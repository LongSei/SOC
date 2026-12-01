"""Chạy lại kiểm tra D/C offline và giữ exit/log riêng, không che lỗi known baseline."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to((ROOT / "artifacts").resolve()):
        parser.error("Logs chỉ lưu dưới artifacts/ local")
    output.mkdir(parents=True, exist_ok=False)
    # Không cần key hoặc env chạy live; socket guard cho pytest chỉ cho loopback.
    env = {k: v for k, v in os.environ.items() if not any(w in k.upper() for w in
           ("API_KEY", "GEMINI", "GOOGLE", "SOC_", "D_RETRIEVAL", "D_CORPUS", "PYTHONPATH"))}
    commands = [
        ("llm", ["-X", "utf8", "-m", "pytest", "tests/llm", "-q", "-p", "no:cacheprovider", "-p", "tests.llm.offline_network_guard"]),
        ("consumer", ["-X", "utf8", "-m", "pytest", "tests/app", "tests/prototype", "-q", "-p", "no:cacheprovider", "-p", "tests.llm.offline_network_guard", "--tb=short"]),
        ("metadata_unit", ["-X", "utf8", "scripts/test_validate_specs.py"]),
        ("metadata_validator", ["-X", "utf8", "scripts/validate_specs.py"]),
        ("inventory", ["-X", "utf8", "-m", "llm.handoff_bundle", "verify", "--manifest", "llm/handoff/v1.0.0/artifact-manifest.json"]),
        ("synthetic_replay", ["-X", "utf8", "-m", "llm.offline_replay", "--packet", "tests/llm/fixtures/offline-replay/packet.json", "--output", str(output / "synthetic-replay.json")]),
        ("user_template", ["-X", "utf8", "-m", "llm.evaluation_rules", "prepare-user-study", "--participants", "8", "--output-dir", str(output / "user-template")]),
    ]
    def git(*values):
        return subprocess.check_output(["git", *values], cwd=ROOT, text=True).strip()
    commit, dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    records = []
    for name, command in commands:
        result = subprocess.run([sys.executable, *command], cwd=ROOT, env=env, capture_output=True)
        raw = result.stdout + result.stderr
        (output / f"{name}.log").write_bytes(raw)
        records.append(dict(name=name, command=command, exit_code=result.returncode,
                            log_sha256=hashlib.sha256(raw).hexdigest()))
        print(f"{name}: exit={result.returncode}", flush=True)
    pins = []
    for name in ("prototype/requirements.lock.txt", "llm/requirements-corpus.txt"):
        for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or "==" not in line:
                continue
            package, expected = line.split("==")
            try:
                actual = importlib.metadata.version(package)
            except importlib.metadata.PackageNotFoundError:
                actual = None
            pins.append(dict(name=package, expected=expected, actual=actual, matches=expected == actual))
    source_paths = sorted(set([p.relative_to(ROOT).as_posix() for pattern in
                              ("llm/*.py", "tests/llm/*.py", "app/ui/brief/*.tsx") for p in ROOT.glob(pattern)]))
    hashes = {p: hashlib.sha256((ROOT / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for p in source_paths}
    report = dict(task_id="v1.0.0-D", source_commit=commit, dirty_before=dirty,
                  dirty_after=bool(git("status", "--porcelain")), python=sys.version,
                  provider_calls=0, acceptance=False, live_status="INCOMPLETE",
                  dependencies=pins, commands=records, source_hash_mode="lf-normalized-text-sha256", source_hashes=hashes)
    (output / "receipt.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 1 if any(r["exit_code"] for r in records) else 0


if __name__ == "__main__":
    raise SystemExit(main())
