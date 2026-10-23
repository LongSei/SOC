"""Tests for Fail-safe Invariants and Incident Brief Generation."""
from fastapi import status


def test_failsafe_ml_error_never_normal(client):
    # Event causing ML failure
    ev = {
        "run_id": "run-fail",
        "event_id": "evt-fail-01",
        "features": {"__simulate_ml_error__": True},
    }
    res = client.post("/api/v1/events", json=ev)
    assert res.status_code == status.HTTP_201_CREATED
    data = res.json()

    # Must be Unscored, NEVER Normal (0) or false safe
    assert data["priority"] == "Unscored"
    assert data["score"] is None


def test_brief_generation_success(client, sample_event):
    res = client.post("/api/v1/events", json=sample_event)
    alert = res.json()
    alert_id = alert["alert_id"]

    # Verify brief status is ready
    assert alert["brief_status"] == "ready"

    # Query brief details
    res_brief = client.get(f"/api/v1/alerts/{alert_id}/brief")
    assert res_brief.status_code == status.HTTP_200_OK
    brief = res_brief.json()
    assert brief["status"] == "success"
    assert len(brief["checklist"]) >= 3
    assert len(brief["source_references"]) >= 1


def test_llm_outage_preserves_alert(client, sample_event):
    ev = {
        "run_id": "run-llm-fail",
        "event_id": "evt-llm-01",
        "features": {"__simulate_llm_error__": True, "sttl": 255},
    }
    res = client.post("/api/v1/events", json=ev)
    assert res.status_code == status.HTTP_201_CREATED
    alert = res.json()

    # Core invariant: Alert is still created and preserved!
    assert alert["alert_id"].startswith("alt-")
    assert alert["priority"] == "Critical"
    assert alert["brief_status"] == "failed"
