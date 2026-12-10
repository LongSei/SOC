"""DDL schema definitions for SOC Copilot SQLite storage.

Standardized SQL syntax compatible with SQLite 3.35+ and Supabase / PostgreSQL.
"""

DDL_STATEMENTS = [
    # 1. Events Table (Single writer: C)
    """
    CREATE TABLE IF NOT EXISTS events (
        run_id TEXT NOT NULL,
        event_id TEXT NOT NULL,
        schema_version TEXT NOT NULL,
        replay_timestamp TEXT,
        features_json TEXT NOT NULL,
        created_at_ms INTEGER NOT NULL,
        PRIMARY KEY (run_id, event_id)
    );
    """,
    # Danh sách event theo run (issue #120): entry của index SQLite xếp theo (run_id, rowid),
    # nên trang "run_id = ? AND rowid > ? ORDER BY rowid" không phải quét/sắp lại cả run.
    """
    CREATE INDEX IF NOT EXISTS idx_events_run_order ON events (run_id);
    """,

    # 2. Predictions Table
    """
    CREATE TABLE IF NOT EXISTS predictions (
        run_id TEXT NOT NULL,
        event_id TEXT NOT NULL,
        status TEXT NOT NULL,
        binary_prediction INTEGER,
        score REAL,
        score_type TEXT,
        model_version TEXT NOT NULL,
        preprocessing_version TEXT,
        feature_schema_version TEXT,
        error_code TEXT,
        created_at_ms INTEGER NOT NULL,
        PRIMARY KEY (run_id, event_id)
    );
    """,

    # 3. Alerts Table
    """
    CREATE TABLE IF NOT EXISTS alerts (
        alert_id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        event_id TEXT NOT NULL,
        priority TEXT NOT NULL,
        score REAL,
        policy_version TEXT NOT NULL,
        case_status TEXT NOT NULL DEFAULT 'open',
        brief_status TEXT NOT NULL DEFAULT 'not_requested',
        created_at_ms INTEGER NOT NULL,
        updated_at_ms INTEGER NOT NULL,
        FOREIGN KEY (run_id, event_id) REFERENCES events (run_id, event_id)
    );
    """,

    # Indexes on alerts for rapid querying and invariant sorting
    """
    CREATE INDEX IF NOT EXISTS idx_alerts_run_event ON alerts (run_id, event_id);
    """,
    # Một alert cho mỗi Event: retry/khôi phục đồng thời không tạo alert thứ hai.
    """
    CREATE UNIQUE INDEX IF NOT EXISTS ux_alerts_run_event ON alerts (run_id, event_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_alerts_priority_score ON alerts (priority, score DESC, event_id ASC);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_alerts_case_status ON alerts (case_status);
    """,

    # 4. Brief Jobs Table
    """
    CREATE TABLE IF NOT EXISTS brief_jobs (
        job_id TEXT PRIMARY KEY,
        alert_id TEXT NOT NULL,
        run_id TEXT NOT NULL,
        event_id TEXT NOT NULL,
        allowed_evidence_json TEXT NOT NULL,
        prediction_json TEXT NOT NULL,
        priority TEXT NOT NULL,
        created_at_ms INTEGER NOT NULL,
        -- Hàng đợi bền (issue #32): queued -> leased -> done | failed | expired.
        status TEXT NOT NULL DEFAULT 'queued',
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 2,
        lease_until_ms INTEGER,
        available_at_ms INTEGER NOT NULL DEFAULT 0,
        deadline_ms INTEGER,
        last_error TEXT,
        updated_at_ms INTEGER,
        FOREIGN KEY (alert_id) REFERENCES alerts (alert_id)
    );
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_brief_jobs_queue ON brief_jobs (status, available_at_ms, created_at_ms);
    """,

    # 5. Brief Results Table
    """
    CREATE TABLE IF NOT EXISTS brief_results (
        job_id TEXT PRIMARY KEY,
        alert_id TEXT NOT NULL,
        run_id TEXT NOT NULL,
        event_id TEXT NOT NULL,
        status TEXT NOT NULL,
        schema_version TEXT NOT NULL,
        summary TEXT NOT NULL,
        checklist_json TEXT NOT NULL,
        uncertainty TEXT,
        source_references_json TEXT NOT NULL,
        error_code TEXT,
        model_version TEXT,
        prompt_version TEXT,
        corpus_version TEXT,
        index_version TEXT,
        created_at_ms INTEGER NOT NULL,
        FOREIGN KEY (job_id) REFERENCES brief_jobs (job_id),
        FOREIGN KEY (alert_id) REFERENCES alerts (alert_id)
    );
    """,

    # 6. Analyst Actions Table (Human Oversight)
    """
    CREATE TABLE IF NOT EXISTS analyst_actions (
        action_id TEXT PRIMARY KEY,
        alert_id TEXT NOT NULL,
        action_type TEXT NOT NULL,
        reason TEXT,
        user_id TEXT NOT NULL,
        created_at_ms INTEGER NOT NULL,
        FOREIGN KEY (alert_id) REFERENCES alerts (alert_id)
    );
    """,

    # 7. Audit Logs Table (Full Traceability - FR-08)
    """
    CREATE TABLE IF NOT EXISTS audit_logs (
        log_id TEXT PRIMARY KEY,
        event_type TEXT NOT NULL,
        entity_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        details_json TEXT NOT NULL,
        created_at_ms INTEGER NOT NULL
    );
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_logs (entity_id);
    """
]

# Cột thêm cho database tạo trước hàng đợi bền (issue #32): (tên, định nghĩa).
BRIEF_JOB_QUEUE_COLUMNS = [
    ("status", "TEXT NOT NULL DEFAULT 'queued'"),
    ("attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("max_attempts", "INTEGER NOT NULL DEFAULT 2"),
    ("lease_until_ms", "INTEGER"),
    ("available_at_ms", "INTEGER NOT NULL DEFAULT 0"),
    ("deadline_ms", "INTEGER"),
    ("last_error", "TEXT"),
    ("updated_at_ms", "INTEGER"),
]
