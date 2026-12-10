"""BriefRunner của C với LLM_PROVIDER (gemini mặc định, openrouter, gemini_then_openrouter).

HTTP giả hoàn toàn (không mạng, không key thật). Bất biến: alert giữ nguyên khi LLM lỗi,
thiếu key -> ERR_LLM_CONFIG và /ready 503, BriefResult.model_version là model thực tế.
"""
import io
import json
from pathlib import Path
from urllib import error

import pytest
from fastapi.testclient import TestClient

from app.backend.application import create_app
from app.backend.core.database import init_db
from app.backend.services import brief_worker
from app.backend.services.brief_worker import DeterministicStubGenerator, get_brief_runner, reset_brief_runner

ENV_NAMES = ("GEMINI_API_KEY", "GEMINI_KEY", "GEMINI_MODEL", "OPENROUTER_API_KEY", "OPENROUTER_MODEL",
             "OPENROUTER_TIMEOUT_SECONDS", "LLM_PROVIDER")
OR_MODEL = "openrouter:google/gemini-3.1-flash-lite"


def _brief_text(payload):
    # Nội dung hợp lệ theo guard: chọn nguyên văn bước đã retrieve (như stub xác định của C).
    return DeterministicStubGenerator().generate(payload)


class RoutingOpener:
    def __init__(self, gemini=(), openrouter=()):
        self.outcomes = {"generativelanguage.googleapis.com": list(gemini), "openrouter.ai": list(openrouter)}
        self.calls = []

    def open(self, req, timeout):
        self.calls.append(req.host)
        outcome = self.outcomes[req.host].pop(0)
        if isinstance(outcome, int):
            raise error.HTTPError("https://example.test", outcome, "x", {}, io.BytesIO(b""))
        body = json.loads(req.data)
        if req.host == "openrouter.ai":
            text = _brief_text(body["messages"][1]["content"])
            data = {"model": "google/gemini-3.1-flash-lite",
                    "choices": [{"finish_reason": "stop", "message": {"content": text}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
        else:
            text = _brief_text(body["contents"][0]["parts"][0]["text"])
            data = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]}
        return io.BytesIO(json.dumps(data).encode())


@pytest.fixture
def llm_env(monkeypatch, tmp_path, override_settings):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(brief_worker, "ROOT", tmp_path)  # .env mặc định -> file tạm

    def apply(env_text="", **outcomes):
        (tmp_path / ".env").write_text(env_text, encoding="utf-8")
        opener = RoutingOpener(**outcomes)
        monkeypatch.setattr("urllib.request.build_opener", lambda *args: opener)
        override_settings(brief_worker="gemini", brief_async=False)
        reset_brief_runner()
        generator = get_brief_runner().generator
        if hasattr(generator, "_sleep"):
            generator._sleep = lambda seconds: None
        return opener

    yield apply
    from app.backend.services.brief_queue import reset_brief_queue

    reset_brief_queue()
    reset_brief_runner()


def _post(client, sample_event):
    alert = client.post("/api/v1/events", json=sample_event).json()
    stored = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
    brief = client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").json()
    assert stored["priority"] == alert["priority"] and stored["score"] == alert["score"]
    return stored, brief


def test_default_provider_is_gemini_unchanged(client, sample_event, llm_env):
    opener = llm_env("GEMINI_API_KEY=g-fake\n", gemini=["ok"])
    runner = get_brief_runner()
    assert runner.describe()["provider"] == "gemini" and runner.describe()["llm_real"] is True
    assert type(runner.generator).__name__ == "GeminiGenerator"
    stored, brief = _post(client, sample_event)
    assert brief["status"] == "success" and brief["model_version"] == "gemini-3.1-flash-lite"
    assert opener.calls == ["generativelanguage.googleapis.com"]


def test_openrouter_only_records_openrouter_model(client, sample_event, llm_env):
    opener = llm_env("LLM_PROVIDER=openrouter\nOPENROUTER_API_KEY=o-fake\n", openrouter=["ok"])
    stored, brief = _post(client, sample_event)
    assert brief["status"] == "success" and brief["model_version"] == OR_MODEL
    assert stored["brief_status"] == "ready" and opener.calls == ["openrouter.ai"]


def test_fallback_success_records_openrouter_model(client, sample_event, llm_env):
    opener = llm_env("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\nOPENROUTER_API_KEY=o\n",
                     gemini=[503], openrouter=["ok"])
    assert get_brief_runner().describe()["provider_chain"] == ["gemini-3.1-flash-lite", OR_MODEL]
    stored, brief = _post(client, sample_event)
    assert brief["status"] == "success" and brief["model_version"] == OR_MODEL
    assert opener.calls == ["generativelanguage.googleapis.com", "openrouter.ai"]


def test_fallback_then_gemini_success_on_same_thread_records_gemini(client, sample_event, llm_env):
    llm_env("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\nOPENROUTER_API_KEY=o\n",
            gemini=[429, "ok"], openrouter=["ok"])
    _, first = _post(client, sample_event)
    _, second = _post(client, {**sample_event, "event_id": "evt-002"})
    assert first["model_version"] == OR_MODEL
    assert second["model_version"] == "gemini-3.1-flash-lite"


def test_fallback_failure_keeps_alert(client, sample_event, llm_env):
    llm_env("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\nOPENROUTER_API_KEY=o\n",
            gemini=[503], openrouter=[503])
    stored, brief = _post(client, sample_event)
    assert stored["brief_status"] == "failed"
    assert brief["status"] == "failure" and brief["error_code"] == "ERR_LLM_HTTP_503"
    assert brief["model_version"] == OR_MODEL  # provider cuối cùng đã thử


@pytest.mark.parametrize("env_text,provider", [
    ("LLM_PROVIDER=openrouter\nGEMINI_API_KEY=g\n", "openrouter"),
    ("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\n", "gemini_then_openrouter"),
    ("LLM_PROVIDER=nonsense\nGEMINI_API_KEY=g\n", "invalid"),
])
def test_missing_openrouter_key_or_bad_provider_is_config_error(client, sample_event, llm_env, env_text, provider):
    opener = llm_env(env_text)
    status = get_brief_runner().describe()
    assert status["config_error"] == "ERR_LLM_CONFIG" and status["llm_real"] is False
    assert status["provider"] == provider
    stored, brief = _post(client, sample_event)
    assert brief["status"] == "failure" and brief["error_code"] == "ERR_LLM_CONFIG"
    assert stored["brief_status"] == "failed" and opener.calls == []


# ------------------------------------------------------------------ /ready
TOKENS = {"reader": "reader-token-0123456789", "ingest": "ingest-token-0123456789"}


@pytest.fixture
def ready_app(tmp_path, override_settings):
    db = tmp_path / "ready.sqlite"
    override_settings(database_url=f"sqlite:///{db}", auth_mode="keys", api_key="", ingest_api_key="",
                      worker_api_key="", auth_tokens=",".join(f"{r}:{r}-user:{t}" for r, t in TOKENS.items()))
    init_db(str(db))
    return db


def _ready():
    with TestClient(create_app()) as c:
        return c.get("/ready")


def test_ready_503_when_openrouter_key_missing(ready_app, llm_env):
    llm_env("LLM_PROVIDER=openrouter\n")
    r = _ready()
    assert r.status_code == 503 and r.json()["checks"]["brief_llm_configured"] is False
    assert "openrouter" not in r.text.lower()  # chỉ boolean, không lộ cấu hình


def test_ready_200_when_provider_configured(ready_app, llm_env):
    llm_env("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\nOPENROUTER_API_KEY=o\n")
    r = _ready()
    assert r.status_code == 200 and r.json()["checks"]["brief_llm_configured"] is True


def test_ready_ignores_llm_check_for_stub_mode(ready_app, override_settings):
    override_settings(brief_worker="stub", brief_async=False)
    reset_brief_runner()
    try:
        r = _ready()
    finally:
        reset_brief_runner()
    assert r.status_code == 200 and r.json()["checks"]["brief_llm_configured"] is True


# ------------------------------------------- deadline sau backoff và model_version khi skip (review #166)
JOB_FIXTURE = Path(__file__).resolve().parents[1] / "llm" / "fixtures" / "brief_job.dev.json"
FALLBACK_ENV = "LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\nOPENROUTER_API_KEY=o\n"


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def clocked_runner(monkeypatch, llm_env):
    """BriefRunner đầy đủ (worker D + FallbackGenerator) với đồng hồ giả và deadline tổng 3,5 s."""
    from llm.input_validation import load_job
    from llm.providers import FallbackGenerator

    clock = _Clock()
    monkeypatch.setattr("time.monotonic", clock)
    monkeypatch.setattr("time.perf_counter", clock)
    monkeypatch.setattr(FallbackGenerator, "total_deadline_seconds", property(lambda self: 3.5))

    def build(wake_at=None, max_calls=None, **outcomes):
        opener = llm_env(FALLBACK_ENV, **outcomes)
        original = opener.open
        opener.times, opener.timeouts = [], []

        def open_(req, timeout):
            opener.times.append(clock())
            opener.timeouts.append(timeout)
            return original(req, timeout)

        opener.open = open_
        runner = brief_worker.BriefRunner("gemini", max_calls=max_calls)

        def sleep(seconds):
            clock.now = wake_at if wake_at is not None else clock.now + seconds

        runner.generator._sleep = sleep
        runner.generator._jitter = lambda low, high: 1.0
        return runner, opener, load_job(JOB_FIXTURE)

    return build


def test_runner_oversleep_past_deadline_sends_no_secondary_request(clocked_runner):
    runner, opener, job = clocked_runner(wake_at=11.0, gemini=[503], openrouter=["ok"])
    result = runner.run(job)
    assert opener.calls == ["generativelanguage.googleapis.com"]  # không có HTTP phụ tại t=11
    assert result.status == "failure" and result.error_code == "ERR_LLM_DEADLINE_EXCEEDED"
    assert result.model_version == "gemini-3.1-flash-lite"
    record = runner.worker.last_telemetry
    assert record.provider_status == "HTTP_503>openrouter:SKIPPED_DEADLINE_AFTER_BACKOFF"
    assert record.attempts == 1 and record.model_version == "gemini-3.1-flash-lite"


def test_runner_normal_backoff_secondary_gets_real_remaining_timeout(clocked_runner):
    runner, opener, job = clocked_runner(gemini=[503], openrouter=["ok"])
    result = runner.run(job)
    assert opener.calls == ["generativelanguage.googleapis.com", "openrouter.ai"]
    assert opener.times == [0.0, 1.0]
    assert opener.timeouts[1] == pytest.approx(2.5)  # 3,5 s - 1 s backoff, dưới timeout cấu hình
    assert result.status == "success" and result.model_version == OR_MODEL


def test_runner_budget_blocks_secondary_records_primary_model(clocked_runner):
    runner, opener, job = clocked_runner(max_calls=1, gemini=[503], openrouter=["ok"])
    result = runner.run(job)
    assert opener.calls == ["generativelanguage.googleapis.com"]
    assert result.status == "failure" and result.error_code == "ERR_LLM_BUDGET_EXCEEDED"
    assert result.model_version == "gemini-3.1-flash-lite"  # OpenRouter không có request
    assert runner.worker.last_telemetry.provider_status == "HTTP_503>openrouter:SKIPPED_BUDGET_EXCEEDED"
    assert runner.budget_tracker.snapshot()["calls_used"] == 1


def test_status_reports_llm_provider_under_brief_worker(ready_app, llm_env):
    # Provider LLM chỉ nằm ở brief_worker.provider/provider_chain. Cấp ngoài không có khóa
    # "provider" (jq .provider -> null vì khóa vắng mặt); model_version cấp ngoài là của ML.
    llm_env(FALLBACK_ENV)
    with TestClient(create_app()) as c:
        body = c.get("/api/v1/status", headers={"Authorization": "Bearer " + TOKENS["reader"]}).json()
    assert body["brief_worker"]["provider"] == "gemini_then_openrouter"
    assert body["brief_worker"]["provider_chain"] == ["gemini-3.1-flash-lite", OR_MODEL]
    assert "provider" not in body
    assert body["model_version"] != body["brief_worker"]["generator"]
