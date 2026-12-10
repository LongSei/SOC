"""F13 (report kiến trúc v1.0.0, mục 7.3): trạng thái detector suy giảm trong GET /api/v1/status cho banner UI.

Nguồn là file monitor-status.v1 (producer A) mà /metrics đã đọc. Trường mới ``detector_health`` nằm ngoài contract
catalog; không đổi Event/Alert/BriefResult, không đổi priority/score.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.application import create_app
from app.backend.core.database import init_db
from app.backend.services import monitor_status as ms
from tests.app.test_prometheus_metrics import TOKENS, bearer

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "monitor_status"
CONTROL = json.loads((FIXTURES / "monitor-status.control.json").read_text(encoding="utf-8"))
DEGRADED = json.loads((FIXTURES / "monitor-status.ttl_shift.json").read_text(encoding="utf-8"))
RUNBOOK = "https://runbook.example/degraded"


@pytest.fixture(autouse=True)
def fresh_reader(monkeypatch):
    monkeypatch.setattr(ms, "_reader", ms.MonitorStatusReader())


@pytest.fixture
def status_path(tmp_path, override_settings):
    db = tmp_path / "health.sqlite"
    path = tmp_path / "status" / "monitor-status.json"
    path.parent.mkdir()
    override_settings(database_url=f"sqlite:///{db}", auth_mode="keys", api_key="", ingest_api_key="",
                      worker_api_key="", monitor_status_path=str(path), degraded_runbook_url=RUNBOOK,
                      auth_tokens=",".join(f"{r}:{r}-user:{t}" for r, t in TOKENS.items()))
    init_db(str(db))
    return path


def write(path: Path, doc) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    os.replace(tmp, path)


def status(client) -> dict:
    r = client.get("/api/v1/status", headers=bearer("reader"))
    assert r.status_code == 200
    return r.json()


def with_model(doc, version, sha=None):
    out = copy.deepcopy(doc)
    out["model"] = {**out["model"], "model_version": version, "bundle_manifest_sha256": sha}
    ms.validate(out)
    return out


SERVING = "mock-serving-v1"


@pytest.fixture
def serving_mock(override_settings):
    override_settings(ml_adapter="mock", model_version=SERVING)


def test_degraded_file_reported_with_age_and_runbook(status_path, serving_mock):
    write(status_path, with_model(DEGRADED, SERVING))
    with TestClient(create_app()) as client:
        health = status(client)["detector_health"]
    assert health["available"] is True and health["degraded"] is True and health["model_match"] is True
    assert health["title"] == "Detector suy giảm: rủi ro bỏ sót tăng"
    assert health["run_finished_at"] == DEGRADED["run_finished_at"]
    assert isinstance(health["run_age_s"], int) and health["run_age_s"] >= 0
    assert health["windows_evaluated"] == DEGRADED["windows_evaluated"]
    assert health["runbook_url"] == RUNBOOK


def test_control_file_not_degraded(status_path, serving_mock):
    write(status_path, with_model(CONTROL, SERVING))
    with TestClient(create_app()) as client:
        health = status(client)["detector_health"]
    assert health["available"] is True and health["degraded"] is False and health["title"] is None
    assert health["model_match"] is True


@pytest.mark.parametrize("file_model", [("other-model", None), (None, None), (SERVING, "a" * 64)])
def test_degraded_other_model_reports_mismatch_without_title(status_path, serving_mock, file_model):
    """File của model khác (hoặc không ghi model, hoặc đòi bundle mà mock không có): không phải trạng thái hiện hành."""
    write(status_path, with_model(DEGRADED, *file_model))
    with TestClient(create_app()) as client:
        health = status(client)["detector_health"]
    assert health["available"] is True and health["degraded"] is True
    assert health["model_match"] is False and health["title"] is None


@pytest.mark.parametrize("content", [None, "{not json", {"schema": "wrong"}])
def test_missing_or_invalid_file_is_unavailable_not_degraded(status_path, content):
    if content is not None:
        write(status_path, content)
    with TestClient(create_app()) as client:
        body = status(client)
    health = body["detector_health"]
    assert (health["available"], health["degraded"], health["title"]) == (False, None, None)
    assert health["model_match"] is None
    assert body["status"] == "healthy"  # file monitor hỏng không làm hỏng /api/v1/status


def test_status_requires_reader(status_path):
    write(status_path, DEGRADED)
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/status").status_code == 401


def test_degraded_does_not_change_alert_priority_or_score(status_path, sample_event):
    with TestClient(create_app()) as client:
        ingest = {"X-API-Key": TOKENS["ingest"]}
        before = client.post("/api/v1/events", json=sample_event, headers=ingest).json()
        write(status_path, DEGRADED)
        assert status(client)["detector_health"]["degraded"] is True
        after = client.get(f"/api/v1/alerts/{before['alert_id']}", headers=bearer("reader")).json()
    assert (after["priority"], after["score"]) == (before["priority"], before["score"])


def test_stale_flag_and_age():
    finished = ms.run_finished_epoch(DEGRADED)
    fresh = ms.detector_health(DEGRADED, RUNBOOK, now_s=finished + 3600)
    old = ms.detector_health(DEGRADED, RUNBOOK, now_s=finished + ms.STALE_AFTER_S + 1)
    assert fresh["model_match"] is False  # fixture không ghi model_version, serving không biết
    assert (fresh["run_age_s"], fresh["stale"]) == (3600, False)
    # File cũ vẫn giữ degraded (luật SocTTLDriftDegraded không tự tắt), chỉ thêm stale.
    assert old["stale"] is True and old["degraded"] is True
    assert ms.detector_health(DEGRADED, RUNBOOK, now_s=finished - 10)["run_age_s"] == 0


def test_ttl_channel_unavailable_gives_null_degraded():
    doc = copy.deepcopy(CONTROL)
    doc["degraded"] = None
    health = ms.detector_health(doc, RUNBOOK, now_s=ms.run_finished_epoch(doc))
    assert health["available"] is True and health["degraded"] is None and health["title"] is None


def test_detector_health_model_match_with_serving():
    doc = with_model(DEGRADED, "m1", "b" * 64)
    now = ms.run_finished_epoch(doc)
    same = ms.detector_health(doc, RUNBOOK, now_s=now, serving={"model_version": "m1", "bundle_manifest_sha256": "b" * 64})
    other = ms.detector_health(doc, RUNBOOK, now_s=now, serving={"model_version": "m1", "bundle_manifest_sha256": "c" * 64})
    assert (same["model_match"], same["title"]) == (True, ms.DEGRADED_TITLE)
    assert (other["model_match"], other["title"], other["degraded"]) == (False, None, True)


def test_none_doc_and_broken_doc_never_raise():
    assert ms.detector_health(None, "")["runbook_url"] is None
    assert ms.detector_health({"degraded": True}, RUNBOOK)["available"] is False
