"""Tests for GET /api/v1/runs and GET /api/v1/runs/{run_id}/events."""
import copy
from fastapi import status


def test_list_runs_and_events_pagination(client, sample_event):
    for idx in range(3):
        ev = copy.deepcopy(sample_event)
        ev["run_id"] = "run-alpha"
        ev["event_id"] = f"evt-{idx}"
        res = client.post("/api/v1/events", json=ev)
        assert res.status_code == status.HTTP_201_CREATED

    ev_beta = copy.deepcopy(sample_event)
    ev_beta["run_id"] = "run-beta"
    ev_beta["event_id"] = "evt-b1"
    assert client.post("/api/v1/events", json=ev_beta).status_code == status.HTTP_201_CREATED

    runs_res = client.get("/api/v1/runs")
    assert runs_res.status_code == status.HTTP_200_OK
    runs = runs_res.json()["items"]
    by_id = {r["run_id"]: r for r in runs}
    assert by_id["run-alpha"]["total_events"] == 3
    assert by_id["run-alpha"]["alert_count"] == 3
    assert by_id["run-beta"]["total_events"] == 1

    # Page 1: limit=2
    page1 = client.get("/api/v1/runs/run-alpha/events?limit=2")
    assert page1.status_code == status.HTTP_200_OK
    p1 = page1.json()
    assert p1["run_id"] == "run-alpha"
    assert [x["event_id"] for x in p1["items"]] == ["evt-0", "evt-1"]
    assert p1["next_cursor"] is not None
    assert "label" not in p1["items"][0]["features"]

    # Page 2: cursor
    page2 = client.get(f"/api/v1/runs/run-alpha/events?limit=2&cursor={p1['next_cursor']}")
    assert page2.status_code == status.HTTP_200_OK
    p2 = page2.json()
    assert [x["event_id"] for x in p2["items"]] == ["evt-2"]
    assert p2["next_cursor"] is None


def test_list_run_events_unknown_run_returns_empty(client):
    res = client.get("/api/v1/runs/nonexistent-run/events")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()
    assert data["run_id"] == "nonexistent-run"
    assert data["items"] == []
    assert data["next_cursor"] is None


def test_calibrated_bands_policy_thresholds(override_settings):
    from app.backend.models.contracts import PredictionResult, PriorityLevel
    from app.backend.services.policy_engine import PolicyEngine

    override_settings(threshold_critical=0.98, threshold_high=0.92, threshold_medium=0.85)
    engine = PolicyEngine(mode="calibrated-bands")

    def pred(score, binary):
        return PredictionResult(
            run_id="r",
            event_id="e",
            status="success",
            score=score,
            binary_prediction=binary,
            model_version="v0.2.0",
            preprocessing_version="v0.2.0",
        )

    assert engine.evaluate(pred(0.20, 0)) is None
    assert engine.evaluate(pred(0.99, 1)) == PriorityLevel.CRITICAL
    assert engine.evaluate(pred(0.95, 1)) == PriorityLevel.HIGH
    assert engine.evaluate(pred(0.87, 1)) == PriorityLevel.MEDIUM
    assert engine.evaluate(pred(0.60, 1)) == PriorityLevel.LOW
    assert engine.evaluate(
        PredictionResult(
            run_id="r",
            event_id="e",
            status="error",
            error_code="ERR_ML",
            model_version="v0.2.0",
            preprocessing_version="v0.2.0",
        )
    ) == PriorityLevel.UNSCORED
