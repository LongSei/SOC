import json

from fastapi.testclient import TestClient
import pytest

from app.backend.core.database import init_db
from app.backend.core.database import db_transaction
from app.backend.repositories.db import SOCRepository
from llm.demo import create_demo_app
from llm.retrieval import DEFAULT_CORPUS, Retriever
from llm.worker import BriefWorker
from llm.gemini import GenerationError


class DemoGenerator:
    model_version = "fake-demo-generator"

    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def generate(self, payload):
        self.calls += 1
        if self.fail:
            raise GenerationError("ERR_LLM_TIMEOUT")
        step = json.loads(payload)["allowed_checklist_items"][0]
        source = step.rsplit("[", 1)[1].rstrip("]")
        return json.dumps({"summary": "Flow development.",
                           "checklist": [step],
                           "uncertainty": "Chưa có kết luận, corpus development.",
                           "source_references": [source]})


@pytest.fixture
def demo_factory(tmp_path, monkeypatch):
    # C lưu thật qua repository của C; chỉ đổi DB path cho app test riêng.
    db_path = str(tmp_path / "demo.db")
    monkeypatch.setattr("app.backend.core.database.get_sqlite_path", lambda *a: db_path)
    init_db()

    def make(fail=False):
        generator = DemoGenerator(fail)
        app = create_demo_app(BriefWorker(Retriever(DEFAULT_CORPUS), generator))
        return TestClient(app), generator
    return make


def event():
    return {"run_id": "demo-integration", "event_id": "flow-001",
            "features": {"sbytes": 680, "dbytes": 1420}}


@pytest.mark.parametrize("fail", [False, True])
def test_pending_alert_then_real_c_callback_and_read(fail, demo_factory):
    client, generator = demo_factory(fail)
    with client:
        alert = client.post("/api/v1/events", json=event()).json()
        assert alert["brief_status"] == "pending"
        assert generator.calls == 0
        assert client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").status_code == 404
        job = client.get("/demo/jobs").json()[0]
        original_job = client.app.state.demo_jobs[job["job_id"]]["job"].model_dump()
        with db_transaction() as conn:
            prediction_before = dict(conn.execute(
                "SELECT * FROM predictions WHERE run_id=? AND event_id=?",
                (alert["run_id"], alert["event_id"]),
            ).fetchone())
        response = client.post(f"/demo/jobs/{job['job_id']}/process")
        assert response.status_code == 200
        assert response.json()["callback_status"] == 200
        saved = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
        assert saved["brief_status"] == ("failed" if fail else "ready")
        assert saved["score"] == alert["score"]
        assert saved["priority"] == alert["priority"]
        brief = client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").json()
        for key in ("job_id", "run_id", "event_id", "alert_id"):
            assert brief[key] == original_job[key]
        assert original_job["run_id"] == alert["run_id"] == event()["run_id"]
        assert original_job["event_id"] == alert["event_id"] == event()["event_id"]
        assert original_job["alert_id"] == alert["alert_id"] == saved["alert_id"]
        assert client.app.state.demo_jobs[job["job_id"]]["job"].model_dump() == original_job
        with db_transaction() as conn:
            prediction_after = dict(conn.execute(
                "SELECT * FROM predictions WHERE run_id=? AND event_id=?",
                (alert["run_id"], alert["event_id"]),
            ).fetchone())
        assert prediction_after == prediction_before
        assert saved["case_status"] == alert["case_status"]
        assert brief["status"] == ("failure" if fail else "success")
        assert generator.calls == 1
        assert client.post(f"/demo/jobs/{job['job_id']}/process").status_code == 409
        assert generator.calls == 1


def test_duplicate_event_does_not_enqueue_twice_and_unknown_job_404(demo_factory):
    client, generator = demo_factory()
    with client:
        first = client.post("/api/v1/events", json=event()).json()
        second = client.post("/api/v1/events", json=event()).json()
        assert first["alert_id"] == second["alert_id"]
        assert len(client.get("/demo/jobs").json()) == 1
        assert client.post("/demo/jobs/missing/process").status_code == 404
        assert generator.calls == 0


def test_callback_failure_keeps_alert_and_does_not_regenerate(demo_factory, monkeypatch):
    client, generator = demo_factory()
    with client:
        alert = client.post("/api/v1/events", json=event()).json()
        job = client.get("/demo/jobs").json()[0]

        def fail_callback(self, result):
            raise RuntimeError("secret must not appear in error response")

        monkeypatch.setattr(SOCRepository, "save_brief_result", fail_callback)
        response = client.post(f"/demo/jobs/{job['job_id']}/process")
        assert response.status_code == 502
        assert "secret" not in response.text
        assert client.get(f"/api/v1/alerts/{alert['alert_id']}").status_code == 200
        assert client.get("/demo/jobs").json()[0]["state"] == "delivery_or_processing_failed"
        assert client.post(f"/demo/jobs/{job['job_id']}/process").status_code == 409
        assert generator.calls == 1


def test_deferred_demo_keeps_real_lease_active_without_spurious_failure(demo_factory):
    client, generator = demo_factory(False)
    with client:
        response = client.post("/api/v1/events", json=event())
        assert response.status_code == 201
        job = client.get("/demo/jobs").json()[0]
        with db_transaction() as conn:
            row = dict(conn.execute("SELECT status, attempts, last_error FROM brief_jobs WHERE job_id=?", (job['job_id'],)).fetchone())
        assert row == {"status": "leased", "attempts": 1, "last_error": None}
        assert generator.calls == 0
        assert client.post(f"/demo/jobs/{job['job_id']}/process").status_code == 200
        assert generator.calls == 1


def test_priority_prose_failure_reaches_c_without_changing_alert(demo_factory, monkeypatch):
    """C nhận typed failure; prediction/priority/case giữ nguyên, không regenerate."""
    client, generator = demo_factory()
    original_generate = generator.generate

    def wrong_priority(payload):
        brief = json.loads(original_generate(payload))
        brief["summary"] = "Mức ưu tiên: Thấp."
        return json.dumps(brief, ensure_ascii=False)

    monkeypatch.setattr(generator, "generate", wrong_priority)
    with client:
        alert = client.post("/api/v1/events", json=event()).json()
        job = client.get("/demo/jobs").json()[0]
        original_job = client.app.state.demo_jobs[job["job_id"]]["job"].model_dump()
        with db_transaction() as conn:
            before = dict(conn.execute("SELECT * FROM predictions WHERE run_id=? AND event_id=?",
                                       (alert["run_id"], alert["event_id"])).fetchone())
        response = client.post(f"/demo/jobs/{job['job_id']}/process")
        assert response.status_code == 200
        assert response.json()["error_code"] == "ERR_LLM_PRIORITY_ASSERTION"
        assert response.json()["callback_status"] == 200
        saved = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
        assert saved["brief_status"] == "failed"
        for name in ("score", "priority", "case_status"):
            assert saved[name] == alert[name]
        brief = client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").json()
        assert brief["status"] == "failure"
        assert brief["error_code"] == "ERR_LLM_PRIORITY_ASSERTION"
        assert brief["checklist"] == brief["source_references"] == []
        for name in ("job_id", "run_id", "event_id", "alert_id"):
            assert brief[name] == original_job[name]
        with db_transaction() as conn:
            after = dict(conn.execute("SELECT * FROM predictions WHERE run_id=? AND event_id=?",
                                      (alert["run_id"], alert["event_id"])).fetchone())
        assert before == after
        assert generator.calls == 1
        assert client.post(f"/demo/jobs/{job['job_id']}/process").status_code == 409
        assert generator.calls == 1
