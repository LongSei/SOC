import copy
import json

import pytest

from evaluation.terminal import reconcile, main


def manifest(cutoff=100):
    return {"protocol_version": "soc-terminal-dev-v1", "clock_id": "observer-1",
            "clock_kind": "monotonic_elapsed_ms", "cutoff_ms": cutoff,
            "events": [{"run_id": "r", "event_id": "1", "sent_at_ms": 0,
                        "deadline_ms": 100, "cohort": "nominal", "expected_terminal_states": ["brief_ready"]}]}


def observation(state, at, **kw):
    result = {"run_id": "r", "event_id": "1", "clock_id": "observer-1", "observed_at_ms": at,
              "state": state, "alert_visible": state.startswith("brief"),
              "alert_id": "a" if state.startswith("brief") else None,
              "job_id": "j" if state.startswith("brief") else None}
    result.update(kw)
    return result


def test_visible_alert_before_brief_and_separate_latency_denominators():
    m = manifest()
    m["events"].append(dict(m["events"][0], event_id="2", expected_terminal_states=["not_flagged"]))
    rows = [observation("accepted", 5), observation("brief_pending", 20), observation("brief_ready", 70),
            observation("not_flagged", 10, event_id="2")]
    r = reconcile(m, rows)
    assert r["status"] == "complete"
    assert r["outcomes"]["terminal"] == 2
    assert r["latency"]["alert_visible"]["p95_ms"] == 20
    assert r["latency"]["brief_terminal"]["p95_ms"] == 70
    assert r["latency"]["alert_visible"]["not_applicable_N"] == 1
    assert r["latency"]["brief_terminal"]["missing_N"] == 0
    assert r["release_acceptance"] is False


@pytest.mark.parametrize("state", ["rejected", "unscored", "not_flagged", "brief_ready", "brief_failed", "brief_fallback", "internal_error", "interrupted", "callback_failed"])
def test_every_terminal_state_preserves_event_count_and_expected_outcome(state):
    m = manifest(); m["events"][0]["expected_terminal_states"] = [state]
    extra = {"alert_id": "a", "job_id": "j", "alert_visible": True} if state == "callback_failed" else {}
    r = reconcile(m, [observation(state, 30, **extra)])
    assert r["status"] == "complete"
    assert r["outcomes"]["terminal"] == r["submitted_logical_events"] == 1
    assert r["records"][0]["outcome"] == state


def test_unscored_with_alert_not_assumed_normal_or_not_applicable():
    m = manifest(); m["events"][0]["expected_terminal_states"] = ["unscored"]
    r = reconcile(m, [observation("unscored", 20, alert_id="a", alert_visible=True)])
    assert r["latency"]["alert_visible"]["measured_N"] == 1
    assert r["latency"]["brief_terminal"]["not_applicable_N"] == 1


def test_pending_deadline_and_late_callback_never_backfill_cutoff():
    rows = [observation("brief_pending", 20)]
    assert reconcile(manifest(90), rows)["outcomes"]["pending"] == 1
    m = manifest(); m["events"][0]["expected_terminal_states"] = ["timeout"]
    r = reconcile(m, rows)
    future = reconcile(m, rows + [observation("brief_ready", 101)])
    assert r["outcomes"]["timeout"] == 1
    assert future["records"] == r["records"]
    assert future["latency"] == r["latency"]
    assert future["observation_counts"]["late_observations"] == 1
    assert future["terminal_completion_rate"] == 0


def test_terminal_before_cutoff_but_after_deadline_is_still_timeout():
    m = manifest(150); m["events"][0]["expected_terminal_states"] = ["timeout"]
    r = reconcile(m, [observation("brief_pending", 20), observation("brief_ready", 120)])
    assert r["outcomes"]["timeout"] == 1
    assert r["records"][0]["terminal_observed_after_deadline"] is True
    assert r["latency"]["brief_terminal"]["measured_N"] == 0


def test_missing_event_and_unexpected_ids_are_never_silently_dropped():
    m = manifest(50)
    r = reconcile(m, [observation("not_flagged", 10, run_id="other"), {}])
    assert r["outcomes"]["missing"] == 1
    assert r["observation_counts"]["unexpected_observations"] == 1
    assert r["observation_counts"]["invalid_observations"] == 1
    assert r["count_equation_holds"] is True
    assert r["accounted_without_missing_or_invalid"] is False
    assert reconcile(manifest(), [])["outcomes"]["timeout"] == 1
    assert reconcile(manifest(), [])["status"] == "violations"


def test_identical_callbacks_repeated_polls_and_retries_do_not_add_events():
    row = observation("brief_ready", 20)
    r = reconcile(manifest(), [row, copy.deepcopy(row), dict(row, observed_at_ms=30)])
    assert r["outcomes"]["terminal"] == 1
    assert r["observation_counts"]["duplicate_observations"] == 1
    assert r["latency"]["brief_terminal"]["measured_N"] == 1
    assert r["latency"]["brief_terminal"]["p95_ms"] == 20


@pytest.mark.parametrize("change,code", [({"state": "brief_failed"}, "terminal_state_changed"),
                                       ({"job_id": "wrong"}, "changed_job_id"),
                                       ({"alert_id": "wrong"}, "changed_alert_id")])
def test_conflicting_or_stale_callbacks_are_visible(change, code):
    a = observation("brief_ready", 20); b = dict(a, observed_at_ms=30, **change)
    r = reconcile(manifest(), [a, b])
    assert r["outcomes"]["invalid"] == 1
    assert code in {x["code"] for x in r["violations"]}
    assert r["latency"]["brief_terminal"]["measured_N"] == 0


def test_job_cannot_bind_to_two_events_or_wrong_expected_job():
    m = manifest(); m["events"].append(dict(m["events"][0], event_id="2"))
    r = reconcile(m, [observation("brief_ready", 20), observation("brief_ready", 30, event_id="2", alert_id="b")])
    assert r["outcomes"]["invalid"] == 2
    m = manifest(); m["events"][0]["job_id"] = "expected"
    assert reconcile(m, [observation("brief_ready", 20)])["outcomes"]["invalid"] == 1


@pytest.mark.parametrize("change", [{"clock_id": "another-host"}, {"observed_at_ms": -1},
                                     {"observed_at_ms": float("nan")}, {"observed_at_ms": True},
                                     {"observed_at_ms": 10 ** 400}, {"state": []},
                                     {"job_id": None}, {"alert_visible": "true"}])
def test_invalid_clock_or_schema_does_not_create_good_latency(change):
    row = observation("brief_ready", 20); row.update(change)
    r = reconcile(manifest(), [row])
    assert r["status"] == "violations"
    assert r["outcomes"]["invalid"] == 1
    assert r["latency"]["brief_terminal"]["measured_N"] == 0


def test_llm_failure_requires_alert_still_readable():
    m = manifest(); m["events"][0].update(cohort="fault", expected_terminal_states=["brief_failed"])
    r = reconcile(m, [observation("brief_pending", 10), observation("brief_failed", 30, alert_visible=False)])
    assert r["status"] == "violations"
    assert "terminal_alert_not_readable" in {v["code"] for v in r["violations"]}
    assert r["cohorts"]["fault"] == {"brief_failed": 1}


def test_component_durations_require_producer_monotonic_clock():
    row = observation("brief_ready", 20, stage_durations={
        "queue_wait": {"duration_ms": 2, "clock_kind": "monotonic", "clock_id": "C-boot-1"},
        "provider_api": {"duration_ms": -5, "clock_kind": "wall", "clock_id": "D"}})
    r = reconcile(manifest(), [row])
    assert r["latency"]["producer_stages"]["queue_wait"]["p95_ms"] == 2
    assert r["latency"]["producer_stages"]["retrieval"]["measured_N"] == 0
    assert "invalid_stage_duration_provider_api" in {v["code"] for v in r["violations"]}


def test_cli_never_overwrites_locked_report_and_pins_inputs(tmp_path):
    m, o, report = (tmp_path / name for name in ("manifest.json", "observations.json", "report.json"))
    m.write_text(json.dumps(manifest())); o.write_text(json.dumps([observation("brief_ready", 20)]))
    args = ["--manifest", str(m), "--observations", str(o), "--output", str(report)]
    assert main(args) == 0
    original = report.read_bytes()
    assert len(json.loads(original)["input_hashes"]["manifest"]["sha256"]) == 64
    with pytest.raises(FileExistsError): main(args)
    assert report.read_bytes() == original


def test_invalid_expected_manifest_is_rejected():
    for field, value in [("clock_kind", "unix_time_ms"), ("cutoff_ms", -1), ("clock_id", None)]:
        m = manifest(); m[field] = value
        with pytest.raises(ValueError): reconcile(m, [])
    m = manifest(); m["events"].append(dict(m["events"][0]))
    with pytest.raises(ValueError, match="Duplicate"): reconcile(m, [])


def test_empty_nonobject_stage_durations_are_not_silently_accepted():
    r = reconcile(manifest(), [observation("brief_ready", 20, stage_durations=[])])
    assert "invalid_stage_durations" in {v["code"] for v in r["violations"]}


def test_same_time_conflict_and_pending_regression_after_terminal():
    for rows in ([observation("brief_ready", 20), observation("brief_failed", 20)],
                 [observation("brief_ready", 20), observation("brief_pending", 30)]):
        assert reconcile(manifest(), rows)["outcomes"]["invalid"] == 1


def test_probe_rejects_external_and_credential_urls(tmp_path):
    from evaluation.prototype_probe import probe
    for url in ("https://example.org", "http://user:pass@localhost", "http://localhost?key=x"):
        with pytest.raises(ValueError, match="loopback"):
            probe(url, tmp_path / "missing", tmp_path / "out", server_commit="a" * 40)


def test_probe_refuses_live_provider_before_posting(monkeypatch, tmp_path):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    from evaluation import prototype_probe
    posts = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self):
            body = b'{"llm":"gemini"}'
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def do_POST(self): posts.append(True); self.send_error(500)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    monkeypatch.setattr(prototype_probe, "load_replay", lambda _: ([], {}, {}))
    try:
        with pytest.raises(ValueError, match="stub/disabled"):
            prototype_probe.probe(f"http://127.0.0.1:{server.server_port}", tmp_path / "unused", tmp_path / "out", server_commit="a" * 40)
        assert posts == []
        assert not (tmp_path / "out").exists()
    finally:
        server.shutdown(); server.server_close(); thread.join()


def test_disabled_brief_has_alert_latency_but_no_brief_job_latency():
    from evaluation.terminal import reconcile
    manifest = {"protocol_version": "soc-terminal-dev-v1", "clock_kind": "monotonic_elapsed_ms",
                "clock_id": "observer", "cutoff_ms": 100,
                "events": [{"run_id": "r", "event_id": "e", "sent_at_ms": 0, "deadline_ms": 100,
                            "cohort": "fault", "expected_terminal_states": ["brief_not_requested"]}]}
    observation = {"run_id": "r", "event_id": "e", "clock_id": "observer", "observed_at_ms": 10,
                   "state": "brief_not_requested", "alert_id": "a", "job_id": None, "alert_visible": True}
    report = reconcile(manifest, [observation])
    assert report["status"] == "complete" and report["latency"]["alert_visible"]["measured_N"] == 1
    assert report["latency"]["brief_terminal"]["not_applicable_N"] == 1
    observation["alert_visible"] = False
    assert reconcile(manifest, [observation])["status"] == "violations"
