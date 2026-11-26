"""Reproduce A's HTTP probes against isolated C snapshots; Python 3.12+.

Run from repo root: python tests/evaluation/run_prototype_probe.py --output-root artifacts/terminal-new
"""
import argparse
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
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from evaluation.prototype_probe import probe


def run(output_root, source_ref="origin/prototype/e2e"):
    output_root = Path(output_root).resolve()
    if output_root.exists(): raise FileExistsError("Use a new output root")
    sha = subprocess.check_output(["git", "rev-parse", source_ref + "^{commit}"], cwd=ROOT, text=True).strip()
    raw = subprocess.check_output(["git", "archive", sha, "app", "ml", "llm", "prototype", "simulator", "contracts", "data/fixtures/unsw-v2-development/runtime"], cwd=ROOT)
    output_root.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="soc-a-terminal-") as directory:
        source = Path(directory)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            archive.extractall(source, filter="data")
        for mode in ("stub", "disabled"):
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0)); port = listener.getsockname()[1]
            base = f"http://127.0.0.1:{port}"
            api_key = secrets.token_urlsafe(24)
            env = dict(os.environ, PYTHONPATH=str(source), SOC_INGEST_API_KEY=api_key)
            # Mode is explicit and no env-file/provider configuration is loaded.
            with (output_root / (mode + "-server.log")).open("w") as log:
                process = subprocess.Popen([sys.executable, "-m", "prototype.server", "--port", str(port),
                                            "--database", str(source / (mode + ".sqlite")), "--llm-mode", mode,
                                            "--env-file", str(source / "absent.env")],
                                           cwd=source, env=env, stdout=log, stderr=log)
                try:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    for _ in range(100):
                        if process.poll() is not None: raise RuntimeError("Isolated server exited during startup")
                        try:
                            with opener.open(base + "/health", timeout=.2) as response:
                                if response.status == 200: break
                        except OSError: time.sleep(.1)
                    else: raise RuntimeError("Isolated server readiness timeout")
                    result = probe(base, ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl",
                                   output_root / mode, server_commit=sha, repeat_first=True, api_key=api_key)
                    print(json.dumps({"mode": mode, "server_commit": sha, "status": result["status"],
                                      "states": result["terminal_states"], "N": result["submitted_logical_events"],
                                      "http_attempts": result["http_attempts"], "violations": result["violations"]}), flush=True)
                    if result["status"] != "complete": raise RuntimeError("Probe reported violations or unfinished events; inspect saved report")
                finally:
                    process.terminate()
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired: process.kill(); process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--source-ref", default="origin/prototype/e2e")
    args = parser.parse_args()
    run(args.output_root, args.source_ref)
