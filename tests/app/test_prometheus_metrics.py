"""GET /metrics (Prometheus text 0.0.4): quyền reader, số khớp /api/v1/metrics, định dạng parse được.

DB file tạm trong tmp_path (giống test_ops_ready_metrics_backup.py); không đụng DB thật.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.backend.api.ingest import get_ingest_service
from app.backend.api.metrics import PROMETHEUS_CONTENT_TYPE, render_prometheus
from app.backend.application import create_app
from app.backend.core import counters
from app.backend.core.config import settings
from app.backend.core.database import init_db
from app.backend.repositories.db import SOCRepository
from app.backend.services.ingest_service import IngestService

TOKENS = {"reader": "reader-token-0123456789", "ingest": "ingest-token-0123456789",
          "analyst": "analyst-token-0123456789", "worker": "worker-token-0123456789"}
SAMPLE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(.*)\})? (\S+)$')
LABEL = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"(,|$)')


def bearer(role):
    return {"Authorization": f"Bearer {TOKENS[role]}"}


@pytest.fixture
def file_app(tmp_path, override_settings):
    db = tmp_path / "prom.sqlite"
    override_settings(database_url=f"sqlite:///{db}", auth_mode="keys", api_key="", ingest_api_key="",
                      worker_api_key="",
                      auth_tokens=",".join(f"{r}:{r}-user:{t}" for r, t in TOKENS.items()))
    init_db(str(db))
    return db


def _unescape(value: str) -> str:
    return re.sub(r'\\(.)', lambda m: {"n": "\n"}.get(m.group(1), m.group(1)), value)


def parse(text: str) -> dict:
    """Parser tối thiểu: mọi dòng không phải comment phải là ``name{labels} value``."""
    assert text.endswith("\n")
    samples, typed = {}, set()
    for line in text.splitlines():
        if line.startswith("# TYPE "):
            _, _, name, kind = line.split(" ", 3)
            assert kind in ("counter", "gauge")
            typed.add(name)
            continue
        if line.startswith("# HELP "):
            continue
        match = SAMPLE.match(line)
        assert match, line
        name, raw_labels, value = match.groups()
        assert name in typed, f"{name} thiếu # TYPE"
        labels = {}
        if raw_labels:
            consumed = 0
            for label in LABEL.finditer(raw_labels):
                assert label.start() == consumed, line
                labels[label.group(1)] = _unescape(label.group(2))
                consumed = label.end()
            assert consumed == len(raw_labels), line
        key = (name, frozenset(labels.items()))
        assert key not in samples, f"sample trùng: {line}"
        samples[key] = float(value)
    return samples


def value(samples, name, **labels):
    return samples[(name, frozenset(labels.items()))]


def series(samples, name):
    return {dict(labels).popitem()[1] if labels else None: v for (n, labels), v in samples.items() if n == name}


def test_prometheus_requires_reader(file_app):
    with TestClient(create_app()) as c:
        r = c.get("/metrics")
        assert r.status_code == 401 and r.json()["detail"] == "AUTH_REQUIRED"
        for role in ("ingest", "worker"):
            r = c.get("/metrics", headers=bearer(role))
            assert r.status_code == 403 and r.json()["detail"] == "ROLE_REQUIRED:reader"
        assert c.get("/metrics", headers=bearer("reader")).status_code == 200
        assert c.get("/metrics", headers=bearer("analyst")).status_code == 200


def test_prometheus_matches_json_metrics(file_app, sample_event):
    counters.reset()
    with TestClient(create_app()) as c:
        for i in range(3):
            r = c.post("/api/v1/events", json={**sample_event, "event_id": f"evt-{i}"}, headers=bearer("ingest"))
            assert r.status_code == 201
        alert_id = r.json()["alert_id"]
        assert c.post(f"/api/v1/alerts/{alert_id}/actions", json={"action": "acknowledge"},
                      headers=bearer("analyst")).status_code == 200

        class Broken:
            model_version = "broken-fixture"

            def score_event(self, event):
                raise RuntimeError("model down")
        service = IngestService(SOCRepository()); service.ml_adapter = Broken()
        c.app.dependency_overrides[get_ingest_service] = lambda: service
        try:
            r = c.post("/api/v1/events", json={**sample_event, "event_id": "evt-unscored"}, headers=bearer("ingest"))
            assert r.status_code == 201 and r.json()["priority"] == "Unscored"
        finally:
            c.app.dependency_overrides.pop(get_ingest_service, None)
        bad = {**sample_event, "event_id": "evt-bad", "features": {**sample_event["features"], "label": 1}}
        assert c.post("/api/v1/events", json=bad, headers=bearer("ingest")).status_code == 422

        js = c.get("/api/v1/metrics", headers=bearer("reader")).json()
        status = c.get("/api/v1/status", headers=bearer("reader")).json()
        r = c.get("/metrics", headers=bearer("reader"))
    assert r.status_code == 200 and r.headers["content-type"] == PROMETHEUS_CONTENT_TYPE
    s = parse(r.text)
    durable, queue, process = js["durable"], js["durable"]["brief_queue"], js["process"]

    assert value(s, "soc_events_total") == durable["events_total"] == 4
    assert sum(series(s, "soc_alerts_total").values()) == durable["alerts_total"] == 4
    mapping = {
        "soc_predictions_total": durable["predictions_by_status"],
        "soc_prediction_errors_total": durable["ml_errors_by_code"],
        "soc_alerts_total": durable["alerts_by_priority"],
        "soc_alerts_by_brief_status": durable["alerts_by_brief_status"],
        "soc_alerts_by_case_status": durable["alerts_by_case_status"],
        "soc_analyst_actions_total": durable["analyst_actions_by_type"],
        "soc_audit_logs_total": durable["audit_by_event_type"],
        "soc_brief_jobs": queue["jobs_by_status"],
        "soc_brief_jobs_terminal_by_error": queue["terminal_errors"],
        "soc_ingest_results_total": {k[len("ingest_http_"):]: v for k, v in process["counters"].items()
                                     if k.startswith("ingest_http_")},
        "soc_process_counter_total": {k: v for k, v in process["counters"].items()
                                      if not k.startswith("ingest_http_")},
    }
    for name, expected in mapping.items():
        got = series(s, name)
        assert {k: got[k] for k in expected} == expected, name
        assert all(v == 0 for k, v in got.items() if k not in expected), name  # enum chưa có dòng = 0
    assert value(s, "soc_predictions_total", status="error") == 1
    assert value(s, "soc_alerts_total", priority="Unscored") == 1
    assert value(s, "soc_alerts_total", priority="Critical") == 3
    assert value(s, "soc_analyst_actions_total", action_type="acknowledge") == 1
    assert value(s, "soc_ingest_results_total", code="201") == 4
    assert value(s, "soc_brief_queue_depth") == queue["depth"]
    assert value(s, "soc_brief_jobs_retried") == queue["jobs_retried"]
    assert value(s, "soc_process_start_time_seconds") == process["since_ms"] / 1000
    assert queue["oldest_active_age_s"] is None
    assert not series(s, "soc_brief_queue_oldest_active_age_seconds")  # rỗng: không bịa giá trị

    info = [dict(labels) for (n, labels), v in s.items() if n == "soc_model_info" and v == 1]
    assert info == [{"ml_adapter": "mock", "model_version": status["model_version"],
                     "threshold": repr(float(settings.threshold_medium)),
                     "policy_version": status["policy_version"]}]
    for secret in (*TOKENS.values(), "reader-user", "ingest-user", "analyst-user", "ct_dst_src_ltm", "sbytes"):
        assert secret not in r.text


def test_render_escapes_labels_and_help():
    snapshot = {
        "durable": {"events_total": 0, "predictions_by_status": {}, "ml_errors_by_code": {'a"b\\c\nd': 2},
                    "alerts_total": 0, "alerts_by_priority": {}, "alerts_by_brief_status": {},
                    "alerts_by_case_status": {}, "analyst_actions_by_type": {}, "audit_by_event_type": {},
                    "brief_queue": {"jobs_by_status": {}, "depth": 0, "oldest_active_age_s": 1.5,
                                    "terminal_errors": {}, "jobs_retried": 0}},
        "process": {"since_ms": 1000, "counters": {}},
    }
    text = render_prometheus(snapshot, {"ml_adapter": "bundle", "model_version": "v\"1", "threshold": "0.5",
                                        "policy_version": "p"})
    assert 'soc_prediction_errors_total{error_code="a\\"b\\\\c\\nd"} 2' in text
    s = parse(text)
    assert value(s, "soc_prediction_errors_total", error_code='a"b\\c\nd') == 2
    assert value(s, "soc_brief_queue_oldest_active_age_seconds") == 1.5
    assert value(s, "soc_model_info", ml_adapter="bundle", model_version='v"1', threshold="0.5",
                 policy_version="p") == 1


def test_model_info_bundle_reads_metadata_without_loading(override_settings, tmp_path, monkeypatch):
    from app.backend.api.metrics import model_info
    from app.backend.services import ml_adapter

    monkeypatch.setattr(ml_adapter, "_bundle_adapter", None)
    (tmp_path / "metadata.json").write_text('{"model_version": "fixture-v2", "threshold": 0.85}', encoding="utf-8")
    override_settings(ml_adapter="bundle", ml_bundle_dir=str(tmp_path), ml_threshold_override="",
                      policy_mode="binary-review", policy_version="")
    assert model_info() == {"ml_adapter": "bundle", "policy_version": "binary-review-v1-dev",
                            "model_version": "fixture-v2", "threshold": "0.85"}
    override_settings(ml_threshold_override="0.5")
    assert model_info()["threshold"] == "0.5"  # cùng thứ tự ưu tiên với adapter B
    override_settings(ml_bundle_dir=str(tmp_path / "missing"), ml_threshold_override="")
    assert model_info()["model_version"] == "unavailable" and model_info()["threshold"] == "not_configured"
    assert ml_adapter._bundle_adapter is None  # scrape không nạp bundle
