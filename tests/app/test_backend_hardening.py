"""Hardening backend C theo báo cáo kiến trúc v1.0.0 mục 7.3 (F1, F2, F4, F5, F6, F7).

Dùng SQLite file thật cho các test transaction (mỗi thread một connection), như
test_brief_queue_actions.py.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend import __version__
from app.backend.application import create_app
from app.backend.core.config import Settings, api_docs_enabled
from app.backend.core.database import db_transaction, init_db, reset_memory_db
from app.backend.models.contracts import BriefResultInput, EventInput, PredictionResult
from app.backend.repositories.db import IN_PROCESS_BRIEF_USER, SOCRepository
from app.backend.services.brief_queue import BriefQueue
from app.backend.services.ingest_service import IngestService

ROOT = Path(__file__).resolve().parents[2]
DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


@pytest.fixture
def fresh_app():
    """Tạo app mới sau khi test đã override settings (docs_url quyết định lúc create_app)."""
    clients = []

    def make():
        reset_memory_db()
        init_db(":memory:")
        client = TestClient(create_app())
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)
    reset_memory_db()


# ------------------------------------------------------------------ F1: tài liệu API
@pytest.mark.parametrize(
    ("value", "auth_mode", "expected"),
    [
        ("auto", "keys", False),
        ("", "keys", False),
        ("auto", "dev-open", True),
        ("true", "keys", True),
        ("1", "keys", True),
        ("false", "dev-open", False),
        ("off", "dev-open", False),
        ("maybe", "dev-open", False),  # giá trị lạ: fail closed
    ],
)
def test_api_docs_enabled_rules(value, auth_mode, expected):
    cfg = Settings(expose_api_docs=value, auth_mode=auth_mode)
    assert api_docs_enabled(cfg) is expected


def test_default_settings_hide_api_docs():
    assert Settings().expose_api_docs == "auto"


def test_api_docs_not_public_by_default(fresh_app, override_settings):
    # Mặc định production: SOC_AUTH_MODE=keys (tests/conftest.py đặt dev-open cho tests nên đặt lại),
    # SOC_EXPOSE_API_DOCS=auto. Chưa đăng nhập không đọc được tài liệu/schema API.
    override_settings(auth_mode="keys", expose_api_docs="auto")
    client = fresh_app()
    for path in DOC_PATHS:
        assert client.get(path).status_code == 404, path
    # Các đường công khai theo RUNBOOK mục 6 vẫn mở.
    assert client.get("/health").status_code == 200


def test_api_docs_exposed_in_dev_open(fresh_app, override_settings):
    override_settings(auth_mode="dev-open", expose_api_docs="auto")
    client = fresh_app()
    for path in DOC_PATHS:
        assert client.get(path).status_code == 200, path
    assert client.get("/openapi.json").json()["info"]["version"] == __version__


def test_api_docs_explicit_switches(fresh_app, override_settings):
    override_settings(auth_mode="dev-open", expose_api_docs="false")
    assert fresh_app().get("/openapi.json").status_code == 404
    override_settings(auth_mode="keys", expose_api_docs="true")
    assert fresh_app().get("/openapi.json").status_code == 200


def test_invalid_api_docs_value_warns_and_hides(fresh_app, override_settings, caplog):
    override_settings(auth_mode="dev-open", expose_api_docs="maybe")
    with caplog.at_level(logging.WARNING, logger="soc-copilot-app"):
        client = fresh_app()
    assert client.get("/docs").status_code == 404
    assert "SOC_EXPOSE_API_DOCS" in caplog.text


# ------------------------------------------------------------------ F6: version
def _latest_milestone() -> str:
    text = (ROOT / "versions.yaml").read_text(encoding="utf-8")
    versions = re.findall(r'^\s+version:\s*"v(\d+\.\d+\.\d+)"', text, flags=re.M)
    assert versions
    return max(versions, key=lambda v: tuple(int(x) for x in v.split(".")))


def test_app_version_matches_current_milestone():
    assert __version__ == _latest_milestone()


def test_health_and_status_report_single_version(client):
    assert client.get("/health").json()["version"] == f"v{__version__}"
    status = client.get("/api/v1/status")
    if status.status_code == 200:  # cấu hình test có thể yêu cầu credential
        assert status.json()["version"] == f"v{__version__}"
    assert client.app.version == __version__


def test_status_reports_single_version_when_authorized(fresh_app, override_settings):
    override_settings(auth_mode="dev-open")
    body = fresh_app().get("/api/v1/status").json()
    assert body["version"] == f"v{__version__}"


# ------------------------------------------------------------------ F7: SOC_DATA_DIR
def test_soc_data_dir_kept_for_compat_and_warns(fresh_app, monkeypatch, caplog):
    monkeypatch.setenv("SOC_DATA_DIR", "./legacy-data")
    assert Settings(data_dir=Path("./legacy-data")).data_dir == Path("./legacy-data")  # env cũ không lỗi
    with caplog.at_level(logging.WARNING, logger="soc-copilot-app"):
        fresh_app()
    assert "SOC_DATA_DIR" in caplog.text and "deprecated" in caplog.text


def test_soc_data_dir_unused_by_runtime_code():
    uses = [p for p in (ROOT / "app/backend").rglob("*.py")
            if "data_dir" in p.read_text(encoding="utf-8") and p.name != "config.py"]
    assert uses == []


# ------------------------------------------------------------------ F4: thông báo khởi động
def test_missing_retrieval_profile_fails_startup_with_clear_hint(override_settings, monkeypatch, tmp_path):
    from app.backend.services.brief_queue import reset_brief_queue
    from app.backend.services.brief_worker import reset_brief_runner

    monkeypatch.setenv("D_RETRIEVAL_CONFIG", str(tmp_path / "missing-profile.json"))
    override_settings(brief_worker="stub", brief_async=False, auto_dispatch_brief=True)
    reset_brief_runner()
    reset_memory_db()
    init_db(":memory:")
    try:
        with pytest.raises(RuntimeError) as err:
            with TestClient(create_app()):
                pass
        message = str(err.value)
        assert "D_RETRIEVAL_CONFIG" in message
        assert "llm/runtime/legacy-development.v1.json" in message
        assert "SOC_BRIEF_WORKER=stub" in message
    finally:
        reset_brief_queue()
        reset_brief_runner()
        reset_memory_db()


# ------------------------------------------------------------------ F2, F5: audit
class FlagAdapter:
    model_version = "flag-v1"
    preprocessing_version = "flag-v1"

    def score_event(self, event):
        return PredictionResult(run_id=event.run_id, event_id=event.event_id, status="success",
                                binary_prediction=1, score=0.91, model_version=self.model_version,
                                preprocessing_version=self.preprocessing_version)


def ok_result(job) -> BriefResultInput:
    return BriefResultInput(job_id=job.job_id, run_id=job.run_id, event_id=job.event_id, alert_id=job.alert_id,
                            status="success", summary="ok", model_version="test-gen")


@pytest.fixture
def db(tmp_path, monkeypatch, override_settings):
    path = str(tmp_path / "hardening.sqlite")
    init_db(path)
    monkeypatch.setattr("app.backend.services.ingest_service.build_ml_adapter", lambda: FlagAdapter())
    # stub + async nhưng không có thread nền: test tự điều khiển worker.
    override_settings(brief_worker="stub", brief_async=True, auto_dispatch_brief=True,
                      brief_max_attempts=2, brief_lease_s=60, brief_deadline_s=900, brief_retry_backoff_s=0)
    monkeypatch.setattr("app.backend.services.brief_queue.BriefQueue.notify", lambda self: None)
    return path


def ingest(path, sample_event, event_id="evt-001"):
    event = EventInput(**{**sample_event, "event_id": event_id})
    return IngestService(SOCRepository(path)).process_event(event)[0]


def audits(path, alert_id, event_type):
    return [a for a in SOCRepository(path).list_audit_logs(entity_id=alert_id) if a["event_type"] == event_type]


def count(path, table):
    with db_transaction(path) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_in_process_worker_writes_brief_result_audit(db, sample_event):
    alert = ingest(db, sample_event)
    assert BriefQueue(db, generate=ok_result).drain() == 1
    received = audits(db, alert.alert_id, "BRIEF_RESULT_RECEIVED")
    assert len(received) == 1
    row = received[0]
    ingested = audits(db, alert.alert_id, "EVENT_INGESTED")[0]["details"]
    assert row["user_id"] == IN_PROCESS_BRIEF_USER
    assert row["details"]["job_id"] == ingested["brief_job_id"]
    assert row["details"]["status"] == "success" and row["details"]["delivery"] == "in-process"
    assert row["details"]["attempt"] == 1
    for key in ("run_id", "event_id", "model_version", "prompt_version", "corpus_version", "index_version"):
        assert key in row["details"], key


def test_stale_in_process_result_writes_no_audit(db, sample_event):
    alert = ingest(db, sample_event)
    repo = SOCRepository(db)
    job, first = repo.claim_brief_job()
    with db_transaction(db) as conn:
        conn.execute("UPDATE brief_jobs SET lease_until_ms = 0")
    _, second = repo.claim_brief_job()
    assert repo.complete_brief_job(job.job_id, second, ok_result(job)) == "stored"
    assert repo.complete_brief_job(job.job_id, first, ok_result(job)) == "stale"
    assert len(audits(db, alert.alert_id, "BRIEF_RESULT_RECEIVED")) == 1


def test_brief_result_and_audit_commit_together(db, sample_event, monkeypatch):
    alert = ingest(db, sample_event)

    def boom(conn, event_type, *args, **kwargs):
        if event_type == "BRIEF_RESULT_RECEIVED":
            raise sqlite3.OperationalError("disk full during audit")
        return original(conn, event_type, *args, **kwargs)

    original = SOCRepository._insert_audit
    monkeypatch.setattr(SOCRepository, "_insert_audit", staticmethod(boom))
    outcome = BriefQueue(db, generate=ok_result).process_one()
    assert outcome == "requeued"  # ghi lỗi -> retry, không có brief nửa vời
    assert SOCRepository(db).get_brief_for_alert(alert.alert_id) is None
    assert SOCRepository(db).get_alert(alert.alert_id).brief_status.value == "pending"


def test_mock_worker_in_request_writes_brief_audit(client, sample_event):
    alert = client.post("/api/v1/events", json=sample_event).json()
    assert alert["brief_status"] == "ready"
    rows = client.get("/api/v1/audit", params={"entity_id": alert["alert_id"]}).json()
    received = [a for a in rows if a["event_type"] == "BRIEF_RESULT_RECEIVED"]
    assert len(received) == 1 and received[0]["user_id"] == IN_PROCESS_BRIEF_USER
    ingested = [a for a in rows if a["event_type"] == "EVENT_INGESTED"]
    assert len(ingested) == 1
    # brief_status trong EVENT_INGESTED là trạng thái lúc commit alert (trước brief).
    assert ingested[0]["details"]["brief_status"] == "pending"


def test_ingest_audit_commits_with_alert(db, sample_event):
    alert = ingest(db, sample_event)
    rows = audits(db, alert.alert_id, "EVENT_INGESTED")
    assert len(rows) == 1
    details = rows[0]["details"]
    assert details["alert_id"] == alert.alert_id and details["priority"] == alert.priority.value
    assert details["score"] == alert.score and details["brief_status"] == "pending"


def test_failure_in_ingest_audit_rolls_back_alert_then_retry_recovers(db, sample_event, monkeypatch):
    original = SOCRepository._insert_audit

    def boom(conn, event_type, *args, **kwargs):
        if event_type == "EVENT_INGESTED":
            raise sqlite3.OperationalError("disk full during audit")
        return original(conn, event_type, *args, **kwargs)

    monkeypatch.setattr(SOCRepository, "_insert_audit", staticmethod(boom))
    with pytest.raises(sqlite3.OperationalError):
        ingest(db, sample_event)
    # Không còn alert thiếu audit: alert, job và audit cùng rollback.
    assert (count(db, "alerts"), count(db, "brief_jobs"), count(db, "audit_logs")) == (0, 0, 0)
    monkeypatch.setattr(SOCRepository, "_insert_audit", staticmethod(original))
    alert = ingest(db, sample_event)  # gửi lại cùng Event: phục hồi đủ alert + job + audit
    assert len(audits(db, alert.alert_id, "EVENT_INGESTED")) == 1
    assert count(db, "alerts") == 1 and count(db, "brief_jobs") == 1


def test_stop_after_alert_commit_keeps_ingest_audit(db, sample_event, monkeypatch):
    # Dừng ngay sau commit alert (trước bước brief): audit ingest đã có cùng alert.
    def stop(self, *args, **kwargs):
        raise KeyboardInterrupt("process stopped")

    monkeypatch.setattr(SOCRepository, "get_alert", stop)
    with pytest.raises(KeyboardInterrupt):
        ingest(db, sample_event)
    monkeypatch.undo()
    with db_transaction(db) as conn:
        alert_id = conn.execute("SELECT alert_id FROM alerts").fetchone()[0]
        n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE event_type='EVENT_INGESTED' AND entity_id=?",
                         (alert_id,)).fetchone()[0]
    assert n == 1


def test_t01_trace_complete_after_ingest(db, sample_event):
    import sys

    sys.path.insert(0, str(ROOT / "deployment"))
    import soc_db

    ingest(db, sample_event)
    BriefQueue(db, generate=ok_result).drain()
    report = soc_db.metrics(db)
    assert report["T01"]["numerator"] == report["T01"]["denominator"] == 1
