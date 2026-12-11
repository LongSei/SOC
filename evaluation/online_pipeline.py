"""Chạy nhánh giám sát và shadow trên sản phẩm thật (protocol online-monitor.v1, sửa bởi
online-monitor-registry-period-fpr.v1).

    python -m evaluation.online_pipeline --output-dir OUT \
        --reference evaluation/reports/v1.0.0-A-online-monitor/reference/train-reference.json \
        [--registry ml/registry/models.v1.json] [--candidate-bundle DIR --candidate-threshold 0.617296224162088]

Model production lấy từ registry (entry stage production: bundle_dir, threshold, model_version); server chạy
đúng bundle đó. Không truyền --candidate-bundle thì shadow là entry stage shadow đầu tiên của registry.
Registry hỏng hoặc bundle production không load được: fail closed, không dựng server, không gửi event.

Dựng server (uvicorn, SQLite tạm, worker stub), gửi cohort demo và cohort dịch phân phối qua simulator,
giả lập vài hành động analyst trên cohort demo, rồi đo từ bên ngoài bằng API reader.
Token sinh ngẫu nhiên mỗi lần, không ghi ra report. Dành cho CI; không chạy thí nghiệm trên máy cá nhân.

Model production/shadow theo ``ml/registry/models.v1.json`` (#127/#132): server chạy bundle production qua
SOC_ML_BUNDLE_DIR (SOC_ML_THRESHOLD_OVERRIDE chỉ khi metadata bundle không ghi đúng ngưỡng registry). Thiếu
registry cũng fail closed như registry hỏng (#188); không còn quay về ``ml/bundle``. ``--production-bundle``
(#153) cho phép đọc bản bundle ghim đúng byte ở chỗ khác, vẫn kiểm sha256 manifest theo registry.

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
THRESHOLD_TOL = 1e-12


class ModelSetupError(RuntimeError):
    """Registry hoặc bundle không dùng được; pipeline dừng trước khi phục vụ event (fail closed)."""


def _clean(text: str) -> str:
    return str(text).replace(str(ROOT), "<repo>").replace(str(Path.home()), "<home>")[:500]


def load_registry(path: Path) -> Dict[str, Any]:
    from evaluation.promotion_gate import validate_registry

    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ModelSetupError(f"Registry không đọc được ({type(exc).__name__})") from exc
    errors = validate_registry(doc) if isinstance(doc, dict) else ["registry không phải JSON object"]
    if errors:
        raise ModelSetupError("Registry không hợp lệ: " + "; ".join(errors[:5]))
    return doc


def threshold_override_for(bundle_dir: Path, threshold: float) -> Optional[float]:
    """None nếu metadata.json của bundle đã ghi đúng ngưỡng registry (giữ threshold_source của bundle)."""
    try:
        saved = json.loads((Path(bundle_dir) / "metadata.json").read_text(encoding="utf-8")).get("threshold")
    except (OSError, ValueError, AttributeError):
        saved = None
    if isinstance(saved, (int, float)) and not isinstance(saved, bool) and \
            abs(float(saved) - float(threshold)) <= THRESHOLD_TOL:
        return None
    return float(threshold)


def load_entry(entry: Dict[str, Any], root: Path = ROOT, loader=None, bundle_override: Optional[Path] = None):
    """Load bundle của một entry registry, kiểm manifest, model_version và ngưỡng; lỗi là ModelSetupError.

    ``bundle_override`` (từ --production-bundle, #153): đọc bản bundle ở đường dẫn khác bundle_dir (vd bản ghim
    đúng byte) nhưng vẫn kiểm manifest sha256, model_version và ngưỡng theo entry registry.
    """
    loader = loader or load_adapter
    version, rel = entry.get("model_version"), entry.get("bundle_dir")
    bundle = Path(bundle_override) if bundle_override is not None else Path(root) / str(rel)
    manifest = bundle / "manifest.json"
    try:
        if not manifest.is_file():
            raise ModelSetupError(f"{version}: không có {rel}/manifest.json")
        actual = om.sha256(manifest)
    except ModelSetupError:
        raise
    except OSError as exc:
        raise ModelSetupError(f"{version}: không đọc được manifest ({type(exc).__name__})") from exc
    if actual != entry.get("manifest_sha256"):
        raise ModelSetupError(f"{version}: manifest sha256 {actual} khác registry {entry.get('manifest_sha256')}")
    override = threshold_override_for(bundle, entry["threshold"])
    try:
        adapter = loader(bundle, override)
    except Exception as exc:  # noqa: BLE001 - mọi lỗi load đều chặn, không quay về model khác
        raise ModelSetupError(f"{version}: bundle không load được ({type(exc).__name__}: {_clean(exc)})") from exc
    if getattr(adapter, "model_version", None) != version:
        raise ModelSetupError(f"{version}: bundle báo model_version {getattr(adapter, 'model_version', None)!r}")
    loaded = getattr(adapter, "threshold", None)
    if not isinstance(loaded, (int, float)) or abs(float(loaded) - float(entry["threshold"])) > THRESHOLD_TOL:
        raise ModelSetupError(f"{version}: ngưỡng sau khi load {loaded!r} khác registry {entry['threshold']}")
    return adapter, {"model_version": version, "bundle_dir": rel, "bundle_path": bundle.resolve(),
                     "bundle_override": bundle_override is not None,
                     "threshold": float(entry["threshold"]), "threshold_override": override,
                     "threshold_source": getattr(adapter, "threshold_source", None), "manifest_sha256": actual}


def resolve_models(registry_path: Path = REGISTRY, root: Path = ROOT, loader=None,
                   production_bundle: Optional[Path] = None) -> Dict[str, Any]:
    """Production (bắt buộc load được) và entry shadow đầu tiên (chưa load) theo registry.

    Thiếu hoặc hỏng registry là ModelSetupError (fail closed, #188); không quay về ml/bundle.
    """
    from evaluation.promotion_gate import production_entry

    registry = load_registry(registry_path)
    adapter, setup = load_entry(production_entry(registry), root, loader, production_bundle)
    shadow = next((m for m in registry["models"] if m.get("stage") == "shadow"), None)
    try:
        rel = Path(registry_path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        rel = Path(registry_path).name
    return {"registry": rel, "registry_sha256": om.sha256(Path(registry_path)), "production_adapter": adapter,
            "production": setup, "shadow_entry": shadow}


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
    if production:
        # Server chạy đúng bundle production của registry; override chỉ khi metadata bundle không có ngưỡng đó.
        env["SOC_ML_BUNDLE_DIR"] = str(production["bundle_path"])
        if production.get("threshold_override") is not None:
            env["SOC_ML_THRESHOLD_OVERRIDE"] = repr(float(production["threshold_override"]))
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


def select_candidate(shadow_entry: Optional[Dict[str, Any]], candidate_bundle: Optional[Path],
                     candidate_threshold: Optional[float], candidate_source: str = "", root: Path = ROOT, loader=None):
    """Candidate shadow: --candidate-bundle nếu có (hành vi cũ), không thì entry shadow của registry.

    Candidate lỗi không chặn sản phẩm (shadow không phục vụ), chỉ ghi candidate_unavailable kèm lý do.
    """
    loader = loader or load_adapter
    if candidate_bundle is not None:
        try:
            candidate = loader(Path(candidate_bundle), candidate_threshold)
        except (ValueError, OSError) as exc:
            return None, {"status": "candidate_unavailable", "reason": str(exc)[:200]}, candidate_source
        return candidate, {"status": "loaded", "model_version": candidate.model_version,
                           "threshold": candidate.threshold, "threshold_source": candidate.threshold_source}, \
            candidate_source
    if shadow_entry is None:
        return None, {"status": "not_configured"}, candidate_source
    source = candidate_source or f"{shadow_entry.get('bundle_dir')} (registry stage shadow)"
    try:
        candidate, _ = load_entry(shadow_entry, root, loader)
    except ModelSetupError as exc:
        return None, {"status": "candidate_unavailable", "registry_stage": "shadow",
                      "registry_model_version": shadow_entry.get("model_version"), "reason": _clean(exc)[:200]}, source
    return candidate, {"status": "loaded", "model_version": candidate.model_version, "threshold": candidate.threshold,
                       "threshold_source": candidate.threshold_source, "registry_stage": "shadow"}, source


def failed_closed_report(output_dir: Path, commit: str, registry_path: Path, reason: str) -> int:
    """Registry/bundle production hỏng: chỉ ghi lý do, không có cohort nào được chấm (không có Normal giả)."""
    report = {"protocol": "soc-online-monitor-v1", "protocol_sha256": om.sha256(om.PROTOCOL),
              "amendment": str(om.PERIOD_PROTOCOL.relative_to(ROOT)),
              "amendment_sha256": om.sha256(om.PERIOD_PROTOCOL), "commit": commit, "status": "failed_closed",
              "reason": _clean(reason), "registry": Path(registry_path).name,
              "production": None, "candidate": {"status": "not_run"}, "cohorts": {},
              "acceptance": {"production_model_loaded_from_registry": False}}
    output_dir.mkdir(parents=True)
    (output_dir / "online-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "summary.md").write_text(
        "# Giám sát online và shadow: fail closed\n\n"
        f"- Commit: `{commit}`. Không dựng server, không gửi event.\n- Lý do: {report['reason']}\n", encoding="utf-8")
    print(json.dumps({"status": "failed_closed", "reason": report["reason"]}, ensure_ascii=False))
    return 2


def run(output_dir: Path, reference_path: Path, candidate_bundle: Optional[Path],
        candidate_threshold: Optional[float], rate: float, commit: str, candidate_source: str = "",
        registry_path: Path = REGISTRY, production_bundle: Optional[Path] = None) -> int:
    from simulator.events import load_replay
    from simulator.http_replay import simulate

    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Choose a new output directory")
    ref_doc = json.loads(Path(reference_path).read_text(encoding="utf-8-sig"))
    ref = om.FrozenReference(ref_doc)
    ttl_config = mtd.load_live_config()
    try:
        models = resolve_models(Path(registry_path), production_bundle=production_bundle)
    except ModelSetupError as exc:
        return failed_closed_report(output_dir, commit, Path(registry_path), str(exc))
    production, prod_setup = models["production_adapter"], models["production"]
    candidate, candidate_info, candidate_source = select_candidate(
        models.get("shadow_entry"), candidate_bundle, candidate_threshold, candidate_source)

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
            served_versions: List[Optional[str]] = []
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
                served_versions.extend(s.get("model_version") for s in served if s and s.get("status") == "success")
                if name == "demo":
                    # Evaluator: nhãn và đợt ghi (stime) chỉ đọc ở đây, sau khi đã có prediction.
                    truth = DEMO / "evaluator/ground_truth.csv"
                    labels = om.read_ground_truth(truth)
                    periods = om.read_evaluator_periods(truth)
                    keys = [(e["run_id"], e["event_id"]) for e in accepted]
                    served_pred = {k: (int(s["binary_prediction"]) if s and s.get("status") == "success" else None)
                                   for k, s in zip(keys, served)}
                    evaluation = {"production_served": om.confusion(labels, served_pred)}
                    by_period = {"production_served": om.fpr_by_period(labels, periods, served_pred)}
                    if cand is not None:
                        cand_pred = {k: (int(c["binary_prediction"]) if c.get("status") == "success" else None)
                                     for k, c in zip(keys, cand)}
                        evaluation["candidate_shadow"] = om.confusion(labels, cand_pred)
                        by_period["candidate_shadow"] = om.fpr_by_period(labels, periods, cand_pred)
                    evaluation["fpr_by_period"] = by_period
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
        "served_model_version_matches_registry": bool(served_versions) and all(
            v == prod_setup["model_version"] for v in served_versions),
    }
    report = {"protocol": "soc-online-monitor-v1", "protocol_sha256": om.sha256(om.PROTOCOL),
              "amendment": str(om.PERIOD_PROTOCOL.relative_to(ROOT)),
              "amendment_sha256": om.sha256(om.PERIOD_PROTOCOL), "commit": commit,
              "reference_sha256": om.sha256(reference_path),
              "production": {"bundle": prod_setup["bundle_dir"], "model_version": production.model_version,
                             "threshold": production.threshold, "threshold_source": production.threshold_source,
                             "manifest_sha256": prod_setup["manifest_sha256"], "source": "registry",
                             "registry": models["registry"], "registry_sha256": models["registry_sha256"],
                             "bundle_override": prod_setup.get("bundle_override", False)},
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
                   help="Registry model: production và shadow mặc định lấy từ đây; thiếu hoặc hỏng thì fail closed")
    p.add_argument("--production-bundle", type=Path,
                   help="Bản bundle production thay cho bundle_dir của registry (vd bản ghim đúng byte); vẫn kiểm sha256 manifest")
    a = p.parse_args(argv)
    extra = {"production_bundle": a.production_bundle} if a.production_bundle is not None else {}
    return run(a.output_dir, a.reference, a.candidate_bundle, a.candidate_threshold, a.rate, a.commit,
               a.candidate_source, a.registry, **extra)


if __name__ == "__main__":
    raise SystemExit(main())
