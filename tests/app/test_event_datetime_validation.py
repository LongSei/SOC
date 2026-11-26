"""Event sai date-time phải bị chặn trước inference và trước khi ghi state."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.backend.core.database import db_transaction
from app.backend.repositories.db import SOCRepository


FIXTURE_DIR = Path(__file__).resolve().parents[2] / "data/fixtures/unsw-v2-development/runtime"


def event_with_timestamp(timestamp):
    event = json.loads((FIXTURE_DIR / "replay.jsonl").read_text().splitlines()[0])
    event["replay_timestamp"] = timestamp
    return event


@pytest.mark.parametrize("timestamp", [
    "not-a-timestamp",
    "2026-02-30T12:00:00Z",
    "2026-11-04T12:00:00",
    "2026-11-04 12:00:00Z",
    "2026-11-04T12:00Z",
    "2026-11-04T12:00:00+24:00",
    "2026-11-04T12:00:00+00:60",
])
def test_invalid_timestamp_rejected_before_inference_or_storage(
    client, override_settings, monkeypatch, timestamp
):
    override_settings(event_schema_path=str(FIXTURE_DIR / "event.schema.json"))
    adapter = Mock(model_version="test-only", preprocessing_version="test-only")
    adapter.score_event.side_effect = RuntimeError("Inference must not run for an invalid Event")
    monkeypatch.setattr("app.backend.services.ingest_service.build_ml_adapter", lambda: adapter)

    response = client.post("/api/v1/events", json=event_with_timestamp(timestamp))

    assert response.status_code == 422
    body = response.json()
    assert body["error_code"] == "INVALID_EVENT"
    assert any(error["path"] == ["replay_timestamp"] and error["rule"] == "format"
               for error in body["errors"])
    adapter.score_event.assert_not_called()
    with db_transaction(":memory:") as connection:
        for table in ("events", "predictions", "alerts", "brief_jobs"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


@pytest.mark.parametrize("timestamp", [
    "2026-11-04T12:00:00Z",
    "2026-11-04T12:00:00.123456789Z",
    "2026-11-04T19:00:00+07:00",
    "2026-11-04T05:00:00-07:00",
    "2026-11-04t12:00:00z",
    "2024-02-29T12:00:00Z",
])
def test_valid_timestamp_preserves_payload_and_retry(client, override_settings, timestamp):
    override_settings(event_schema_path=str(FIXTURE_DIR / "event.schema.json"))
    event = event_with_timestamp(timestamp)

    first = client.post("/api/v1/events", json=event)
    retry = client.post("/api/v1/events", json=event)

    assert first.status_code == retry.status_code == 201
    assert first.json()["alert_id"] == retry.json()["alert_id"]
    assert retry.json()["duplicate"] is True
    stored = SOCRepository().get_event(event["run_id"], event["event_id"])
    assert stored["replay_timestamp"] == timestamp
