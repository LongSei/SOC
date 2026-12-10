"""Họ metric soc_monitor_* đọc từ file trạng thái monitor theo lô (monitor-status.v1).

File thiếu/hỏng/sai schema: chỉ soc_monitor_status_available 0, /metrics và ingest vẫn chạy. File hợp lệ: số khớp
file. Fixture là hai file ví dụ của producer A (PR #162, xuất từ CI run 48497719261).
"""
from __future__ import annotations

import copy
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.api.metrics import render_prometheus
from app.backend.application import create_app
from app.backend.core.database import init_db
from app.backend.services import monitor_status as ms
from tests.app.test_prometheus_metrics import TOKENS, bearer, parse, value

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "monitor_status"
CONTROL = json.loads((FIXTURES / "monitor-status.control.json").read_text(encoding="utf-8"))
DEGRADED = json.loads((FIXTURES / "monitor-status.ttl_shift.json").read_text(encoding="utf-8"))
PRODUCER_SCHEMA = ROOT / "evaluation" / "schemas" / "monitor-status.v1.schema.json"
MONITOR_METRICS = ("soc_monitor_status_available", "soc_monitor_last_run_timestamp_seconds",
                   "soc_monitor_windows_total", "soc_monitor_channel_alarm", "soc_monitor_channel_statistic",
                   "soc_monitor_channel_threshold", "soc_monitor_degraded", "soc_monitor_model_matches_serving",
                   "soc_monitor_run_info")


@pytest.fixture(autouse=True)
def fresh_reader(monkeypatch):
    monkeypatch.setattr(ms, "_reader", ms.MonitorStatusReader())


@pytest.fixture
def status_app(tmp_path, override_settings):
    db = tmp_path / "monitor.sqlite"
    path = tmp_path / "status" / "monitor-status.json"
    path.parent.mkdir()
    override_settings(database_url=f"sqlite:///{db}", auth_mode="keys", api_key="", ingest_api_key="",
                      worker_api_key="", monitor_status_path=str(path),
                      auth_tokens=",".join(f"{r}:{r}-user:{t}" for r, t in TOKENS.items()))
    init_db(str(db))
    return path


def write_atomic(path: Path, doc) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    os.replace(tmp, path)


def scrape(client) -> dict:
    r = client.get("/metrics", headers=bearer("reader"))
    assert r.status_code == 200
    return parse(r.text)


def monitor_samples(samples) -> dict:
    return {key: v for key, v in samples.items() if key[0].startswith("soc_monitor_")}


def only_unavailable(samples) -> bool:
    return monitor_samples(samples) == {("soc_monitor_status_available", frozenset()): 0.0}


def test_not_configured_or_missing_file_exports_only_available_zero(status_app, override_settings):
    with TestClient(create_app()) as c:
        assert only_unavailable(scrape(c))          # đường dẫn cấu hình nhưng chưa có file
        override_settings(monitor_status_path="")
        assert only_unavailable(scrape(c))          # chưa cấu hình


@pytest.mark.parametrize("content", [
    "{not json",
    "",
    "[]",
    lambda d: {**d, "schema_version": "monitor-status.v2"},
    lambda d: {**d, "label": 1},
    lambda d: {**d, "degraded": True},
    lambda d: {**d, "run_finished_at": "2026-12-10 07:43:43"},
    lambda d: {**d, "model": {**d["model"], "model_version": "recall 99%"}},
])
def test_broken_or_invalid_file_does_not_break_metrics_or_ingest(status_app, sample_event, content):
    write_atomic(status_app, content(copy.deepcopy(CONTROL)) if callable(content) else content)
    with TestClient(create_app()) as c:
        assert only_unavailable(scrape(c))
        r = c.post("/api/v1/events", json={**sample_event, "event_id": "evt-monitor"}, headers=bearer("ingest"))
        assert r.status_code == 201
        assert c.get("/ready").status_code in (200, 503)  # /ready không phụ thuộc monitor


def test_oversized_file_rejected(status_app):
    doc = copy.deepcopy(CONTROL)
    doc["run_id"] = "x"
    write_atomic(status_app, json.dumps(doc) + " " * (ms.MAX_BYTES + 1))
    with TestClient(create_app()) as c:
        assert only_unavailable(scrape(c))


def test_valid_control_file(status_app):
    write_atomic(status_app, CONTROL)
    with TestClient(create_app()) as c:
        s = scrape(c)
    assert value(s, "soc_monitor_status_available") == 1
    expected_ts = datetime(2026, 12, 10, 7, 43, 43, tzinfo=timezone.utc).timestamp()
    assert value(s, "soc_monitor_last_run_timestamp_seconds") == expected_ts
    assert value(s, "soc_monitor_windows_total") == 5
    assert value(s, "soc_monitor_degraded") == 0
    for channel in ("drift", "capture_trace", "ttl_drift"):
        assert value(s, "soc_monitor_channel_alarm", channel=channel) == 0
    assert value(s, "soc_monitor_channel_statistic", channel="drift", stat="psi_max") == 1.670602
    assert value(s, "soc_monitor_channel_threshold", channel="drift", stat="psi_max") == 2.35
    assert value(s, "soc_monitor_channel_threshold", channel="capture_trace", stat="missing_rate_delta_max") == 0.15
    assert value(s, "soc_monitor_channel_threshold", channel="ttl_drift", stat="psi_sttl") == 0.5
    # flagged_in_support không đủ event flagged (value null): có ngưỡng, không có giá trị bịa
    assert ("soc_monitor_channel_statistic",
            frozenset({"channel": "ttl_drift", "stat": "flagged_in_support"}.items())) not in s
    assert value(s, "soc_monitor_channel_threshold", channel="ttl_drift", stat="flagged_in_support") == 0.75
    # hi_ttl_share tắt theo file ngưỡng: không có series
    assert not [k for k in s if dict(k[1]).get("stat") == "hi_ttl_share"]


def test_degraded_file_and_reload_on_change(status_app):
    write_atomic(status_app, CONTROL)
    with TestClient(create_app()) as c:
        assert value(scrape(c), "soc_monitor_degraded") == 0
        write_atomic(status_app, DEGRADED)
        s = scrape(c)
        assert value(s, "soc_monitor_degraded") == 1
        assert value(s, "soc_monitor_channel_alarm", channel="ttl_drift") == 1
        assert value(s, "soc_monitor_channel_alarm", channel="drift") == 1
        assert value(s, "soc_monitor_channel_statistic", channel="ttl_drift", stat="oos_triple") == 0.996
        os.remove(status_app)
        assert only_unavailable(scrape(c))  # file bị xóa: không giữ số cũ


def test_channel_unavailable_has_no_alarm_and_no_degraded():
    doc = copy.deepcopy(CONTROL)
    doc["channels"]["ttl_drift"] = {"available": False, "reason": "thiếu file ngưỡng ttl-drift.v1"}
    doc["degraded"] = None
    ms.validate(doc)
    s = parse(render_prometheus(_empty_snapshot(), _info(), doc))
    assert value(s, "soc_monitor_status_available") == 1
    assert value(s, "soc_monitor_channel_alarm", channel="drift") == 0
    assert ("soc_monitor_channel_alarm", frozenset({"channel": "ttl_drift"}.items())) not in s
    assert not [k for k in s if k[0] == "soc_monitor_degraded"]
    assert not [k for k in s if dict(k[1]).get("channel") == "ttl_drift"]


def test_cache_reads_file_once_until_it_changes(tmp_path, monkeypatch):
    path = tmp_path / "monitor-status.json"
    write_atomic(path, CONTROL)
    calls = []
    original = ms.MonitorStatusReader._load
    monkeypatch.setattr(ms.MonitorStatusReader, "_load",
                        staticmethod(lambda p, size: calls.append(p) or original(p, size)))
    reader = ms.MonitorStatusReader()
    assert reader.read(str(path))["run_id"] == "monitor-control"
    assert reader.read(str(path))["run_id"] == "monitor-control"
    assert len(calls) == 1
    write_atomic(path, DEGRADED)
    assert reader.read(str(path))["degraded"] is True
    assert len(calls) == 2


def test_unexpected_reader_error_is_swallowed(monkeypatch, tmp_path):
    def boom(path):
        raise RuntimeError("bất ngờ")
    monkeypatch.setattr(ms._reader, "read", boom)
    assert ms.current(str(tmp_path / "x.json")) is None


def test_no_label_or_score_in_monitor_metrics():
    s = render_prometheus(_empty_snapshot(), _info(), DEGRADED)
    monitor_lines = [line for line in s.splitlines() if "soc_monitor_" in line and not line.startswith("#")]
    assert monitor_lines
    for line in monitor_lines:
        assert not any(token in line.lower() for token in ("label", "attack", "score", "%"))
    names = {line.split("{")[0].split(" ")[0] for line in monitor_lines}
    assert names == set(MONITOR_METRICS)


@pytest.mark.skipif(not PRODUCER_SCHEMA.is_file(), reason="schema producer (PR #162) chưa có trong checkout")
def test_schema_copy_matches_producer():
    copy_doc = json.loads(ms.SCHEMA_PATH.read_text(encoding="utf-8"))
    copy_doc.pop("$comment")
    assert copy_doc == json.loads(PRODUCER_SCHEMA.read_text(encoding="utf-8"))


def test_fixtures_valid():
    ms.validate(CONTROL)
    ms.validate(DEGRADED)
    assert CONTROL["degraded"] is False and DEGRADED["degraded"] is True


def _empty_snapshot():
    return {
        "durable": {"events_total": 0, "predictions_by_status": {}, "ml_errors_by_code": {}, "alerts_total": 0,
                    "alerts_by_priority": {}, "alerts_by_brief_status": {}, "alerts_by_case_status": {},
                    "analyst_actions_by_type": {}, "audit_by_event_type": {},
                    "brief_queue": {"jobs_by_status": {}, "depth": 0, "oldest_active_age_s": None,
                                    "terminal_errors": {}, "jobs_retried": 0}},
        "process": {"since_ms": 1000, "counters": {}},
    }


def _info():
    return {"ml_adapter": "bundle", "model_version": "m", "threshold": "0.5", "policy_version": "p"}


# ---------------------------------------------------------------- model đang phục vụ (F: khớp model)
def _with_model(doc, version, sha=None):
    out = copy.deepcopy(doc)
    out["model"] = {**out["model"], "model_version": version, "bundle_manifest_sha256": sha}
    ms.validate(out)
    return out


SHA_A, SHA_B = "a" * 64, "b" * 64


@pytest.mark.parametrize("file_model, serving, expected", [
    (("m1", None), {"model_version": "m1", "bundle_manifest_sha256": SHA_A}, True),   # producer follow: sha null
    (("m1", SHA_A), {"model_version": "m1", "bundle_manifest_sha256": SHA_A}, True),
    (("m1", SHA_A), {"model_version": "m1", "bundle_manifest_sha256": SHA_B}, False),  # cùng tên, bundle khác
    (("m1", SHA_A), {"model_version": "m1", "bundle_manifest_sha256": None}, False),   # không biết sha đang chạy
    (("m2", None), {"model_version": "m1", "bundle_manifest_sha256": SHA_A}, False),
    ((None, None), {"model_version": "m1", "bundle_manifest_sha256": SHA_A}, False),   # file không ghi model
    (("m1", None), {"model_version": None, "bundle_manifest_sha256": None}, False),
])
def test_model_match_rules(file_model, serving, expected):
    assert ms.model_match(_with_model(DEGRADED, *file_model), serving) is expected


def test_model_match_none_without_file():
    assert ms.model_match(None, {"model_version": "m1"}) is None


def test_serving_model_hashes_bundle_manifest(tmp_path):
    (tmp_path / "manifest.json").write_bytes(b'{"x": 1}\n')
    import hashlib

    expected = hashlib.sha256(b'{"x": 1}\n').hexdigest()
    info = {"ml_adapter": "bundle", "model_version": "m1"}
    assert ms.serving_model(info, str(tmp_path)) == {"model_version": "m1", "bundle_manifest_sha256": expected}
    assert ms.serving_model(info, str(tmp_path / "missing"))["bundle_manifest_sha256"] is None
    assert ms.serving_model({"ml_adapter": "mock", "model_version": "m1"}) == {
        "model_version": "m1", "bundle_manifest_sha256": None}
    assert ms.serving_model({"ml_adapter": "bundle", "model_version": "unavailable"}, str(tmp_path))[
        "model_version"] is None


def test_degraded_other_model_exports_match_zero_and_run_info():
    doc = _with_model(DEGRADED, "old-model")
    s = parse(render_prometheus(_empty_snapshot(), _info(), doc,
                                {"model_version": "m", "bundle_manifest_sha256": None}))
    assert value(s, "soc_monitor_degraded") == 1          # vẫn xuất đúng như file
    assert value(s, "soc_monitor_model_matches_serving") == 0
    info = [dict(k[1]) for k in s if k[0] == "soc_monitor_run_info"]
    assert info == [{"run_id": "monitor-control-ttl-shift", "commit": DEGRADED["commit"],
                     "protocol": DEGRADED["monitor_protocol"]["id"], "model_version": "old-model",
                     "model_source": "default"}]


def test_degraded_same_model_exports_match_one():
    doc = _with_model(DEGRADED, "m")
    s = parse(render_prometheus(_empty_snapshot(), _info(), doc,
                                {"model_version": "m", "bundle_manifest_sha256": None}))
    assert value(s, "soc_monitor_degraded") == 1 and value(s, "soc_monitor_model_matches_serving") == 1


def test_scrape_compares_with_serving_bundle(status_app, override_settings, tmp_path):
    """/metrics so với model backend đang phục vụ (mock: SOC_MODEL_VERSION, không có sha bundle)."""
    override_settings(ml_adapter="mock", model_version="mock-v9")
    write_atomic(status_app, _with_model(DEGRADED, "mock-v9"))
    with TestClient(create_app()) as c:
        assert value(scrape(c), "soc_monitor_model_matches_serving") == 1
        write_atomic(status_app, _with_model(DEGRADED, "mock-v9", SHA_A))  # file đòi bundle, mock không có
        assert value(scrape(c), "soc_monitor_model_matches_serving") == 0
        write_atomic(status_app, _with_model(DEGRADED, "other"))
        s = scrape(c)
        assert value(s, "soc_monitor_model_matches_serving") == 0 and value(s, "soc_monitor_degraded") == 1
        os.remove(status_app)
        assert only_unavailable(scrape(c))  # không có file: không có match, chỉ available 0
