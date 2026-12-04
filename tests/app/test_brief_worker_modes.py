"""Worker brief thật của D chạy trong backend C (SOC_BRIEF_WORKER=stub|gemini|disabled)."""
import json
from pathlib import Path

import pytest

from app.backend.services import brief_worker
from app.backend.services.brief_worker import BriefRunner, get_brief_runner, reset_brief_runner
from llm.retrieval import Retriever

ROOT = Path(__file__).resolve().parents[2]
REPLAY = ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl"
SCHEMA = ROOT / "data/fixtures/unsw-v2-development/runtime/event.schema.json"


@pytest.fixture
def worker_mode(override_settings):
    def apply(mode, **extra):
        override_settings(brief_worker=mode, brief_async=False, **extra)
        reset_brief_runner()

    yield apply
    from app.backend.services.brief_queue import reset_brief_queue

    reset_brief_queue()  # dừng thread worker trước khi đổi mode/xóa DB
    reset_brief_runner()


def _brief(client, alert_id):
    res = client.get(f"/api/v1/alerts/{alert_id}/brief")
    assert res.status_code == 200
    return res.json()


def test_stub_worker_uses_real_retrieval_and_citations(client, sample_event, worker_mode):
    worker_mode("stub")
    alert = client.post("/api/v1/events", json=sample_event).json()
    assert client.get(f"/api/v1/alerts/{alert['alert_id']}").json()["brief_status"] == "ready"
    brief = _brief(client, alert["alert_id"])
    assert brief["status"] == "success"
    assert brief["model_version"] == brief_worker.STUB_MODEL_VERSION
    allowed = {p.source_id for p in Retriever().passages}
    assert brief["source_references"] and set(brief["source_references"]) <= allowed
    assert brief["corpus_version"].startswith("dev-sha256:")


def test_worker_exception_keeps_alert_and_marks_failed(client, sample_event, worker_mode, monkeypatch):
    worker_mode("stub")
    runner = get_brief_runner()

    def boom(job):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(runner.worker, "process", boom)
    alert = client.post("/api/v1/events", json=sample_event).json()
    stored = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
    assert stored["brief_status"] == "failed"
    assert stored["priority"] == alert["priority"] and stored["score"] == alert["score"]
    brief = _brief(client, alert["alert_id"])
    assert brief["status"] == "failure" and brief["error_code"] == "ERR_WORKER_EXCEPTION"


def test_gemini_without_key_fails_instead_of_stub(client, sample_event, worker_mode, monkeypatch, tmp_path):
    for name in ("GEMINI_API_KEY", "GEMINI_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(brief_worker, "ROOT", tmp_path)  # .env mặc định -> file rỗng
    (tmp_path / ".env").write_text("GEMINI_API_KEY=\n", encoding="utf-8")
    worker_mode("gemini")
    assert get_brief_runner().describe()["llm_real"] is False
    alert = client.post("/api/v1/events", json=sample_event).json()
    brief = _brief(client, alert["alert_id"])
    assert brief["status"] == "failure" and brief["error_code"] == "ERR_LLM_CONFIG"
    assert brief["model_version"] != brief_worker.STUB_MODEL_VERSION
    assert client.get(f"/api/v1/alerts/{alert['alert_id']}").json()["brief_status"] == "failed"


def test_disabled_worker_keeps_alert_without_job(client, sample_event, worker_mode):
    worker_mode("disabled")
    alert = client.post("/api/v1/events", json=sample_event).json()
    assert alert["brief_status"] == "not_requested"
    assert client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").status_code == 404


def test_duplicate_post_does_not_create_second_job(client, sample_event, worker_mode, monkeypatch):
    worker_mode("stub")
    runner = get_brief_runner()
    calls = []
    original = runner.run

    def counting(job):
        calls.append(job.job_id)
        return original(job)

    monkeypatch.setattr(runner, "run", counting)
    first = client.post("/api/v1/events", json=sample_event)
    second = client.post("/api/v1/events", json=sample_event)
    assert second.json()["duplicate"] is True
    assert second.json()["alert_id"] == first.json()["alert_id"]
    assert len(calls) == 1


def test_async_worker_stores_result_after_response(client, sample_event, worker_mode, override_settings, monkeypatch):
    import threading

    worker_mode("stub")
    override_settings(brief_async=True, brief_workers=1)
    runner = get_brief_runner()
    release = threading.Event()
    original_run = runner.run

    def gated_run(job):  # worker chỉ chạy sau khi request đã trả -> pending là xác định
        assert release.wait(10)
        return original_run(job)

    monkeypatch.setattr(runner, "run", gated_run)
    from app.backend.services.brief_queue import get_brief_queue

    get_brief_queue().start(1)  # client fixture đã chạy lifespan trước khi đổi mode
    alert = client.post("/api/v1/events", json=sample_event).json()
    assert alert["brief_status"] == "pending"
    assert client.get(f"/api/v1/alerts/{alert['alert_id']}").json()["brief_status"] == "pending"
    release.set()
    import time

    deadline = time.time() + 20
    status = "pending"
    while time.time() < deadline and status == "pending":
        time.sleep(0.05)
        status = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()["brief_status"]
    assert status == "ready"


def test_pending_briefs_fail_on_restart(client, sample_event, worker_mode):
    from app.backend.repositories.db import SOCRepository

    worker_mode("disabled")
    alert = client.post("/api/v1/events", json=sample_event).json()
    repo = SOCRepository()
    repo.update_alert_brief_status(alert["alert_id"], brief_worker.BriefStatus.PENDING)
    assert repo.fail_pending_briefs() == 1
    stored = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
    assert stored["brief_status"] == "failed" and stored["priority"] == alert["priority"]


def test_invalid_mode_rejected():
    with pytest.raises(ValueError):
        BriefRunner("mock")


def test_real_bundle_binary_review_and_stub_end_to_end(client, worker_mode, override_settings):
    """B thật + policy binary-review + D worker: flagged -> Medium + brief; binary 0 -> không alert/job."""
    worker_mode("stub", ml_adapter="bundle", policy_mode="binary-review", event_schema_path=str(SCHEMA))
    events = {e["event_id"]: e for e in map(json.loads, REPLAY.read_text().splitlines())}
    flagged = client.post("/api/v1/events", json=events["evt-0013"])
    assert flagged.status_code == 201
    body = flagged.json()
    assert body["priority"] == "Medium" and body["score"] == pytest.approx(0.9306, abs=1e-4)
    assert _brief(client, body["alert_id"])["status"] == "success"
    quiet = client.post("/api/v1/events", json=events["evt-0001"])
    assert quiet.status_code == 200 and quiet.json()["outcome"] == "Not flagged"
    assert "alert_id" not in quiet.json()
    assert len(client.get("/api/v1/alerts").json()) == 1
    health = client.get("/api/v1/status").json()
    assert health["model_version"] == "v0.2.0_f2_optimized"
    assert health["brief_worker"]["mode"] == "stub" and health["brief_worker"]["llm_real"] is False


def test_brief_runner_budget_and_telemetry_wiring(client, sample_event, worker_mode, override_settings):
    """BriefRunner nối BudgetTracker + JsonlTelemetrySink của D; quá cap trả ERR_LLM_BUDGET_EXCEEDED và giữ alert."""
    telemetry_file = Path("artifacts/test-brief-runner-telemetry.jsonl")
    if telemetry_file.exists():
        telemetry_file.unlink()
    try:
        worker_mode("stub", brief_max_calls=1, brief_telemetry_path=str(telemetry_file))
        r1 = client.post("/api/v1/events", json=sample_event)
        assert r1.status_code == 201
        b1 = _brief(client, r1.json()["alert_id"])
        assert b1["status"] == "success"

        ev2 = dict(sample_event, event_id="evt-002")
        r2 = client.post("/api/v1/events", json=ev2)
        assert r2.status_code == 201
        b2 = _brief(client, r2.json()["alert_id"])
        assert b2["status"] == "failure" and b2["error_code"] == "ERR_LLM_BUDGET_EXCEEDED"
        assert client.get(f"/api/v1/alerts/{r2.json()['alert_id']}").json()["priority"] == r2.json()["priority"]

        info = get_brief_runner().describe()
        assert info["telemetry_enabled"] is True and info["telemetry_errors"] == 0
        assert info["budget"]["calls_used"] == 1 and info["budget"]["rejected_calls"] == 1
        lines = [json.loads(line) for line in telemetry_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(lines) == 2
        assert lines[0]["status"] == "success" and lines[1]["error_code"] == "ERR_LLM_BUDGET_EXCEEDED"
    finally:
        if telemetry_file.exists():
            telemetry_file.unlink()
