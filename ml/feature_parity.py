"""Audit đồng nhất danh sách feature giữa bundle, adapter và contract (C13).

Chỉ đọc artifact đã có: manifest, thuộc tính model/preprocessor sau khi kiểm
sha256, ``PredictionAdapter`` nạp trên bản sao. Không train, không fit.

Lệnh:
  python -m ml.feature_parity audit --output <json>
  python -m ml.feature_parity rescore --data-dir <dataset-v2> --output <json>

``rescore`` cần dataset v2 dựng lại (chỉ đọc validation), chạy trên máy thuê.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PRODUCTION_BUNDLE = "ml/bundle"
DEC04_BUNDLE = "ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42"
SPLIT_MANIFEST = "data/reports/unsw-nb15-dataset-v2/split_manifest.json"
EVENT_SCHEMA = "data/fixtures/unsw-v2-development/runtime/event.schema.json"
REPLAY_FIXTURE = "data/fixtures/unsw-v2-development/runtime/replay.jsonl"
REGISTRY = "ml/registry/models.v1.json"
DEC04_T_R = 0.617296224162088

FORBIDDEN = ("srcip", "dstip", "stime", "ltime", "label", "attack_cat", "record_id")
JOBLIB_ARTIFACTS = ("model.joblib", "preprocessor.joblib")

# Lý do cho từng cột có trong 43 cột canonical nhưng bundle production không dùng.
# Mỗi lý do phải trỏ tới code/manifest kiểm được (test đối chiếu lại).
PRODUCTION_EXCLUSION_REASONS = {
    "sport": "ml/preprocess.py LEGACY_FORBIDDEN_COLUMNS (cổng coi là định danh) khi train ml/train.py",
    "dsport": "ml/preprocess.py LEGACY_FORBIDDEN_COLUMNS (cổng coi là định danh) khi train ml/train.py",
    "sjit": "ml/train.py drop_cols (bỏ trước khi fit, code không ghi lý do)",
    "djit": "ml/train.py drop_cols (bỏ trước khi fit, code không ghi lý do)",
    "sintpkt": "ml/train.py drop_cols (bỏ trước khi fit, code không ghi lý do)",
    "dintpkt": "ml/train.py drop_cols (bỏ trước khi fit, code không ghi lý do)",
}
# Bundle candidate không phải production: cột bỏ có chủ đích, có protocol khai báo trước.
CANDIDATE_EXCLUSION_REASONS = {
    "sttl": "candidate V3 bỏ TTL có chủ đích (ml/experiments/v1.0.0-B-v3-candidate.prereg.json)",
    "dttl": "candidate V3 bỏ TTL có chủ đích (ml/experiments/v1.0.0-B-v3-candidate.prereg.json)",
    "ct_state_ttl": "candidate V3 bỏ TTL có chủ đích (ml/experiments/v1.0.0-B-v3-candidate.prereg.json)",
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _as_list(value) -> list:
    return [] if value is None else list(value)


def _rel(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def discover_bundles(root: Path = ROOT) -> list[str]:
    """Bundle đăng ký: ml/bundle, mọi bundles/*/seed-* trong ml/reports, registry nếu có."""
    found = []
    if (root / PRODUCTION_BUNDLE / "manifest.json").is_file():
        found.append(PRODUCTION_BUNDLE)
    for manifest in sorted((root / "ml/reports").glob("*/bundles/*/seed-*/manifest.json")):
        found.append(_rel(manifest.parent, root))
    registry = root / REGISTRY
    if registry.is_file():
        for entry in read_json(registry).get("models", []):
            bundle_dir = entry.get("bundle_dir") if isinstance(entry, dict) else None
            if bundle_dir and (root / bundle_dir / "manifest.json").is_file():
                found.append(Path(bundle_dir).as_posix().rstrip("/"))
    return list(dict.fromkeys(found))


def artifact_integrity(bundle_dir: Path) -> dict:
    """exact | crlf_only (chỉ khác LF/CRLF) | mismatch | missing cho từng artifact."""
    manifest = read_json(bundle_dir / "manifest.json")
    result = {}
    for name, details in manifest.get("artifacts", {}).items():
        path = bundle_dir / name
        expected = details.get("sha256")
        if not path.is_file():
            result[name] = "missing"
            continue
        data = path.read_bytes()
        if _sha256(data) == expected:
            result[name] = "exact"
        elif (
            not name.endswith(".joblib")
            and _sha256(data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")) == expected
        ):
            result[name] = "crlf_only"
        else:
            result[name] = "mismatch"
    return result


def stage_bundle(bundle_dir: Path, dest: Path) -> Path:
    """Sao bundle sang dest; file chỉ lệch CRLF được khôi phục và kiểm lại hash."""
    integrity = artifact_integrity(bundle_dir)
    bad = {k: v for k, v in integrity.items() if v in ("mismatch", "missing")}
    if bad:
        raise ValueError(f"Bundle artifact integrity failed: {bad}")
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bundle_dir / "manifest.json", dest / "manifest.json")
    manifest = read_json(bundle_dir / "manifest.json")
    for name, state in integrity.items():
        data = (bundle_dir / name).read_bytes()
        if state == "crlf_only":
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if _sha256(data) != manifest["artifacts"][name]["sha256"]:
            raise ValueError("Staged artifact hash mismatch: " + name)
        (dest / name).write_bytes(data)
    for name in ("metadata.json", "model.joblib", "preprocessor.joblib"):
        if not (dest / name).is_file():
            shutil.copy2(bundle_dir / name, dest / name)
    return dest


def load_verified_estimators(bundle_dir: Path):
    """Chỉ unpickle joblib khi sha256 khớp manifest."""
    import joblib

    integrity = artifact_integrity(bundle_dir)
    for name in JOBLIB_ARTIFACTS:
        if integrity.get(name) != "exact":
            raise ValueError(f"Refusing to load {name}: integrity {integrity.get(name)}")
    return (
        joblib.load(bundle_dir / "model.joblib"),
        joblib.load(bundle_dir / "preprocessor.joblib"),
    )


def preprocessor_input_columns(preprocessor) -> list[str]:
    fitted = list(getattr(preprocessor, "feature_columns", None) or [])
    return fitted or list(getattr(preprocessor, "fill_values", {}) or {})


def canonical_columns(root: Path = ROOT) -> list[str]:
    return list(read_json(root / SPLIT_MANIFEST)["feature_columns"])


def event_schema_columns(root: Path = ROOT) -> list[str]:
    return list(read_json(root / EVENT_SCHEMA)["properties"]["features"]["required"])


def train_py_drop_cols(root: Path = ROOT) -> list[str]:
    tree = ast.parse((root / "ml/train.py").read_text(encoding="utf-8-sig"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "drop_cols" for t in node.targets
        ):
            return list(ast.literal_eval(node.value))
    return []


def dec04_model_bundle(root: Path = ROOT) -> str | None:
    import yaml

    data = yaml.safe_load((root / "docs/decisions.yaml").read_text(encoding="utf-8"))
    for item in data.get("decisions", data if isinstance(data, list) else []):
        if isinstance(item, dict) and item.get("id") == "DEC04":
            return (item.get("value") or {}).get("model_bundle")
    return None


def collect_bundle(root: Path, bundle: str) -> dict:
    """Danh sách cột của một bundle theo từng nguồn, cùng thứ tự."""
    from ml.adapter import PredictionAdapter

    bundle_dir = root / bundle
    manifest = read_json(bundle_dir / "manifest.json")
    integrity = artifact_integrity(bundle_dir)
    model, preprocessor = load_verified_estimators(bundle_dir)
    with tempfile.TemporaryDirectory() as tmp:
        staged = stage_bundle(bundle_dir, Path(tmp) / "bundle")
        adapter = PredictionAdapter(staged, threshold_override=0.5)
        adapter_model = list(adapter.model_feature_columns)
        adapter_event = list(adapter.event_feature_columns)
        strict = bool(adapter.strict_event_schema)
        schema_version = adapter.feature_schema_version
    names = getattr(model, "feature_names_in_", None)
    return {
        "bundle": bundle,
        "model_version": manifest.get("model_version"),
        "artifact_integrity": integrity,
        "manifest_model_feature_columns": list(manifest.get("model_feature_columns") or []),
        "manifest_event_feature_columns": (
            None if manifest.get("event_feature_columns") is None
            else list(manifest["event_feature_columns"])
        ),
        # Bundle production ghi unused_A_features; bundle định dạng train_compare ghi excluded_from_model_features.
        "manifest_unused_features": list(
            manifest.get("unused_A_features") or manifest.get("excluded_from_model_features") or []),
        "manifest_aliases": dict(manifest.get("aliases") or {}),
        "model_feature_names_in": None if names is None else [str(n) for n in names],
        "model_n_features_in": int(getattr(model, "n_features_in_", -1)),
        "model_categorical_columns": [
            str(n) for n, flag in zip(names, list(_as_list(getattr(model, "is_categorical_", None))))
            if flag
        ] if names is not None else [],
        "preprocessor_input_columns": preprocessor_input_columns(preprocessor),
        "preprocessor_forbidden_columns": list(getattr(preprocessor, "forbidden_columns", [])),
        "adapter_model_feature_columns": adapter_model,
        "adapter_event_feature_columns": adapter_event,
        "adapter_strict_event_schema": strict,
        "adapter_feature_schema_version": schema_version,
    }


def bundle_checks(info: dict, canonical: list[str], event_schema: list[str]) -> dict:
    """Các phép so sánh của luật A1/A2 cho một bundle; True là đạt."""
    model = info["manifest_model_feature_columns"]
    checks = {
        "manifest_eq_feature_names_in": model == info["model_feature_names_in"],
        "manifest_eq_adapter_model": model == info["adapter_model_feature_columns"],
        "n_features_in_eq_len": info["model_n_features_in"] == len(model),
        "preprocessor_input_eq_adapter_event": (
            info["preprocessor_input_columns"] == info["adapter_event_feature_columns"]
        ),
        "model_subset_of_event_in_order": [
            c for c in info["adapter_event_feature_columns"] if c in set(model)
        ] == model,
        "model_subset_of_canonical_in_order": [c for c in canonical if c in set(model)] == model,
        "no_forbidden_columns": not (
            set(FORBIDDEN)
            & (set(model) | set(info["adapter_event_feature_columns"]) | set(info["preprocessor_input_columns"]))
        ),
        "no_duplicates": len(model) == len(set(model)),
    }
    if info["manifest_event_feature_columns"] is not None:
        checks["manifest_event_eq_adapter_event"] = (
            info["manifest_event_feature_columns"] == info["adapter_event_feature_columns"]
        )
    if len(model) == len(canonical):
        checks["event_eq_canonical_split_manifest"] = info["adapter_event_feature_columns"] == canonical
        checks["event_eq_runtime_event_schema"] = info["adapter_event_feature_columns"] == event_schema
    else:
        missing = [c for c in canonical if c not in set(model)]
        checks["canonical_minus_model_eq_manifest_unused"] = missing == info["manifest_unused_features"]
        checks["every_excluded_column_has_reason"] = all(
            c in PRODUCTION_EXCLUSION_REASONS or c in CANDIDATE_EXCLUSION_REASONS for c in missing
        )
    return checks


def build_audit(root: Path = ROOT) -> dict:
    from ml.preprocess import Preprocessor

    canonical = canonical_columns(root)
    schema_cols = event_schema_columns(root)
    bundles = [collect_bundle(root, b) for b in discover_bundles(root)]
    for info in bundles:
        info["checks"] = bundle_checks(info, canonical, schema_cols)

    prod = next(b for b in bundles if b["bundle"] == PRODUCTION_BUNDLE)
    dec04 = next(b for b in bundles if b["bundle"] == DEC04_BUNDLE)
    prod_set = set(prod["manifest_model_feature_columns"])
    dec_set = set(dec04["manifest_model_feature_columns"])
    only_dec04 = [c for c in dec04["manifest_model_feature_columns"] if c not in prod_set]
    only_prod = [c for c in prod["manifest_model_feature_columns"] if c not in dec_set]
    legacy_ports = [
        c for c in Preprocessor.LEGACY_FORBIDDEN_COLUMNS
        if c not in Preprocessor.EVENT_43_FORBIDDEN_COLUMNS
    ]
    drop_cols = train_py_drop_cols(root)
    explained = {
        c: PRODUCTION_EXCLUSION_REASONS.get(c)
        for c in only_dec04
        if (c in legacy_ports or c in drop_cols) and c in PRODUCTION_EXCLUSION_REASONS
    }
    unexplained = [c for c in only_dec04 + only_prod if c not in explained]

    def position(cols, name):
        return cols.index(name) if name in cols else None

    rows = []
    for name in canonical:
        rows.append({
            "feature": name,
            "canonical_index": canonical.index(name),
            "event_schema_index": position(schema_cols, name),
            "dec04_seed42_index": position(dec04["manifest_model_feature_columns"], name),
            "production_index": position(prod["manifest_model_feature_columns"], name),
            "in_dec04_seed42": name in dec_set,
            "in_production": name in prod_set,
            "production_exclusion_reason": PRODUCTION_EXCLUSION_REASONS.get(name)
            if name not in prod_set else None,
        })

    return {
        "audit_id": "v1.0.0-B-feature-parity.v1",
        "protocol": "ml/reports/v1.0.0-B-feature-parity/protocol.v1.json",
        "canonical_source": SPLIT_MANIFEST,
        "canonical_feature_count": len(canonical),
        "event_schema_source": EVENT_SCHEMA,
        "event_schema_feature_count": len(schema_cols),
        "event_contract_catalog": "contracts/v1/catalog.yaml chỉ khai báo trường features, không có danh sách cột",
        "train_py_drop_cols": drop_cols,
        "preprocess_legacy_forbidden_extra": legacy_ports,
        "dec04_model_bundle_text": dec04_model_bundle(root),
        "production_vs_dec04": {
            "production_bundle": PRODUCTION_BUNDLE,
            "production_model_version": prod["model_version"],
            "production_feature_count": len(prod_set),
            "dec04_bundle": DEC04_BUNDLE,
            "dec04_model_version": dec04["model_version"],
            "dec04_feature_count": len(dec_set),
            "only_in_dec04": only_dec04,
            "only_in_production": only_prod,
            "explained": explained,
            "unexplained": unexplained,
            "shared_column_relative_order_equal": [
                c for c in dec04["manifest_model_feature_columns"] if c in prod_set
            ] == prod["manifest_model_feature_columns"],
        },
        "feature_table": rows,
        "bundles": bundles,
        "all_checks_pass": all(all(b["checks"].values()) for b in bundles) and not unexplained,
    }


def order_invariance(root: Path, bundle: str, events: list[dict]) -> dict:
    """Điểm theo thứ tự canonical, đảo ngược, chữ cái; trả chênh tuyệt đối tối đa."""
    import numpy as np
    import pandas as pd
    from ml.adapter import PredictionAdapter

    with tempfile.TemporaryDirectory() as tmp:
        adapter = PredictionAdapter(stage_bundle(root / bundle, Path(tmp) / "b"), threshold_override=0.5)
        cols = list(adapter.event_feature_columns)
        frame = pd.DataFrame([{c: e[c] for c in cols} for e in events])
        base = adapter.predict_proba_df(frame.loc[:, cols]).to_numpy()
        rev = adapter.predict_proba_df(frame.loc[:, cols[::-1]]).to_numpy()
        alpha = adapter.predict_proba_df(frame.loc[:, sorted(cols)]).to_numpy()
        single = []
        for event in events:
            payload = {
                "run_id": "parity", "event_id": "parity", "schema_version": "1.0.0",
                "features": {k: event[k] for k in sorted(event)},
            }
            out = adapter.predict(payload)
            if out["status"] != "success":
                raise ValueError("Single-event prediction failed: " + str(out["error_code"]))
            single.append(out["score"])
    return {
        "bundle": bundle,
        "rows": len(events),
        "max_abs_diff_reversed": float(np.max(np.abs(base - rev))),
        "max_abs_diff_alphabetical": float(np.max(np.abs(base - alpha))),
        "max_abs_diff_single_event_alphabetical_payload": float(
            np.max(np.abs(base - np.asarray(single, dtype=float)))
        ),
    }


def rescore(root: Path, data_dir: Path, bundle: str = DEC04_BUNDLE, threshold: float = DEC04_T_R) -> dict:
    """Chấm lại validation qua PredictionAdapter; đếm FN/FP theo V_A/V_B (luật A4)."""
    import numpy as np
    from data.load_dataset import load_split
    from ml.adapter import PredictionAdapter

    x, y, ids = load_split(data_dir, "validation", with_labels=True)
    with tempfile.TemporaryDirectory() as tmp:
        adapter = PredictionAdapter(stage_bundle(root / bundle, Path(tmp) / "b"), threshold_override=threshold)
        cols = list(adapter.event_feature_columns)
        scores = adapter.predict_proba_df(x.loc[:, cols]).to_numpy(dtype=float)
        rev = adapter.predict_proba_df(x.loc[:, cols[::-1]]).to_numpy(dtype=float)
        model_version = adapter.model_version
    label = y.to_numpy(dtype=int)
    alert = scores >= threshold
    half = np.array([
        int(hashlib.sha256(str(r).encode("utf-8")).hexdigest(), 16) % 2 for r in ids.record_id
    ])

    def counts(mask):
        lab, al = label[mask], alert[mask]
        return {
            "rows": int(mask.sum()),
            "attack": int(lab.sum()),
            "benign": int((lab == 0).sum()),
            "TP": int(((lab == 1) & al).sum()),
            "FN": int(((lab == 1) & ~al).sum()),
            "FP": int(((lab == 0) & al).sum()),
            "TN": int(((lab == 0) & ~al).sum()),
        }

    result = {
        "bundle": bundle,
        "model_version": model_version,
        "threshold": threshold,
        "rule": "score >= threshold",
        "split": "validation",
        "event_feature_columns_used": cols,
        "V_A": counts(half == 0),
        "V_B": counts(half == 1),
        "all": counts(np.ones(len(label), dtype=bool)),
        "max_abs_diff_reversed_column_order": float(np.max(np.abs(scores - rev))),
    }
    expected = {"V_A": (4, 1359), "V_B": (8, 1350), "all": (12, 2709)}
    result["A4_pass"] = all(
        (result[k]["FN"], result[k]["FP"]) == v for k, v in expected.items()
    ) and result["all"]["rows"] == 205941
    return result


def load_replay_events(root: Path = ROOT) -> list[dict]:
    lines = (root / REPLAY_FIXTURE).read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["features"] for line in lines if line.strip()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit")
    a.add_argument("--output", type=Path, required=True)
    r = sub.add_parser("rescore")
    r.add_argument("--data-dir", type=Path, required=True)
    r.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "audit":
        report = build_audit(ROOT)
        events = load_replay_events(ROOT)
        report["order_invariance_replay_fixture"] = [
            order_invariance(ROOT, b, events) for b in (PRODUCTION_BUNDLE, DEC04_BUNDLE)
        ]
    else:
        report = rescore(ROOT, args.data_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in report if k in ("all_checks_pass", "A4_pass", "all")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
