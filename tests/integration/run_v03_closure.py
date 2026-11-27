"""Real HTTP regression on isolated C snapshots; never calls a configured LLM."""
import argparse
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from evaluation.prototype_probe import probe
from evaluation.terminal import reconcile
from simulator.events import canonical_bytes, load_replay


def request(base, path, key=None, payload=None):
    headers = {"Accept": "application/json"}
    if key:
        headers["X-API-Key"] = key
    if payload is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=payload, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5) as response:
            data = response.read(1024 * 1024)
            try:
                body = json.loads(data)
            except ValueError:
                body = None
            return response.status, body
    except urllib.error.HTTPError as exc:
        code = exc.code; exc.close(); return code, None


def start(source, database, mode, workers, log, credentials):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0)); port = listener.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = {k: v for k, v in os.environ.items() if k not in {
        "GEMINI_API_KEY", "GEMINI_KEY", "GOOGLE_API_KEY", "D_CORPUS_PATH", "D_RETRIEVAL_MIN_COVERAGE"}}
    env.update(DATABASE_URL="sqlite:///" + str(database), SOC_AUTH_MODE="keys", SOC_API_KEY=credentials["admin"],
               SOC_INGEST_API_KEY=credentials["admin"], SOC_WORKER_API_KEY=credentials["worker"],
               SOC_AUTH_TOKENS=f"reader:r:{credentials['reader']},ingest:i:{credentials['ingest']}",
               SOC_ML_ADAPTER="bundle", SOC_POLICY_MODE="binary-review", SOC_BRIEF_WORKER=mode,
               SOC_AUTO_DISPATCH_BRIEF="true", SOC_BRIEF_ASYNC="true", SOC_BRIEF_WORKERS=str(workers),
               SOC_BRIEF_MAX_ATTEMPTS="2", SOC_BRIEF_RETRY_BACKOFF_S="0.05", SOC_BRIEF_QUEUE_MAX="1000",
               D_RETRIEVAL_CONFIG=str(source / "llm/runtime/legacy-development.v1.json"), PYTHONPATH=str(source),
               SOC_EVENT_SCHEMA_PATH=str(source / "data/fixtures/unsw-v2-development/runtime/event.schema.json"))
    command = [sys.executable, "-m", "uvicorn", "app.backend.main:app", "--host", "127.0.0.1", "--port", str(port)]
    if workers == 0:
        # Explicit fault injection in this isolated process only: prevent worker startup.
        # Production start() clamps zero to one; do not weaken that safety behavior.
        code = ("from app.backend.services.brief_queue import BriefQueue; "
                "BriefQueue.start=lambda self, workers: None; "
                f"import uvicorn; uvicorn.run('app.backend.main:app',host='127.0.0.1',port={port})")
        command = [sys.executable, "-c", code]
    process = subprocess.Popen(command, cwd=source, env=env, stdout=log, stderr=log)
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError("Isolated C startup failed; inspect server log")
        try:
            if request(base, "/health")[0] == 200:
                if workers > 0 and request(base, "/ready")[0] != 200:
                    time.sleep(.1)
                    continue
                return process, base
        except OSError:
            time.sleep(.1)
    process.terminate(); process.wait(timeout=10)
    raise RuntimeError("Startup readiness wait exceeded")


def stop(process, crash=False):
    if process.poll() is None:
        process.kill() if crash else process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait()


def restart_case(source, output, credentials):
    events, _, _ = load_replay(ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl")
    run_id, clock = "restart-" + secrets.token_hex(6), "observer-" + secrets.token_hex(6)
    begin = time.monotonic(); elapsed = lambda: (time.monotonic() - begin) * 1000
    expected, observations = [], []
    database = source / "restart.sqlite"
    with (output / "restart-server.log").open("w") as log:
        process, base = start(source, database, "stub", 0, log, credentials)
        try:
            assert request(base, "/ready")[0] == 503  # intentional zero-worker fault
            for event in events:
                event["run_id"] = run_id
                expected.append(dict(run_id=run_id, event_id=event["event_id"], sent_at_ms=elapsed(),
                                     deadline_ms=60000, cohort="fault", expected_terminal_states=["not_flagged", "brief_ready"]))
                assert request(base, "/api/v1/events", credentials["admin"], canonical_bytes(event))[0] in (200, 201)
            pending = 0
            for event in events:
                code, row = request(base, f"/api/v1/runs/{run_id}/events/{event['event_id']}", credentials["admin"])
                assert code == 200
                pending += row["state"] == "brief_pending"
                observations.append({k: row[k] for k in ("run_id", "event_id", "state", "alert_id", "job_id")} |
                                    dict(clock_id=clock, observed_at_ms=elapsed(), alert_visible=bool(row["alert_id"]) and request(base, "/api/v1/alerts/" + row["alert_id"], credentials["admin"])[0] == 200))
            assert pending == 5
            stop(process, crash=True)
            process, base = start(source, database, "stub", 1, log, credentials)
            for event in events:  # exact retry after process crash
                assert request(base, "/api/v1/events", credentials["admin"], canonical_bytes(event))[0] in (200, 201)
            latest = {}
            for _ in range(100):
                latest = {}
                for event in events:
                    code, row = request(base, f"/api/v1/runs/{run_id}/events/{event['event_id']}", credentials["admin"])
                    assert code == 200
                    visible = row["alert_id"] is not None and request(base, "/api/v1/alerts/" + row["alert_id"], credentials["admin"])[0] == 200
                    observations.append({k: row[k] for k in ("run_id", "event_id", "state", "alert_id", "job_id")} |
                                        dict(clock_id=clock, observed_at_ms=elapsed(), alert_visible=visible))
                    latest[row["event_id"]] = row
                if all(r["state"] in ("not_flagged", "brief_ready") for r in latest.values()):
                    break
                time.sleep(.05)
            manifest = dict(protocol_version="soc-terminal-dev-v1", clock_id=clock,
                            clock_kind="monotonic_elapsed_ms", cutoff_ms=elapsed(), events=expected)
            report = reconcile(manifest, observations)
            assert report["status"] == "complete", report["violations"]
            alerts = [r for r in latest.values() if r["alert_id"]]
            assert len(alerts) == len({r["alert_id"] for r in alerts}) == 5
            assert {r["job_attempts"] for r in alerts} == {1}
            code, rows = request(base, "/api/v1/alerts?limit=100", credentials["admin"])
            assert code == 200 and len(rows) == 5
            assert request(base, "/api/v1/alerts")[0] == 401
            assert request(base, "/api/v1/alerts", credentials["ingest"])[0] == 403
            bad = dict(events[0]); bad["features"] = dict(bad["features"], label=1)
            assert request(base, "/api/v1/events", credentials["admin"], canonical_bytes(bad))[0] == 422
            conflict = dict(events[0]); conflict["replay_timestamp"] = "2026-01-01T00:00:00Z"
            assert request(base, "/api/v1/events", credentials["admin"], canonical_bytes(conflict))[0] == 409
            assert request(base, "/")[0] == 200
            report["restart_evidence"] = dict(pending_before_crash=pending, alerts_after_restart=5,
                fault_injection="worker startup disabled only in first isolated process; then SIGKILL",
                logical_N=50, http_submissions=100, job_attempts=[1] * 5, dashboard_http_status=200,
                missing_auth_http=401, wrong_role_http=403, label_injection_http=422, conflict_http=409)
            (output / "restart-report.json").write_text(json.dumps(report, indent=2) + "\n")
            return report
        finally:
            stop(process)


def run(output, source_ref):
    output = Path(output).resolve(); output.mkdir(parents=True, exist_ok=False)
    sha = subprocess.check_output(["git", "rev-parse", source_ref + "^{commit}"], cwd=ROOT, text=True).strip()
    raw = subprocess.check_output(["git", "archive", sha], cwd=ROOT)
    credentials = {role: secrets.token_urlsafe(24) for role in ("admin", "reader", "ingest", "worker")}
    with tempfile.TemporaryDirectory(prefix="soc-v03-isolated-") as directory:
        source = Path(directory)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            archive.extractall(source, filter="data")
        dist = ROOT / "app/ui/dist"
        if not (dist / "index.html").is_file():
            raise RuntimeError("Build app/ui before running HTTP regression")
        shutil.copytree(dist, source / "app/ui/dist")
        summaries = []
        for mode in ("stub", "disabled", "gemini"):
            with (output / (mode + "-server.log")).open("w") as log:
                process, base = start(source, source / (mode + ".sqlite"), mode, 1, log, credentials)
                try:
                    report = probe(base, ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl",
                                   output / mode, server_commit=sha, repeat_first=True,
                                   api_key=credentials["admin"], backend="app", request_timeout=5.0)
                    assert report["status"] == "complete", report["violations"]
                    assert request(base, "/")[0] == 200
                    summaries.append(dict(mode=mode, N=report["submitted_logical_events"],
                                          status=report["status"], states=report["terminal_states"]))
                    print(json.dumps(summaries[-1]), flush=True)
                finally:
                    stop(process)
        restart = restart_case(source, output, credentials)
        result = dict(server_commit=sha, mode="isolated_development", provider_calls=0,
                      release_acceptance=False, runs=summaries, restart=restart["restart_evidence"],
                      limitation="Legacy development retrieval and missing-key failure do not replace source-corpus/live-LLM acceptance.")
        (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--source-ref", default="HEAD")
    args = parser.parse_args()
    run(args.output, args.source_ref)
