from app.backend.api.ingest import get_ingest_service
from app.backend.models.contracts import PredictionResult
from app.backend.repositories.db import SOCRepository
from app.backend.services.ingest_service import IngestService
from app.backend.services.policy_engine import PolicyEngine


def test_trace_includes_not_flagged_without_leaking_features(client, sample_event):
    class NotFlagged:
        def score_event(self, event):
            return PredictionResult(run_id=event.run_id, event_id=event.event_id, status="success",
                                    binary_prediction=0, score=.1, model_version="fixture", preprocessing_version="fixture")
    service = IngestService(SOCRepository()); service.ml_adapter = NotFlagged()
    service.policy_engine = PolicyEngine(mode="binary-review")
    client.app.dependency_overrides[get_ingest_service] = lambda: service
    try:
        assert client.post("/api/v1/events", json=sample_event).status_code == 200
        url = f"/api/v1/runs/{sample_event['run_id']}/events/{sample_event['event_id']}"
        row = client.get(url).json()
        assert row["state"] == "not_flagged" and row["alert_id"] is None
        assert row["prediction"]["binary_prediction"] == 0
        assert "features" not in row and "allowed_evidence" not in row
        assert client.get(url.replace(sample_event['event_id'], 'unknown')).status_code == 404
    finally:
        client.app.dependency_overrides.pop(get_ingest_service, None)


def test_disabled_brief_is_explicit_terminal_alert_state(client, sample_event, override_settings):
    override_settings(brief_worker="disabled")
    r = client.post("/api/v1/events", json=sample_event)
    assert r.status_code == 201
    trace = client.get(f"/api/v1/runs/{sample_event['run_id']}/events/{sample_event['event_id']}").json()
    assert trace["state"] == "brief_not_requested" and trace["job_id"] is None
    assert client.get(f"/api/v1/alerts/{trace['alert_id']}").status_code == 200


def test_trace_rejects_non_reader_before_lookup(client, override_settings):
    override_settings(auth_mode="keys", api_key="", ingest_api_key="", worker_api_key="",
                      auth_tokens="reader:r:reader-trace-token-123,ingest:i:ingest-trace-token-123")
    path = "/api/v1/runs/unknown/events/unknown"
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer ingest-trace-token-123"}).status_code == 403
    assert client.get(path, headers={"Authorization": "Bearer reader-trace-token-123"}).status_code == 404


def test_trace_does_not_finalize_prediction_before_policy_commits(client, sample_event):
    from app.backend.models.contracts import EventInput
    repo = SOCRepository()
    event = EventInput.model_validate(sample_event)
    repo.save_event(event)
    repo.insert_prediction_once(PredictionResult(run_id=event.run_id, event_id=event.event_id,
        status="success", binary_prediction=0, score=.1, model_version="fixture", preprocessing_version="fixture"))
    assert repo.get_event_trace(event.run_id, event.event_id)["state"] == "processing"
    repo.record_audit("EVENT_NOT_FLAGGED", event.event_id, "fixture", {"run_id": "other-run", "event_id": event.event_id})
    assert repo.get_event_trace(event.run_id, event.event_id)["state"] == "processing"
    repo.record_audit("EVENT_NOT_FLAGGED", event.event_id, "fixture", {"run_id": event.run_id, "event_id": event.event_id})
    assert repo.get_event_trace(event.run_id, event.event_id)["state"] == "not_flagged"
