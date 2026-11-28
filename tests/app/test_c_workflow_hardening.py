"""Tests C cho tiêu chí v0.1.0-C / v0.2.0-C / v0.3.0-C trên entrypoint mặc định `app.backend`.

- Reject invalid (top-level label, schema A), fingerprint toàn Event, batch 207.
- ML lỗi/không tải được/sai contract -> Unscored, không Normal; Not flagged không tạo alert.
- Boundary/tie-break của policy và sắp xếp.
- Auth: ingest/action/callback từ chối thiếu hoặc sai key; key tách vai trò.
- Callback BriefResult: binding job, idempotent, conflict, không đổi score/priority.
- Tắt LLM vẫn còn alert.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from fastapi import status

from app.backend.api.ingest import get_ingest_service
from app.backend.models.contracts import PredictionResult, PriorityLevel
from app.backend.repositories.db import SOCRepository
from app.backend.services import ml_adapter as ml_adapter_module
from app.backend.services.brief_dispatcher import BriefDispatcher
from app.backend.services.ingest_service import IngestService
from app.backend.services.policy_engine import PolicyEngine

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = ROOT / "data/fixtures/unsw-v2-development/runtime"


# ----------------------------------------------------------------- helpers
class FixedAdapter:
    """Adapter giả lập Prediction v1 với output cố định theo event_id."""

    model_version = "fixed-test-model"
    preprocessing_version = "fixed-test-prep"

    def __init__(self, outputs=None, raises=None, mismatch=False):
        self.outputs = outputs or {}
        self.raises = raises
        self.mismatch = mismatch
        self.calls = 0

    def score_event(self, event):
        self.calls += 1
        if self.raises:
            raise self.raises
        binary, score = self.outputs.get(event.event_id, (1, 0.5))
        return PredictionResult(
            run_id=event.run_id,
            event_id="other-id" if self.mismatch else event.event_id,
            status="success",
            binary_prediction=binary,
            score=score,
            score_type="probability",
            model_version=self.model_version,
            preprocessing_version=self.preprocessing_version,
        )


def use_adapter(client, adapter):
    def factory():
        service = IngestService(SOCRepository())
        service.ml_adapter = adapter
        return service

    client.app.dependency_overrides[get_ingest_service] = factory


def ev(event_id, run_id="run-c", **features):
    return {
        "run_id": run_id,
        "event_id": event_id,
        "schema_version": "1.0.0",
        "replay_timestamp": "2026-10-22T01:00:00Z",
        "features": features or {"sttl": 64},
    }


def fixture_events(n):
    lines = (FIXTURE_DIR / "replay.jsonl").read_text().splitlines()[:n]
    return [json.loads(line) for line in lines]


# ----------------------------------------------------------------- validation & idempotency
def test_top_level_label_rejected_not_silently_dropped(client, sample_event):
    leak = copy.deepcopy(sample_event)
    leak["label"] = 1
    assert client.post("/api/v1/events", json=leak).status_code == 422
    leak = copy.deepcopy(sample_event)
    leak["attack_cat"] = "Exploits"
    assert client.post("/api/v1/events", json=leak).status_code == 422
    assert client.get("/api/v1/alerts").json() == []


@pytest.mark.parametrize("field,value", [("replay_timestamp", "2026-10-22T09:09:09Z"), ("schema_version", "1.1.0")])
def test_same_id_different_non_feature_payload_conflicts(client, sample_event, field, value):
    assert client.post("/api/v1/events", json=sample_event).status_code == 201
    changed = copy.deepcopy(sample_event)
    changed[field] = value
    res = client.post("/api/v1/events", json=changed)
    assert res.status_code == 409
    assert res.json()["error_code"] == "EVENT_PAYLOAD_CONFLICT"
    assert len(client.get("/api/v1/alerts").json()) == 1


def test_batch_conflict_returns_207_and_keeps_other_items(client, sample_event):
    assert client.post("/api/v1/events", json=sample_event).status_code == 201
    conflicting = copy.deepcopy(sample_event)
    conflicting["features"]["sbytes"] = 1
    fresh = copy.deepcopy(sample_event)
    fresh["event_id"] = "evt-new"
    res = client.post("/api/v1/events", json=[fresh, conflicting])
    assert res.status_code == 207
    items = res.json()
    assert [i["http_status"] for i in items] == [201, 409]
    assert items[1]["error_code"] == "EVENT_PAYLOAD_CONFLICT"
    assert {a["event_id"] for a in client.get("/api/v1/alerts").json()} == {"evt-001", "evt-new"}


def test_batch_with_one_invalid_item_rejected_before_inference(client, sample_event):
    adapter = FixedAdapter()
    use_adapter(client, adapter)
    bad = copy.deepcopy(sample_event)
    bad["event_id"] = ""
    res = client.post("/api/v1/events", json=[sample_event, bad])
    assert res.status_code == 422
    assert adapter.calls == 0
    assert client.get("/api/v1/alerts").json() == []


def test_schema_a_validation_rejects_before_inference(client, override_settings):
    override_settings(event_schema_path=str(FIXTURE_DIR / "event.schema.json"))
    adapter = FixedAdapter()
    use_adapter(client, adapter)
    valid = fixture_events(1)[0]
    assert client.post("/api/v1/events", json=valid).status_code in (200, 201)
    broken = copy.deepcopy(valid)
    broken["event_id"] = "evt-broken"
    broken["features"].pop("sbytes")
    res = client.post("/api/v1/events", json=broken)
    assert res.status_code == 422
    assert res.json()["error_code"] == "INVALID_EVENT"
    assert adapter.calls == 1
    assert SOCRepository().get_prediction(broken["run_id"], "evt-broken") is None


# ----------------------------------------------------------------- fail-safe ML
@pytest.mark.parametrize(
    "adapter",
    [FixedAdapter(raises=RuntimeError("boom")), FixedAdapter(mismatch=True), FixedAdapter(outputs={"e1": (1, None)})],
    ids=["exception", "id-mismatch", "success-without-score"],
)
def test_ml_failure_becomes_unscored_alert_without_brief(client, adapter):
    use_adapter(client, adapter)
    res = client.post("/api/v1/events", json=ev("e1"))
    assert res.status_code == 201
    body = res.json()
    assert body["priority"] == "Unscored" and body["score"] is None
    assert body["outcome"] == "Unscored"
    assert body["brief_status"] == "not_requested"
    pred = SOCRepository().get_prediction("run-c", "e1")
    assert pred.status == "error" and pred.binary_prediction is None
    audit = client.get("/api/v1/audit", params={"entity_id": body["alert_id"]}).json()
    assert audit[0]["details"]["ml_error_code"] == "ERR_ML_ADAPTER"


def test_ml_bundle_load_failure_still_ingests_as_unscored(client, monkeypatch, override_settings):
    override_settings(ml_adapter="bundle")

    def broken(kind=None):
        raise FileNotFoundError("missing bundle")

    monkeypatch.setattr("app.backend.services.ingest_service.build_ml_adapter", broken)
    res = client.post("/api/v1/events", json=ev("e1"))
    assert res.status_code == 201
    assert res.json()["priority"] == "Unscored"


def test_binary_review_not_flagged_creates_no_alert_and_is_idempotent(client, override_settings):
    override_settings(policy_mode="binary-review")
    adapter = FixedAdapter(outputs={"neg": (0, 0.1), "pos": (1, 0.93)})
    use_adapter(client, adapter)
    res = client.post("/api/v1/events", json=ev("neg"))
    assert res.status_code == 200
    body = res.json()
    assert body["outcome"] == "Not flagged" and "alert_id" not in body
    again = client.post("/api/v1/events", json=ev("neg"))
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert adapter.calls == 1
    pos = client.post("/api/v1/events", json=ev("pos")).json()
    assert pos["priority"] == "Medium"
    assert pos["policy_version"] == "binary-review-v1-dev"
    assert [a["event_id"] for a in client.get("/api/v1/alerts").json()] == ["pos"]


# ----------------------------------------------------------------- policy boundary & tie-break
def _pred(score, binary=1):
    return PredictionResult(run_id="r", event_id="e", status="success", binary_prediction=binary, score=score,
                            model_version="m", preprocessing_version="p")


def test_policy_boundaries_are_inclusive(override_settings):
    override_settings(threshold_critical=0.9, threshold_high=0.75, threshold_medium=0.45)
    engine = PolicyEngine(mode="mock-score-bands")
    assert engine.evaluate(_pred(0.9)) == PriorityLevel.CRITICAL
    assert engine.evaluate(_pred(0.8999)) == PriorityLevel.HIGH
    assert engine.evaluate(_pred(0.75)) == PriorityLevel.HIGH
    assert engine.evaluate(_pred(0.7499)) == PriorityLevel.MEDIUM
    assert engine.evaluate(_pred(0.45)) == PriorityLevel.MEDIUM
    assert engine.evaluate(_pred(0.4499)) == PriorityLevel.LOW
    assert engine.evaluate(_pred(0.0)) == PriorityLevel.LOW
    assert engine.policy_version == "mock-score-bands-v0.1-dev"


def test_policy_never_returns_normal_for_errors():
    for mode in ("mock-score-bands", "binary-review"):
        engine = PolicyEngine(mode=mode)
        assert engine.evaluate(None) == PriorityLevel.UNSCORED
        err = PredictionResult(run_id="r", event_id="e", status="error", error_code="ERR_TEST_FAILURE", model_version="m", preprocessing_version="p")
        assert engine.evaluate(err) == PriorityLevel.UNSCORED
    binary = PolicyEngine(mode="binary-review")
    assert binary.evaluate(_pred(0.99, 1)) == PriorityLevel.MEDIUM
    assert binary.evaluate(_pred(0.01, 0)) is None


def test_unknown_policy_mode_rejected():
    with pytest.raises(ValueError):
        PolicyEngine(mode="made-up")


def test_sorting_tie_break_event_id_ascending(client):
    adapter = FixedAdapter(outputs={"e-b": (1, 0.6), "e-a": (1, 0.6), "e-c": (1, 0.7), "e-z": (1, 0.95)})
    use_adapter(client, adapter)
    for eid in ["e-b", "e-c", "e-a", "e-z"]:
        assert client.post("/api/v1/events", json=ev(eid)).status_code == 201
    order = [(a["priority"], a["score"], a["event_id"]) for a in client.get("/api/v1/alerts").json()]
    assert order == [("Critical", 0.95, "e-z"), ("Medium", 0.7, "e-c"), ("Medium", 0.6, "e-a"), ("Medium", 0.6, "e-b")]


# ----------------------------------------------------------------- auth
def test_ingest_requires_key_when_configured(client, sample_event, override_settings):
    override_settings(auth_mode="keys", ingest_api_key="ingest-secret")
    assert client.post("/api/v1/events", json=sample_event).status_code == 401
    assert client.post("/api/v1/events", json=sample_event, headers={"X-API-Key": "wrong"}).status_code == 401
    # Key ingest không được đọc case (issue #28: reader/analyst mới đọc).
    assert client.get("/api/v1/alerts", headers={"X-API-Key": "ingest-secret"}).status_code == 403
    ok = client.post("/api/v1/events", json=sample_event, headers={"X-API-Key": "ingest-secret"})
    assert ok.status_code == 201
    assert "ingest-secret" not in ok.text


def test_actions_and_callback_keys_are_role_separated(client, sample_event, override_settings):
    override_settings(auth_mode="keys", api_key="analyst-secret", ingest_api_key="ingest-secret",
                      worker_api_key="worker-secret", auto_dispatch_brief=False)
    alert = client.post("/api/v1/events", json=sample_event, headers={"X-API-Key": "ingest-secret"}).json()
    action = {"action": "acknowledge", "reason": "x"}
    url = f"/api/v1/alerts/{alert['alert_id']}/actions"
    assert client.post(url, json=action).status_code == 401
    assert client.post(url, json=action, headers={"X-API-Key": "worker-secret"}).status_code == 403
    assert client.post(url, json=action, headers={"X-API-Key": "ingest-secret"}).status_code == 403
    assert client.post(url, json=action, headers={"X-API-Key": "analyst-secret"}).status_code == 200

    result = _make_job_and_result(alert)
    cb = "/api/v1/briefs/results"
    assert client.post(cb, json=result).status_code == 401
    assert client.post(cb, json=result, headers={"X-Worker-Key": "analyst-secret"}).status_code == 403
    assert client.post(cb, json=result, headers={"X-API-Key": "ingest-secret"}).status_code == 403
    analyst = {"X-API-Key": "analyst-secret"}
    assert client.get(f"/api/v1/alerts/{alert['alert_id']}", headers=analyst).json()["brief_status"] == "pending"
    assert client.post(cb, json=result, headers={"X-Worker-Key": "worker-secret"}).json()["status"] == "accepted"


# ----------------------------------------------------------------- brief callback
def _make_job_and_result(alert, **changes):
    repo = SOCRepository()
    stored = repo.get_alert(alert["alert_id"])
    event = repo.get_event(stored.run_id, stored.event_id)
    from app.backend.models.contracts import EventInput

    job = BriefDispatcher().create_job(stored, EventInput(**{k: event[k] for k in
                                       ("run_id", "event_id", "schema_version", "replay_timestamp", "features")}),
                                       repo.get_prediction(stored.run_id, stored.event_id))
    repo.save_brief_job(job)
    result = dict(job_id=job.job_id, run_id=job.run_id, event_id=job.event_id, alert_id=job.alert_id,
                  status="success", schema_version="1.0.0", summary="s", checklist=["c1"], uncertainty="u",
                  source_references=["doc#1"], error_code=None, model_version="stub", prompt_version="p",
                  corpus_version="c", index_version="i")
    result.update(changes)
    return result


def test_callback_binding_idempotency_and_conflict(client, sample_event, override_settings):
    override_settings(auto_dispatch_brief=False)
    alert = client.post("/api/v1/events", json=sample_event).json()
    other = client.post("/api/v1/events", json={**sample_event, "event_id": "evt-other"}).json()
    result = _make_job_and_result(alert)
    cb = "/api/v1/briefs/results"

    assert client.post(cb, json={**result, "job_id": "job-missing"}).status_code == 404
    assert client.post(cb, json={**result, "alert_id": other["alert_id"]}).status_code == 409
    assert client.post(cb, json={**result, "event_id": "evt-other"}).status_code == 409
    assert client.post(cb, json={**result, "schema_version": "9.9.9"}).status_code == 422
    assert client.post(cb, json={**result, "error_code": "ERR_X"}).status_code == 422
    assert client.post(cb, json={**result, "status": "failure"}).status_code == 422
    assert client.get(f"/api/v1/alerts/{other['alert_id']}/brief").status_code == 404

    assert client.post(cb, json=result).json()["status"] == "accepted"
    assert client.post(cb, json=result).json()["status"] == "duplicate"
    assert client.post(cb, json={**result, "summary": "changed"}).status_code == 409
    assert client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").json()["summary"] == "s"

    after = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
    assert after["brief_status"] == "ready"
    assert (after["priority"], after["score"], after["case_status"]) == (alert["priority"], alert["score"], "open")
    received = [a for a in client.get("/api/v1/audit", params={"entity_id": alert["alert_id"]}).json()
                if a["event_type"] == "BRIEF_RESULT_RECEIVED"]
    assert len(received) == 1


def test_failure_callback_keeps_alert(client, sample_event, override_settings):
    override_settings(auto_dispatch_brief=False)
    alert = client.post("/api/v1/events", json=sample_event).json()
    result = _make_job_and_result(alert, status="failure", error_code="ERR_LLM_TIMEOUT", checklist=[],
                                  source_references=[])
    assert client.post("/api/v1/briefs/results", json=result).status_code == 200
    after = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
    assert after["brief_status"] == "failed" and after["priority"] == alert["priority"]


def test_llm_disabled_keeps_alert(client, sample_event, override_settings):
    override_settings(auto_dispatch_brief=False)
    res = client.post("/api/v1/events", json=sample_event)
    assert res.status_code == 201
    alert = res.json()
    assert alert["brief_status"] == "not_requested"
    assert client.get(f"/api/v1/alerts/{alert['alert_id']}").status_code == 200
    assert client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").status_code == 404


def test_ingest_audit_traces_all_ids(client, sample_event):
    alert = client.post("/api/v1/events", json=sample_event).json()
    details = client.get("/api/v1/audit", params={"entity_id": alert["alert_id"]}).json()
    ingested = next(a["details"] for a in details if a["event_type"] == "EVENT_INGESTED")
    for key in ("run_id", "event_id", "alert_id", "brief_job_id", "model_version", "policy_version"):
        assert ingested[key], key
    assert ingested["brief_job_id"].startswith("job-")


# ----------------------------------------------------------------- real B bundle through C ingestion
def test_real_bundle_through_default_ingestion(client, override_settings, monkeypatch):
    if not (ROOT / "ml/bundle/model.joblib").exists():
        pytest.skip("B bundle không có trong checkout")
    override_settings(ml_adapter="bundle", policy_mode="binary-review", auto_dispatch_brief=False,
                      event_schema_path=str(FIXTURE_DIR / "event.schema.json"))
    monkeypatch.setattr(ml_adapter_module, "_bundle_adapter", None)
    outcomes = []
    for event in fixture_events(12):
        res = client.post("/api/v1/events", json=event)
        assert res.status_code in (200, 201), res.text
        outcomes.append(res.json()["outcome"])
        pred = SOCRepository().get_prediction(event["run_id"], event["event_id"])
        assert pred.status == "success" and pred.model_version != "v0.1.0-baseline-mock"
    assert set(outcomes) <= {"Alert", "Not flagged"}
    alerts = client.get("/api/v1/alerts").json()
    assert len(alerts) == outcomes.count("Alert")
    assert all(a["priority"] == "Medium" for a in alerts)
