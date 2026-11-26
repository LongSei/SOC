"""Issue #32 (v0.3.0-C): hàng đợi brief bền, callback an toàn, action có audit nhất quán.

Dùng file SQLite thật (mỗi thread một connection) để mô phỏng restart/crash/đồng thời.
"""
from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from app.backend.core.database import db_transaction, init_db
from app.backend.models.contracts import ActionType, BriefResultInput, CaseStatus, EventInput, PredictionResult
from app.backend.repositories.db import ConflictError, InvalidTransition, SOCRepository
from app.backend.services.action_service import ActionService
from app.backend.services.brief_queue import BriefQueue
from app.backend.services.ingest_service import IngestService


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
    path = str(tmp_path / "queue.sqlite")
    init_db(path)
    monkeypatch.setattr("app.backend.services.ingest_service.build_ml_adapter", lambda: FlagAdapter())
    # stub + async, nhưng KHÔNG có thread nền: test tự điều khiển worker để mô phỏng restart.
    override_settings(brief_worker="stub", brief_async=True, auto_dispatch_brief=True,
                      brief_max_attempts=2, brief_lease_s=60, brief_deadline_s=900, brief_retry_backoff_s=0)
    monkeypatch.setattr("app.backend.services.brief_queue.BriefQueue.notify", lambda self: None)
    return path


def ingest(path, sample_event, event_id="evt-001"):
    event = EventInput(**{**sample_event, "event_id": event_id})
    alert, action, outcome = IngestService(SOCRepository(path)).process_event(event)
    return alert


def job_row(path, alert_id):
    with db_transaction(path) as conn:
        return dict(conn.execute("SELECT * FROM brief_jobs WHERE alert_id = ?", (alert_id,)).fetchone())


def alert_row(path, alert_id):
    return SOCRepository(path).get_alert(alert_id)


# ------------------------------------------------------------------ outbox / LLM down
def test_alert_and_job_commit_together_or_not_at_all(db, sample_event, monkeypatch):
    def boom(self, conn, job, now_ms):
        raise sqlite3.OperationalError("disk full during enqueue")

    monkeypatch.setattr(SOCRepository, "_insert_job", boom)
    with pytest.raises(sqlite3.OperationalError):
        ingest(db, sample_event)
    with db_transaction(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM brief_jobs").fetchone()[0] == 0
    monkeypatch.undo()
    # Retry cùng Event (đã lưu event + prediction) khôi phục: một alert + một job.
    monkeypatch.setattr("app.backend.services.ingest_service.build_ml_adapter", lambda: FlagAdapter())
    alert = ingest(db, sample_event)
    assert alert.brief_status.value == "pending"
    assert job_row(db, alert.alert_id)["status"] == "queued"


def test_hung_llm_does_not_block_alert(db, sample_event):
    started = time.monotonic()
    alert = ingest(db, sample_event)
    assert time.monotonic() - started < 2.0  # alert budget p95 <= 2 s; ingest không chờ LLM
    release = threading.Event()

    def hung(job):
        release.wait(30)
        return ok_result(job)

    queue = BriefQueue(db, generate=hung)
    worker = threading.Thread(target=queue.process_one)
    worker.start()
    time.sleep(0.2)
    seen = alert_row(db, alert.alert_id)  # đọc được trong lúc LLM treo
    assert seen.brief_status.value == "pending" and seen.priority == alert.priority
    assert job_row(db, alert.alert_id)["status"] == "leased"
    release.set()
    worker.join(10)
    assert alert_row(db, alert.alert_id).brief_status.value == "ready"


# ------------------------------------------------------------------ restart points
def test_restart_after_commit_before_worker(db, sample_event):
    alert = ingest(db, sample_event)
    # process mới: hàng đợi nằm trong DB, không mất như queue RAM
    assert BriefQueue(db, generate=ok_result).drain() == 1
    assert alert_row(db, alert.alert_id).brief_status.value == "ready"


def test_restart_during_job_requeues_and_bounds_attempts(db, sample_event):
    alert = ingest(db, sample_event)
    repo = SOCRepository(db)
    assert repo.claim_brief_job() is not None  # worker A nhận lease rồi process chết
    assert repo.requeue_orphaned_leases() == 1  # khởi động lại
    assert BriefQueue(db, generate=ok_result).drain() == 1
    row = job_row(db, alert.alert_id)
    assert (row["status"], row["attempts"]) == ("done", 2)
    assert alert_row(db, alert.alert_id).brief_status.value == "ready"


def test_restart_before_callback_with_expired_lease_reclaims(db, sample_event):
    alert = ingest(db, sample_event)
    repo = SOCRepository(db)
    job, first_attempt = repo.claim_brief_job()
    with db_transaction(db) as conn:  # lease của worker A hết hạn
        conn.execute("UPDATE brief_jobs SET lease_until_ms = 0")
    job2, second_attempt = repo.claim_brief_job()
    assert job2.job_id == job.job_id and second_attempt == first_attempt + 1
    assert repo.complete_brief_job(job.job_id, second_attempt, ok_result(job)) == "stored"
    late = ok_result(job).model_copy(update={"summary": "old attempt"})
    assert repo.complete_brief_job(job.job_id, first_attempt, late) == "stale"
    assert repo.get_brief_for_alert(alert.alert_id)["summary"] == "ok"


def test_attempt_limit_fails_brief_without_touching_alert(db, sample_event, override_settings):
    override_settings(brief_max_attempts=1)
    alert = ingest(db, sample_event)
    repo = SOCRepository(db)
    assert repo.claim_brief_job() is not None
    with db_transaction(db) as conn:
        conn.execute("UPDATE brief_jobs SET lease_until_ms = 0")
    assert repo.claim_brief_job() is None  # hết attempts -> failed
    row, after = job_row(db, alert.alert_id), alert_row(db, alert.alert_id)
    assert row["status"] == "failed"
    assert after.brief_status.value == "failed"
    assert (after.priority, after.score, after.case_status) == (alert.priority, alert.score, CaseStatus.OPEN)


def test_deadline_expires_job(db, sample_event, override_settings):
    override_settings(brief_deadline_s=-1)
    alert = ingest(db, sample_event)
    assert SOCRepository(db).claim_brief_job() is None
    assert job_row(db, alert.alert_id)["status"] == "expired"
    assert alert_row(db, alert.alert_id).brief_status.value == "failed"


def test_generator_exception_retries_then_fails(db, sample_event):
    alert = ingest(db, sample_event)

    def crash(job):
        raise RuntimeError("provider 500")

    queue = BriefQueue(db, generate=crash)
    assert queue.process_one() == "requeued"
    assert queue.process_one() == "failed"
    assert queue.process_one() is None
    assert job_row(db, alert.alert_id)["last_error"] == "ERR_WORKER_EXCEPTION"
    assert alert_row(db, alert.alert_id).brief_status.value == "failed"


def test_backlog_does_not_block_ingest(db, sample_event):
    started = time.monotonic()
    alerts = [ingest(db, sample_event, f"evt-{i:03d}") for i in range(30)]
    assert time.monotonic() - started < 10
    assert SOCRepository(db).queue_stats() == {"queued": 30}
    assert all(a.brief_status.value == "pending" for a in alerts)


# ------------------------------------------------------------------ callbacks
def test_callback_rules_forged_stale_duplicate_out_of_order(db, sample_event):
    a1 = ingest(db, sample_event, "evt-a")
    a2 = ingest(db, sample_event, "evt-b")
    repo = SOCRepository(db)
    j1 = job_row(db, a1.alert_id)
    result = BriefResultInput(job_id=j1["job_id"], run_id=a1.run_id, event_id=a1.event_id,
                              alert_id=a1.alert_id, status="success", summary="first")
    forged = result.model_copy(update={"alert_id": a2.alert_id, "event_id": a2.event_id})
    with pytest.raises(ConflictError):
        repo.accept_brief_result(forged)  # cross-case
    assert repo.accept_brief_result(result) == "stored"
    assert repo.accept_brief_result(result) == "duplicate"
    with pytest.raises(ConflictError):
        repo.accept_brief_result(result.model_copy(update={"status": "failure", "error_code": "ERR_X",
                                                            "summary": "later failure"}))
    assert alert_row(db, a1.alert_id).brief_status.value == "ready"  # không lùi trạng thái
    assert job_row(db, a1.alert_id)["status"] == "done"


def test_late_callback_for_expired_job_is_rejected(db, sample_event, override_settings):
    override_settings(brief_deadline_s=-1)
    alert = ingest(db, sample_event)
    SOCRepository(db).claim_brief_job()
    job = job_row(db, alert.alert_id)
    late = BriefResultInput(job_id=job["job_id"], run_id=alert.run_id, event_id=alert.event_id,
                            alert_id=alert.alert_id, status="success", summary="late")
    with pytest.raises(ConflictError, match="JOB_NOT_ACTIVE"):
        SOCRepository(db).accept_brief_result(late)
    assert SOCRepository(db).get_brief_for_alert(alert.alert_id) is None


LEGACY_SQL = """
        CREATE TABLE brief_jobs (job_id TEXT PRIMARY KEY, alert_id TEXT NOT NULL, run_id TEXT NOT NULL,
            event_id TEXT NOT NULL, allowed_evidence_json TEXT NOT NULL, prediction_json TEXT NOT NULL,
            priority TEXT NOT NULL, created_at_ms INTEGER NOT NULL);
        CREATE TABLE brief_results (job_id TEXT PRIMARY KEY, alert_id TEXT NOT NULL, run_id TEXT NOT NULL,
            event_id TEXT NOT NULL, status TEXT NOT NULL, schema_version TEXT NOT NULL, summary TEXT NOT NULL,
            checklist_json TEXT NOT NULL, uncertainty TEXT, source_references_json TEXT NOT NULL,
            error_code TEXT, model_version TEXT, prompt_version TEXT, corpus_version TEXT,
            index_version TEXT, created_at_ms INTEGER NOT NULL);
        CREATE TABLE alerts (alert_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, event_id TEXT NOT NULL,
            priority TEXT NOT NULL, score REAL, policy_version TEXT NOT NULL,
            case_status TEXT NOT NULL DEFAULT 'open', brief_status TEXT NOT NULL DEFAULT 'not_requested',
            created_at_ms INTEGER NOT NULL, updated_at_ms INTEGER NOT NULL);
        INSERT INTO alerts VALUES ('a1','r','e1','Medium',0.5,'p','open','ready',1,1);
        INSERT INTO alerts VALUES ('a2','r','e2','Medium',0.5,'p','open','pending',1,1);
        INSERT INTO alerts VALUES ('a3','r','e3','Medium',0.5,'p','open','failed',1,1);
        INSERT INTO brief_jobs VALUES ('j1','a1','r','e1','{}','{}','Medium',1);
        INSERT INTO brief_jobs VALUES ('j2','a2','r','e2','{}','{}','Medium',1);
        INSERT INTO brief_jobs VALUES ('j3','a3','r','e3','{}','{}','Medium',1);
        INSERT INTO brief_results VALUES ('j1','a1','r','e1','success','1.0.0','s','[]',NULL,'[]',NULL,NULL,NULL,NULL,NULL,1);
"""


def legacy_db(path, extra=""):
    conn = sqlite3.connect(path)
    conn.executescript(LEGACY_SQL + extra)
    conn.commit()
    conn.close()


def job_states(path):
    with db_transaction(path) as c:
        return dict(c.execute("SELECT job_id, status FROM brief_jobs").fetchall())


def test_legacy_database_migrates_queue_columns(tmp_path):
    path = str(tmp_path / "legacy.sqlite")
    legacy_db(path)
    init_db(path)
    assert job_states(path) == {"j1": "done", "j2": "queued", "j3": "failed"}


def test_failed_migration_rolls_back_and_never_requeues_done_jobs(tmp_path):
    path = str(tmp_path / "legacy-dup.sqlite")
    # alert trùng (run_id, event_id) do INSERT OR REPLACE cũ: UNIQUE index không tạo được
    legacy_db(path, "INSERT INTO alerts VALUES ('a1b','r','e1','Low',0.1,'p','open','ready',1,1);")
    with pytest.raises(RuntimeError, match="nhiều alert"):
        init_db(path)
    raw = sqlite3.connect(path)
    columns = {row[1] for row in raw.execute("PRAGMA table_info(brief_jobs)")}
    assert "status" not in columns  # rollback cả ALTER: lần sau migrate lại từ đầu
    raw.execute("DELETE FROM alerts WHERE alert_id = 'a1b'")
    raw.commit()
    raw.close()
    init_db(path)
    assert job_states(path) == {"j1": "done", "j2": "queued", "j3": "failed"}


def test_job_with_result_is_always_repaired_to_done(db, sample_event):
    alert = ingest(db, sample_event)
    job = job_row(db, alert.alert_id)
    with db_transaction(db) as conn:  # trạng thái hỏng: có kết quả nhưng job còn queued
        conn.execute(
            "INSERT INTO brief_results (job_id, alert_id, run_id, event_id, status, schema_version, summary, "
            "checklist_json, source_references_json, created_at_ms) VALUES (?,?,?,?,'success','1.0.0','s','[]','[]',1)",
            (job["job_id"], alert.alert_id, alert.run_id, alert.event_id),
        )
    init_db(db)
    assert job_row(db, alert.alert_id)["status"] == "done"
    assert BriefQueue(db, generate=ok_result).drain() == 0


def test_mock_worker_hang_keeps_committed_alert_readable(db, sample_event, override_settings, monkeypatch):
    """#14: worker mock (mặc định, chạy trong request) treo: alert đã commit, request khác đọc được."""
    override_settings(brief_worker="mock")
    release = threading.Event()
    from app.backend.services.brief_dispatcher import BriefDispatcher

    original = BriefDispatcher.execute_mock_worker

    def hang(self, job):
        assert release.wait(10)
        return original(self, job)

    monkeypatch.setattr(BriefDispatcher, "execute_mock_worker", hang)
    results = []
    worker = threading.Thread(target=lambda: results.append(ingest(db, sample_event)))
    worker.start()
    deadline = time.time() + 5
    seen = None
    while time.time() < deadline and seen is None:
        seen = SOCRepository(db).get_alert_by_event(sample_event["run_id"], sample_event["event_id"])
        time.sleep(0.02)
    assert seen is not None and seen.brief_status.value == "pending"
    release.set()
    worker.join(10)
    assert results[0].alert_id == seen.alert_id
    assert alert_row(db, seen.alert_id).brief_status.value == "ready"


# ------------------------------------------------------------------ actions + audit
def audit_actions(path, alert_id):
    with db_transaction(path) as conn:
        return conn.execute("SELECT COUNT(*) FROM audit_logs WHERE entity_id = ? AND event_type = 'ANALYST_ACTION'",
                            (alert_id,)).fetchone()[0]


def ledger(path, alert_id):
    with db_transaction(path) as conn:
        return conn.execute("SELECT COUNT(*) FROM analyst_actions WHERE alert_id = ?", (alert_id,)).fetchone()[0]


def test_transitions_and_terminal_close(db, sample_event):
    alert = ingest(db, sample_event)
    service = ActionService(SOCRepository(db))
    service.execute_action(alert.alert_id, ActionType.ACKNOWLEDGE, "alice")
    service.execute_action(alert.alert_id, ActionType.ESCALATE, "alice", "lateral movement")
    service.execute_action(alert.alert_id, ActionType.CLOSE, "bob", "contained")
    for action in ActionType:
        with pytest.raises(InvalidTransition):
            service.execute_action(alert.alert_id, action, "alice")
    assert alert_row(db, alert.alert_id).case_status == CaseStatus.CLOSED
    assert audit_actions(db, alert.alert_id) == ledger(db, alert.alert_id) == 3


def test_double_click_and_concurrent_actions_record_once(db, sample_event):
    alert = ingest(db, sample_event)
    barrier = threading.Barrier(6)
    outcomes = []

    def click():
        service = ActionService(SOCRepository(db))
        barrier.wait()
        try:
            service.execute_action(alert.alert_id, ActionType.ACKNOWLEDGE, "alice")
            outcomes.append("ok")
        except InvalidTransition:
            outcomes.append("conflict")

    threads = [threading.Thread(target=click) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert sorted(outcomes) == ["conflict"] * 5 + ["ok"]
    assert audit_actions(db, alert.alert_id) == ledger(db, alert.alert_id) == 1


def test_crash_between_state_and_audit_leaves_no_partial_decision(db, sample_event):
    alert = ingest(db, sample_event)
    with db_transaction(db) as conn:
        conn.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON audit_logs "
                     "WHEN NEW.event_type = 'ANALYST_ACTION' BEGIN SELECT RAISE(ABORT, 'crash'); END;")
    with pytest.raises(sqlite3.IntegrityError):
        ActionService(SOCRepository(db)).execute_action(alert.alert_id, ActionType.CLOSE, "alice", "x")
    assert alert_row(db, alert.alert_id).case_status == CaseStatus.OPEN
    assert ledger(db, alert.alert_id) == 0


def test_invalid_transition_is_409_over_http(client, sample_event):
    alert = client.post("/api/v1/events", json=sample_event).json()
    url = f"/api/v1/alerts/{alert['alert_id']}/actions"
    assert client.post(url, json={"action": "close", "reason": "done"}).status_code == 200
    second = client.post(url, json={"action": "acknowledge"})
    assert second.status_code == 409
    assert second.json()["detail"] == "INVALID_TRANSITION:closed->acknowledge"
