"""Công cụ cho cổng phát hành v1.0.0 (protocol: deployment/release-gate/protocol.v1.json).

Không gọi LLM thật, không cần secret. Dùng bởi tests/app/test_release_gate_*.py và workflow
release-gate; chạy tay được:

    python deployment/release_gate.py load --out artifacts/release-gate
    python deployment/release_gate.py score --replay <jsonl> --limit 200 --db <sqlite> --out <json>
    python deployment/release_gate.py summary --dir artifacts/release-gate

- ``resolve_fixture``: fixture validation 1.000 event; lấy từ checkout hoặc đúng byte từ commit pin
  (PR #115 chưa merge), luôn kiểm sha256.
- ``stage_seed42``: bundle seed 42 khớp manifest của bundle (checkout hoặc bản tạm LF -> CRLF).
- ``score``: một process mới (giống restart) chấm lát event qua POST /api/v1/events.
- ``run_load``: hai lượt replay qua uvicorn (baseline shadow, stress production x1,1).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = ROOT / "deployment/release-gate/protocol.v1.json"
FIXTURE_REL = "data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl"
FIXTURE_SHA256 = "8ad4287d4f0bdee9e01d441f311ed5a9b1c6dee6193cb7d11c9fb8e276cf4087"
FIXTURE_PIN = "1088df3755aced74c5be9e13d3a4bad5013a7ee7"
SEED42_REL = "ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42"
SHADOW_REL = "ml/bundle"
T_R = "0.617296224162088"
RETRIEVAL_PROFILE = "llm/runtime/legacy-development.v1.json"
ROLLBACK_VARS = ("SOC_ML_BUNDLE_DIR", "SOC_ML_THRESHOLD_OVERRIDE")


def protocol() -> Dict[str, Any]:
    return json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_commit() -> str:
    res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return res.stdout.strip() if res.returncode == 0 else "unknown"


def runner_info() -> Dict[str, Any]:
    return {"cpus": os.cpu_count(), "python": sys.version.split()[0], "platform": sys.platform,
            "ci": bool(os.environ.get("GITHUB_ACTIONS"))}


def pct(values: List[float], q: float) -> Optional[float]:
    """Nearest rank (evaluation/TERMINAL_PROTOCOL.md); không có mẫu -> None."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-int(round(q * 1000)) * len(ordered) // 1000))  # ceil(q * n)
    return ordered[min(len(ordered), rank) - 1]


# --------------------------------------------------------------------------- fixture
def resolve_fixture(cache_dir: Path) -> Tuple[Optional[Path], str]:
    """Trả (đường dẫn, nguồn). Hash sai luôn là lỗi; không tìm được -> (None, lý do)."""
    explicit = os.environ.get("SOC_RELEASE_GATE_REPLAY", "").strip()
    if explicit:
        path = Path(explicit)
        if sha256_bytes(path.read_bytes()) != FIXTURE_SHA256:
            raise ValueError("SOC_RELEASE_GATE_REPLAY khác sha256 đã khai báo")
        return path, "env"
    local = ROOT / FIXTURE_REL
    if local.is_file():
        if sha256_bytes(local.read_bytes()) != FIXTURE_SHA256:
            raise ValueError(FIXTURE_REL + " khác sha256 đã khai báo")
        return local, "checkout"
    res = subprocess.run(["git", "show", f"{FIXTURE_PIN}:{FIXTURE_REL}"], cwd=ROOT, capture_output=True)
    if res.returncode != 0:
        return None, "fixture chưa có trong checkout và không lấy được từ commit pin " + FIXTURE_PIN[:7]
    if sha256_bytes(res.stdout) != FIXTURE_SHA256:
        raise ValueError("fixture lấy từ commit pin khác sha256 đã khai báo")
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / "demo-val-replay.jsonl"
    path.write_bytes(res.stdout)
    return path, "git-pin-" + FIXTURE_PIN[:7]


def load_events(path: Path, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return events[:limit] if limit else events


# --------------------------------------------------------------------------- bundles
def _artifact_ok(data: bytes, spec: Dict[str, Any]) -> bool:
    return sha256_bytes(data) == spec.get("sha256") and len(data) == spec.get("size_bytes", len(data))


def stage_seed42(dest: Path) -> Tuple[Optional[Path], str]:
    """Bundle seed 42 đúng byte theo manifest.json của bundle.

    Checkout khớp -> dùng checkout. Không khớp -> copy vào ``dest`` và đổi LF -> CRLF chỉ cho
    file lệch; chỉ dùng khi sha256 và size_bytes khớp manifest. Không bao giờ sửa file trong repo.
    """
    src = ROOT / SEED42_REL
    manifest_path = src / "manifest.json"
    if not manifest_path.is_file():
        return None, "không có manifest.json của bundle seed 42"
    artifacts = json.loads(manifest_path.read_text(encoding="utf-8")).get("artifacts", {})
    if all((src / name).is_file() and _artifact_ok((src / name).read_bytes(), spec)
           for name, spec in artifacts.items()):
        return src, "checkout"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    for name, spec in artifacts.items():
        data = (dest / name).read_bytes()
        if _artifact_ok(data, spec):
            continue
        crlf = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if not _artifact_ok(crlf, spec):
            return None, name + " khác manifest kể cả sau khi đổi LF -> CRLF (cần #116/#132)"
        (dest / name).write_bytes(crlf)
    return dest, "reconstructed_crlf"


def config_env(name: str, seed42_dir: Optional[Path]) -> Tuple[Dict[str, str], Tuple[str, ...]]:
    """(biến đặt, biến bỏ) cho cấu hình ``shadow`` hoặc ``production`` của protocol."""
    common = {"SOC_ML_ADAPTER": "bundle", "SOC_POLICY_MODE": "binary-review"}
    if name == "shadow":
        return common, ROLLBACK_VARS
    if name == "production":
        if seed42_dir is None:
            raise ValueError("production cần bundle seed 42 đã stage")
        return {**common, "SOC_ML_BUNDLE_DIR": str(seed42_dir), "SOC_ML_THRESHOLD_OVERRIDE": T_R}, ()
    if name == "missing-bundle":
        return {**common, "SOC_ML_BUNDLE_DIR": str(ROOT / "artifacts/release-gate-missing-bundle")}, (
            "SOC_ML_THRESHOLD_OVERRIDE",)
    raise ValueError(name)


def child_env(overrides: Dict[str, str], unset: Tuple[str, ...]) -> Dict[str, str]:
    env = dict(os.environ)
    for name in (*unset, "SOC_EVENT_SCHEMA_PATH", "DATABASE_URL"):  # schema: profile mặc định config.py
        env.pop(name, None)
    env.update(overrides)
    env.update({"GEMINI_API_KEY": "", "GEMINI_KEY": "", "PYTHONDONTWRITEBYTECODE": "1",
                "D_RETRIEVAL_CONFIG": str(ROOT / RETRIEVAL_PROFILE)})
    return env


# --------------------------------------------------------------------------- score (child process)
def cmd_score(args: argparse.Namespace) -> int:
    """Process mới: chấm lát event qua POST /api/v1/events, ghi predictions + thông tin adapter."""
    os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(args.db).resolve())
    os.environ["SOC_BRIEF_WORKER"] = "disabled"
    os.environ["SOC_AUTH_MODE"] = "dev-open"
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    from fastapi.testclient import TestClient

    from app.backend.application import create_app
    from app.backend.core.config import settings
    from app.backend.services import ml_adapter

    events = load_events(Path(args.replay), args.limit)
    run_id = args.run_id
    codes: Dict[str, int] = {}
    with TestClient(create_app()) as client:
        for event in events:
            res = client.post("/api/v1/events", json=dict(event, run_id=run_id))
            codes[str(res.status_code)] = codes.get(str(res.status_code), 0) + 1
        status = client.get("/api/v1/status").json()
    inner = getattr(ml_adapter._bundle_adapter, "_adapter", None)
    adapter: Dict[str, Any]
    if inner is None:
        adapter = {"loaded": False}
    else:
        bundle_dir = Path(inner.bundle_dir).resolve()
        try:
            bundle_label = str(bundle_dir.relative_to(ROOT))
        except ValueError:
            bundle_label = "staged:" + bundle_dir.name  # bản tạm ngoài repo, không ghi đường dẫn máy
        adapter = {
            "loaded": True, "bundle": bundle_label, "model_version": inner.model_version,
            "threshold": inner.threshold, "threshold_source": inner.threshold_source,
            "event_feature_columns": list(inner.event_feature_columns),
            "model_feature_columns": list(inner.model_feature_columns),
        }
    conn = sqlite3.connect(str(Path(args.db).resolve()))
    try:
        rows = conn.execute(
            "SELECT event_id, status, score, binary_prediction, model_version, error_code FROM predictions "
            "WHERE run_id = ? ORDER BY event_id", (run_id,)).fetchall()
        alerts = dict(conn.execute("SELECT priority, COUNT(*) FROM alerts WHERE run_id = ? GROUP BY priority",
                                   (run_id,)).fetchall())
        not_flagged = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE event_type = 'EVENT_NOT_FLAGGED'"
                                   ).fetchone()[0]
    finally:
        conn.close()
    out = {
        "settings": {"ml_adapter": settings.ml_adapter, "policy_mode": settings.policy_mode,
                     "bundle_dir_is_default": settings.ml_bundle_dir == SHADOW_REL,
                     "threshold_override": settings.ml_threshold_override or None},
        "adapter": adapter,
        "status_model_version": status.get("model_version"),
        "http_codes": codes,
        "events": len(events),
        "alerts_by_priority": alerts,
        "not_flagged": not_flagged,
        "predictions": [dict(zip(("event_id", "status", "score", "binary_prediction", "model_version",
                                  "error_code"), row)) for row in rows],
    }
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


def score_in_fresh_process(replay: Path, limit: int, workdir: Path, name: str, overrides: Dict[str, str],
                           unset: Tuple[str, ...], timeout: float = 300) -> Dict[str, Any]:
    db = workdir / f"{name}.sqlite"
    out = workdir / f"{name}.json"
    res = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "score", "--replay", str(replay), "--limit", str(limit),
         "--db", str(db), "--out", str(out), "--run-id", "rg-rollback"],
        cwd=ROOT, env=child_env(overrides, unset), capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(f"score {name} exit {res.returncode}:\n{res.stderr[-4000:]}")
    return json.loads(out.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- load
class Server:
    """uvicorn trong process riêng với SQLite file mới (giống load test eval/load-test-10k)."""

    def __init__(self, workdir: Path, overrides: Dict[str, str], unset: Tuple[str, ...]):
        self.workdir = workdir
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.ingest = secrets.token_urlsafe(24)
        self.reader = secrets.token_urlsafe(24)
        self.db = workdir / "gate.sqlite"
        self.env = child_env({
            **overrides,
            "DATABASE_URL": "sqlite:///" + str(self.db),
            "SOC_AUTH_MODE": "keys",
            "SOC_AUTH_TOKENS": f"ingest:rg-ingest:{self.ingest},reader:rg-reader:{self.reader}",
            "SOC_BRIEF_WORKER": "stub", "SOC_BRIEF_ASYNC": "true",
        }, unset)

    def __enter__(self) -> "Server":
        self.log = (self.workdir / "server.log").open("w")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.backend.main:app", "--host", "127.0.0.1",
             "--port", str(self.port), "--log-level", "warning"],
            cwd=ROOT, env=self.env, stdout=self.log, stderr=self.log)
        deadline = time.time() + 180
        while time.time() < deadline:
            if self.proc.poll() is not None:
                self.log.flush()
                raise RuntimeError("server exited:\n" + (self.workdir / "server.log").read_text()[-4000:])
            try:
                with urllib.request.urlopen(self.base + "/ready", timeout=2) as res:
                    if res.status == 200:
                        return self
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.5)
        self.log.flush()
        raise RuntimeError("server not ready in 180 s:\n" + (self.workdir / "server.log").read_text()[-4000:])

    def __exit__(self, *exc: Any) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=15)
        self.log.close()

    def get(self, path: str) -> Any:
        req = urllib.request.Request(self.base + path, headers={"X-API-Key": self.reader})
        with urllib.request.urlopen(req, timeout=10) as res:
            return json.load(res)

    def query(self, sql: str, params: Tuple[Any, ...] = ()) -> List[Tuple[Any, ...]]:
        conn = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True, timeout=10)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def post(self, event: Dict[str, Any], timeout: float = 30) -> Tuple[Any, float, float, Optional[str]]:
        body = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + "/api/v1/events", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "X-API-Key": self.ingest})
        sent_epoch_ms = time.time() * 1000
        t0 = time.perf_counter()
        alert_id = None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                raw = res.read()
                code: Any = res.status
            if code == 201:
                alert_id = json.loads(raw).get("alert_id")
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            code = "error:" + type(exc).__name__
        return code, (time.perf_counter() - t0) * 1000, sent_epoch_ms, alert_id


def _send_paced(server: Server, events: List[Dict[str, Any]], rate: float, concurrency: int):
    results: List[Any] = [None] * len(events)
    lock = threading.Lock()
    order = iter(range(len(events)))
    start = time.perf_counter()

    def worker() -> None:
        while True:
            with lock:
                i = next(order, None)
            if i is None:
                return
            wait = start + i / rate - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            results[i] = server.post(events[i])

    with ThreadPoolExecutor(concurrency) as pool:
        for _ in range(concurrency):
            pool.submit(worker)
    return results, time.perf_counter() - start


def run_load_once(spec: Dict[str, Any], events: List[Dict[str, Any]], overrides: Dict[str, str],
                  unset: Tuple[str, ...], workdir: Path, drain_timeout: float = 120) -> Dict[str, Any]:
    workdir.mkdir(parents=True, exist_ok=True)
    run_id = "rg-load-" + spec["name"]
    measured = [dict(e, run_id=run_id) for e in events[: spec["events"]]]
    with Server(workdir, overrides, unset) as srv:
        for event in events[:50]:  # warmup, không tính
            srv.post(dict(event, run_id="rg-warmup"))
        results, send_s = _send_paced(srv, measured, spec["rate_events_per_s"], spec["concurrency"])
        t_sent = time.perf_counter()
        drained = False
        while time.perf_counter() - t_sent < drain_timeout:
            if srv.query("SELECT COUNT(*) FROM brief_jobs WHERE status IN ('queued','leased')")[0][0] == 0:
                drained = True
                break
            time.sleep(1)
        codes: Dict[str, int] = {}
        for r in results:
            key = str(r[0]) if r else "not_sent"
            codes[key] = codes.get(key, 0) + 1
        lat_alert = [r[1] for r in results if r and r[0] == 201]
        lat_ok = [r[1] for r in results if r and r[0] in (200, 201)]
        returned_ids = [r[3] for r in results if r and r[0] == 201]
        db_alerts = dict(srv.query("SELECT alert_id, created_at_ms FROM alerts WHERE run_id = ?", (run_id,)))
        sent_by_alert = {r[3]: r[2] for r in results if r and r[0] == 201 and r[3]}
        server_side = [db_alerts[a] - sent_by_alert[a] for a in sent_by_alert if a in db_alerts]
        preds = dict(srv.query("SELECT status, COUNT(*) FROM predictions WHERE run_id = ? GROUP BY status",
                               (run_id,)))
        report = {
            "name": spec["name"], "configuration": spec["configuration"],
            "rate_events_per_s": spec["rate_events_per_s"], "concurrency": spec["concurrency"],
            "events_sent": len(measured), "send_seconds": round(send_s, 2),
            "http_status_counts": codes,
            "alerts_201": len(lat_alert),
            "alerts_per_second": round(len(lat_alert) / send_s, 4) if send_s else None,
            "latency_ms_201": {"n": len(lat_alert), "p50": pct(lat_alert, .5), "p95": pct(lat_alert, .95),
                               "p99": pct(lat_alert, .99), "max": max(lat_alert) if lat_alert else None},
            "latency_ms_200_or_201": {"n": len(lat_ok), "p50": pct(lat_ok, .5), "p95": pct(lat_ok, .95)},
            "server_side_alert_created_minus_send_ms": {"n": len(server_side), "p50": pct(server_side, .5),
                                                        "p95": pct(server_side, .95)},
            "db": {
                "events": srv.query("SELECT COUNT(*) FROM events WHERE run_id = ?", (run_id,))[0][0],
                "alerts": len(db_alerts),
                "returned_alert_ids_missing_in_db": sum(1 for a in returned_ids if a not in db_alerts),
                "predictions_by_status": preds,
                "alerts_by_brief_status": dict(srv.query(
                    "SELECT brief_status, COUNT(*) FROM alerts WHERE run_id = ? GROUP BY brief_status", (run_id,))),
            },
            "brief_queue_drained": drained,
            "brief_drain_timeout_s": drain_timeout,
            "model_version": srv.query("SELECT model_version, COUNT(*) FROM predictions WHERE run_id = ? "
                                       "GROUP BY model_version", (run_id,)),
        }
    return report


def evaluate_load(baseline: Dict[str, Any], stress: Dict[str, Any]) -> Dict[str, Any]:
    def integrity(r: Dict[str, Any]) -> bool:
        codes = r["http_status_counts"]
        only_ok = set(codes) <= {"200", "201"}
        db = r["db"]
        return (only_ok and db["events"] == r["events_sent"] and db["alerts"] == r["alerts_201"]
                and db["returned_alert_ids_missing_in_db"] == 0
                and set(db["predictions_by_status"]) <= {"success"})

    p95_b = baseline["latency_ms_201"]["p95"]
    p95_s = stress["latency_ms_201"]["p95"]
    ratio = (stress["alerts_per_second"] / baseline["alerts_per_second"]
             if baseline["alerts_per_second"] else None)
    limit_l3 = 1.5 * p95_b + 5 if p95_b is not None else None
    criteria = {
        "min_samples": baseline["alerts_201"] >= 100,
        "L1_integrity": integrity(baseline) and integrity(stress),
        "L2_stress_valid": ratio is not None and ratio >= 1.08,
        "L3_relative_regression": p95_s is not None and limit_l3 is not None and p95_s <= limit_l3,
        "L4_product_target": p95_s is not None and p95_s <= 2000,
    }
    return {
        "criteria": criteria,
        "alerts_per_second_ratio": round(ratio, 4) if ratio is not None else None,
        "p95_baseline_ms": p95_b, "p95_stress_ms": p95_s, "l3_limit_ms": limit_l3,
        "L5_reference_only": {
            "p95_stress_le_35ms": p95_s is not None and p95_s <= 35,
            "adapter_only_reference_ms": 28.787729726172955,
            "note": "Số tham chiếu chỉ đo adapter.predict trên macOS arm64, không gồm HTTP/SQLite/brief.",
        },
        "pass": all(criteria.values()),
    }


def run_load(out_dir: Path, fixture: Path, fixture_source: str) -> Dict[str, Any]:
    proto = protocol()["parts"]["load"]
    events = load_events(fixture)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rg-load-") as tmp:
        seed42, seed42_source = stage_seed42(Path(tmp) / "seed-42")
        runs = []
        notes = []
        for spec in proto["runs"]:
            spec = dict(spec)
            if spec["configuration"] == "production" and seed42 is None:
                notes.append("Bundle seed 42 không dùng được (" + seed42_source + "); stress dùng shadow.")
                spec["configuration"] = "shadow"
            overrides, unset = config_env(spec["configuration"], seed42)
            runs.append(run_load_once(spec, events, overrides, unset, Path(tmp) / spec["name"]))
            log = Path(tmp) / spec["name"] / "server.log"
            (out_dir / f"load-{spec['name']}-server.log").write_bytes(log.read_bytes()[-100000:])
    verdict = evaluate_load(runs[0], runs[1])
    report = {
        "protocol": "deployment/release-gate/protocol.v1.json", "part": "load",
        "commit": git_commit(), "runner": runner_info(),
        "fixture": {"path": FIXTURE_REL, "source": fixture_source, "sha256": FIXTURE_SHA256,
                    "events": len(events)},
        "seed42_source": seed42_source, "notes": notes, "runs": runs, "verdict": verdict,
    }
    (out_dir / "load-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                              encoding="utf-8")
    return report


# --------------------------------------------------------------------------- summary
def summarize(directory: Path) -> str:
    lines = ["# Cổng phát hành v1.0.0 (protocol v1)", ""]
    for name in ("chaos-report.json", "rollback-report.json", "load-report.json"):
        path = directory / name
        if not path.is_file():
            lines.append(f"- `{name}`: không có (phần này không chạy hoặc lỗi trước khi ghi).")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        verdict = data.get("verdict", {})
        lines.append(f"## {data.get('part')}: {'pass' if verdict.get('pass') else 'KHÔNG đạt / chưa đủ'}")
        for key, value in (verdict.get("criteria") or {}).items():
            lines.append(f"- {key}: {value}")
        for key in ("alerts_per_second_ratio", "p95_baseline_ms", "p95_stress_ms", "l3_limit_ms", "xfail"):
            if key in verdict:
                lines.append(f"- {key}: {verdict[key]}")
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_score = sub.add_parser("score")
    p_score.add_argument("--replay", required=True)
    p_score.add_argument("--limit", type=int, default=200)
    p_score.add_argument("--db", required=True)
    p_score.add_argument("--out", required=True)
    p_score.add_argument("--run-id", default="rg-rollback")
    p_load = sub.add_parser("load")
    p_load.add_argument("--out", type=Path, required=True)
    p_sum = sub.add_parser("summary")
    p_sum.add_argument("--dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "score":
        return cmd_score(args)
    if args.cmd == "summary":
        sys.stdout.write(summarize(args.dir))
        return 0
    with tempfile.TemporaryDirectory(prefix="rg-fixture-") as tmp:
        fixture, source = resolve_fixture(Path(tmp))
        if fixture is None:
            print(source, file=sys.stderr)
            return 2
        report = run_load(args.out, fixture, source)
    print(json.dumps(report["verdict"], ensure_ascii=False, indent=2))
    return 0 if report["verdict"]["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
