"""Issue #36 (v0.4.0-C): giới hạn request, backpressure, lỗi chung, link tham chiếu an toàn."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.application import create_app
from app.backend.core.database import db_transaction, init_db
from app.backend.core.limits import ingest_rate_limiter
from app.backend.models.contracts import EventInput, PredictionResult
from app.backend.repositories.db import SOCRepository
from app.backend.services.ingest_service import IngestService

ROOT = Path(__file__).resolve().parents[2]


def count(client_or_path, table):
    with db_transaction(client_or_path) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ------------------------------------------------------------------ body / batch / rate
def test_body_over_limit_is_413_before_any_state(client, override_settings, sample_event):
    override_settings(max_body_bytes=2048)
    big = {**sample_event, "features": {**sample_event["features"], "pad": "x" * 200}}
    batch = [{**big, "event_id": f"evt-{i}"} for i in range(20)]
    response = client.post("/api/v1/events", json=batch)
    assert response.status_code == 413
    assert response.json()["error_code"] == "BODY_TOO_LARGE"
    assert count(":memory:", "events") == 0


def test_streamed_body_without_content_length_is_counted(client, override_settings):
    override_settings(max_body_bytes=1024)

    def chunks():
        for _ in range(10):
            yield b"[" + b" " * 200

    response = client.post("/api/v1/events", content=chunks(), headers={"Content-Type": "application/json"})
    assert response.status_code == 413


def test_lying_content_length_is_counted(client, override_settings):
    # Content-Length nhỏ, body thật lớn: middleware đếm byte nhận được, không tin header.
    override_settings(max_body_bytes=1024)

    def chunks():
        yield b"[" + b" " * 2000 + b"]"

    response = client.post("/api/v1/events", content=chunks(),
                           headers={"Content-Type": "application/json", "Content-Length": "10"})
    assert response.status_code in (400, 413)  # h11 có thể từ chối trước; không bao giờ 2xx
    assert count(":memory:", "events") == 0


def test_body_under_limit_passes(client, override_settings, sample_event):
    override_settings(max_body_bytes=4096)
    assert client.post("/api/v1/events", json=sample_event).status_code == 201


def test_batch_over_cap_is_413_and_nothing_stored(client, override_settings, sample_event):
    override_settings(max_batch_events=3)
    batch = [{**sample_event, "event_id": f"evt-{i}"} for i in range(4)]
    response = client.post("/api/v1/events", json=batch)
    assert response.status_code == 413 and response.json()["error_code"] == "BATCH_TOO_LARGE"
    assert count(":memory:", "events") == 0
    assert client.post("/api/v1/events", json=batch[:3]).status_code == 201


def test_rate_limit_per_principal_counts_events(client, override_settings, sample_event):
    ingest_rate_limiter.reset()
    override_settings(ingest_rate_per_s=3)
    try:
        batch = [{**sample_event, "event_id": f"evt-{i}"} for i in range(3)]
        assert client.post("/api/v1/events", json=batch).status_code == 201
        limited = client.post("/api/v1/events", json={**sample_event, "event_id": "evt-x"})
        assert limited.status_code == 429 and limited.headers["retry-after"] == "1"
        assert limited.json()["error_code"] == "RATE_LIMITED"
    finally:
        ingest_rate_limiter.reset()


def test_rate_limit_off_by_default_allows_simulator_rate(client, sample_event):
    ingest_rate_limiter.reset()
    batch = [{**sample_event, "event_id": f"evt-{i}"} for i in range(250)]  # > 200 event/s của A
    assert client.post("/api/v1/events", json=batch).status_code == 201


# ------------------------------------------------------------------ backpressure
class FlagAdapter:
    model_version = "flag-v1"
    preprocessing_version = "flag-v1"

    def score_event(self, event):
        return PredictionResult(run_id=event.run_id, event_id=event.event_id, status="success",
                                binary_prediction=1, score=0.91, model_version=self.model_version,
                                preprocessing_version=self.preprocessing_version)


@pytest.fixture
def queue_db(tmp_path, monkeypatch, override_settings):
    path = str(tmp_path / "bp.sqlite")
    init_db(path)
    monkeypatch.setattr("app.backend.services.ingest_service.build_ml_adapter", lambda: FlagAdapter())
    override_settings(brief_worker="stub", brief_async=True, auto_dispatch_brief=True, brief_queue_max=2)
    monkeypatch.setattr("app.backend.services.brief_queue.BriefQueue.notify", lambda self: None)
    # Không thread nền: số job queued phải ổn định giữa các request (test xác định).
    monkeypatch.setattr("app.backend.services.brief_queue.BriefQueue.start", lambda self, n: None)
    return path


def test_queue_full_keeps_alert_and_fails_brief(queue_db, sample_event):
    service = IngestService(SOCRepository(queue_db))
    alerts = [service.process_event(EventInput(**{**sample_event, "event_id": f"evt-{i}"}))[0] for i in range(3)]
    assert [a.brief_status.value for a in alerts] == ["pending", "pending", "failed"]
    assert all(a.priority.value != "Unscored" for a in alerts)  # alert/priority không bị ảnh hưởng
    with db_transaction(queue_db) as conn:
        rows = conn.execute("SELECT status, last_error FROM brief_jobs ORDER BY created_at_ms, job_id").fetchall()
    statuses = sorted((r["status"], r["last_error"]) for r in rows)
    assert statuses == [("failed", "ERR_QUEUE_FULL"), ("queued", None), ("queued", None)]
    assert count(queue_db, "alerts") == 3
    metrics = SOCRepository(queue_db).queue_metrics()
    assert metrics["depth"] == 2 and metrics["terminal_errors"] == {"ERR_QUEUE_FULL": 1}


def test_queue_full_never_rejects_ingest_over_http(queue_db, sample_event, override_settings):
    override_settings(database_url=f"sqlite:///{queue_db}")
    with TestClient(create_app()) as c:
        codes = [c.post("/api/v1/events", json={**sample_event, "event_id": f"evt-h{i}"}).status_code
                 for i in range(4)]
    assert codes == [201, 201, 201, 201]
    assert SOCRepository(queue_db).queue_metrics()["terminal_errors"] == {"ERR_QUEUE_FULL": 2}


# ------------------------------------------------------------------ errors / headers / UI
def test_unhandled_exception_returns_generic_500(override_settings):
    override_settings(auth_mode="dev-open")
    app = create_app()

    @app.get("/boom-test")
    def boom():
        raise RuntimeError("secret detail /etc/passwd")

    with TestClient(app, raise_server_exceptions=False) as c:
        response = c.get("/boom-test")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal Server Error", "error_code": "INTERNAL_ERROR"}
    assert "secret" not in response.text and "Traceback" not in response.text


def test_security_headers_on_responses(client):
    for url in ("/health", "/api/v1/alerts", "/api/v1/references/none.md"):
        headers = client.get(url).headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "no-referrer"


def test_fallback_root_is_static_without_api_calls(client):
    if (ROOT / "app" / "ui" / "dist" / "index.html").exists():
        pytest.skip("UI đã build: / phục vụ SPA")
    html = client.get("/").text
    assert "innerHTML" not in html and "fetch(" not in html and "<script" not in html


@pytest.mark.parametrize("name", [
    "javascript:alert(1)",
    "..%2F..%2Fapp%2Fbackend%2Fcore%2Fconfig.py",
    "../README.md",
    "%3Cscript%3Ealert(1)%3C%2Fscript%3E.md",
    "%22%3E%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E.md",
])
def test_reference_viewer_rejects_unsafe_names(client, name):
    response = client.get(f"/api/v1/references/{name}")
    assert response.status_code == 404
    assert "<script>alert" not in response.text and "<img src=x" not in response.text
    assert "SOC_" not in response.text  # không đọc file ngoài corpus


def test_ui_reference_href_encodes_whole_file_part():
    source = (ROOT / "app" / "ui" / "brief" / "IncidentBrief.tsx").read_text(encoding="utf-8")
    body = re.search(r"const referenceHref = .*?\n};", source, re.S).group(0)
    assert "encodeURIComponent(file)" in body and 'split("/")' not in body
