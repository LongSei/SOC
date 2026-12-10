"""Fit and evaluate split conformal sets for an existing Tier-2 bundle.

Protocol: ml/experiments/v1.0.0-B-tier2-conformal.prereg.json (declared before
the run). Calibration uses V_A, evaluation uses V_B; the final Test split is
never opened. The input Tier-2 bundle is not modified: a new bundle directory is
written with the same model/metadata bytes plus a checksummed conformal.json.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data.load_dataset import load_split  # noqa: E402
from ml.adapter import PredictionAdapter  # noqa: E402
from ml.attack_category import AttackCategoryAdapter, sha256_file, validation_cohort  # noqa: E402
from ml.category_conformal import (  # noqa: E402
    CONFORMAL_ARTIFACT, CONFORMAL_FORMAT_VERSION, METHODS, acceptance, config_key,
    conformal_quantile, evaluate_sets, prediction_sets, set_statistics, true_class_scores,
)
from ml.features import transform_for_model  # noqa: E402
from ml.schema import validate_feature_columns  # noqa: E402
from ml import train_attack_category as trainer  # noqa: E402

PROTOCOL_ID = "v1.0.0-B-tier2-conformal.prereg.v1"
DEFAULT_PROTOCOL = ROOT / "ml/experiments/v1.0.0-B-tier2-conformal.prereg.json"
DEFAULT_OUTPUT = ROOT / "runs/ml-attack-category-conformal"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def load_protocol(path: Path) -> dict[str, Any]:
    protocol = json.loads(Path(path).read_text(encoding="utf-8"))
    if protocol.get("protocol_id") != PROTOCOL_ID:
        raise ValueError("Unexpected conformal protocol id")
    methods = protocol["methods"]
    alphas = [float(a) for a in methods["alphas"]]
    configured = [m for m in METHODS if m in methods]
    max_size = int(protocol["abstention_rule"]["max_answer_set_size"])
    method_name, alpha_text = protocol["methods"]["primary_config"].split(" alpha=")
    primary = config_key(method_name, float(alpha_text))
    return {
        "protocol": protocol, "alphas": alphas, "methods": configured,
        "max_answer_set_size": max_size, "primary": primary,
        "sha256": sha256_file(path),
    }


def load_validation_inputs(dataset_root: Path, stage1_bundle: Path):
    """Validation rows only, after the same provenance checks as the Tier-2 trainer."""
    _hashes, split_manifest = trainer.verify_training_data(Path(dataset_root), Path(stage1_bundle))
    event_features = validate_feature_columns(split_manifest.get("feature_columns"))
    X_val, y_val, ids_val = load_split(Path(dataset_root), "validation", with_labels=True)
    truth = trainer.read_ground_truth(Path(dataset_root), "validation", ids_val, y_val)
    return (
        X_val.loc[:, event_features],
        truth["label"].to_numpy(dtype=int),
        truth["attack_cat"].astype(str).to_numpy(),
        ids_val["record_id"].astype(str).tolist(),
        split_manifest.get("dataset_version"),
    )


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def run_conformal(
    dataset_root: Path, stage1_bundle: Path, tier2_bundle: Path, output_root: Path, *,
    protocol_path: Path = DEFAULT_PROTOCOL,
    tier1_threshold: float = trainer.DEFAULT_TIER1_THRESHOLD,
) -> Path:
    spec = load_protocol(protocol_path)
    stage1 = PredictionAdapter(Path(stage1_bundle), threshold_override=float(tier1_threshold))
    tier2 = AttackCategoryAdapter(Path(tier2_bundle), stage1)
    if tier2.conformal is not None:
        raise ValueError("Input Tier-2 bundle already carries conformal.json")
    dependency = tier2.manifest.get("tier1_dependency", {})
    if "threshold" in dependency and float(dependency["threshold"]) != float(tier1_threshold):
        raise ValueError("Tier-1 threshold differs from the one the Tier-2 bundle was built with")
    classes = list(tier2.classes)

    X_val, labels, categories, record_ids, dataset_version = load_validation_inputs(dataset_root, stage1_bundle)
    if list(X_val.columns) != tier2.event_feature_columns:
        raise ValueError("Validation feature schema differs from Tier-2 bundle")
    cohorts = np.asarray([validation_cohort(r) for r in record_ids], dtype=str)
    attack = labels == 1
    unknown = sorted(set(categories[attack]) - set(classes))
    if unknown:
        raise ValueError("Validation has attack categories absent from Tier-2 classes: " + ", ".join(unknown))
    label_index = np.full(len(labels), -1, dtype=int)
    for j, name in enumerate(classes):
        label_index[attack & (categories == name)] = j

    matrix = transform_for_model(stage1.preprocessor, X_val, tier2.model_feature_columns)
    probabilities = np.asarray(tier2.model.predict_proba(matrix), dtype=float)
    if probabilities.shape != (len(X_val), len(classes)):
        raise ValueError("predict_proba returned an unexpected shape")
    top1 = np.argmax(probabilities, axis=1)
    tier1_flags = stage1.predict_proba_df(X_val).to_numpy(dtype=float) >= float(tier1_threshold)

    populations = {
        "calibration_V_A_flagged_attacks": (cohorts == "V_A") & attack & tier1_flags,
        "primary_V_B_flagged_attacks": (cohorts == "V_B") & attack & tier1_flags,
        "secondary_V_B_all_attacks": (cohorts == "V_B") & attack,
    }
    benign_routed = (cohorts == "V_B") & ~attack & tier1_flags
    calibration = populations["calibration_V_A_flagged_attacks"]
    if not calibration.any() or not populations["primary_V_B_flagged_attacks"].any():
        raise ValueError("Calibration or primary evaluation population is empty")

    max_size = spec["max_answer_set_size"]
    configs: dict[str, Any] = {}
    results: dict[str, Any] = {}
    for method in spec["methods"]:
        for alpha in spec["alphas"]:
            key = config_key(method, alpha)
            cal_scores = true_class_scores(probabilities[calibration], label_index[calibration], method)
            q_hat = conformal_quantile(cal_scores, alpha)
            if not np.isfinite(q_hat):
                raise ValueError(f"{key}: calibration set too small for alpha (q_hat=inf)")
            sets = prediction_sets(probabilities, method, q_hat)
            configs[key] = {"method": method, "alpha": alpha, "q_hat": q_hat,
                            "calibration_samples": int(calibration.sum())}
            per_population = {
                name: evaluate_sets(sets[mask], label_index[mask], classes, alpha=alpha,
                                    max_answer_set_size=max_size, top1_index=top1[mask])
                for name, mask in populations.items()
            }
            per_population["descriptive_V_B_benign_routed"] = set_statistics(sets[benign_routed], max_size)
            results[key] = {
                "method": method, "alpha": alpha, "q_hat": q_hat,
                "populations": per_population,
                "acceptance_on_primary": acceptance(per_population["primary_V_B_flagged_attacks"], len(classes)),
            }

    primary = spec["primary"]
    selected = primary if results[primary]["acceptance_on_primary"]["accepted"] else None

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_dir = Path(output_root) / timestamp
    bundle_out = run_dir / "bundle"
    bundle_out.mkdir(parents=True, exist_ok=False)
    source_artifacts = tier2.manifest["artifacts"]
    for name in source_artifacts:
        shutil.copyfile(Path(tier2_bundle) / name, bundle_out / name)
        if sha256_file(bundle_out / name) != source_artifacts[name]["sha256"]:
            raise ValueError(f"Copied artifact checksum differs: {name}")

    conformal = {
        "format_version": CONFORMAL_FORMAT_VERSION,
        "protocol_id": PROTOCOL_ID,
        "protocol_sha256": spec["sha256"],
        "model_version": tier2.model_version,
        "model_sha256": source_artifacts["model.joblib"]["sha256"],
        "tier1_dependency": dependency,
        "categories": classes,
        "score_input": "raw uncalibrated predict_proba",
        "calibration_population": "V_A, label==1 and tier1_score >= t_R",
        "guarantee": "marginal coverage >= 1 - alpha over exchangeable Tier-1 flagged true attacks; not per category; not for benign rows",
        "max_answer_set_size": max_size,
        "configs": configs,
        "selected": selected,
        "selected_status": "proposed_pending_B_review" if selected else "primary_config_not_accepted",
        "final_test_accessed": False,
    }
    _write_json(bundle_out / CONFORMAL_ARTIFACT, conformal)
    manifest = dict(tier2.manifest)
    manifest["artifacts"] = {
        **source_artifacts,
        CONFORMAL_ARTIFACT: {"sha256": sha256_file(bundle_out / CONFORMAL_ARTIFACT),
                             "size_bytes": (bundle_out / CONFORMAL_ARTIFACT).stat().st_size},
    }
    manifest["conformal_set_prediction"] = {
        "artifact": CONFORMAL_ARTIFACT, "protocol_id": PROTOCOL_ID,
        "selected": selected, "status": conformal["selected_status"], "opt_in": "AttackCategoryAdapter.predict_set",
    }
    _write_json(bundle_out / "manifest.json", manifest)

    # Runtime consistency: reload the new bundle and compare predict_set with the batch sets.
    consistency = {"checked": 0, "mismatches": 0, "selected": selected}
    if selected:
        reloaded = AttackCategoryAdapter(bundle_out, stage1)
        sel = configs[selected]
        batch_sets = prediction_sets(probabilities, sel["method"], sel["q_hat"])
        rows = np.flatnonzero(populations["primary_V_B_flagged_attacks"])[:200]
        for row in rows:
            out = reloaded.predict_set(X_val.iloc[row].to_dict(), tier1_binary_prediction=1)
            expected = {classes[j] for j in np.flatnonzero(batch_sets[row])}
            consistency["checked"] += 1
            consistency["mismatches"] += int(set(out["category_set"] or []) != expected)

    report = {
        "status": "conformal_validation_experiment",
        "created_at_utc": utc_now(),
        "protocol_id": PROTOCOL_ID,
        "protocol_sha256": spec["sha256"],
        "dataset_version": dataset_version,
        "model_version": tier2.model_version,
        "model_sha256": conformal["model_sha256"],
        "tier1_dependency": dependency,
        "categories": classes,
        "validation_cohort_rule": "int(sha256(record_id.encode('utf-8')).hexdigest(), 16) % 2; even=V_A (calibration); odd=V_B (evaluation)",
        "population_sizes": {name: int(mask.sum()) for name, mask in populations.items()}
        | {"descriptive_V_B_benign_routed": int(benign_routed.sum())},
        "calibration_category_counts": {
            name: int((label_index[calibration] == j).sum()) for j, name in enumerate(classes)
        },
        "max_answer_set_size": max_size,
        "primary_config": primary,
        "results": results,
        "selected": selected,
        "runtime_consistency_check": consistency,
        "conformal_artifact_sha256": manifest["artifacts"][CONFORMAL_ARTIFACT]["sha256"],
        "final_test_accessed": False,
        "deployment_eligible": False,
    }
    _write_json(run_dir / "conformal-report.json", report)
    print(json.dumps({"run_dir": str(run_dir), "selected": selected,
                      "consistency": consistency}, ensure_ascii=False))
    return run_dir


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=ROOT / "data/processed/unsw-dataset-v2")
    parser.add_argument("--stage1-bundle", type=Path, default=trainer.DEFAULT_STAGE1)
    parser.add_argument("--tier2-bundle", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL)
    parser.add_argument("--tier1-threshold", type=float, default=trainer.DEFAULT_TIER1_THRESHOLD)
    args = parser.parse_args(argv)
    run_conformal(args.dataset_root, args.stage1_bundle, args.tier2_bundle, args.output_root,
                  protocol_path=args.protocol, tier1_threshold=args.tier1_threshold)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
