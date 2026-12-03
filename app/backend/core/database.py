"""Database connection and transaction context for SOC Copilot (Component C).

Designed following the OtelTrace db_context pattern:
- Transactional context manager (db_transaction) yielding an active database connection
- Automatic WAL mode, busy timeout, and foreign key enforcement for SQLite
- Clean row-mapping compatible with standard dictionary / tuple access
- Prepared for Supabase / PostgreSQL migration via standardized schema queries
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

from app.backend.core.config import settings

log = logging.getLogger("soc-copilot-db")

_thread_local = threading.local()
_global_memory_conn: Optional[sqlite3.Connection] = None
_conn_lock = threading.Lock()
_memory_transaction_lock = threading.RLock()


def get_sqlite_path(custom_url: Optional[str] = None) -> str:
    url = custom_url or settings.database_url
    if url.startswith("sqlite:///"):
        path = url.replace("sqlite:///", "")
        if path == ":memory:":
            return ":memory:"
        p = Path(path).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return str(p)
    return ":memory:"


def create_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    target = db_path or get_sqlite_path()
    conn = sqlite3.connect(
        target,
        timeout=10.0,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    # Enforce SQLite performance & integrity standards
    if target != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def reset_memory_db() -> None:
    """Reset in-memory database between test cases."""
    global _global_memory_conn
    with _conn_lock:
        if _global_memory_conn is not None:
            try:
                _global_memory_conn.close()
            except Exception:
                pass
            _global_memory_conn = None


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    global _global_memory_conn
    target = db_path or get_sqlite_path()
    
    # In-memory connections are shared across worker threads for test runs
    if target == ":memory:":
        with _conn_lock:
            if _global_memory_conn is None:
                _global_memory_conn = create_connection(":memory:")
            return _global_memory_conn

    conns = getattr(_thread_local, "connections", None)
    if conns is None:
        conns = {}
        _thread_local.connections = conns

    conn = conns.get(target)
    if conn is None:
        conn = create_connection(target)
        conns[target] = conn
    return conn


@contextmanager
def db_transaction(db_path: Optional[str] = None) -> Iterator[sqlite3.Connection]:
    """Execute an atomic transaction.

    The in-memory database uses one shared connection across threads, so its
    transaction lifetime must be serialized. Nested calls use savepoints to
    avoid committing an enclosing transaction prematurely.
    """
    target = db_path or get_sqlite_path()
    shared_memory = target == ":memory:"

    if shared_memory:
        _memory_transaction_lock.acquire()

    try:
        conn = get_connection(db_path)
        nested = conn.in_transaction

        if nested:
            conn.execute("SAVEPOINT db_transaction_nested")

        try:
            yield conn
        except Exception:
            if nested:
                try:
                    conn.execute("ROLLBACK TO SAVEPOINT db_transaction_nested")
                    conn.execute("RELEASE SAVEPOINT db_transaction_nested")
                except sqlite3.Error:
                    conn.rollback()
            else:
                conn.rollback()
            raise
        else:
            if nested:
                conn.execute("RELEASE SAVEPOINT db_transaction_nested")
            else:
                conn.commit()
    finally:
        if shared_memory:
            _memory_transaction_lock.release()


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize database tables and indexes."""
    from app.backend.repositories.schema import BRIEF_JOB_QUEUE_COLUMNS, DDL_STATEMENTS

    with db_transaction(db_path) as conn:
        # Một transaction cho cả ALTER/UPDATE/CREATE (DDL của SQLite có transaction): lỗi giữa
        # chừng rollback toàn bộ, lần khởi động sau migrate lại từ đầu.
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(brief_jobs)")}
        if existing and "status" not in existing:
            for name, definition in BRIEF_JOB_QUEUE_COLUMNS:
                if name not in existing:
                    conn.execute(f"ALTER TABLE brief_jobs ADD COLUMN {name} {definition}")
            # Job cũ không có kết quả: alert còn pending -> giữ queued (xử lý lại, có giới hạn
            # attempts); còn lại -> failed.
            conn.execute(
                "UPDATE brief_jobs SET status = 'failed', attempts = 1, last_error = 'LEGACY_UNFINISHED' "
                "WHERE job_id NOT IN (SELECT job_id FROM brief_results) AND alert_id NOT IN "
                "(SELECT alert_id FROM alerts WHERE brief_status = 'pending')"
            )
        if "alerts" in {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}:
            duplicates = conn.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM alerts GROUP BY run_id, event_id HAVING COUNT(*) > 1)"
            ).fetchone()[0]
            if duplicates:
                # Không tự xóa alert/case của analyst: dừng để người vận hành xử lý.
                raise RuntimeError(
                    f"{duplicates} cặp (run_id, event_id) có nhiều alert; cần xử lý trước khi bật UNIQUE index"
                )
        for ddl in DDL_STATEMENTS:
            conn.execute(ddl)
        # Luôn sửa: job đã có BriefResult không bao giờ được xử lý lại.
        conn.execute(
            "UPDATE brief_jobs SET status = 'done', lease_until_ms = NULL, attempts = MAX(attempts, 1) "
            "WHERE status != 'done' AND job_id IN (SELECT job_id FROM brief_results)"
        )
    log.info("SOC Copilot database initialized successfully.")
