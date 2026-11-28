"""HTTP-only development probe for an isolated loopback prototype (stub/disabled LLM)."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from evaluation.terminal import TERMINAL, reconcile
from simulator.events import canonical_bytes, file_sha256, load_replay, validate_event
from simulator.http_replay import NoRedirect


def probe(base_url, replay, output, *, server_commit, deadline_ms=15000, poll_ms=50,
          request_timeout=1.0, repeat_first=False, api_key=None, backend="prototype"):
    if backend not in {"prototype", "app"}:
        raise ValueError("Unknown backend")
    parsed = urllib.parse.urlsplit(base_url)
    if (parsed.scheme not in {"http", "https"} or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {"", "/"}):
        raise ValueError("Use an isolated loopback prototype URL")
    if not isinstance(server_commit, str) or len(server_commit) != 40 or any(c not in "0123456789abcdef" for c in server_commit):
        raise ValueError("Pin the server source commit")
    from evaluation.cohorts import finite
    if any(not finite(v) or v <= 0 for v in (deadline_ms, poll_ms, request_timeout)):
        raise ValueError("Positive deadline/poll/request timeout required")
    output = Path(output)
    if output.exists(): raise FileExistsError("Use a new output directory")
    events, _, schema = load_replay(replay)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    base_url = base_url.rstrip("/")

    def request(path, body=None):
        headers = {"Accept": "application/json"}
        if body is not None: headers["Content-Type"] = "application/json"
        if api_key: headers["X-API-Key"] = api_key
        req = urllib.request.Request(base_url + path, data=body, headers=headers)
        try:
            with opener.open(req, timeout=request_timeout) as reply:
                raw = reply.read(1048577)
                if len(raw) > 1048576: return reply.status, None
                return reply.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            status = error.code; error.close(); return status, None
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
            return None, None

    code, health = request("/api/v1/status" if backend == "app" else "/health")
    if backend == "app" and code == 200 and isinstance(health, dict):
        if health.get("ml_adapter") != "bundle":
            raise ValueError("App integration probe requires real B bundle mode")
        worker = health.get("brief_worker", {})
        mode = worker.get("mode")
        if mode == "gemini" and worker.get("config_error") == "ERR_LLM_CONFIG" and worker.get("llm_real") is False:
            mode = "unconfigured"
        health = {"ml": health.get("ml_adapter"), "llm": mode, "retrieval": worker.get("corpus_version"),
                  "unsafe_provider": bool(worker.get("llm_real"))}
    if code != 200 or not isinstance(health, dict) or health.get("llm") not in {"stub", "disabled", "unconfigured"} or health.get("unsafe_provider"):
        raise ValueError("Probe requires confirmed stub/disabled LLM mode; live provider is a separate acceptance run")
    output.mkdir(parents=True)
    clock = "observer-" + uuid.uuid4().hex
    run_id = "a-terminal-" + uuid.uuid4().hex[:16]
    begin = time.monotonic()
    elapsed = lambda: (time.monotonic() - begin) * 1000
    fault_ids = set(health.get("fault_event_ids") or [])
    expected, observations, attempts, errors = [], [], [], []
    for index, event in enumerate(events):
        event["run_id"] = run_id; validate_event(event, schema)
        fault = health["llm"] in {"disabled", "unconfigured"} or event["event_id"] in fault_ids
        alert_terminal = "brief_not_requested" if backend == "app" and health["llm"] == "disabled" else "brief_failed" if fault else "brief_ready"
        sent = elapsed()
        expected.append({"run_id": run_id, "event_id": event["event_id"], "sent_at_ms": sent,
                         "deadline_ms": sent + deadline_ms, "cohort": "fault" if fault else "nominal",
                         "expected_terminal_states": ["not_flagged", alert_terminal]})
        body = canonical_bytes(event)
        for attempt in range(2 if index == 0 and repeat_first else 1):
            code, _ = request("/api/v1/events", body)
            attempts.append({"run_id": run_id, "event_id": event["event_id"], "attempt": attempt + 1,
                             "http_status": code, "payload_sha256": hashlib.sha256(body).hexdigest()})
    pending = {event["event_id"] for event in events}
    while pending:
        for entry in expected:
            event_id = entry["event_id"]
            if event_id not in pending: continue
            if elapsed() >= entry["deadline_ms"]:
                pending.remove(event_id); continue
            path = ("/api/v1/runs/" if backend == "app" else "/prototype/runs/") + urllib.parse.quote(run_id, safe="") + "/events/" + urllib.parse.quote(event_id, safe="")
            code, trace = request(path)
            if code != 200 or not isinstance(trace, dict):
                errors.append({"event_id": event_id, "operation": "trace", "http_status": code})
                continue
            visible = False
            if isinstance(trace.get("alert_id"), str):
                ac, alert = request("/api/v1/alerts/" + urllib.parse.quote(trace["alert_id"], safe=""))
                visible = ac == 200 and isinstance(alert, dict) and all(alert.get(k) == trace.get(k) for k in ("run_id", "event_id", "alert_id"))
                if not visible: errors.append({"event_id": event_id, "operation": "read_alert", "http_status": ac})
            observations.append({"run_id": trace.get("run_id"), "event_id": trace.get("event_id"),
                                 "state": trace.get("state"), "alert_id": trace.get("alert_id"), "job_id": trace.get("job_id"),
                                 "alert_visible": visible, "clock_id": clock, "observed_at_ms": elapsed()})
            if isinstance(trace.get("state"), str) and trace["state"] in TERMINAL: pending.remove(event_id)
        if pending: time.sleep(poll_ms / 1000)
    manifest = {"protocol_version": "soc-terminal-dev-v1", "clock_id": clock,
                "clock_kind": "monotonic_elapsed_ms", "cutoff_ms": elapsed(), "events": expected,
                "backend": backend, "source_replay_sha256": file_sha256(replay), "server_source_commit": server_commit,
                "component_modes": {k: health.get(k) for k in ("ml", "llm", "retrieval")},
                "measurement": "Polling starts after submissions; observed upper bounds, includes serialization/transport/polling.",
                "request_timeout_seconds": request_timeout, "poll_interval_ms": poll_ms,
                "provider_calls": 0, "scope": "isolated development probe, not live LLM acceptance"}
    for name, value in (("manifest", manifest), ("observations", observations), ("attempts", attempts), ("transport_errors", errors)):
        (output / (name + ".json")).write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    report = reconcile(manifest, observations)
    report["input_hashes"] = {name: file_sha256(output / (name + ".json")) for name in ("manifest", "observations", "attempts", "transport_errors")}
    report["source_hashes"] = {name: file_sha256(Path(__file__).with_name(name)) for name in ("prototype_probe.py", "terminal.py", "cohorts.py", "evaluate.py")}
    report["transport_error_count"] = len(errors)
    report["http_attempts"] = len(attempts)
    report["submission_http_errors"] = sum(a["http_status"] is None or not 200 <= a["http_status"] < 300 for a in attempts)
    if report["submission_http_errors"]:
        report["violations"].append({"code": "submission_http_error"})
        report["status"] = "violations"
    (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base-url", required=True)
    p.add_argument("--backend", choices=["prototype", "app"], default="prototype")
    p.add_argument("--replay", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--server-commit", required=True)
    p.add_argument("--deadline-ms", type=float, default=15000)
    p.add_argument("--poll-ms", type=float, default=50)
    p.add_argument("--repeat-first", action="store_true")
    a = p.parse_args(argv)
    report = probe(a.base_url, a.replay, a.output, server_commit=a.server_commit,
                   deadline_ms=a.deadline_ms, poll_ms=a.poll_ms, repeat_first=a.repeat_first,
                   api_key=os.environ.get("SOC_INGEST_API_KEY"), backend=a.backend)
    print(json.dumps({"status": report["status"], "outcomes": report["outcomes"], "violations": report["violations"]}))
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
