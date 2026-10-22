"""Unit and contract tests for Ingestion, Validation, and Idempotency."""
import copy
from fastapi import status


def test_ingest_single_event_success(client, sample_event):
    res = client.post("/api/v1/events", json=sample_event)
    assert res.status_code == status.HTTP_201_CREATED
    data = res.json()
    assert data["run_id"] == "run-test-01"
    assert data["event_id"] == "evt-001"
    assert data["alert_id"].startswith("alt-")
    assert data["priority"] in ["Critical", "High", "Medium", "Low", "Unscored"]
    assert data["case_status"] == "open"
    assert data["brief_status"] in ["ready", "pending", "not_requested"]


def test_ingest_batch_events_success(client, sample_event):
    e1 = copy.deepcopy(sample_event)
    e2 = copy.deepcopy(sample_event)
    e2["event_id"] = "evt-002"

    res = client.post("/api/v1/events", json=[e1, e2])
    assert res.status_code == status.HTTP_201_CREATED
    data = res.json()
    assert isinstance(data, list)
    assert len(data) == 2
    assert data[0]["event_id"] == "evt-001"
    assert data[1]["event_id"] == "evt-002"


def test_validation_rejects_label_leakage(client, sample_event):
    leak_event = copy.deepcopy(sample_event)
    leak_event["features"]["label"] = 1  # FORBIDDEN: Ground-truth leak!

    res = client.post("/api/v1/events", json=leak_event)
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert "label or attack_cat" in res.text


def test_validation_rejects_attack_cat_leakage(client, sample_event):
    leak_event = copy.deepcopy(sample_event)
    leak_event["features"]["attack_cat"] = "Exploits"  # FORBIDDEN!

    res = client.post("/api/v1/events", json=leak_event)
    assert res.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert "label or attack_cat" in res.text


def test_idempotency_duplicate_payload(client, sample_event):
    # First ingestion
    res1 = client.post("/api/v1/events", json=sample_event)
    assert res1.status_code == status.HTTP_201_CREATED
    alert_id1 = res1.json()["alert_id"]

    # Second ingestion with identical payload (retry)
    res2 = client.post("/api/v1/events", json=sample_event)
    assert res2.status_code == status.HTTP_201_CREATED
    alert_id2 = res2.json()["alert_id"]

    # Must return the same alert without creating a duplicate
    assert alert_id1 == alert_id2

    # Check alert table count
    res_list = client.get("/api/v1/alerts")
    assert len(res_list.json()) == 1


def test_conflict_detection_different_payload_same_id(client, sample_event):
    # First ingestion
    res1 = client.post("/api/v1/events", json=sample_event)
    assert res1.status_code == status.HTTP_201_CREATED

    # Second ingestion with same run_id + event_id but DIFFERENT features
    conflicting_event = copy.deepcopy(sample_event)
    conflicting_event["features"]["sbytes"] = 999999

    res2 = client.post("/api/v1/events", json=conflicting_event)
    assert res2.status_code == status.HTTP_409_CONFLICT
    assert "Conflict" in res2.json()["detail"]
