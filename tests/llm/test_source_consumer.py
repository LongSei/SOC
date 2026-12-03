"""C lưu callback thật và đọc lại citation; generator synthetic, không API trả phí."""
import json

from fastapi.testclient import TestClient
import pytest

from app.backend.core.config import settings
from app.backend.core.database import init_db
from llm.demo import create_demo_app
from llm.gemini import GenerationError
from llm.retrieval import Retriever
from llm.worker import BriefWorker


@pytest.mark.parametrize("failure", [False, True, "ml-state"])
def test_c_callback_reader_same_snapshot_and_failure_keeps_alert(corpus_bundle, tmp_path, monkeypatch, failure):
    db = str(tmp_path / "consumer.sqlite")
    monkeypatch.setattr("app.backend.core.database.get_sqlite_path", lambda *a: db)
    values = dict(api_key="", ingest_api_key="", worker_api_key="", auto_dispatch_brief=True,
                  event_schema_path="", ml_adapter="mock", policy_mode="mock-score-bands")
    saved = {k: getattr(settings, k) for k in values}
    for key, value in values.items():
        object.__setattr__(settings, key, value)
    retriever = Retriever(corpus_bundle[0])
    class Generator:
        model_version = "synthetic-source-consumer-not-provider"
        calls = 0
        def generate(self, payload):
            self.calls += 1
            if failure is True:
                raise GenerationError("ERR_LLM_TIMEOUT_INJECTED")
            data = json.loads(payload)
            step = data["allowed_checklist_items"][0]
            wrong_state = ("Mô hình chưa gắn cờ." if data["prediction"].get("binary_prediction") == 1
                           and data["prediction"].get("status") != "error" and data["priority"] != "Unscored"
                           else "Mô hình đã gắn cờ.")
            return json.dumps(dict(summary=wrong_state if failure == "ml-state" else "Cần đối chiếu thêm ngữ cảnh.", checklist=[step],
                                   uncertainty="Chưa xác nhận xâm nhập.", source_references=[step.rsplit("[", 1)[1][:-1]]))
    generator = Generator()
    try:
        init_db()
        with TestClient(create_demo_app(BriefWorker(retriever, generator))) as client:
            event = dict(run_id="synthetic-source-consumer", event_id="source-event", features=dict(proto="tcp", sbytes=680, dbytes=1420))
            first = client.post("/api/v1/events", json=event)
            assert first.status_code == 201
            alert = first.json()
            assert alert["brief_status"] == "pending" and generator.calls == 0
            job = client.get("/demo/jobs").json()[0]
            result = client.post(f"/demo/jobs/{job['job_id']}/process")
            assert result.status_code == 200 and result.json()["callback_status"] == 200
            brief = client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").json()
            assert brief["corpus_version"] == retriever.corpus_version
            assert brief["index_version"] == retriever.index_version
            assert (brief["run_id"], brief["event_id"], brief["alert_id"], brief["job_id"]) == (
                event["run_id"], event["event_id"], alert["alert_id"], job["job_id"])
            saved_alert = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
            assert saved_alert["score"] == alert["score"] and saved_alert["priority"] == alert["priority"]
            assert saved_alert["case_status"] == alert["case_status"]
            assert saved_alert["brief_status"] == ("failed" if failure else "ready")
            if failure:
                assert brief["source_references"] == [] and brief["error_code"] == ("ERR_LLM_PREDICTION_STATE_ASSERTION" if failure == "ml-state" else "ERR_LLM_TIMEOUT_INJECTED")
            else:
                for source_id in brief["source_references"]:
                    response = client.get("/api/v1/source-references", params=dict(source_id=source_id,
                        corpus_version=brief["corpus_version"], index_version=brief["index_version"]))
                    assert response.status_code == 200
                    assert response.json()["text"] == retriever.resolve(source_id)["text"]
            assert client.post(f"/demo/jobs/{job['job_id']}/process").status_code == 409
            assert generator.calls == 1
    finally:
        for key, value in saved.items():
            object.__setattr__(settings, key, value)
