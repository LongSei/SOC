"""Chạy replay qua HTTP tới snapshot C riêng, không chạm server/DB của người dùng."""
import argparse
from collections import Counter
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

from simulator.events import canonical_bytes, load_replay
from simulator.http_replay import simulate


def smoke(repo, replay, output, source_ref="origin/main"):
    output = Path(output)
    if output.exists():
        raise FileExistsError("Choose a new smoke output directory")
    revision = subprocess.check_output(["git", "rev-parse", source_ref], cwd=repo, text=True).strip()
    # Backend hiện import llm/ml/contracts và đọc Event schema của A trong data/fixtures;
    # chỉ lấy các đường dẫn có ở revision đó.
    present = set(subprocess.check_output(["git", "ls-tree", "-r", "-d", "--name-only", revision],
                                          cwd=repo, text=True).split())
    parts = [d for d in ("app", "llm", "ml", "contracts", "shared", "data/fixtures") if d in present]
    archive = subprocess.check_output(["git", "archive", revision, *parts], cwd=repo)
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="soc-c-http-smoke-") as tmp:
        source = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(archive)) as contents:
            contents.extractall(source, filter="data")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0)); port = listener.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        key = secrets.token_urlsafe(24)
        env = dict(os.environ, DATABASE_URL="sqlite:///" + str(source / "smoke.sqlite"),
                   SOC_API_KEY=key, SOC_INGEST_API_KEY=key, SOC_AUTO_DISPATCH_BRIEF="true")
        with (source / "server.log").open("w") as log:
            process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.backend.main:app",
                                        "--host", "127.0.0.1", "--port", str(port)],
                                       cwd=source, env=env, stdout=log, stderr=log)
            try:
                ready = False
                for _ in range(100):
                    if process.poll() is not None: break
                    try:
                        with urllib.request.urlopen(base + "/health", timeout=0.2) as response:
                            ready = response.status == 200
                        if ready: break
                    except (urllib.error.URLError, TimeoutError, OSError): time.sleep(0.1)
                if not ready: raise RuntimeError("Isolated C server did not become healthy")
                run_id = "a-replay-v2-http-smoke"
                first = simulate(replay, base + "/api/v1/events", output / "first", rate=25,
                                 seed=42, shuffle=True, run_id=run_id, api_key=key)
                second = simulate(replay, base + "/api/v1/events", output / "duplicate", rate=100,
                                  seed=42, shuffle=True, run_id=run_id, api_key=key)
                assert first["failed"] == second["failed"] == 0
                expected = {e["event_id"]: e["alert_id"] for e in first["events"]}
                assert expected == {e["event_id"]: e["alert_id"] for e in second["events"]}
                events, _, _ = load_replay(replay)
                event = deepcopy(events[0]); event["run_id"] = run_id
                def post_status(value):
                    request = urllib.request.Request(base + "/api/v1/events", data=canonical_bytes(value),
                                                     headers={"Content-Type": "application/json", "X-API-Key": key})
                    try:
                        with urllib.request.urlopen(request, timeout=5) as response: return response.status
                    except urllib.error.HTTPError as error:
                        code = error.code; error.close(); return code
                event["features"]["dur"] += 1
                conflict = post_status(event)
                event["features"]["label"] = 1
                label_reject = post_status(event)
                assert conflict == 409 and label_reject == 422
                def get_json(path):
                    # Backend nay yêu cầu key cả cho lệnh đọc.
                    request = urllib.request.Request(base + path, headers={"X-API-Key": key})
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return json.load(response)
                alerts = get_json("/api/v1/alerts?limit=500")
                assert len(alerts) == len(events)
                expected_keys = {(run_id, e["event_id"]) for e in events}
                stored_keys = Counter((a["run_id"], a["event_id"]) for a in alerts)
                missing = sorted(expected_keys - stored_keys.keys())
                unexpected = sorted(stored_keys.keys() - expected_keys)
                duplicates = sorted(k for k, count in stored_keys.items() if count > 1)
                assert not missing and not unexpected and not duplicates
                assert expected == {a["event_id"]: a["alert_id"] for a in alerts}
                source_features = {e["event_id"]: e["features"] for e in events}
                brief_count = 0
                for alert in alerts:
                    assert alert["flow_features"] == source_features[alert["event_id"]]
                    brief = get_json("/api/v1/alerts/" + alert["alert_id"] + "/brief")
                    assert all(brief[k] == alert[k] for k in ["run_id", "event_id", "alert_id"])
                    assert brief["status"] == "success" and alert["brief_status"] == "ready"
                    brief_count += 1
                result = {"status": "pass", "c_commit": revision, "source_ref": source_ref,
                          "isolated_server": True, "user_server_modified": False,
                          "sent_logical_events": len(events), "first_http_accepted": first["http_accepted"],
                          "first_alert_returned": first["alert_returned"],
                          "duplicate_http_accepted": second["http_accepted"],
                          "same_alert_ids_on_repeat": True, "stored_alert_count_after_repeat": len(alerts),
                          "missing_event_ids": missing, "unexpected_event_ids": unexpected,
                          "duplicate_event_ids": duplicates,
                          "all_feature_values_match_replay": True,
                          "brief_ready_with_matching_ids": brief_count,
                          "conflicting_payload_status": conflict, "label_injection_status": label_reject,
                          "limits": ["C ML/brief are mock; no detection or LLM quality evaluated",
                                     "C policy, 43-feature validation and synchronous brief gaps are not fixed by this transport smoke",
                                     "Developer replay has fixed virtual timestamps; actual HTTP times logged separately"]}
            finally:
                process.terminate()
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=5)
    (output / "integration_report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    p.add_argument("--replay", type=Path, required=True)
    p.add_argument("--output-root", type=Path, required=True)
    p.add_argument("--source-ref", default="origin/main")
    a = p.parse_args()
    print(json.dumps(smoke(a.repo, a.replay, a.output_root, a.source_ref), indent=2))
