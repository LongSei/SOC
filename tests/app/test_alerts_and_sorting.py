"""Tests for SOC Alerts API and the Policy Sorting Invariant."""
import copy
from fastapi import status


def test_alert_sorting_invariant(client):
    # Ingest multiple events with known features to trigger different priorities
    events = [
        # Critical event (sttl=255, score ~0.95)
        {"run_id": "r1", "event_id": "e_crit", "features": {"sttl": 255}},
        # High event (ct_dst_src_ltm=35, score ~0.88)
        {"run_id": "r1", "event_id": "e_high", "features": {"ct_dst_src_ltm": 35}},
        # Error / Unscored event
        {"run_id": "r1", "event_id": "e_unscored", "features": {"__simulate_ml_error__": True}},
        # Low event (normal flow)
        {"run_id": "r1", "event_id": "e_low", "features": {"sttl": 64, "ct_dst_src_ltm": 1}},
    ]

    for ev in events:
        res = client.post("/api/v1/events", json=ev)
        assert res.status_code == status.HTTP_201_CREATED

    # Retrieve sorted alerts
    res = client.get("/api/v1/alerts")
    assert res.status_code == status.HTTP_200_OK
    alerts = res.json()
    assert len(alerts) == 4

    # Verify priority sorting order invariant: Critical -> High -> Medium/Low -> Unscored
    priorities = [a["priority"] for a in alerts]
    assert priorities[0] == "Critical"
    assert priorities[1] == "High"
    assert priorities[-1] == "Unscored"


def test_alert_filters(client, sample_event):
    e1 = copy.deepcopy(sample_event)
    e1["event_id"] = "e_crit"
    e1["features"]["sttl"] = 255

    e2 = copy.deepcopy(sample_event)
    e2["event_id"] = "e_fail"
    e2["features"] = {"__simulate_ml_error__": True}

    client.post("/api/v1/events", json=[e1, e2])

    # Filter Critical
    res_crit = client.get("/api/v1/alerts?priority=Critical")
    assert len(res_crit.json()) == 1
    assert res_crit.json()[0]["priority"] == "Critical"

    # Filter Unscored
    res_unscored = client.get("/api/v1/alerts?priority=Unscored")
    assert len(res_unscored.json()) == 1
    assert res_unscored.json()[0]["priority"] == "Unscored"
