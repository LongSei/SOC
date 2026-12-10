"""soc_brief_results_total{status,error_code}: thấy lỗi LLM khi BriefResult failure vẫn đóng job ``done``.

Phát hiện ở PR #133, xác nhận bằng test xfail ``test_llm_failures_visible_in_job_level_metrics`` (PR #149):
40/40 brief lỗi 503 nhưng ``brief_queue.terminal_errors`` rỗng. Metric mới đếm từ bảng brief_results,
không đổi trạng thái job, schema DB hay contract BriefResult.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.backend.api.metrics import (BRIEF_RESULT_ERROR_CODES, brief_result_samples, durable_metrics,
                                     render_prometheus)
from app.backend.application import create_app
from app.backend.core.database import db_transaction, init_db
from app.backend.models.contracts import BriefResultInput, EventInput, PredictionResult
from app.backend.repositories.db import SOCRepository
from app.backend.services.brief_queue import BriefQueue
from app.backend.services.ingest_service import IngestService

N_ALERTS = 40
SAMPLE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(.*)\})? (\S+)$')
LABEL = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"(,|$)')


def parse(text: str) -> dict:
    """Parser tối thiểu (giống test_prometheus_metrics.py): mỗi dòng sample là ``name{labels} value``."""
    samples = {}
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        match = SAMPLE.match(line)
        assert match, line
        name, raw_labels, number = match.groups()
        labels = {m.group(1): m.group(2) for m in LABEL.finditer(raw_labels or "")}
        key = (name, frozenset(labels.items()))
        assert key not in samples, f"sample trùng: {line}"
        samples[key] = float(number)
    return samples


def value(samples, name, **labels):
    return samples[(name, frozenset(labels.items()))]


def samples_dict(samples):
    return {(labels["status"], labels["error_code"]): count for labels, count in samples}


def snapshot_with(by_status_error):
    return {
        "durable": {"events_total": 0, "predictions_by_status": {}, "ml_errors_by_code": {}, "alerts_total": 0,
                    "alerts_by_priority": {}, "alerts_by_brief_status": {}, "alerts_by_case_status": {},
                    "analyst_actions_by_type": {}, "audit_by_event_type": {},
                    "brief_results_by_status_error": by_status_error,
                    "brief_queue": {"jobs_by_status": {}, "depth": 0, "oldest_active_age_s": None,
                                    "terminal_errors": {}, "jobs_retried": 0}},
        "process": {"since_ms": 1000, "counters": {}},
    }


INFO = {"ml_adapter": "mock", "model_version": "m", "threshold": "0.5", "policy_version": "p"}


# ------------------------------------------------------------------ unit
def test_samples_success_and_failure_by_error_code():
    got = samples_dict(brief_result_samples({
        "success": {"none": 7},
        "failure": {"ERR_LLM_HTTP_503": 40, "ERR_LLM_TIMEOUT": 3, "ERR_LLM_HTTP_429": 2,
                    "ERR_RETRIEVAL_NO_EVIDENCE": 1},
    }))
    assert got[("success", "none")] == 7
    assert got[("failure", "ERR_LLM_HTTP_503")] == 40
    assert got[("failure", "ERR_LLM_TIMEOUT")] == 3
    assert got[("failure", "ERR_LLM_HTTP_429")] == 2
    assert got[("failure", "ERR_RETRIEVAL_NO_EVIDENCE")] == 1
    assert got[("failure", "other")] == 0
    assert sum(v for (s, _), v in got.items() if s == "failure") == 46  # không mất mẫu số


def test_unknown_codes_and_statuses_collapse_to_other():
    got = samples_dict(brief_result_samples({
        "failure": {"ERR_LLM_HTTP_418": 2, "ERR_SOMETHING_NEW": 3, 'x"y\nz': 1, "ERR_LLM_HTTP_503": 1},
        "weird": {"none": 4, "ERR_LLM_TIMEOUT": 1},
    }))
    assert got[("failure", "other")] == 6
    assert got[("failure", "ERR_LLM_HTTP_503")] == 1
    assert got[("other", "none")] == 4 and got[("other", "ERR_LLM_TIMEOUT")] == 1
    labels = {code for _, code in got}
    assert labels <= set(BRIEF_RESULT_ERROR_CODES) | {"none", "other"}
    assert not any(code.startswith("ERR_LLM_HTTP_418") or code == "ERR_SOMETHING_NEW" for code in labels)


def test_empty_store_emits_known_zero_series_with_bounded_cardinality():
    got = samples_dict(brief_result_samples({}))
    assert got[("success", "none")] == 0 and got[("failure", "other")] == 0
    assert all(got[("failure", code)] == 0 for code in BRIEF_RESULT_ERROR_CODES)
    assert set(got.values()) == {0}
    assert len(got) == len(BRIEF_RESULT_ERROR_CODES) + 2
    # Mã lạ không thêm series mới, chỉ dồn vào other.
    many = {"failure": {f"ERR_RANDOM_{i}": 1 for i in range(500)}}
    assert len(brief_result_samples(many)) == len(got)


def test_render_prometheus_exposes_counter():
    text = render_prometheus(snapshot_with({"success": {"none": 2}, "failure": {"ERR_LLM_HTTP_503": 5,
                                                                                 "ERR_NEW": 1}}), INFO)
    assert "# TYPE soc_brief_results_total counter" in text
    s = parse(text)
    assert value(s, "soc_brief_results_total", status="failure", error_code="ERR_LLM_HTTP_503") == 5
    assert value(s, "soc_brief_results_total", status="failure", error_code="other") == 1
    assert value(s, "soc_brief_results_total", status="success", error_code="none") == 2


def test_render_without_key_keeps_old_snapshots_working():
    snapshot = snapshot_with({})
    del snapshot["durable"]["brief_results_by_status_error"]
    s = parse(render_prometheus(snapshot, INFO))
    assert value(s, "soc_brief_results_total", status="failure", error_code="ERR_LLM_HTTP_503") == 0


# ------------------------------------------------------------------ tích hợp nhẹ: worker giả trả 503
class FlagAdapter:
    model_version = "flag-v1"
    preprocessing_version = "flag-v1"

    def score_event(self, event):
        return PredictionResult(run_id=event.run_id, event_id=event.event_id, status="success",
                                binary_prediction=1, score=0.91, model_version=self.model_version,
                                preprocessing_version=self.preprocessing_version)


def failure_503(job) -> BriefResultInput:
    """Worker giả: provider LLM trả 503, worker trả BriefResult failure (không ném exception)."""
    return BriefResultInput(job_id=job.job_id, run_id=job.run_id, event_id=job.event_id, alert_id=job.alert_id,
                            status="failure", error_code="ERR_LLM_HTTP_503",
                            summary="Chưa tạo được Incident Brief hợp lệ.", checklist=[], source_references=[],
                            model_version="fake-503")


@pytest.fixture
def file_db(tmp_path, monkeypatch, override_settings):
    path = str(tmp_path / "brief-metric.sqlite")
    init_db(path)
    monkeypatch.setattr("app.backend.services.ingest_service.build_ml_adapter", lambda: FlagAdapter())
    override_settings(database_url=f"sqlite:///{path}", brief_worker="stub", brief_async=True,
                      auto_dispatch_brief=True, brief_max_attempts=2, brief_retry_backoff_s=0)
    monkeypatch.setattr("app.backend.services.brief_queue.BriefQueue.notify", lambda self: None)
    return path


def test_fake_worker_503_for_40_alerts_counts_40_failed_and_keeps_alerts(file_db, sample_event):
    repo = SOCRepository(file_db)
    service = IngestService(repo)
    before = {}
    for i in range(N_ALERTS):
        alert, _, _ = service.process_event(EventInput(**{**sample_event, "event_id": f"evt-503-{i:03d}"}))
        before[alert.alert_id] = alert
    assert BriefQueue(file_db, generate=failure_503).drain() == N_ALERTS

    durable = durable_metrics(file_db)
    # Hiện trạng giữ nguyên (không đổi trạng thái job): job done, terminal_errors không thấy lỗi.
    assert durable["brief_queue"]["jobs_by_status"] == {"done": N_ALERTS}
    assert durable["brief_queue"]["terminal_errors"] == {}
    # Metric mới thấy đủ 40 lỗi.
    assert durable["brief_results_by_status_error"] == {"failure": {"ERR_LLM_HTTP_503": N_ALERTS}}
    assert durable["alerts_by_brief_status"] == {"failed": N_ALERTS}

    # Alert giữ nguyên: không mất, không đổi kết luận ML/case.
    for alert_id, old in before.items():
        now = repo.get_alert(alert_id)
        assert now is not None and now.brief_status.value == "failed"
        for field in ("priority", "score", "case_status", "policy_version", "created_at_ms", "event_id"):
            assert getattr(now, field) == getattr(old, field), (alert_id, field)
    with db_transaction(file_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == N_ALERTS
        assert conn.execute("SELECT COUNT(*) FROM brief_results").fetchone()[0] == N_ALERTS

    # Qua HTTP: JSON giữ mã gốc, Prometheus có counter mới.
    with TestClient(create_app()) as c:
        js = c.get("/api/v1/metrics").json()["durable"]
        text = c.get("/metrics").text
    assert js["brief_results_by_status_error"]["failure"]["ERR_LLM_HTTP_503"] == N_ALERTS
    s = parse(text)
    assert value(s, "soc_brief_results_total", status="failure", error_code="ERR_LLM_HTTP_503") == N_ALERTS
    assert value(s, "soc_brief_results_total", status="success", error_code="none") == 0
    failures = sum(v for (name, labels), v in s.items()
                   if name == "soc_brief_results_total" and dict(labels)["status"] == "failure")
    assert failures == N_ALERTS
    assert not any(name == "soc_brief_jobs_terminal_by_error" for name, _ in s)  # vẫn rỗng như trước


def test_mixed_results_success_known_and_unknown_codes(file_db, sample_event):
    service = IngestService(SOCRepository(file_db))
    codes = ["ERR_LLM_HTTP_503", "ERR_LLM_TIMEOUT", "ERR_LLM_HTTP_429", "ERR_FROM_FUTURE_WORKER", None, None]
    for i in range(len(codes)):
        service.process_event(EventInput(**{**sample_event, "event_id": f"evt-mix-{i}"}))
    plan = iter(codes)

    def mixed(job):
        code = next(plan)
        return BriefResultInput(job_id=job.job_id, run_id=job.run_id, event_id=job.event_id, alert_id=job.alert_id,
                                status="failure" if code else "success", error_code=code,
                                summary="x", model_version="fake")

    assert BriefQueue(file_db, generate=mixed).drain() == len(codes)
    snapshot = {"durable": durable_metrics(file_db), "process": {"since_ms": 0, "counters": {}}}
    s = parse(render_prometheus(snapshot, INFO))
    assert value(s, "soc_brief_results_total", status="success", error_code="none") == 2
    for code in ("ERR_LLM_HTTP_503", "ERR_LLM_TIMEOUT", "ERR_LLM_HTTP_429"):
        assert value(s, "soc_brief_results_total", status="failure", error_code=code) == 1
    assert value(s, "soc_brief_results_total", status="failure", error_code="other") == 1
    assert snapshot["durable"]["brief_results_by_status_error"]["failure"]["ERR_FROM_FUTURE_WORKER"] == 1
