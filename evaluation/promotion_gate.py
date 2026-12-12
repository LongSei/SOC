"""Gate nâng model từ shadow lên production (protocol data/protocols/model-promotion.v1.json).

Gate chỉ đọc registry, bundle, bằng chứng validation và online-report của nhánh shadow, rồi trả quyết định.
Gate không sửa registry, không đổi cấu hình server; đổi stage là PR do người duyệt.

    python -m evaluation.promotion_gate validate --registry ml/registry/models.v1.json
    python -m evaluation.promotion_gate gate --registry R --candidate VERSION --shadow-report online-report.json \
        [--candidate-bundle DIR] [--validation-events V.csv] [--shadow-events S.jsonl] --output promotion-decision.json
    python -m evaluation.promotion_gate transition --base BASE.json --head HEAD.json [--decision D.json]

R3 và R5 ghi thêm details.cluster_ci (khoảng tin cậy theo cụm, protocol data/protocols/promotion-gate-cluster-ci.v1.json)
khi có input per-event; chỉ báo cáo, không đổi luật pass.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

STAGES = ("experiment", "shadow", "production", "retired")
RECALL_TARGET = 0.995
RECALL_NONINFERIORITY = 0.005
ALERT_VOLUME_MAX_RATIO = 1.10
THRESHOLD_TOL = 1e-12
REQUIRED_SHADOW_COHORTS = ("demo", "shifted")
REQUIRED_SHADOW_ACCEPTANCE = (
    "shifted_all_windows_alarm_on_scaled_columns",
    "parity_passed_all_cohorts",
    "no_prediction_error_reported_as_not_flagged",
)
PROTOCOL_PATH = Path("data/protocols/model-promotion.v1.json")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def resolve_pointer(document: Any, pointer: str) -> Any:
    """JSON Pointer (RFC 6901)."""
    if pointer in ("", "/"):
        return document
    if not pointer.startswith("/"):
        raise ValueError(f"Pointer phải bắt đầu bằng '/': {pointer}")
    node = document
    for raw in pointer[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, list):
            node = node[int(token)]
        elif isinstance(node, dict):
            node = node[token]
        else:
            raise KeyError(pointer)
    return node


def validate_registry(registry: Dict[str, Any]) -> List[str]:
    """Trả danh sách lỗi schema; rỗng là hợp lệ."""
    errors = []
    if registry.get("registry_version") != 1:
        errors.append("registry_version phải là 1")
    if list(registry.get("stages", [])) != list(STAGES):
        errors.append(f"stages phải là {list(STAGES)}")
    models = registry.get("models")
    if not isinstance(models, list) or not models:
        return errors + ["models phải là danh sách không rỗng"]
    seen = set()
    production = []
    for index, model in enumerate(models):
        where = f"models[{index}]"
        version = model.get("model_version")
        if not isinstance(version, str) or not version:
            errors.append(f"{where}: thiếu model_version")
            continue
        if version in seen:
            errors.append(f"{where}: model_version trùng {version}")
        seen.add(version)
        stage = model.get("stage")
        if stage not in STAGES:
            errors.append(f"{version}: stage không hợp lệ {stage!r}")
        if stage == "production":
            production.append(version)
        if stage in ("shadow", "production"):
            for key in ("bundle_dir", "manifest_sha256", "threshold", "validation_evidence"):
                if model.get(key) in (None, ""):
                    errors.append(f"{version}: stage {stage} cần {key}")
            threshold = model.get("threshold")
            if threshold is not None and (isinstance(threshold, bool) or not isinstance(threshold, (int, float))
                                          or not 0 <= float(threshold) <= 1):
                errors.append(f"{version}: threshold phải trong [0, 1]")
            evidence = model.get("validation_evidence") or {}
            if evidence and not {"file", "pointer"} <= set(evidence):
                errors.append(f"{version}: validation_evidence cần file và pointer")
    if len(production) != 1:
        errors.append(f"Cần đúng một model production, đang có {len(production)}: {production}")
    return errors


def model_entry(registry: Dict[str, Any], version: str) -> Optional[Dict[str, Any]]:
    return next((m for m in registry.get("models", []) if m.get("model_version") == version), None)


def production_entry(registry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    entries = [m for m in registry.get("models", []) if m.get("stage") == "production"]
    return entries[0] if len(entries) == 1 else None


def _result(name: str, failures: List[str], details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"gate": name, "passed": not failures, "failures": failures, "details": details or {}}


def gate_registry(registry, candidate_version) -> Dict[str, Any]:
    failures = validate_registry(registry)
    entry = model_entry(registry, candidate_version)
    if entry is None:
        failures.append(f"Không có {candidate_version} trong registry")
    elif entry.get("stage") != "shadow":
        failures.append(f"{candidate_version} đang ở stage {entry.get('stage')!r}, chỉ shadow mới được xét nâng")
    return _result("R1_registry", failures)


def _load_adapter(bundle_dir: Path, threshold: float):
    from ml.adapter import PredictionAdapter

    return PredictionAdapter(bundle_dir, threshold_override=float(threshold))


def gate_bundles(registry, candidate_version, candidate_bundle: Optional[Path], root: Path,
                 loader=_load_adapter) -> Dict[str, Any]:
    failures, details = [], {}
    pairs = [("candidate", model_entry(registry, candidate_version), candidate_bundle),
             ("production", production_entry(registry), None)]
    for role, entry, override in pairs:
        if entry is None:
            failures.append(f"{role}: không có entry")
            continue
        bundle = Path(override) if override else root / entry["bundle_dir"]
        manifest = bundle / "manifest.json"
        if not manifest.is_file():
            failures.append(f"{role}: không có {entry['bundle_dir']}/manifest.json")
            continue
        actual = sha256_file(manifest)
        details[role] = {"model_version": entry["model_version"], "bundle_source": "override" if override else "checkout",
                         "manifest_sha256": actual}
        if actual != entry["manifest_sha256"]:
            failures.append(f"{role}: manifest sha256 {actual} khác registry {entry['manifest_sha256']}")
            continue
        try:
            adapter = loader(bundle, entry["threshold"])
        except Exception as exc:  # noqa: BLE001 - lỗi load là kết quả gate
            failures.append(f"{role}: bundle không load được ({type(exc).__name__}: {exc})")
            continue
        if getattr(adapter, "model_version", None) != entry["model_version"]:
            failures.append(f"{role}: bundle báo model_version {getattr(adapter, 'model_version', None)!r}")
    return _result("R2_bundle_integrity", failures, details)


def _cluster_ci(kind: str, *args: Any) -> Dict[str, Any]:
    """details.cluster_ci của R3/R5: chỉ báo cáo; mọi lỗi (kể cả thiếu numpy) thành status, không đổi pass."""
    try:
        from evaluation import cluster_ci
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "reason": f"{type(exc).__name__}: {exc}", "affects_pass": False}
    return cluster_ci.safe_offline(*args) if kind == "R3" else cluster_ci.safe_shadow(*args)


def gate_offline(registry, candidate_version, root: Path, validation_events: Optional[Path] = None) -> Dict[str, Any]:
    result = _gate_offline_rules(registry, candidate_version, root)
    threshold = (model_entry(registry, candidate_version) or {}).get("threshold")
    result["details"]["cluster_ci"] = _cluster_ci("R3", validation_events, threshold, result["details"].get("recall"))
    return result


def _gate_offline_rules(registry, candidate_version, root: Path) -> Dict[str, Any]:
    entry = model_entry(registry, candidate_version) or {}
    evidence = entry.get("validation_evidence") or {}
    failures, details = [], {}
    path = root / evidence.get("file", "")
    if not evidence or not path.is_file():
        return _result("R3_offline_validation", [f"Không có file bằng chứng validation: {evidence.get('file')}"])
    try:
        metrics = resolve_pointer(load_json(path), evidence["pointer"])
    except (KeyError, IndexError, ValueError) as exc:
        return _result("R3_offline_validation", [f"Pointer {evidence['pointer']} không trỏ được: {exc}"])
    threshold, recall = metrics.get("threshold"), metrics.get("recall")
    details = {"file": evidence["file"], "file_sha256": sha256_file(path), "pointer": evidence["pointer"],
               "threshold": threshold, "recall": recall, "fpr": metrics.get("FPR", metrics.get("fpr")),
               "split": evidence.get("split")}
    if not isinstance(threshold, (int, float)) or abs(float(threshold) - float(entry["threshold"])) > THRESHOLD_TOL:
        failures.append(f"Ngưỡng trong bằng chứng {threshold} khác ngưỡng registry {entry['threshold']}")
    if not isinstance(recall, (int, float)) or recall < RECALL_TARGET:
        failures.append(f"Recall validation {recall} < recall_target {RECALL_TARGET}")
    return _result("R3_offline_validation", failures, details)


def gate_shadow_operational(report: Dict[str, Any], candidate_version: str) -> Dict[str, Any]:
    """Fail-closed: require every cohort and acceptance key declared by the monitor protocol."""
    failures = []
    candidate = report.get("candidate") or {}
    if candidate.get("model_version") != candidate_version:
        failures.append(f"online-report chạy candidate {candidate.get('model_version')!r}, không phải {candidate_version}")
    if candidate.get("status") != "loaded":
        failures.append(f"Candidate trong online-report không load được: {candidate.get('status')!r}")

    cohorts = report.get("cohorts")
    if not isinstance(cohorts, dict) or not cohorts:
        failures.append("online-report không có cohort hợp lệ")
        cohorts = {}
    for name in REQUIRED_SHADOW_COHORTS:
        if name not in cohorts:
            failures.append(f"Thiếu cohort bắt buộc trong online-report: {name}")

    # Kiểm tra mọi cohort được cung cấp; cohort lạ cũng không được bỏ qua.
    for name, cohort in cohorts.items():
        if not isinstance(cohort, dict):
            failures.append(f"{name}: cohort không phải object")
            continue
        if not (cohort.get("parity") or {}).get("passed"):
            failures.append(f"{name}: parity không đạt hoặc thiếu kết quả parity")
        shadow = cohort.get("shadow") or {}
        if shadow.get("candidate_errors", 1) != 0:
            failures.append(f"{name}: candidate lỗi {shadow.get('candidate_errors')} event")
        if (cohort.get("kpis") or {}).get("prediction_error_but_not_flagged", 1) != 0:
            failures.append(f"{name}: có prediction error bị báo Not flagged hoặc thiếu KPI")

    acceptance = report.get("acceptance")
    if not isinstance(acceptance, dict):
        failures.append("online-report không có acceptance object hợp lệ")
        acceptance = {}
    for key in REQUIRED_SHADOW_ACCEPTANCE:
        if key not in acceptance:
            failures.append(f"Thiếu acceptance bắt buộc của monitor: {key}")
        elif acceptance[key] is not True:
            failures.append(f"Acceptance monitor không đạt: {key}")
    # Các acceptance bổ sung (nếu có) cũng phải true; không bỏ qua giá trị false/null.
    for key, value in acceptance.items():
        if key not in REQUIRED_SHADOW_ACCEPTANCE and value is not True:
            failures.append(f"Acceptance monitor không đạt: {key}")
    return _result("R4_shadow_operational", failures)

def gate_shadow_quality(report: Dict[str, Any], shadow_events: Optional[Path] = None) -> Dict[str, Any]:
    result = _gate_shadow_quality_rules(report)
    evaluation = (((report.get("cohorts") or {}).get("demo") or {}).get("evaluation") or {})
    result["details"]["cluster_ci"] = _cluster_ci("R5", shadow_events, evaluation)
    return result


def _gate_shadow_quality_rules(report: Dict[str, Any]) -> Dict[str, Any]:
    demo = (report.get("cohorts") or {}).get("demo") or {}
    evaluation = demo.get("evaluation") or {}
    production, candidate = evaluation.get("production_served"), evaluation.get("candidate_shadow")
    if not production or not candidate:
        return _result("R5_shadow_quality", ["Cohort demo thiếu đánh giá có nhãn cho production/candidate"])
    prod_alerts = production["tp"] + production["fp"]
    cand_alerts = candidate["tp"] + candidate["fp"]
    details = {"production_recall": production["recall"], "candidate_recall": candidate["recall"],
               "production_alerts": prod_alerts, "candidate_alerts": cand_alerts,
               "alert_ratio": (cand_alerts / prod_alerts) if prod_alerts else None,
               "production_precision": production.get("precision"), "candidate_precision": candidate.get("precision")}
    failures = []
    if candidate["recall"] < production["recall"] - RECALL_NONINFERIORITY:
        failures.append(f"Recall candidate {candidate['recall']:.4f} thấp hơn production "
                        f"{production['recall']:.4f} quá {RECALL_NONINFERIORITY}")
    if prod_alerts == 0 or cand_alerts > ALERT_VOLUME_MAX_RATIO * prod_alerts:
        failures.append(f"Số alert candidate {cand_alerts} vượt {ALERT_VOLUME_MAX_RATIO} x production {prod_alerts}")
    return _result("R5_shadow_quality", failures, details)


def _sha_or_none(path: Optional[Path]) -> Optional[str]:
    return sha256_file(path) if path is not None and Path(path).is_file() else None


def run_gate(registry_path: Path, candidate_version: str, shadow_report_path: Path,
             candidate_bundle: Optional[Path] = None, root: Path = Path("."), loader=_load_adapter,
             validation_events: Optional[Path] = None, shadow_events: Optional[Path] = None) -> Dict[str, Any]:
    registry = load_json(registry_path)
    report = load_json(shadow_report_path)
    gates = [
        gate_registry(registry, candidate_version),
        gate_bundles(registry, candidate_version, candidate_bundle, root, loader=loader),
        gate_offline(registry, candidate_version, root, validation_events),
        gate_shadow_operational(report, candidate_version),
        gate_shadow_quality(report, shadow_events),
    ]
    eligible = all(g["passed"] for g in gates)
    return {
        "protocol": str(PROTOCOL_PATH),
        "protocol_sha256": sha256_file(root / PROTOCOL_PATH) if (root / PROTOCOL_PATH).is_file() else None,
        "candidate": candidate_version,
        "production": (production_entry(registry) or {}).get("model_version"),
        "inputs": {"registry_sha256": sha256_file(registry_path),
                   "shadow_report_sha256": sha256_file(shadow_report_path),
                   "shadow_report_commit": report.get("commit"),
                   "validation_events_sha256": _sha_or_none(validation_events),
                   "shadow_events_sha256": _sha_or_none(shadow_events)},
        "gates": gates,
        "decision": "eligible_for_promotion_pr" if eligible else "blocked",
        "note": "Gate không sửa registry hay cấu hình server; nâng model là PR do người duyệt.",
    }


def check_transition(base: Dict[str, Any], head: Dict[str, Any],
                     decision: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    failures = [f"head: {e}" for e in validate_registry(head)]
    old, new = production_entry(base), production_entry(head)
    changed = bool(old and new and old["model_version"] != new["model_version"])
    if changed:
        if not decision:
            failures.append("PR đổi production nhưng không có quyết định gate")
        else:
            if decision.get("candidate") != new["model_version"]:
                failures.append(f"Quyết định gate là cho {decision.get('candidate')!r}, không phải {new['model_version']}")
            if decision.get("decision") != "eligible_for_promotion_pr":
                failures.append(f"Gate trả {decision.get('decision')!r}")
        base_new = model_entry(base, new["model_version"])
        if not base_new or base_new.get("stage") != "shadow":
            failures.append(f"{new['model_version']} phải ở shadow trong registry base trước khi lên production")
        old_in_head = model_entry(head, old["model_version"])
        if not old_in_head or old_in_head.get("stage") not in ("retired", "shadow"):
            failures.append(f"Production cũ {old['model_version']} phải chuyển sang retired hoặc shadow")
    return {"gate": "R6_transition", "production_changed": changed,
            "base_production": (old or {}).get("model_version"), "head_production": (new or {}).get("model_version"),
            "passed": not failures, "failures": failures}


def summary_markdown(decision: Dict[str, Any]) -> str:
    lines = [f"## Gate nâng model: `{decision['candidate']}` so với production `{decision['production']}`", "",
             f"**Quyết định: {decision['decision']}**", "", "| Gate | Kết quả | Lý do |", "|---|---|---|"]
    for gate in decision["gates"]:
        reason = "; ".join(gate["failures"]) if gate["failures"] else "-"
        lines.append(f"| {gate['gate']} | {'đạt' if gate['passed'] else 'không đạt'} | {reason} |")
    lines += ["", "### Khoảng tin cậy 95% theo cụm (chỉ báo cáo, không đổi quyết định)", ""]
    for gate in decision["gates"]:
        ci = (gate.get("details") or {}).get("cluster_ci")
        if not ci:
            continue
        if ci.get("status") != "computed":
            lines.append(f"- {gate['gate']}: {ci.get('status')} ({ci.get('reason')})")
            continue
        clusters = ci["clusters"]
        lines.append(f"- {gate['gate']}: khóa `{clusters['key']}`, {clusters['clusters_total']} cụm, "
                     f"{clusters['rows']} dòng.")
        for name, metric in ci["metrics"].items():
            if metric.get("status") == "ok":
                lo, hi = metric["cluster"]["ci_95"]
                ilo, ihi = metric["iid"]["ci_95"]
                lines.append(f"  - {name}: {metric['point']:.4f}, cụm [{lo:.4f}, {hi:.4f}], iid [{ilo:.4f}, {ihi:.4f}]")
            else:
                lines.append(f"  - {name}: {metric.get('status')} ({metric.get('reason')})")
    lines += ["", decision["note"], ""]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_val = sub.add_parser("validate")
    p_val.add_argument("--registry", type=Path, required=True)
    p_gate = sub.add_parser("gate")
    p_gate.add_argument("--registry", type=Path, required=True)
    p_gate.add_argument("--candidate", required=True)
    p_gate.add_argument("--shadow-report", type=Path, required=True)
    p_gate.add_argument("--candidate-bundle", type=Path)
    p_gate.add_argument("--output", type=Path, required=True)
    p_gate.add_argument("--summary", type=Path)
    p_gate.add_argument("--validation-events", type=Path,
                        help="Per-event tập xác nhận (label, score|pred, stime/srcip/dstip/period) cho CI theo cụm R3")
    p_gate.add_argument("--shadow-events", type=Path,
                        help="Per-event cohort demo (label, production_pred, candidate_pred, stime...) cho CI theo cụm R5")
    p_tr = sub.add_parser("transition")
    p_tr.add_argument("--base", type=Path, required=True)
    p_tr.add_argument("--head", type=Path, required=True)
    p_tr.add_argument("--decision", type=Path)
    args = parser.parse_args(argv)

    if args.command == "validate":
        errors = validate_registry(load_json(args.registry))
        print(json.dumps({"valid": not errors, "errors": errors}, ensure_ascii=False, indent=2))
        return 0 if not errors else 1
    if args.command == "gate":
        decision = run_gate(args.registry, args.candidate, args.shadow_report, args.candidate_bundle,
                            validation_events=args.validation_events, shadow_events=args.shadow_events)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(decision, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.summary:
            args.summary.write_text(summary_markdown(decision), encoding="utf-8")
        print(json.dumps({"decision": decision["decision"],
                          "failed": [g["gate"] for g in decision["gates"] if not g["passed"]]}, ensure_ascii=False))
        return 0
    decision = load_json(args.decision) if args.decision and args.decision.is_file() else None
    result = check_transition(load_json(args.base), load_json(args.head), decision)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
