"""HTTP loopback riêng: B thật/retrieval thật/generator stub; không gọi Gemini."""
import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

import httpx


def run(output):
    root = Path(__file__).resolve().parents[2]
    output = Path(output).resolve()
    if not output.is_relative_to(root / "artifacts"):
        raise ValueError("Smoke outputs phải nằm trong artifacts local")
    output.mkdir(parents=True, exist_ok=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_urlsafe(32)
    ingest_key = secrets.token_urlsafe(32)
    environment = dict(os.environ, SOC_API_KEY=key, SOC_INGEST_API_KEY=ingest_key,
                       SOC_AUTH_MODE="keys", SOC_AUTH_TOKENS="",
                       D_RETRIEVAL_CONFIG="llm/runtime/public-pdfs-reviewed.v1.json",
                       PYTHONUTF8="1")
    for name in ("D_CORPUS_PATH", "D_RETRIEVAL_MIN_COVERAGE"):
        environment.pop(name, None)
    env_file = output / "empty.env"
    env_file.write_text("# Smoke configuration comes from child environment; no secrets here.\n")
    command = [sys.executable, "-X", "utf8", "-m", "prototype.server", "--port", str(port),
               "--database", str(output / "state.sqlite"), "--env-file", str(env_file),
               "--llm-mode", "stub", "--fail-brief-for", "evt-0042"]
    cases = [json.loads(line) for line in (root / "data/fixtures/unsw-v2-development/runtime/replay.jsonl").read_text().splitlines()]
    run_id = "issue29-source-" + secrets.token_hex(5)
    states, references = {}, []
    with (output / "server.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=root, env=environment, stdout=log, stderr=log)
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=10) as client:
                for _ in range(300):
                    if process.poll() is not None:
                        raise RuntimeError("Smoke server exited before readiness; inspect local server.log")
                    try:
                        response = client.get("/health")
                        if response.is_success:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(.1)
                else:
                    raise RuntimeError("Smoke server startup timeout")
                health = response.json()
                assert health["llm"] == "stub" and health["ml"] == "real"
                headers = {"X-API-Key": key}
                ingest_headers = {"X-API-Key": ingest_key}
                for position, expected in [(0, "not_flagged"), (12, "brief_ready"), (41, "brief_failed")]:
                    event = dict(cases[position], run_id=run_id)
                    first = client.post("/api/v1/events", json=event, headers=ingest_headers)
                    assert first.status_code == 201
                    for _ in range(300):
                        trace = client.get(f"/prototype/runs/{run_id}/events/{event['event_id']}").raise_for_status().json()
                        if trace["state"] not in {"processing", "brief_pending"}:
                            break
                        time.sleep(.05)
                    assert trace["state"] == expected, (event["event_id"], trace["state"])
                    states[event["event_id"]] = trace["state"]
                    retry = client.post("/api/v1/events", json=event, headers=ingest_headers)
                    assert retry.status_code == 200 and retry.json()["duplicate"]
                    assert retry.json().get("alert_id") == first.json().get("alert_id")
                    if expected == "not_flagged":
                        assert not trace.get("alert_id")
                        continue
                    alert_path = f"/api/v1/alerts/{trace['alert_id']}"
                    assert client.get(alert_path).status_code == 401
                    assert client.get(alert_path, headers=ingest_headers).status_code == 403
                    alert = client.get(alert_path, headers=headers).raise_for_status().json()
                    assert alert["score"] == trace["prediction"]["score"]
                    assert alert["priority"] == "Medium" and alert["brief_status"] == ("ready" if expected == "brief_ready" else "failed")
                    if expected == "brief_failed":
                        continue
                    brief = client.get(f"/api/v1/alerts/{trace['alert_id']}/brief", headers=headers).raise_for_status().json()
                    for source_id in brief["source_references"]:
                        query = dict(source_id=source_id, corpus_version=brief["corpus_version"], index_version=brief["index_version"])
                        assert client.get("/api/v1/source-references", params=query).status_code == 401
                        assert client.get("/api/v1/source-references", params=query, headers=ingest_headers).status_code == 403
                        source = client.get("/api/v1/source-references", params=query, headers=headers).raise_for_status().json()
                        assert source["source_id"] == source_id and source["text"] and source["source_sha256"]
                        assert source["attribution"] and "path" not in source and key not in json.dumps(source)
                        references.append({k: source[k] for k in ("source_id", "corpus_version", "index_version", "source_sha256", "page")})
                        assert client.get("/api/v1/source-references", params=dict(query, corpus_version="stale"), headers=headers).status_code == 409
                        assert client.get("/api/v1/source-references", params=dict(query, source_id="unknown#source"), headers=headers).status_code == 404
                assert references
                report = dict(run_id=run_id, states=states, references=references, mode="real-http-B-real-retrieval-real-generator-stub",
                              provider_calls=0, retry_same_alert=True, failure_kept_alert=True,
                              source_read_auth_401=True, source_version_mismatch_409=True, source_unknown_404=True,
                              source_ingest_forbidden_403=True, alert_read_auth_checked=True,
                              release_acceptance=False, limitations="Three prototype development events; selected reader/ingest checks, not full role matrix, durable queue, load, benchmark or live LLM.")
                (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                return report
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.output)
    print(json.dumps({k: result[k] for k in ("run_id", "states", "provider_calls")}))
