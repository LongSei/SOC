"""Issue #14 (v0.1.0-C): kiểm Event trước state/inference và idempotency chịu được đồng thời.

- Kiểm cấu trúc luôn bật: nhãn lồng (dict/list), features rỗng, bool/object/NaN/Inf,
  schema_version không hỗ trợ, timestamp sai -> 422, không gọi ML, không ghi bảng nào.
- Profile JSON Schema của A (mặc định của server) và fail closed khi file profile hỏng.
- Retry đồng thời cùng key (file SQLite, nhiều thread) chỉ tạo một alert/một BriefJob;
  khôi phục sau crash dùng lại prediction đã lưu.
"""
from __future__ import annotations

import json
import threading
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.backend.core.database import db_transaction, init_db
from app.backend.models.contracts import EventInput, PredictionResult
from app.backend.repositories.db import SOCRepository
from app.backend.services.ingest_service import IngestService

ROOT = Path(__file__).resolve().parents[2]
A_SCHEMA = ROOT / "data/fixtures/unsw-v2-development/runtime/event.schema.json"
A_REPLAY = ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl"
TABLES = ("events", "predictions", "alerts", "brief_jobs", "brief_results")


def a_event(index: int = 0) -> dict:
    return json.loads(A_REPLAY.read_text(encoding="utf-8").splitlines()[index])


def counts(db_path: str = ":memory:") -> dict:
    with db_transaction(db_path) as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


@pytest.fixture
def guarded_adapter(monkeypatch):
    adapter = Mock(model_version="test-only", preprocessing_version="test-only")
    adapter.score_event.side_effect = AssertionError("ML must not run for an invalid Event")
    monkeypatch.setattr("app.backend.services.ingest_service.build_ml_adapter", lambda: adapter)
    return adapter


def mutate(event: dict, path: list, value) -> dict:
    changed = deepcopy(event)
    target = changed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return changed


STRUCTURAL_CASES = {
    "nested-label-dict": (["features", "meta"], {"label": 1}),
    "nested-label-list": (["features", "history"], [{"attack_cat": "DoS"}]),
    "nested-ground-truth-upper": (["features", "extra"], {"Ground_Truth": 1}),
    "empty-features": (["features"], {}),
    "boolean-feature": (["features", "sttl"], True),
    "object-feature": (["features", "sttl"], {"v": 1}),
    "unsupported-version": (["schema_version"], "2.0.0"),
    "bad-version-text": (["schema_version"], "latest"),
    "timestamp-no-offset": (["replay_timestamp"], "2026-11-04T12:00:00"),
    "timestamp-garbage": (["replay_timestamp"], "yesterday"),
    "timestamp-impossible-date": (["replay_timestamp"], "2026-02-30T12:00:00Z"),
}


@pytest.mark.parametrize("case", sorted(STRUCTURAL_CASES))
def test_structural_invalid_rejected_before_state_and_ml(client, sample_event, guarded_adapter, case):
    path, value = STRUCTURAL_CASES[case]
    response = client.post("/api/v1/events", json=mutate(sample_event, path, value))

    assert response.status_code == 422, response.text
    guarded_adapter.score_event.assert_not_called()
    assert counts() == {t: 0 for t in TABLES}


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_number_rejected(client, sample_event, guarded_adapter, literal):
    body = json.dumps(sample_event).replace('"sttl": 254', f'"sttl": {literal}')
    assert literal in body
    response = client.post("/api/v1/events", content=body, headers={"Content-Type": "application/json"})

    assert response.status_code == 422
    assert {"path": ["features", "sttl"], "rule": "finite_number"} in response.json()["errors"]
    guarded_adapter.score_event.assert_not_called()
    assert counts()["events"] == 0


def test_a_profile_accepts_tracked_event_and_rejects_missing_or_wrong_type(client, override_settings, guarded_adapter):
    override_settings(event_schema_path=str(A_SCHEMA))
    base = a_event()
    missing = deepcopy(base)
    missing["features"].pop("dur")
    cases = [
        mutate(base, ["features", "dur"], "fast"),
        mutate(base, ["features", "sport"], 70000),
        mutate(base, ["features", "unknown_feature"], 1),
        missing,
    ]
    for event in cases:
        response = client.post("/api/v1/events", json=event)
        assert response.status_code == 422, event
        assert response.json()["error_code"] == "INVALID_EVENT"
    guarded_adapter.score_event.assert_not_called()
    assert counts()["events"] == 0


def test_a_profile_is_the_server_default():
    from app.backend.core import config

    assert config.Settings.__dataclass_fields__["event_schema_path"].default in (
        "data/fixtures/unsw-v2-development/runtime/event.schema.json",
        "",  # env của tests/app ghi đè trước import
    )


def test_unreadable_schema_profile_fails_closed(client, sample_event, override_settings, guarded_adapter, tmp_path):
    broken = tmp_path / "broken.schema.json"
    broken.write_text("{not json", encoding="utf-8")
    override_settings(event_schema_path=str(broken))

    response = client.post("/api/v1/events", json=sample_event)

    assert response.status_code == 503
    assert response.json()["error_code"] == "EVENT_SCHEMA_UNAVAILABLE"
    guarded_adapter.score_event.assert_not_called()
    assert counts()["events"] == 0
    health = client.get("/api/v1/status").json()
    assert health["event_validation"]["available"] is False


# ---------------------------------------------------------------------------
# Idempotency dưới đồng thời (file SQLite thật, mỗi thread một connection)
# ---------------------------------------------------------------------------
class CountingAdapter:
    model_version = "count-v1"
    preprocessing_version = "count-v1"

    def __init__(self):
        self.calls = 0
        self.lock = threading.Lock()

    def score_event(self, event):
        with self.lock:
            self.calls += 1
        return PredictionResult(run_id=event.run_id, event_id=event.event_id, status="success",
                                binary_prediction=1, score=0.97, model_version=self.model_version,
                                preprocessing_version=self.preprocessing_version)


def run_concurrently(db_path: str, event: EventInput, workers: int = 8):
    barrier = threading.Barrier(workers)
    results, errors = [], []

    def worker():
        service = IngestService(SOCRepository(db_path))
        barrier.wait()
        try:
            results.append(service.process_event(event))
        except Exception as exc:  # pragma: no cover - báo lỗi qua assert bên dưới
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return results, errors


@pytest.fixture
def file_db(tmp_path, monkeypatch, override_settings):
    path = str(tmp_path / "race.sqlite")
    init_db(path)
    adapter = CountingAdapter()
    monkeypatch.setattr("app.backend.services.ingest_service.build_ml_adapter", lambda: adapter)
    override_settings(brief_worker="mock", auto_dispatch_brief=True)
    return path, adapter


def test_concurrent_identical_events_create_one_alert_and_one_job(file_db, sample_event):
    path, _adapter = file_db
    results, errors = run_concurrently(path, EventInput(**sample_event))

    assert not errors
    assert len(results) == 8
    assert len({alert.alert_id for alert, _, _ in results}) == 1
    assert sorted(action for _, action, _ in results).count("created") == 1
    c = counts(path)
    assert (c["events"], c["predictions"], c["alerts"], c["brief_jobs"]) == (1, 1, 1, 1)


def test_concurrent_conflicting_payloads_never_both_win(file_db, sample_event):
    path, _ = file_db
    other = deepcopy(sample_event)
    other["features"]["sbytes"] = 1
    barrier = threading.Barrier(2)
    outcomes = []

    def worker(payload):
        service = IngestService(SOCRepository(path))
        barrier.wait()
        try:
            service.process_event(EventInput(**payload))
            outcomes.append("ok")
        except Exception as exc:
            outcomes.append(type(exc).__name__)

    threads = [threading.Thread(target=worker, args=(p,)) for p in (sample_event, other)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)

    assert sorted(outcomes) == ["ConflictError", "ok"]
    assert counts(path)["alerts"] == 1


def test_recovery_after_crash_before_alert_reuses_prediction(file_db, sample_event):
    path, adapter = file_db
    event = EventInput(**sample_event)
    repo = SOCRepository(path)
    # Crash giả lập: Event và Prediction đã ghi, alert chưa ghi.
    repo.save_event(event)
    repo.save_prediction(adapter.score_event(event))
    adapter.calls = 0

    results, errors = run_concurrently(path, event, workers=4)

    assert not errors
    assert adapter.calls == 0  # không gọi ML lần hai cho cùng Event
    assert len({alert.alert_id for alert, _, _ in results}) == 1
    c = counts(path)
    assert (c["events"], c["predictions"], c["alerts"], c["brief_jobs"]) == (1, 1, 1, 1)


def test_legacy_save_alert_never_replaces_existing_alert(file_db, sample_event):
    path, _ = file_db
    event = EventInput(**sample_event)
    service = IngestService(SOCRepository(path))
    first, _, _ = service.process_event(event)

    from app.backend.models.contracts import PriorityLevel

    again = SOCRepository(path).save_alert("alt-other", event.run_id, event.event_id,
                                           PriorityLevel.LOW, 0.1, "x")
    assert again.alert_id == first.alert_id
    assert again.priority == first.priority
    assert counts(path)["alerts"] == 1
