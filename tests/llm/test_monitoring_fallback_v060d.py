"""Tests kiểm chứng telemetry, budget, deadline, fallback thật với C và idempotence (v0.6.0-D #45)."""
import io
import json
from pathlib import Path
from urllib import error
import uuid

from fastapi.testclient import TestClient
import pytest

from app.backend.core.database import init_db
from llm.config import Settings
from llm.demo import create_demo_app
from llm.gemini import GenerationError, GeminiGenerator
from llm.input_validation import load_job
from llm.retrieval import DEFAULT_CORPUS, Retriever
from llm.telemetry import BudgetPolicy, BudgetTracker, JsonlTelemetrySink, estimate_cost_usd
from llm.worker import BriefWorker

FIXTURE = Path(__file__).parent / "fixtures" / "brief_job.dev.json"
SOURCE = "development.md#byte-statistics"


class FakeOpener:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = []

    def open(self, req, timeout):
        self.calls.append((req, timeout))
        value = next(self.outcomes)
        if isinstance(value, Exception):
            raise value
        return io.BytesIO(json.dumps(value).encode())


def valid_brief_text(source=SOURCE):
    return json.dumps({
        "summary": "Quan sát flow development, chưa xác nhận intrusion.",
        "checklist": [
            f"Đối chiếu sbytes và dbytes có trong evidence; nếu thiếu thống kê packet hoặc ngữ cảnh dịch vụ, yêu cầu bổ sung trước khi suy luận mục đích lưu lượng. [{source}]"
        ],
        "uncertainty": "Thiếu ngữ cảnh; corpus development chưa được duyệt.",
        "source_references": [source],
    })


def gemini_ok_response(text=None, prompt_tokens=320, completion_tokens=110):
    return {
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text or valid_brief_text()}]}}],
        "usageMetadata": {
            "promptTokenCount": prompt_tokens,
            "candidatesTokenCount": completion_tokens,
            "totalTokenCount": prompt_tokens + completion_tokens,
        },
    }


# ---------------------------------------------------------------------------
# 1. Telemetry: Latency từng pha, tokens, cost, attempts, NO SECRETS
# ---------------------------------------------------------------------------

def test_telemetry_tracks_phases_tokens_cost_and_redacts_secrets(monkeypatch):
    opener = FakeOpener([gemini_ok_response(prompt_tokens=1000, completion_tokens=500)])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)

    secret = "AIza-SUPER-SECRET-KEY-DO-NOT-LOG"
    settings = Settings(api_key=secret, model="gemini-3.1-flash-lite")
    records = []
    log_path = Path("artifacts/test-runs") / f"telemetry-{uuid.uuid4().hex}.jsonl"
    sink = JsonlTelemetrySink(log_path)

    def combined_sink(rec):
        records.append(rec)
        sink(rec)

    try:
        worker = BriefWorker(
            Retriever(DEFAULT_CORPUS),
            GeminiGenerator(settings),
            telemetry_sink=combined_sink,
        )
        job = load_job(FIXTURE)
        result = worker.process(job)

        assert result.status == "success"
        assert len(records) == 1
        rec = records[0]
        assert worker.last_telemetry == rec
        assert rec.retrieval_ms >= 0.0
        assert rec.api_ms >= 0.0
        assert rec.validation_ms >= 0.0
        assert rec.total_ms >= 0.0
        assert rec.attempts == 1
        assert rec.provider_status == "200_STOP"
        assert rec.prompt_tokens == 1000
        assert rec.completion_tokens == 500
        assert rec.total_tokens == 1500
        # gemini-3.1-flash-lite: (1000 * 0.10 + 500 * 0.40) / 1M = 0.0003 USD
        assert rec.estimated_cost_usd == estimate_cost_usd("gemini-3.1-flash-lite", 1000, 500)
        assert rec.estimated_cost_usd > 0

        # Kiểm tra tuyệt đối không lộ secret hay raw payload trong file telemetry
        raw_log = log_path.read_text(encoding="utf-8")
        assert secret not in raw_log
        assert "allowed_checklist_items" not in raw_log
        assert '"sbytes": 680' not in raw_log
    finally:
        if log_path.exists():
            log_path.unlink()


def test_telemetry_sink_rejects_paths_outside_artifacts(tmp_path):
    with pytest.raises(ValueError, match="artifacts"):
        JsonlTelemetrySink(tmp_path / "outside.jsonl")


# ---------------------------------------------------------------------------
# 2. Total deadline & finite retry guardrail
# ---------------------------------------------------------------------------

def test_total_deadline_stops_retry_before_hanging(monkeypatch):
    def http_429():
        return error.HTTPError("https://example.test", 429, "rate-limit-secret", {}, None)

    opener = FakeOpener([http_429(), http_429(), http_429()])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)

    # Giả lập đồng hồ tăng 1.5s mỗi lần gọi monotonic() để sleep 2s sẽ vượt total_deadline=2.0
    ticks = iter([0.0, 0.0, 1.5, 1.5, 2.5, 2.5])
    monkeypatch.setattr("llm.gemini.time.monotonic", lambda: next(ticks))
    sleeps = []
    monkeypatch.setattr("llm.gemini.time.sleep", lambda s: sleeps.append(s))

    settings = Settings(api_key="fake-secret", max_retries=2, timeout_seconds=10, total_deadline_seconds=2.0)
    gen = GeminiGenerator(settings)
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), gen)
    result = worker.process(load_job(FIXTURE))

    assert result.status == "failure"
    assert result.error_code == "ERR_LLM_DEADLINE_EXCEEDED"
    # Đã cắt trước khi sleep vì monotonic (1.5) + sleep (1.0) >= deadline (2.0)
    assert sleeps == []
    assert worker.last_telemetry.attempts == 1
    assert worker.last_telemetry.provider_status == "ERR_LLM_DEADLINE_EXCEEDED"
    assert "fake-secret" not in result.summary
    assert "rate-limit-secret" not in result.uncertainty


# ---------------------------------------------------------------------------
# 3. Budget exhaustion (calls / tokens / cost) — không retry storm
# ---------------------------------------------------------------------------

def test_budget_tracker_blocks_calls_after_limit_without_calling_generator(monkeypatch):
    opener = FakeOpener([
        gemini_ok_response(prompt_tokens=600, completion_tokens=400),
        gemini_ok_response(prompt_tokens=600, completion_tokens=400),
    ])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)

    tracker = BudgetTracker(BudgetPolicy(max_calls=5, max_tokens=900))
    gen = GeminiGenerator(Settings(api_key="fake-secret"))
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), gen, budget_tracker=tracker)
    job = load_job(FIXTURE)

    # Ca 1 thành công (1000 tokens > max_tokens=900)
    first = worker.process(job)
    assert first.status == "success"
    assert len(opener.calls) == 1

    # Ca 2 phải bị chặn TRƯỚC khi gọi Gemini API
    second = worker.process(job)
    assert second.status == "failure"
    assert second.error_code == "ERR_LLM_BUDGET_EXCEEDED"
    assert len(opener.calls) == 1  # không gọi thêm lần nào
    assert worker.last_telemetry.provider_status == "SKIPPED_BUDGET_EXCEEDED"
    assert tracker.snapshot()["rejected_calls"] == 1


# ---------------------------------------------------------------------------
# 4. Diễn tập fallback thật với ứng dụng C: giữ Alert, score, priority & trace
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("fault_outcome,expected_error", [
    (error.HTTPError("https://example.test", 429, "secret-key-429", {}, None), "ERR_LLM_HTTP_429"),
    (error.HTTPError("https://example.test", 503, "secret-key-503", {}, None), "ERR_LLM_HTTP_503"),
    (TimeoutError("secret-timeout"), "ERR_LLM_TIMEOUT"),
    ({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "{bad json"}]}}]}, "ERR_LLM_OUTPUT_SCHEMA"),
])
def test_fault_drill_with_c_app_preserves_alert_score_priority_and_versions(
    tmp_path, monkeypatch, fault_outcome, expected_error
):
    db_path = str(tmp_path / "drill.db")
    monkeypatch.setattr("app.backend.core.database.get_sqlite_path", lambda *a: db_path)
    init_db()

    opener = FakeOpener([fault_outcome])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    monkeypatch.setattr("llm.gemini.time.sleep", lambda s: None)

    secret = "AIza-DRILL-SECRET-999"
    gen = GeminiGenerator(Settings(api_key=secret, max_retries=0))
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), gen)
    app = create_demo_app(worker)
    client = TestClient(app)

    with client:
        event = {"run_id": "drill-run", "event_id": "drill-evt-1", "features": {"sbytes": 680, "dbytes": 1420}}
        alert = client.post("/api/v1/events", json=event).json()
        assert alert["brief_status"] == "pending"

        job = client.get("/demo/jobs").json()[0]
        proc = client.post(f"/demo/jobs/{job['job_id']}/process")
        assert proc.status_code == 200
        assert proc.json()["status"] == "failure"
        assert proc.json()["error_code"] == expected_error

        # Alert vẫn tồn tại nguyên vẹn, score & priority không đổi
        saved_alert = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
        assert saved_alert["brief_status"] == "failed"
        assert saved_alert["score"] == alert["score"]
        assert saved_alert["priority"] == alert["priority"]

        # BriefResult fallback ghi rõ lỗi và giữ phiên bản trace
        saved_brief = client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").json()
        assert saved_brief["status"] == "failure"
        assert saved_brief["error_code"] == expected_error
        assert saved_brief["checklist"] == []
        assert saved_brief["model_version"] == "gemini-3.1-flash-lite"
        assert saved_brief["prompt_version"]
        assert saved_brief["corpus_version"]
        assert saved_brief["index_version"]
        assert secret not in json.dumps(saved_brief)


def test_duplicate_or_late_job_never_overwrites_ready_brief(tmp_path, monkeypatch):
    db_path = str(tmp_path / "idempotence.db")
    monkeypatch.setattr("app.backend.core.database.get_sqlite_path", lambda *a: db_path)
    init_db()

    opener = FakeOpener([gemini_ok_response()])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)

    worker = BriefWorker(Retriever(DEFAULT_CORPUS), GeminiGenerator(Settings(api_key="fake-secret")))
    app = create_demo_app(worker)
    client = TestClient(app)

    with client:
        event = {"run_id": "idem-run", "event_id": "idem-evt-1", "features": {"sbytes": 680, "dbytes": 1420}}
        alert = client.post("/api/v1/events", json=event).json()
        job = client.get("/demo/jobs").json()[0]

        first_proc = client.post(f"/demo/jobs/{job['job_id']}/process")
        assert first_proc.status_code == 200
        metrics = app.state.demo_delivery_metrics[job["job_id"]]
        assert metrics["queue_wait_ms"] >= 0
        assert metrics["callback_ms"] >= 0
        assert metrics["callback_status"] == 200
        ready_brief = client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").json()
        assert ready_brief["status"] == "success"

        # Gửi trùng job_id bị từ chối 409; không gọi LLM lại; không ghi đè brief sẵn có
        dup_proc = client.post(f"/demo/jobs/{job['job_id']}/process")
        assert dup_proc.status_code == 409
        assert len(opener.calls) == 1

        duplicate = client.post("/api/v1/briefs/results", json=ready_brief)
        assert duplicate.status_code == 200
        assert duplicate.json()["status"] == "duplicate"
        stale = dict(ready_brief, status="failure", error_code="ERR_LLM_TIMEOUT", checklist=[], source_references=[])
        assert client.post("/api/v1/briefs/results", json=stale).status_code == 409

        # Gửi late/stale failure callback lên C không được ghi đè brief success trước đó nếu sai/lặp
        after_brief = client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").json()
        assert after_brief["summary"] == ready_brief["summary"]
        assert after_brief["status"] == "success"


# ---------------------------------------------------------------------------
# 5. Đổi model/alias vẫn ghi nhận metadata và quality check vẫn fail nếu sai
# ---------------------------------------------------------------------------

def test_model_alias_change_records_version_and_rejects_bad_citation(monkeypatch):
    bad_citation = json.dumps({
        "summary": "Quan sát flow development.",
        "checklist": [f"Đối chiếu sbytes và dbytes có trong evidence; nếu thiếu thống kê packet hoặc ngữ cảnh dịch vụ, yêu cầu bổ sung trước khi suy luận mục đích lưu lượng. [{SOURCE}]"],
        "uncertainty": "Thiếu ngữ cảnh.",
        "source_references": ["unverified-alias-source"],
    })
    opener = FakeOpener([gemini_ok_response(text=bad_citation)])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)

    gen = GeminiGenerator(Settings(api_key="fake-secret", model="gemini-2.5-flash"))
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), gen)
    result = worker.process(load_job(FIXTURE))

    assert result.status == "failure"
    assert result.error_code == "ERR_LLM_CITATION"
    assert result.model_version == "gemini-2.5-flash"
    assert worker.last_telemetry.model_version == "gemini-2.5-flash"


def test_retry_consumes_attempt_budget(monkeypatch):
    opener = FakeOpener([error.HTTPError("https://example.test", 429, "secret", {}, None), gemini_ok_response()])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    monkeypatch.setattr("llm.gemini.time.sleep", lambda seconds: None)
    tracker = BudgetTracker(BudgetPolicy(max_calls=1))
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), GeminiGenerator(Settings(api_key="fake", max_retries=2)), budget_tracker=tracker)
    result = worker.process(load_job(FIXTURE))
    assert result.error_code == "ERR_LLM_BUDGET_EXCEEDED"
    assert len(opener.calls) == tracker.snapshot()["calls_used"] == 1
    assert worker.last_telemetry.attempts == 1


def test_monitoring_sink_failure_does_not_discard_brief(monkeypatch):
    opener = FakeOpener([gemini_ok_response()])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    def broken_sink(record):
        raise OSError("secret-disk-error")
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), GeminiGenerator(Settings(api_key="fake")), telemetry_sink=broken_sink)
    assert worker.process(load_job(FIXTURE)).status == "success"
    assert worker.last_telemetry.status == "success"


def test_late_provider_response_is_not_accepted(monkeypatch):
    now = [0.0]
    class SlowOpener(FakeOpener):
        def open(self, req, timeout):
            result = super().open(req, timeout)
            now[0] = 3.0
            return result
    monkeypatch.setattr("llm.gemini.time.monotonic", lambda: now[0])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: SlowOpener([gemini_ok_response()]))
    generator = GeminiGenerator(Settings(api_key="fake", total_deadline_seconds=2))
    with pytest.raises(GenerationError, match="ERR_LLM_DEADLINE_EXCEEDED"):
        generator.generate("{}")


@pytest.mark.parametrize("kwargs", [{"max_calls": 1.5}, {"max_tokens": True}, {"max_cost_usd": float("nan")}, {"max_cost_usd": float("inf")}])
def test_invalid_budget_is_rejected(kwargs):
    with pytest.raises(ValueError):
        BudgetPolicy(**kwargs)


def test_new_model_preserves_provider_version_without_inventing_price(monkeypatch):
    response = gemini_ok_response()
    response["modelVersion"] = "gemini-3.5-flash-lite-snapshot"
    opener = FakeOpener([response])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), GeminiGenerator(Settings(api_key="fake", model="gemini-3.5-flash-lite")))
    assert worker.process(load_job(FIXTURE)).status == "success"
    record = worker.last_telemetry
    assert record.model_version == "gemini-3.5-flash-lite"
    assert record.provider_model_version == "gemini-3.5-flash-lite-snapshot"
    assert record.usage_available is True
    assert record.estimated_cost_usd is None and record.cost_status == "unknown"
    assert estimate_cost_usd("gemini-3.5-flash-lite", 1000, 500) is None
    assert estimate_cost_usd("provider-dev-real-model", 1000, 500) is None


def test_unknown_price_with_monetary_budget_is_rejected_before_transport(monkeypatch):
    opener = FakeOpener([])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    tracker = BudgetTracker(BudgetPolicy(max_cost_usd=1))
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), GeminiGenerator(Settings(api_key="fake", model="gemini-3.5-flash-lite")), budget_tracker=tracker)
    assert worker.process(load_job(FIXTURE)).error_code == "ERR_LLM_BUDGET_EXCEEDED"
    assert opener.calls == [] and tracker.calls_used == 0


def test_missing_usage_is_unknown_and_blocks_next_token_limited_call(monkeypatch):
    response = gemini_ok_response()
    response.pop("usageMetadata")
    opener = FakeOpener([response])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    tracker = BudgetTracker(BudgetPolicy(max_tokens=10000))
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), GeminiGenerator(Settings(api_key="fake")), budget_tracker=tracker)
    assert worker.process(load_job(FIXTURE)).status == "success"
    assert worker.last_telemetry.usage_available is False
    assert worker.last_telemetry.estimated_cost_usd is None
    assert tracker.snapshot()["usage_unknown"] is True
    assert worker.process(load_job(FIXTURE)).error_code == "ERR_LLM_BUDGET_EXCEEDED"
    assert len(opener.calls) == 1
