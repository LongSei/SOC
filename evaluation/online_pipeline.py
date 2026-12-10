"""Chạy nhánh giám sát và shadow trên sản phẩm thật (protocol online-monitor.v1).

    python -m evaluation.online_pipeline --output-dir OUT \
        --reference evaluation/reports/v1.0.0-A-online-monitor/reference/train-reference.json \
        [--candidate-bundle DIR --candidate-threshold 0.617296224162088]

Dựng server (uvicorn, SQLite tạm, worker stub), gửi cohort demo và cohort dịch phân phối qua simulator,
giả lập vài hành động analyst trên cohort demo, rồi đo từ bên ngoài bằng API reader.
Token sinh ngẫu nhiên mỗi lần, không ghi ra report. Dành cho CI; không chạy thí nghiệm trên máy cá nhân.

Model production/shadow: nếu có ``ml/registry/models.v1.json`` (#127/#132) thì production là entry stage
``production`` (server chạy bundle đó qua SOC_ML_BUNDLE_DIR/SOC_ML_THRESHOLD_OVERRIDE) và shadow là entry
stage ``shadow`` đầu tiên khi không truyền ``--candidate-bundle``. Không có registry thì giữ hành vi cũ:
production là ``ml/bundle`` với ngưỡng của bundle, shadow chỉ khi truyền ``--candidate-bundle``.

Kênh ttl_drift (protocol ttl-drift.v1): nếu có ngưỡng và support trong
``evaluation/reports/v1.0.0-A-monitor-ttl-drift/`` thì mỗi cohort có thêm ``ttl_drift`` (reference 500 event
not_flagged theo prediction được phục vụ, cửa sổ 250). Chỉ mô tả, không vào acceptance v1.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from evaluation import monitor_ttl_drift as mtd
from evaluation import online_monitor as om

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data/fixtures/unsw-v2-demo-val"
RETRIEVAL_PROFILE = "llm/runtime/legacy-development.v1.json"
DEMO_RUN, SHIFT_RUN = "demo-unsw-v2-val", "demo-unsw-v2-val-shifted"
ACK_COUNT, FP_COUNT = 30, 5
REGISTRY = ROOT / "ml/registry/models.v1.json"
DEFAULT_PRODUCTION = {"model_version": None, "bundle_dir": "ml/bundle", "threshold": None,
                      "manifest_sha256": None}


def resolve_models(registry_path: Optional[Path] = REGISTRY, root: Path = ROOT) -> Dict[str, Any]:
    """Production/shadow theo registry nếu file có; nếu không có thì giữ mặc định cũ (ml/bundle, không shadow).

    Registry có nhưng hỏng (không đúng một entry production có bundle_dir) là lỗi, không lặng lẽ quay về
    ml/bundle, để report không gắn nhầm tên production.
    """
    path = Path(registry_path) if registry_path is not None else None
    if path is None or not path.is_file():
        return {"source": "default", "registry": None, "production": dict(DEFAULT_PRODUCTION), "shadow": None}
    doc = json.loads(path.read_text(encoding="utf-8"))
    models = doc.get("models") or []
    production = [m for m in models if m.get("stage") == "production"]
    if len(production) != 1 or not production[0].get("bundle_dir"):
        raise ValueError(f"Registry {path.name}: cần đúng một entry production có bundle_dir")
    shadow = next((m for m in models if m.get("stage") == "shadow" and m.get("bundle_dir")), None)
    keep = ("model_version", "bundle_dir", "threshold", "manifest_sha256")
    try:
        rel = str(path.resolve().relative_to(Path(root).resolve()))
    except ValueError:
        rel = path.name
    return {"source": "registry", "registry": rel, "registry_sha256": om.sha256(path),
            "production": {k: production[0].get(k) for k in keep},
            "shadow": {k: shadow.get(k) for k in keep} if shadow else None}


def check_manifest(entry: Dict[str, Any], bundle_dir: Path) -> None:
    expected = entry.get("manifest_sha256")
    if expected and om.sha256(Path(bundle_dir) / "manifest.json") != expected:
        raise ValueError(f"{entry.get('model_version')}: manifest.json khác sha256 trong registry")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Api:
    def __init__(self, base: str, tokens: Dict[str, str]):
        self.base, self.tokens = base, tokens
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method: str, path: str, *, as_user: str = "reader-1", body: Any = None):
        headers = {"Accept": "application/json", "Authorization": f"Bearer {self.tokens[as_user]}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=30) as reply:
                return reply.status, json.loads(reply.read() or b"null")
        except urllib.error.HTTPError as error:
            payload = error.read()
            error.close()
            try:
                return error.code, json.loads(payload or b"null")
            except ValueError:
                return error.code, None

    def alerts(self, run_id: str) -> List[Dict[str, Any]]:
        out, offset = [], 0
        while True:
            status, page = self.call("GET", f"/api/v1/alerts?limit=500&offset={offset}")
            if status != 200:
                raise RuntimeError(f"GET /alerts {status}")
            out += [a for a in page if a["run_id"] == run_id]
            if len(page) < 500:
                return out
            offset += 500

    def trace(self, run_id: str, event_id: str) -> Optional[Dict[str, Any]]:
        status, body = self.call("GET", f"/api/v1/runs/{urllib.parse.quote(run_id)}/events/{urllib.parse.quote(event_id)}")
        return body if status == 200 else None


def server_env(tokens: Dict[str, str], db_path: Path, port: int,
               production: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    roles = {"analyst-a": "analyst", "reader-1": "reader", "sim-ingest": "ingest"}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SOC_", "GEMINI_", "D_", "DATABASE_"))}
    env.update(PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1", SOC_AUTH_MODE="keys",
               SOC_AUTH_TOKENS=",".join(f"{roles[u]}:{u}:{t}" for u, t in tokens.items()),
               SOC_PORT=str(port), DATABASE_URL=f"sqlite:///{db_path}", SOC_ML_ADAPTER="bundle",
               SOC_POLICY_MODE="binary-review", SOC_BRIEF_WORKER="stub", SOC_BRIEF_ASYNC="true",
               GEMINI_API_KEY="", GEMINI_KEY="", D_RETRIEVAL_CONFIG=RETRIEVAL_PROFILE)
    # Chỉ đặt khi production khác mặc định (registry); không có registry thì server tự dùng ml/bundle như cũ.
    if production and production.get("bundle_path"):
        env["SOC_ML_BUNDLE_DIR"] = str(production["bundle_path"])
        if production.get("threshold") is not None:
            env["SOC_ML_THRESHOLD_OVERRIDE"] = repr(float(production["threshold"]))
    return env


def wait_ready(base: str, proc: subprocess.Popen, timeout: float = 120) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited {proc.returncode}")
        try:
            with opener.open(base + "/ready", timeout=5) as reply:
                if reply.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(1)
    raise RuntimeError("server not ready")


def wait_settled(api: Api, events: List[Dict[str, Any]], timeout: float = 300) -> List[Optional[Dict[str, Any]]]:
    deadline = time.monotonic() + timeout
    while True:
        traces = [api.trace(e["run_id"], e["event_id"]) for e in events]
        busy = [t for t in traces if t is None or t.get("state") in ("processing", "brief_pending")]
        if not busy or time.monotonic() > deadline:
            return traces
        time.sleep(3)


def synthetic_analyst(api: Api, run_id: str) -> Dict[str, Any]:
    alerts = [a for a in api.alerts(run_id) if a["priority"] != "Unscored"][:ACK_COUNT]
    log = []
    for a in alerts:
        status, _ = api.call("POST", f"/api/v1/alerts/{a['alert_id']}/actions", as_user="analyst-a",
                             body={"action": "acknowledge", "reason": "synthetic-analyst online-monitor.v1"})
        log.append(status)
    for a in alerts[-FP_COUNT:]:
        status, _ = api.call("POST", f"/api/v1/alerts/{a['alert_id']}/actions", as_user="analyst-a",
                             body={"action": "false_positive", "reason": "synthetic-analyst online-monitor.v1"})
        log.append(status)
    return {"acknowledged": len(alerts), "false_positive": min(FP_COUNT, len(alerts)),
            "http_statuses": {str(s): log.count(s) for s in sorted(set(log))},
            "note": "Hành động giả lập để có số cho KPI; không phải đánh giá của analyst thật."}


def action_history(api: Api, alerts: List[Dict[str, Any]]):
    first, types = {}, {}
    for a in alerts:
        if a["case_status"] == "open":
            continue
        status, logs = api.call("GET", f"/api/v1/audit?entity_id={urllib.parse.quote(a['alert_id'])}&limit=500")
        actions = [x for x in (logs or []) if x.get("event_type") == "ANALYST_ACTION"] if status == 200 else []
        first[a["alert_id"]] = min((x["created_at_ms"] for x in actions), default=None)
        types[a["alert_id"]] = [x["details"].get("action_type") for x in actions]
    return first, types


def load_adapter(bundle: Path, threshold: Optional[float]):
    from ml.adapter import PredictionAdapter
    return PredictionAdapter(bundle_dir=bundle, threshold_override=threshold)


def production_setup(models: Dict[str, Any], production_bundle: Optional[Path] = None) -> Dict[str, Any]:
    """Đường dẫn bundle production và biến môi trường server tương ứng (``bundle_path`` None = mặc định cũ)."""
    entry = models["production"]
    if models["source"] == "default" and production_bundle is None:
        return {**entry, "bundle_path": None, "load_dir": ROOT / "ml/bundle"}
    path = Path(production_bundle) if production_bundle is not None else ROOT / entry["bundle_dir"]
    check_manifest(entry, path)
    return {**entry, "bundle_path": path.resolve(), "load_dir": path}


def run(output_dir: Path, reference_path: Path, candidate_bundle: Optional[Path],
        candidate_threshold: Optional[float], rate: float, commit: str, candidate_source: str = "",
        registry_path: Optional[Path] = REGISTRY, production_bundle: Optional[Path] = None) -> int:
    from simulator.events import load_replay
    from simulator.http_replay import simulate

    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Choose a new output directory")
    ref_doc = json.loads(Path(reference_path).read_text())
    ref = om.FrozenReference(ref_doc)
    ttl_config = mtd.load_live_config()
    models = resolve_models(registry_path)
    prod_setup = production_setup(models, production_bundle)
    production = load_adapter(prod_setup["load_dir"], prod_setup.get("threshold"))
    if prod_setup.get("model_version") and production.model_version != prod_setup["model_version"]:
        raise ValueError(f"Bundle production báo {production.model_version}, registry ghi {prod_setup['model_version']}")
    if candidate_bundle is None and models.get("shadow"):
        shadow = models["shadow"]
        candidate_bundle, candidate_threshold = ROOT / shadow["bundle_dir"], shadow.get("threshold")
        candidate_source = f"{shadow['bundle_dir']} (registry stage shadow)"
    candidate_info: Dict[str, Any] = {"status": "not_configured"}
    candidate = None
    if candidate_bundle is not None:
        try:
            candidate = load_adapter(Path(candidate_bundle), candidate_threshold)
            candidate_info = {"status": "loaded", "model_version": candidate.model_version,
                              "threshold": candidate.threshold, "threshold_source": candidate.threshold_source}
        except (ValueError, OSError) as exc:
            candidate_info = {"status": "candidate_unavailable", "reason": str(exc)[:200]}

    tokens = {u: secrets.token_urlsafe(24) for u in ("analyst-a", "reader-1", "sim-ingest")}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        shift_root = tmp / "shifted"
        om.shift_cohort(DEMO / "runtime/replay.jsonl", shift_root, SHIFT_RUN)
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        log_path = tmp / "server.log"
        with log_path.open("w") as log:
            proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.backend.main:app", "--host", "127.0.0.1",
                                     "--port", str(port)], cwd=ROOT, env=server_env(tokens, tmp / "soc.db", port, prod_setup),
                                    stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_ready(base, proc)
            api = Api(base, tokens)
            cohorts: Dict[str, Any] = {}
            sims = {}
            for name, replay in (("demo", DEMO / "runtime/replay.jsonl"), ("shifted", shift_root / "runtime/replay.jsonl")):
                sims[name] = simulate(replay, base + "/api/v1/events", tmp / f"sim-{name}", rate=rate,
                                      api_key=tokens["sim-ingest"])
            analyst = None
            for name, replay in (("demo", DEMO / "runtime/replay.jsonl"), ("shifted", shift_root / "runtime/replay.jsonl")):
                events, _, _ = load_replay(replay)
                accepted = om.accepted_events(events, sims[name])
                traces = wait_settled(api, accepted)
                if name == "demo":
                    analyst = synthetic_analyst(api, events[0]["run_id"])
                alerts = api.alerts(events[0]["run_id"])
                first, types = action_history(api, alerts)
                served = [(t or {}).get("prediction") for t in traces]
                rescored = om.score_events(production.predict, accepted)
                cand = om.score_events(candidate.predict, accepted) if candidate is not None else None
                frame = om.feature_frame(accepted, ref.columns)
                cohorts[name] = {
                    "run_id": events[0]["run_id"], "sent": len(events), "accepted": len(accepted),
                    "simulator": {k: sims[name][k] for k in ("http_accepted", "failed", "not_sent", "unknown",
                                                              "rate_actual_logical_per_second")},
                    "kpis": om.operational_kpis(len(accepted), traces, alerts, first, types),
                    "drift_windows": om.drift_windows(frame, ref),
                    "parity": om.parity(served, rescored),
                    "shadow": om.shadow(served, cand) if cand is not None else candidate_info,
                }
                if ttl_config:
                    ok = [bool(s) and s.get("status") == "success" for s in served]
                    nf = [o and int(s.get("binary_prediction") or 0) == 0 for o, s in zip(ok, served)]
                    fl = [o and int(s.get("binary_prediction") or 0) == 1 for o, s in zip(ok, served)]
                    cohorts[name]["ttl_drift"] = {"thresholds_file": ttl_config["thresholds_file"],
                                                  **mtd.offline_windows(frame, nf, fl, ttl_config)}
                if name == "demo":
                    labels = om.read_ground_truth(DEMO / "evaluator/ground_truth.csv")
                    keys = [(e["run_id"], e["event_id"]) for e in accepted]
                    evaluation = {"production_served": om.confusion(labels, {
                        k: (int(s["binary_prediction"]) if s and s.get("status") == "success" else None)
                        for k, s in zip(keys, served)})}
                    if cand is not None:
                        evaluation["candidate_shadow"] = om.confusion(labels, {
                            k: (int(c["binary_prediction"]) if c.get("status") == "success" else None)
                            for k, c in zip(keys, cand)})
                    cohorts[name]["evaluation"] = evaluation
            status, metrics = api.call("GET", "/api/v1/metrics")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
        server_log = log_path.read_text(errors="replace")
    for token in tokens.values():
        server_log = server_log.replace(token, "<token>")
    server_log = server_log.replace(str(ROOT), "<repo>").replace(str(Path.home()), "<home>")

    shifted = cohorts["shifted"]["drift_windows"]
    acceptance = {
        "shifted_all_windows_alarm_on_scaled_columns": bool(shifted) and all(
            w["status"] == "alarm" and set(om.SHIFT_COLUMNS) <= set(w["alarm_features"]) for w in shifted),
        "parity_passed_all_cohorts": all(c["parity"]["passed"] for c in cohorts.values()),
        "no_prediction_error_reported_as_not_flagged": all(
            c["kpis"]["prediction_error_but_not_flagged"] == 0 for c in cohorts.values()),
    }
    report = {"protocol": "soc-online-monitor-v1", "protocol_sha256": om.sha256(om.PROTOCOL), "commit": commit,
              "reference_sha256": om.sha256(reference_path),
              "production": {"bundle": (str(prod_setup["bundle_path"].relative_to(ROOT))
                                        if prod_setup["bundle_path"] and prod_setup["bundle_path"].is_relative_to(ROOT)
                                        else (prod_setup.get("bundle_dir") or "ml/bundle")),
                             "model_version": production.model_version, "threshold": production.threshold,
                             "source": models["source"], "registry": models.get("registry"),
                             "registry_sha256": models.get("registry_sha256")},
              "candidate": {"source": candidate_source, **candidate_info},
              "synthetic_analyst": analyst, "cohorts": cohorts,
              "metrics_endpoint": metrics if status == 200 else {"status": status},
              "acceptance": acceptance}
    output_dir.mkdir(parents=True)
    (output_dir / "online-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    (output_dir / "summary.md").write_text(om.summary_markdown(report) + ttl_summary(cohorts), encoding="utf-8")
    (output_dir / "server.log").write_text(server_log[-200_000:])
    print(json.dumps(acceptance, indent=2))
    return 0 if all(acceptance.values()) else 1


def ttl_summary(cohorts: Dict[str, Any]) -> str:
    rows = [(n, c["ttl_drift"]) for n, c in cohorts.items() if c.get("ttl_drift")]
    if not rows:
        return ""
    lines = ["", "## Kênh ttl_drift (ttl-drift.v1, mô tả)", "",
             "| Cohort | Reference | Cửa sổ | Alarm | Đặc trưng alarm |", "|---|---|---:|---:|---|"]
    for name, t in rows:
        feats = sorted({f for w in t["windows"] for f in w["features"]})
        lines.append(f"| {name} | {'đủ' if t['reference_ready'] else 'chưa đủ 500 not_flagged'} | {len(t['windows'])} | "
                     f"{t.get('alarm_windows', 0)} | {', '.join(feats) or '-'} |")
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--reference", type=Path, required=True)
    p.add_argument("--candidate-bundle", type=Path)
    p.add_argument("--candidate-threshold", type=float)
    p.add_argument("--candidate-source", default="", help="Nguồn bundle ứng viên (đường dẫn repo hoặc commit ghim)")
    p.add_argument("--rate", type=float, default=100.0)
    p.add_argument("--commit", default=os.environ.get("GITHUB_SHA", "local"))
    p.add_argument("--registry", type=Path, default=REGISTRY,
                   help="Registry model; không có file thì production là ml/bundle như cũ")
    p.add_argument("--production-bundle", type=Path,
                   help="Bản bundle production thay cho bundle_dir của registry (vd bản ghim đúng byte); vẫn kiểm sha256 manifest")
    a = p.parse_args(argv)
    return run(a.output_dir, a.reference, a.candidate_bundle, a.candidate_threshold, a.rate, a.commit,
               a.candidate_source, a.registry, a.production_bundle)


if __name__ == "__main__":
    raise SystemExit(main())
