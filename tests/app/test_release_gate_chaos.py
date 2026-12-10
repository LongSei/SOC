"""Cổng phát hành v1.0.0, phần chaos LLM (deployment/release-gate/protocol.v1.json, parts.chaos_llm).

Provider LLM lỗi 503/timeout 100% và 50%: GeminiGenerator thật của D chạy trong worker nền của C,
chỉ transport HTTP (urllib build_opener) bị thay bằng bản giả. Không gọi mạng, key là chuỗi giả.
ML dùng mock (sttl=254 -> score 0.95) để mọi event thành alert và cô lập phần LLM.
"""
from __future__ import annotations

import io
import json
import os
import socket
import sys
import threading
import time
import urllib.error
from pathlib import Path

import pytest

from app.backend.services import brief_worker
from app.backend.services.brief_queue import get_brief_queue, reset_brief_queue
from app.backend.services.brief_worker import DeterministicStubGenerator, get_brief_runner, reset_brief_runner

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deployment"))
import release_gate  # noqa: E402

N_EVENTS = 40
LLM_ERRORS = {"http503": "ERR_LLM_HTTP_503", "timeout": "ERR_LLM_TIMEOUT"}
SCENARIOS = {
    "http503_all": ("http503", "all"),
    "timeout_all": ("timeout", "all"),
    "http503_half": ("http503", "odd"),
}
REPORT: dict = {}


class FakeTransport:
    """Thay ``urllib.request.build_opener`` trong llm.gemini: chặn tới khi ``release`` rồi trả lỗi/OK."""

    def __init__(self, error: str, pattern: str):
        self.error = error
        self.pattern = pattern
        self.release = threading.Event()
        self.lock = threading.Lock()
        self.calls = 0
        self.failed = 0

    def build_opener(self, *handlers):
        return self

    def open(self, req, timeout=None):
        assert self.release.wait(30), "transport giả không được mở trong 30 s"
        with self.lock:
            self.calls += 1
            fail = self.pattern == "all" or self.calls % 2 == 1
            if fail:
                self.failed += 1
        assert "generativelanguage.googleapis.com" in req.full_url  # đúng đường gọi Gemini của D
        if fail and self.error == "http503":
            raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {}, io.BytesIO(b""))
        if fail:
            raise socket.timeout("timed out")
        payload = json.loads(req.data)["contents"][0]["parts"][0]["text"]
        text = DeterministicStubGenerator().generate(payload)
        body = {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2},
                "modelVersion": "fake-transport"}
        return _Response(json.dumps(body).encode("utf-8"))


class _Response(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@pytest.fixture
def gemini_chaos(client, override_settings, monkeypatch, tmp_path):
    """Worker gemini nền (2 thread) với key giả; trả hàm cài transport giả cho từng kịch bản."""
    for name in ("GEMINI_KEY",):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "release-gate-fake-key-not-real")
    monkeypatch.setenv("D_LLM_MAX_RETRIES", "0")  # mặc định production
    monkeypatch.setattr(brief_worker, "ROOT", tmp_path)  # không đọc .env của máy
    (tmp_path / ".env").write_text("", encoding="utf-8")
    override_settings(ml_adapter="mock", policy_mode="mock-score-bands", brief_worker="gemini",
                      brief_async=True, brief_workers=2, brief_max_attempts=2, brief_retry_backoff_s=0.05,
                      auto_dispatch_brief=True)
    reset_brief_queue()
    reset_brief_runner()
    runner = get_brief_runner()
    assert runner.describe()["mode"] == "gemini" and runner.config_error is None

    def install(error: str, pattern: str) -> FakeTransport:
        import llm.gemini

        fake = FakeTransport(error, pattern)
        monkeypatch.setattr(llm.gemini.request, "build_opener", fake.build_opener)
        get_brief_queue().start(2)
        return fake

    yield install
    reset_brief_queue()
    reset_brief_runner()


def _event(sample_event, i: int, run_id: str) -> dict:
    event = json.loads(json.dumps(sample_event))
    event.update(run_id=run_id, event_id=f"evt-chaos-{i:03d}")
    event["features"]["sttl"] = 254  # mock ML -> 0.95 -> alert
    return event


def _wait_drained(client, timeout: float = 60) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        queue = client.get("/api/v1/metrics").json()["durable"]["brief_queue"]
        if queue["depth"] == 0:
            return queue
        time.sleep(0.1)
    raise AssertionError("hàng đợi brief không xả hết trong thời hạn")


def _find_count(obj, key: str):
    """Tìm mọi giá trị số gắn với ``key`` trong JSON metrics (không phụ thuộc chỗ C đặt metric)."""
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and isinstance(v, int):
                found.append(v)
            found.extend(_find_count(v, key))
    elif isinstance(obj, list):
        for v in obj:
            found.extend(_find_count(v, key))
    return found


def _run_scenario(client, sample_event, install, name: str) -> dict:
    error, pattern = SCENARIOS[name]
    fake = install(error, pattern)
    run_id = f"rg-chaos-{name}"
    events = [_event(sample_event, i, run_id) for i in range(N_EVENTS)]

    # C1: alert lưu và đọc được trước khi LLM trả lời (transport còn bị chặn).
    posted = {}
    for event in events:
        res = client.post("/api/v1/events", json=event)
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["brief_status"] == "pending"
        got = client.get(f"/api/v1/alerts/{body['alert_id']}")
        assert got.status_code == 200
        posted[body["alert_id"]] = got.json()
    assert fake.calls == 0
    audit_before = client.get("/api/v1/audit", params={"limit": 1000}).json()

    fake.release.set()
    _wait_drained(client)

    # C2: không mất alert, không đổi kết luận ML/case.
    alerts = {aid: client.get(f"/api/v1/alerts/{aid}").json() for aid in posted}
    assert all("alert_id" in a for a in alerts.values())
    for aid, before in posted.items():
        after = alerts[aid]
        for field in ("priority", "score", "case_status", "policy_version", "created_at_ms", "event_id"):
            assert after[field] == before[field], (aid, field)

    # C3 + C4: đúng một job/brief mỗi alert, trạng thái brief phản ánh thất bại.
    from app.backend.repositories.db import SOCRepository

    repo = SOCRepository()
    statuses = {"failed": 0, "ready": 0}
    error_codes: dict = {}
    job_status_of_failed: dict = {}
    from app.backend.core.database import db_transaction

    with db_transaction(repo.db_path) as conn:
        jobs = conn.execute("SELECT alert_id, COUNT(*) AS n FROM brief_jobs WHERE run_id = ? GROUP BY alert_id",
                            (run_id,)).fetchall()
        results = conn.execute("SELECT alert_id, COUNT(*) AS n FROM brief_results WHERE run_id = ? "
                               "GROUP BY alert_id", (run_id,)).fetchall()
    assert len(jobs) == N_EVENTS and all(r["n"] == 1 for r in jobs)
    assert len(results) == N_EVENTS and all(r["n"] == 1 for r in results)
    assert fake.calls == N_EVENTS  # max_retries 0: một lời gọi mỗi job, không gọi lặp
    for aid in posted:
        alert = client.get(f"/api/v1/alerts/{aid}").json()
        brief = client.get(f"/api/v1/alerts/{aid}/brief").json()
        if brief["status"] == "failure":
            assert alert["brief_status"] == "failed"
            assert brief["error_code"] == LLM_ERRORS[error]
            assert brief["checklist"] == [] and brief["source_references"] == []
            error_codes[brief["error_code"]] = error_codes.get(brief["error_code"], 0) + 1
            job = repo.get_brief_job(brief["job_id"])
            job_status_of_failed[job["status"]] = job_status_of_failed.get(job["status"], 0) + 1
        else:
            assert brief["status"] == "success" and alert["brief_status"] == "ready"
        statuses[alert["brief_status"]] += 1
    expected_failed = N_EVENTS if pattern == "all" else N_EVENTS // 2
    assert statuses == {"failed": expected_failed, "ready": N_EVENTS - expected_failed}
    assert fake.failed == expected_failed

    # C5: audit trước khi mở transport còn nguyên; không có action nào; gửi lại không tạo job/lời gọi mới.
    audit_after = client.get("/api/v1/audit", params={"limit": 1000}).json()
    after_ids = {json.dumps(e, sort_keys=True) for e in audit_after}
    assert all(json.dumps(e, sort_keys=True) in after_ids for e in audit_before)
    metrics = client.get("/api/v1/metrics").json()["durable"]
    assert metrics["analyst_actions_by_type"] == {}
    for event in events:
        res = client.post("/api/v1/events", json=event)
        assert res.status_code == 201 and res.json()["duplicate"] is True
    time.sleep(0.3)
    assert fake.calls == N_EVENTS
    with db_transaction(repo.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM brief_jobs WHERE run_id = ?", (run_id,)).fetchone()[0] == N_EVENTS

    # C6: metric mức alert thấy lỗi.
    metrics = client.get("/api/v1/metrics").json()["durable"]
    assert metrics["alerts_by_brief_status"].get("failed", 0) == expected_failed

    REPORT[name] = {
        "events": N_EVENTS, "alerts": len(alerts), "transport_calls": fake.calls,
        "brief_status": statuses, "error_codes": error_codes,
        "job_status_of_failed_briefs": job_status_of_failed,
        "terminal_errors": metrics["brief_queue"]["terminal_errors"],
        "jobs_by_status": metrics["brief_queue"]["jobs_by_status"],
    }
    return {"metrics": metrics, "error_code": LLM_ERRORS[error], "failed": expected_failed}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_llm_outage_keeps_alerts_and_marks_brief_failed(client, sample_event, gemini_chaos, name):
    _run_scenario(client, sample_event, gemini_chaos, name)


def test_llm_failures_visible_in_job_level_metrics(client, sample_event, gemini_chaos):
    """Bỏ xfail strict: cần #151 (metric BriefResult theo error_code, xếp chồng trên #125) đã vào main.

    Bản tích hợp (main + #125 + #151 + ...) cho XPASS ở CI run 48522144398. Merge #149 sau #125 và #151.
    """
    out = _run_scenario(client, sample_event, gemini_chaos, "http503_all")
    assert out["failed"] in _find_count(out["metrics"], out["error_code"])
    REPORT["job_level_failure_signal"] = {"error_code": out["error_code"], "failed": out["failed"]}


def test_external_worker_failure_callback_does_not_overwrite(client, sample_event, override_settings):
    """Worker D ngoài gửi BriefResult failure qua callback: không đổi alert, idempotent, 409 khi khác."""
    override_settings(ml_adapter="mock", brief_worker="stub", brief_async=True, auto_dispatch_brief=True)
    reset_brief_queue()  # không có thread nền: job giữ queued để worker ngoài trả lời
    event = _event(sample_event, 0, "rg-chaos-callback")
    alert = client.post("/api/v1/events", json=event).json()
    from app.backend.repositories.db import SOCRepository

    repo = SOCRepository()
    from app.backend.core.database import db_transaction

    with db_transaction(repo.db_path) as conn:
        job_id = conn.execute("SELECT job_id FROM brief_jobs WHERE alert_id = ?",
                              (alert["alert_id"],)).fetchone()[0]
    failure = {
        "job_id": job_id, "run_id": event["run_id"], "event_id": event["event_id"], "alert_id": alert["alert_id"],
        "schema_version": "1.0.0", "status": "failure", "error_code": "ERR_LLM_HTTP_503",
        "summary": "Chưa tạo được Incident Brief hợp lệ.", "checklist": [], "uncertainty": "Provider lỗi 503.",
        "source_references": [], "model_version": "gemini-fake", "prompt_version": "p", "corpus_version": "c",
        "index_version": "i",
    }
    first = client.post("/api/v1/briefs/results", json=failure)
    assert first.status_code == 200 and first.json()["status"] == "accepted"
    again = client.post("/api/v1/briefs/results", json=failure)
    assert again.status_code == 200 and again.json()["status"] == "duplicate"
    success = dict(failure, status="success", error_code=None, summary="ok")
    assert client.post("/api/v1/briefs/results", json=success).status_code == 409
    stored = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
    assert stored["brief_status"] == "failed"
    for field in ("priority", "score", "case_status", "created_at_ms"):
        assert stored[field] == alert[field]
    REPORT["external_callback_failure"] = {"accepted": True, "duplicate": True, "conflict_409": True}


def test_zz_write_chaos_report():
    """Ghi report JSON cho artifact CI (chạy sau các test trên trong cùng file)."""
    out = os.environ.get("SOC_RELEASE_GATE_OUT", "").strip()
    if not out:
        pytest.skip("SOC_RELEASE_GATE_OUT không đặt: không ghi report")
    scenarios = [n for n in SCENARIOS if n in REPORT]
    criteria = {f"{n}_C1-C6": n in REPORT for n in SCENARIOS}
    criteria["external_callback_C5"] = "external_callback_failure" in REPORT
    criteria["C7_job_level_failure_signal"] = "job_level_failure_signal" in REPORT
    report = {
        "protocol": "deployment/release-gate/protocol.v1.json", "part": "chaos_llm",
        "commit": release_gate.git_commit(), "runner": release_gate.runner_info(), "scenarios": REPORT,
        "verdict": {"criteria": criteria, "pass": all(criteria.values()) and len(scenarios) == len(SCENARIOS),
                    "xfail": []},
    }
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / "chaos-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                 encoding="utf-8")
