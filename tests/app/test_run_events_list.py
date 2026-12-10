"""Issue #120: GET /api/v1/runs/{run_id}/events (reader), phân trang ổn định theo thứ tự nhận.

Kiểm: 401/403, không lặp/không sót qua nhiều trang (kể cả event mới giữa chừng), giới hạn limit,
cursor sai, run lạ, khóa nhãn không bao giờ có, Unscored hiện là unscored (không phải not_flagged).
"""
import json

from app.backend.api.ingest import get_ingest_service
from app.backend.core.database import db_transaction
from app.backend.models.contracts import PredictionResult
from app.backend.repositories.db import SOCRepository
from app.backend.services.ingest_service import IngestService
from app.backend.services.policy_engine import PolicyEngine

ITEM_KEYS = {"event_id", "received_at_ms", "schema_version", "state", "prediction", "alert_id", "priority",
             "policy_version", "brief_status", "features"}
FORBIDDEN = ("label", "attack_cat", "ground_truth", "target")


def ingest(client, sample_event, event_id, run_id=None):
    body = {**sample_event, "event_id": event_id, "run_id": run_id or sample_event["run_id"]}
    r = client.post("/api/v1/events", json=body)
    assert r.status_code in (200, 201), r.text
    return r


def page_through(client, run_id, limit):
    seen, cursor, pages = [], None, 0
    while True:
        params = {"limit": limit, **({"cursor": cursor} if cursor else {})}
        r = client.get(f"/api/v1/runs/{run_id}/events", params=params)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["run_id"] == run_id and len(body["items"]) <= limit
        seen += [item["event_id"] for item in body["items"]]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            return seen, pages


def page_through_from(client, run_id, cursor, limit):
    seen, pages = [], 0
    while cursor is not None:
        body = client.get(f"/api/v1/runs/{run_id}/events", params={"limit": limit, "cursor": cursor}).json()
        seen += [item["event_id"] for item in body["items"]]
        cursor, pages = body["next_cursor"], pages + 1
    return seen, pages


def test_run_events_rejects_non_reader_before_lookup(client, override_settings):
    override_settings(auth_mode="keys", api_key="", ingest_api_key="", worker_api_key="",
                      auth_tokens="reader:r:reader-list-token-123,analyst:a:analyst-list-token-12,"
                                  "ingest:i:ingest-list-token-123,worker:w:worker-list-token-123")
    path = "/api/v1/runs/unknown/events"
    r = client.get(path)
    assert r.status_code == 401 and r.json()["detail"] == "AUTH_REQUIRED"
    for token in ("ingest-list-token-123", "worker-list-token-123"):
        r = client.get(path, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 403 and r.json()["detail"] == "ROLE_REQUIRED:reader"
    for token in ("reader-list-token-123", "analyst-list-token-12"):
        r = client.get(path, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200 and r.json() == {"run_id": "unknown", "items": [], "next_cursor": None}


def test_pagination_is_stable_in_receive_order(client, sample_event):
    order = ["evt-c", "evt-a", "evt-e", "evt-b", "evt-d", "evt-g", "evt-f"]  # không theo thứ tự chữ
    for event_id in order:
        ingest(client, sample_event, event_id)
    ingest(client, sample_event, "evt-a", run_id="run-other")  # run khác không lẫn vào
    ingest(client, sample_event, "evt-c")  # gửi lại trùng: không tạo dòng mới

    seen, pages = page_through(client, sample_event["run_id"], limit=3)
    assert seen == order and pages == 3

    # Event mới đến giữa lúc phân trang: không lặp, không sót, nằm cuối.
    run = sample_event["run_id"]
    first = client.get(f"/api/v1/runs/{run}/events", params={"limit": 4}).json()
    ingest(client, sample_event, "evt-0-late")
    rest, _ = page_through_from(client, run, first["next_cursor"], limit=2)
    assert [i["event_id"] for i in first["items"]] + rest == order + ["evt-0-late"]

    exact = client.get(f"/api/v1/runs/{run}/events", params={"limit": 8}).json()
    assert len(exact["items"]) == 8 and exact["next_cursor"] is None  # đúng bằng limit: không trang rỗng
    assert client.get(f"/api/v1/runs/{run}/events", params={"limit": 500}).status_code == 200


def test_limit_and_cursor_bounds(client, sample_event):
    ingest(client, sample_event, "evt-1")
    path = f"/api/v1/runs/{sample_event['run_id']}/events"
    for params in ({"limit": 0}, {"limit": 501}, {"limit": -1}, {"cursor": "abc"}, {"cursor": "-1"},
                   {"cursor": "1" * 19}):
        assert client.get(path, params=params).status_code == 422, params
    body = client.get(path).json()
    assert len(body["items"]) == 1 and body["next_cursor"] is None  # mặc định limit 100
    assert client.get(path, params={"cursor": "999999"}).json()["items"] == []


def test_items_carry_state_prediction_and_features_without_labels(client, sample_event):
    ingest(client, sample_event, "evt-1")
    # Dòng cũ (trước khi ingest chặn nhãn) ghi thẳng vào DB: projection vẫn phải bỏ khóa nhãn.
    legacy = {**sample_event["features"], "label": 1, "Attack_Cat": "Exploits", "ground_truth": 1, "target": 1}
    with db_transaction() as conn:
        conn.execute("INSERT INTO events (run_id, event_id, schema_version, replay_timestamp, features_json, "
                     "created_at_ms) VALUES (?, ?, ?, ?, ?, ?)",
                     (sample_event["run_id"], "evt-legacy", "1.0.0", None, json.dumps(legacy), 1))
    r = client.get(f"/api/v1/runs/{sample_event['run_id']}/events")
    items = r.json()["items"]
    assert [i["event_id"] for i in items] == ["evt-1", "evt-legacy"]
    for item in items:
        assert set(item) == ITEM_KEYS
        assert item["features"] == sample_event["features"]
    lowered = r.text.lower()
    assert all(f'"{key}"' not in lowered for key in FORBIDDEN) and "exploits" not in lowered
    scored, legacy_item = items
    trace = client.get(f"/api/v1/runs/{sample_event['run_id']}/events/evt-1").json()
    assert scored["state"] == trace["state"] == "brief_ready"
    assert scored["prediction"] == trace["prediction"] and scored["prediction"]["status"] == "success"
    assert scored["alert_id"] == trace["alert_id"] and scored["priority"] == "Critical"
    assert scored["brief_status"] == "ready" and isinstance(scored["received_at_ms"], int)
    assert legacy_item["state"] == "processing" and legacy_item["prediction"] is None


def test_unscored_is_never_listed_as_not_flagged(client, sample_event):
    class Broken:
        model_version = "broken-fixture"

        def score_event(self, event):
            raise RuntimeError("model down")

    class NotFlagged:
        def score_event(self, event):
            return PredictionResult(run_id=event.run_id, event_id=event.event_id, status="success",
                                    binary_prediction=0, score=.1, model_version="fixture",
                                    preprocessing_version="fixture")
    service = IngestService(SOCRepository())
    service.policy_engine = PolicyEngine(mode="binary-review")
    client.app.dependency_overrides[get_ingest_service] = lambda: service
    try:
        service.ml_adapter = Broken()
        assert ingest(client, sample_event, "evt-unscored").status_code == 201
        service.ml_adapter = NotFlagged()
        assert ingest(client, sample_event, "evt-clear").status_code == 200
    finally:
        client.app.dependency_overrides.pop(get_ingest_service, None)
    items = {i["event_id"]: i for i in client.get(f"/api/v1/runs/{sample_event['run_id']}/events").json()["items"]}
    unscored, clear = items["evt-unscored"], items["evt-clear"]
    assert unscored["state"] == "unscored" and unscored["priority"] == "Unscored"
    assert unscored["prediction"]["status"] == "error" and unscored["prediction"]["score"] is None
    assert unscored["prediction"]["binary_prediction"] is None and unscored["alert_id"] is not None
    assert clear["state"] == "not_flagged" and clear["alert_id"] is None
    assert clear["prediction"]["binary_prediction"] == 0
