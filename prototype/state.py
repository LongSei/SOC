"""Trace/state phụ của harness C; cùng SQLite với repository C, không chứa key/nhãn."""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading

STAGES = [
    ('replay', 'A', 'HTTP Event'), ('ingest', 'C', 'Validate'),
    ('ml', 'B', 'ML inference'), ('policy', 'C', 'Policy'),
    ('store', 'C', 'Persist / job'), ('retrieval', 'D', 'Retrieval'),
    ('brief', 'D', 'Generate / validate brief'), ('callback', 'C', 'Callback / persist'),
]


def utc():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def without_labels(value):
    forbidden = {'label', 'attack_cat', 'ground_truth', 'target', 'record_id'}
    if isinstance(value, dict):
        return {k: without_labels(v) for k, v in value.items() if k.lower() not in forbidden}
    if isinstance(value, list):
        return [without_labels(v) for v in value]
    return value


class Journal:
    def __init__(self, path):
        self.path = str(Path(path).resolve())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.connection() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS prototype_traces (
                    run_id TEXT, event_id TEXT, payload_hash TEXT, body TEXT,
                    PRIMARY KEY(run_id,event_id));
                CREATE TABLE IF NOT EXISTS prototype_jobs (
                    job_id TEXT PRIMARY KEY, body TEXT, state TEXT, result_hash TEXT);
            ''')

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.execute('PRAGMA busy_timeout=15000')
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get(self, run_id, event_id):
        with self.lock, self.connection() as conn:
            row = conn.execute('SELECT body FROM prototype_traces WHERE run_id=? AND event_id=?', (run_id,event_id)).fetchone()
            return json.loads(row['body']) if row else None

    def mutate(self, key, change):
        with self.lock, self.connection() as conn:
            row = conn.execute('SELECT body FROM prototype_traces WHERE run_id=? AND event_id=?', key).fetchone()
            body = json.loads(row['body'])
            change(body)
            body['updated_at'] = utc()
            conn.execute('UPDATE prototype_traces SET body=? WHERE run_id=? AND event_id=?', (canonical(body),*key))
            return deepcopy(body)

    def begin(self, raw, key):
        hashed = digest(raw)
        with self.lock, self.connection() as conn:
            prior = conn.execute('SELECT payload_hash FROM prototype_traces WHERE run_id=? AND event_id=?', key).fetchone()
            if prior:
                return 'duplicate' if prior['payload_hash'] == hashed else 'conflict'
            body = dict(run_id=key[0], event_id=key[1], payload_sha256=hashed,
                        input=without_labels(raw), state='processing', outcome=None,
                        created_at=utc(), updated_at=utc(), receipt_count=1, stages=[
                            dict(id=k,owner=owner,title=title,status='not_started',mode=None,input=None,output=None)
                            for k,owner,title in STAGES])
            conn.execute('INSERT INTO prototype_traces VALUES (?,?,?,?)', (*key,hashed,canonical(body)))
        return 'created'

    def start(self, key, stage, input_value, mode='real'):
        def change(body):
            item = next(s for s in body['stages'] if s['id']==stage)
            item.update(status='running', mode=mode, input=without_labels(input_value), started_at=utc(), output=None)
        self.mutate(key, change)

    def finish(self, key, stage, output, status='success', error_code=None):
        def change(body):
            item=next(s for s in body['stages'] if s['id']==stage)
            end=utc()
            elapsed=(datetime.fromisoformat(end)-datetime.fromisoformat(item.get('started_at',end))).total_seconds()*1000
            item.update(status=status,output=without_labels(output),ended_at=end,duration_ms=round(elapsed,3),error_code=error_code)
        self.mutate(key,change)

    def skip(self, key, stages, reason):
        for stage in stages:
            self.start(key,stage,{},'skipped')
            self.finish(key,stage,{'reason':reason},'skipped')

    def list(self, run_id=None):
        with self.lock, self.connection() as conn:
            rows = conn.execute('SELECT body FROM prototype_traces'+(' WHERE run_id=?' if run_id else '')+' ORDER BY run_id,event_id', (run_id,) if run_id else ()).fetchall()
            return [json.loads(row['body']) for row in rows]

    def put_job(self, job):
        with self.lock, self.connection() as conn:
            conn.execute('INSERT INTO prototype_jobs VALUES (?,?,?,NULL)', (job.job_id,canonical(job.model_dump()),'pending'))

    def job(self, job_id):
        with self.lock, self.connection() as conn:
            row=conn.execute('SELECT * FROM prototype_jobs WHERE job_id=?',(job_id,)).fetchone()
            return dict(row) if row else None

    def set_job(self, job_id, state, result_hash=None):
        with self.lock, self.connection() as conn:
            conn.execute('UPDATE prototype_jobs SET state=?,result_hash=? WHERE job_id=?',(state,result_hash,job_id))

    def unfinished_jobs(self):
        with self.lock, self.connection() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM prototype_jobs WHERE state IN ('pending','processing')").fetchall()]
