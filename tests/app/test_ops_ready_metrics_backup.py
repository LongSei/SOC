"""Issue #40/#44 (v0.5.0/v0.6.0-C): readiness, metrics, backup/restore, T01/H01.

Mọi thao tác DB dùng file tạm trong tmp_path; không đụng DB thật.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.application import create_app
from app.backend.core import counters
from app.backend.core.database import init_db

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deployment"))
import soc_db  # noqa: E402

TOKENS = {"reader": "reader-token-0123456789", "ingest": "ingest-token-0123456789",
          "analyst": "analyst-token-0123456789"}


def bearer(role):
    return {"Authorization": f"Bearer {TOKENS[role]}"}


@pytest.fixture
def file_app(tmp_path, override_settings):
    db = tmp_path / "ops.sqlite"
    override_settings(database_url=f"sqlite:///{db}", auth_mode="keys", api_key="", ingest_api_key="",
                      worker_api_key="",
                      auth_tokens=",".join(f"{r}:{r}-user:{t}" for r, t in TOKENS.items()))
    init_db(str(db))
    return db


def populate(client, sample_event, n=3):
    ids = []
    for i in range(n):
        r = client.post("/api/v1/events", json={**sample_event, "event_id": f"evt-{i}"}, headers=bearer("ingest"))
        assert r.status_code == 201
        ids.append(r.json()["alert_id"])
    client.post(f"/api/v1/alerts/{ids[0]}/actions", json={"action": "escalate", "reason": "r"}, headers=bearer("analyst"))
    client.post(f"/api/v1/alerts/{ids[1]}/actions", json={"action": "close", "reason": "r"}, headers=bearer("analyst"))
    client.post(f"/api/v1/alerts/{ids[2]}/actions", json={"action": "acknowledge"}, headers=bearer("analyst"))
    return ids


# ------------------------------------------------------------------ /ready
def test_ready_is_public_booleans_only(file_app):
    with TestClient(create_app()) as c:
        r = c.get("/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["ready"] is True and all(v is True for v in body["checks"].values())
    assert str(file_app) not in r.text and "token" not in r.text.lower()


def test_ready_503_without_credentials(file_app, override_settings):
    override_settings(auth_tokens="")
    with TestClient(create_app()) as c:
        r = c.get("/ready")
    assert r.status_code == 503 and r.json()["checks"]["credentials_configured"] is False


def test_ready_503_when_schema_profile_missing(file_app, override_settings, tmp_path):
    override_settings(event_schema_path=str(tmp_path / "missing.schema.json"))
    with TestClient(create_app()) as c:
        r = c.get("/ready")
    assert r.status_code == 503 and r.json()["checks"]["event_schema_loaded"] is False


def test_ready_503_when_ml_adapter_cannot_load(file_app, override_settings):
    override_settings(ml_adapter="nonexistent")
    with TestClient(create_app()) as c:
        r = c.get("/ready")
    assert r.status_code == 503 and r.json()["checks"]["ml_adapter_loaded"] is False


def test_ready_503_when_async_workers_not_running(file_app, override_settings, monkeypatch):
    override_settings(brief_worker="stub", brief_async=True)
    monkeypatch.setattr("app.backend.services.brief_queue.BriefQueue.start", lambda self, n: None)
    with TestClient(create_app()) as c:
        r = c.get("/ready")
    assert r.status_code == 503 and r.json()["checks"]["brief_workers_running"] is False


# ------------------------------------------------------------------ /api/v1/metrics
def test_metrics_requires_reader_and_counts(file_app, sample_event):
    counters.reset()
    with TestClient(create_app()) as c:
        assert c.get("/api/v1/metrics").status_code == 401
        assert c.get("/api/v1/metrics", headers=bearer("ingest")).status_code == 403
        populate(c, sample_event)
        bad = {**sample_event, "event_id": "evt-bad", "features": {**sample_event["features"], "label": 1}}
        assert c.post("/api/v1/events", json=bad, headers=bearer("ingest")).status_code == 422
        m = c.get("/api/v1/metrics", headers=bearer("reader")).json()
    durable = m["durable"]
    assert durable["events_total"] == 3 and durable["alerts_total"] == 3
    assert durable["analyst_actions_by_type"] == {"escalate": 1, "close": 1, "acknowledge": 1}
    assert durable["brief_queue"]["depth"] == 0
    assert m["process"]["counters"]["ingest_http_201"] == 3
    counted = m["process"]["counters"]
    assert counted.get("ingest_http_422", 0) + counted.get("http_422_request_validation", 0) == 1
    assert TOKENS["reader"] not in json.dumps(m)


# ------------------------------------------------------------------ backup / restore / metrics
def test_backup_restore_roundtrip_counts_and_hashes(file_app, sample_event, tmp_path):
    with TestClient(create_app()) as c:
        populate(c, sample_event)
    backup = tmp_path / "bk" / "copy.sqlite"
    out = soc_db.backup(str(file_app), str(backup))
    assert out["ok"] and out["source_match"]
    assert out["backup"]["counts"]["alerts"] == 3 and out["backup"]["counts"]["analyst_actions"] == 3

    with pytest.raises(FileExistsError):
        soc_db.backup(str(file_app), str(backup))  # không ghi đè bản sao

    target = tmp_path / "restore" / "live.sqlite"  # thư mục chưa có: restore tự tạo
    restored = soc_db.restore(str(backup), str(target), force=False)
    assert restored["ok"] and restored["restored"]["counts"] == out["backup"]["counts"]

    # Ghi đè cần --force và giữ DB cũ.
    with pytest.raises(FileExistsError):
        soc_db.restore(str(backup), str(target), force=False)
    again = soc_db.restore(str(backup), str(target), force=True)
    assert again["ok"] and Path(again["previous_kept_at"]).is_file()

    # Bản restore chạy được: app đọc lại đủ alert.
    from app.backend.repositories.db import SOCRepository

    assert len(SOCRepository(str(target)).list_alerts(limit=10)) == 3


def test_restore_refuses_corrupt_backup(tmp_path):
    bad = tmp_path / "bad.sqlite"
    bad.write_bytes(b"SQLite format 3\x00" + b"\xff" * 4096)
    target = tmp_path / "live.sqlite"
    with pytest.raises(sqlite3.DatabaseError):
        soc_db.restore(str(bad), str(target), force=False)
    assert not target.exists()


def test_backup_includes_committed_rows_still_in_wal(tmp_path):
    """DB WAL: copy riêng file db mất giao dịch còn trong -wal; backup API phải giữ chúng."""
    import shutil

    live_dir = tmp_path / "data"
    live_dir.mkdir()
    live = live_dir / "soc_app.db"
    writer = sqlite3.connect(live)
    try:
        assert writer.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal"
        writer.execute("PRAGMA wal_autocheckpoint = 0")  # giữ giao dịch trong -wal
        writer.execute("CREATE TABLE alerts (alert_id TEXT PRIMARY KEY)")
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        writer.executemany("INSERT INTO alerts VALUES (?)", [(f"a{i}",) for i in range(5)])
        writer.commit()  # đã commit nhưng chưa checkpoint (writer vẫn mở như server đang chạy)
        assert Path(str(live) + "-wal").stat().st_size > 0

        only_db = tmp_path / "only-db" / "soc_app.db"
        only_db.parent.mkdir()
        shutil.copy2(live, only_db)  # cách sai: bỏ qua -wal
        lost = sqlite3.connect(only_db)
        try:
            assert lost.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0
        finally:
            lost.close()

        whole = tmp_path / "copy"
        shutil.copytree(live_dir, whole)  # cách đúng: nguyên thư mục (db, -wal, -shm)
        out = soc_db.backup(str(whole / "soc_app.db"), str(tmp_path / "bk" / "whole.sqlite"))
        assert out["ok"] and out["backup"]["counts"]["alerts"] == 5

        online = soc_db.backup(str(live), str(tmp_path / "bk" / "online.sqlite"))
        assert online["ok"] and online["backup"]["counts"]["alerts"] == 5
    finally:
        writer.close()


def test_t01_h01_full_on_clean_flow(file_app, sample_event):
    with TestClient(create_app()) as c:
        populate(c, sample_event)
    report = soc_db.metrics(str(file_app))
    assert report["ok"] is True
    assert (report["T01"]["numerator"], report["T01"]["denominator"]) == (3, 3)
    assert (report["H01"]["numerator"], report["H01"]["denominator"]) == (2, 2)


def test_t01_h01_detect_missing_trace(file_app, sample_event):
    with TestClient(create_app()) as c:
        ids = populate(c, sample_event)
    conn = sqlite3.connect(file_app)
    conn.execute("DELETE FROM audit_logs WHERE event_type = 'EVENT_INGESTED' AND entity_id = ?", (ids[0],))
    conn.execute("DELETE FROM audit_logs WHERE event_type = 'ANALYST_ACTION' AND entity_id = ?", (ids[1],))
    conn.execute("UPDATE predictions SET status = 'error' WHERE event_id = 'evt-2'")
    conn.commit()
    conn.close()
    report = soc_db.metrics(str(file_app))
    assert report["ok"] is False
    assert report["T01"]["numerator"] == 2 and report["T01"]["missing"][0]["missing"] == ["audit_ingested"]
    assert report["H01"]["numerator"] == 1
    assert len(report["failsafe"]["error_predictions_not_unscored"]) == 1


def test_cli_exit_codes(file_app, sample_event, tmp_path):
    with TestClient(create_app()) as c:
        populate(c, sample_event)

    script = str(ROOT / "deployment" / "soc_db.py")

    ok = subprocess.run(
        [sys.executable, "-I", script, "metrics", str(file_app)],
        capture_output=True,
        text=True,
    )

    assert ok.returncode == 0, ok.stderr
    report = json.loads(ok.stdout)
    assert report["T01"]["percent"] == 100.0

    # ASCII JSON escapes are safe on Windows legacy code pages.
    # json.loads restores the original Unicode text.
    assert report["D01"] == (
        "kh\u00f4ng t\u00ednh t\u1eeb DB: c\u1ea7n suite ca d\u1eef li\u1ec7u sai c\u1ee7a A "
        "(PR #12) ch\u1ea1y qua API, xem RUNBOOK."
    )

    missing = subprocess.run(
        [sys.executable, "-I", script, "verify", str(tmp_path / "nope.sqlite")],
        capture_output=True,
        text=True,
    )
    assert missing.returncode == 2


def test_posix_wrapper_runs_under_dash(file_app, sample_event, tmp_path):
    dash = Path("/bin/dash")
    if not dash.exists():
        pytest.skip("dash không có")
    with TestClient(create_app()) as c:
        populate(c, sample_event)
    r = subprocess.run([str(dash), str(ROOT / "deployment" / "db.sh"), "metrics", str(file_app)],
                       capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "PYTHON": sys.executable})
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["H01"]["percent"] == 100.0


@pytest.mark.parametrize("field", ["run_id", "event_id", "model_version", "policy_version"])
def test_t01_rejects_present_but_mismatched_audit_fields(file_app, sample_event, field):
    with TestClient(create_app()) as c:
        populate(c, sample_event)
    with sqlite3.connect(file_app) as conn:
        for rowid, raw in conn.execute("SELECT rowid, details_json FROM audit_logs WHERE event_type='EVENT_INGESTED'").fetchall():
            data = json.loads(raw); data[field] = "wrong-value"
            conn.execute("UPDATE audit_logs SET details_json=? WHERE rowid=?", (json.dumps(data), rowid))
    report = soc_db.metrics(str(file_app))
    assert report["T01"]["numerator"] == 0 and report["T01"]["denominator"] == 3
    assert report["ok"] is False
    assert all(f"audit.{field}_mismatch" in row["missing"] for row in report["T01"]["missing"])


def test_t01_rejects_audits_swapped_between_alerts(file_app, sample_event):
    with TestClient(create_app()) as c:
        populate(c, sample_event)
    with sqlite3.connect(file_app) as conn:
        rows = conn.execute("SELECT rowid, details_json FROM audit_logs WHERE event_type='EVENT_INGESTED' ORDER BY rowid").fetchall()
        conn.execute("UPDATE audit_logs SET details_json=? WHERE rowid=?", (rows[1][1], rows[0][0]))
        conn.execute("UPDATE audit_logs SET details_json=? WHERE rowid=?", (rows[0][1], rows[1][0]))
    report = soc_db.metrics(str(file_app))
    assert report["T01"]["numerator"] == 1 and report["ok"] is False


def test_h01_rejects_action_audit_bound_to_another_alert(file_app, sample_event):
    with TestClient(create_app()) as c:
        ids = populate(c, sample_event)
    with sqlite3.connect(file_app) as conn:
        conn.execute("UPDATE audit_logs SET entity_id=? WHERE event_type='ANALYST_ACTION' AND entity_id=?", (ids[2], ids[0]))
    report = soc_db.metrics(str(file_app))
    assert report["H01"]["numerator"] == 1 and report["ok"] is False


def test_t01_rejects_wrong_event_on_brief_job(file_app, sample_event):
    with TestClient(create_app()) as c:
        ids = populate(c, sample_event)
    with sqlite3.connect(file_app) as conn:
        conn.execute("UPDATE brief_jobs SET event_id='wrong-event' WHERE alert_id=?", (ids[0],))
    report = soc_db.metrics(str(file_app))
    assert report["T01"]["numerator"] == 2 and report["ok"] is False


def test_t01_handles_non_object_audit_without_crashing(file_app, sample_event):
    with TestClient(create_app()) as c:
        ids = populate(c, sample_event)
    with sqlite3.connect(file_app) as conn:
        conn.execute("UPDATE audit_logs SET details_json='[]' WHERE event_type='EVENT_INGESTED' AND entity_id=?", (ids[0],))
    report = soc_db.metrics(str(file_app))
    assert report["T01"]["numerator"] == 2 and report["ok"] is False
