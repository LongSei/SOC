"""Train/evaluate tier-2 attack_cat model on Train and V_A/V_B only.

The final Test split is intentionally never opened by this program.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data.load_dataset import load_split  # noqa: E402
from ml.adapter import PredictionAdapter  # noqa: E402
from ml.attack_category import (  # noqa: E402
    FORBIDDEN_FEATURES, SCORE_TYPE, build_category_model, classification_metrics,
    sha256_file, top1_predictions, validation_cohort,
)
from ml.features import transform_for_model  # noqa: E402
from ml.schema import validate_feature_columns  # noqa: E402

# Six data files are pinned twice: raw SHA-256 to the Tier-1 receipt and
# LF-normalized SHA-256 to the canonical dataset manifest. The rerun manifest
# itself is metadata and is verified structurally, not against the historical
# Tier-1 receipt's raw manifest digest.
REQUIRED_INPUTS = (
    "train_features.csv", "train_ids.csv", "train_ground_truth.csv",
    "validation_features.csv", "validation_ids.csv", "validation_ground_truth.csv",
)
CANONICAL_SPLIT_MANIFEST_PATH = ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json"
CANONICAL_SPLIT_MANIFEST_SHA256 = "78773e43e613f64b27c9e4515326aa36f507f9fbe8946dde600f58d59f66b0c3"
DEFAULT_STAGE1 = ROOT / "ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42"
DEFAULT_OUTPUT = ROOT / "runs/ml-attack-category"
DEFAULT_TIER1_THRESHOLD = 0.617296224162088


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def git_value(args: list[str], fallback: str) -> str:
    try:
        return subprocess.check_output(args, cwd=ROOT, stderr=subprocess.DEVNULL, text=True).strip()
    except Exception:
        return fallback


def git_working_tree_status() -> tuple[str, list[str]]:
    """Capture tracked and untracked source changes before creating run artifacts."""
    try:
        output = subprocess.check_output(
            ["git", "status", "--porcelain=v1", "--untracked-files=all"],
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except Exception:
        return "unknown", []
    changes = [line.rstrip() for line in output.splitlines() if line.strip()]
    return ("dirty" if changes else "clean"), changes


def package_versions() -> dict[str, str]:
    names = ("numpy", "pandas", "scikit-learn", "scipy", "joblib", "threadpoolctl")
    out = {"python": platform.python_version(), "platform": platform.platform()}
    for name in names:
        try:
            out[name] = version(name)
        except PackageNotFoundError:
            out[name] = "not-installed"
    return out


def read_ground_truth(dataset_root: Path, split: str, ids: pd.DataFrame, labels: pd.Series) -> pd.DataFrame:
    path = dataset_root / f"{split}_ground_truth.csv"
    truth = pd.read_csv(path, keep_default_na=False)
    required = {"record_id", "label", "attack_cat"}
    if not required.issubset(truth.columns):
        raise ValueError(f"{path.name} must contain record_id, label and attack_cat")
    expected_ids = ids["record_id"].astype(str).tolist()
    actual_ids = truth["record_id"].astype(str).tolist()
    if actual_ids != expected_ids:
        raise ValueError(f"{split} ground-truth record_id order does not align")
    truth_labels = pd.to_numeric(truth["label"], errors="raise").astype(int).to_numpy()
    source_labels = pd.to_numeric(labels, errors="raise").astype(int).to_numpy()
    if not np.array_equal(truth_labels, source_labels):
        raise ValueError(f"{split} ground-truth label differs from load_split()")
    categories = truth["attack_cat"].astype(str).str.strip()
    if categories.eq("").any():
        raise ValueError(f"{split} has empty attack_cat values")
    if ((truth_labels == 0) & categories.ne("Normal").to_numpy()).any():
        raise ValueError(f"{split} benign rows must use the canonical Normal category")
    if ((truth_labels == 1) & categories.eq("Normal").to_numpy()).any():
        raise ValueError(f"{split} attack rows cannot use Normal as attack_cat")
    truth = truth.copy()
    truth["label"] = truth_labels
    truth["attack_cat"] = categories
    return truth


def normalized_sha256_file(path: Path) -> str:
    # SHA-256 after normalizing CRLF/CR to LF, using bounded memory.
    digest = hashlib.sha256()
    pending_cr = False
    with Path(path).open("rb") as stream:
        while True:
            chunk = stream.read(8 * 1024 * 1024)
            if not chunk:
                break
            if pending_cr:
                if chunk.startswith(b"\n"):
                    chunk = chunk[1:]
                digest.update(b"\n")
                pending_cr = False
            if chunk.endswith(b"\r"):
                chunk = chunk[:-1]
                pending_cr = True
            chunk = chunk.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            digest.update(chunk)
        if pending_cr:
            digest.update(b"\n")
    return digest.hexdigest()


def verify_training_data(dataset_root: Path, stage1_bundle: Path) -> tuple[dict[str, str], dict[str, Any]]:
    dataset_root = Path(dataset_root)
    manifest_path = dataset_root / "split_manifest.json"
    missing = [name for name in (*REQUIRED_INPUTS, "split_manifest.json") if not (dataset_root / name).is_file()]
    if missing:
        raise FileNotFoundError("Missing dataset inputs: " + ", ".join(missing))

    receipt_path = stage1_bundle / "training_receipt.json"
    if not receipt_path.is_file():
        raise FileNotFoundError("Frozen tier-1 training_receipt.json is required")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    expected = receipt.get("dataset_provenance", {}).get("input_file_sha256", {})
    if not expected:
        raise ValueError("Tier-1 receipt has no input_file_sha256 provenance")

    # First pin the six CSVs byte-for-byte to the files consumed by Tier-1.
    actual = {name: sha256_file(dataset_root / name) for name in REQUIRED_INPUTS}
    missing_receipt_hashes = [name for name in REQUIRED_INPUTS if not expected.get(name)]
    if missing_receipt_hashes:
        raise ValueError("Tier-1 receipt is missing CSV hashes: " + ", ".join(missing_receipt_hashes))
    mismatches = [name for name in REQUIRED_INPUTS if expected.get(name) != actual[name]]
    if mismatches:
        raise ValueError(
            "Dataset CSVs differ from frozen Tier-1 inputs: " + ", ".join(mismatches)
        )

    # Then pin normalized CSV contents and the canonical manifest.
    canonical_path = Path(CANONICAL_SPLIT_MANIFEST_PATH)
    if not canonical_path.is_file():
        raise FileNotFoundError("Canonical repository split_manifest.json is missing")
    canonical_manifest_sha = sha256_file(canonical_path)
    if canonical_manifest_sha != CANONICAL_SPLIT_MANIFEST_SHA256:
        raise ValueError(
            "Repository canonical split_manifest.json SHA-256 mismatch: "
            f"{canonical_manifest_sha} != {CANONICAL_SPLIT_MANIFEST_SHA256}"
        )

    local_manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    canonical_manifest = json.loads(canonical_path.read_text(encoding="utf-8-sig"))
    for key in ("dataset_version", "feature_columns"):
        if local_manifest.get(key) != canonical_manifest.get(key):
            raise ValueError(f"Rerun/canonical manifest mismatch for {key}")

    # Validate only Train and Validation split metadata. Test data/labels/scores
    # are not opened or used by this experiment.
    local_splits = local_manifest.get("splits", {})
    canonical_splits = canonical_manifest.get("splits", {})
    for split_name in ("train", "validation"):
        if split_name not in local_splits or split_name not in canonical_splits:
            raise ValueError(f"Missing {split_name} split metadata in rerun/canonical manifest")
        for field in ("rows", "label_counts", "attack_category_counts", "id_order_sha256"):
            if local_splits[split_name].get(field) != canonical_splits[split_name].get(field):
                raise ValueError(f"Rerun/canonical manifest mismatch for {split_name}.{field}")

    normalized_hashes = {
        name: normalized_sha256_file(dataset_root / name) for name in REQUIRED_INPUTS
    }
    artifacts = canonical_manifest.get("artifacts", {})
    canonical_mismatches = []
    for name in REQUIRED_INPUTS:
        expected_canonical = artifacts.get(name, {}).get("sha256")
        if not expected_canonical or normalized_hashes[name] != expected_canonical:
            canonical_mismatches.append(name)
    if canonical_mismatches:
        raise ValueError(
            "LF-normalized CSVs differ from canonical dataset artifacts: "
            + ", ".join(canonical_mismatches)
        )

    manifest_provenance = {
        "dataset_root_manifest_path": str(manifest_path),
        "dataset_root_manifest_sha256_raw": sha256_file(manifest_path),
        "dataset_root_manifest_sha256_lf_normalized": normalized_sha256_file(manifest_path),
        "tier1_receipt_manifest_sha256_historical": expected.get("split_manifest.json"),
        "canonical_manifest_path": canonical_path.as_posix(),
        "canonical_manifest_sha256": canonical_manifest_sha,
        "canonical_csv_lf_normalized_sha256": normalized_hashes,
        "tier1_csv_raw_sha256": actual,
        "train_validation_manifest_fields_verified": [
            "dataset_version", "feature_columns",
            "splits.train.rows", "splits.train.label_counts",
            "splits.train.attack_category_counts", "splits.train.id_order_sha256",
            "splits.validation.rows", "splits.validation.label_counts",
            "splits.validation.attack_category_counts", "splits.validation.id_order_sha256",
        ],
        "manifest_note": (
            "Rerun manifest raw/normalized hashes differ from historical Tier-1/canonical "
            "manifest metadata. Six CSV raw hashes match the Tier-1 receipt, six LF-normalized "
            "CSV hashes match canonical artifacts, and Train/Validation split metadata matches. "
            "No Test split files, labels, or scores were read."
        ),
    }
    canonical_manifest["_tier2_manifest_provenance"] = manifest_provenance
    return actual, canonical_manifest


def _binary_counts(labels: np.ndarray, flags: np.ndarray) -> dict[str, Any]:
    labels = np.asarray(labels, dtype=int)
    flags = np.asarray(flags, dtype=bool)
    tp = int(np.sum((labels == 1) & flags))
    fn = int(np.sum((labels == 1) & ~flags))
    fp = int(np.sum((labels == 0) & flags))
    tn = int(np.sum((labels == 0) & ~flags))
    attacks = tp + fn
    benign = fp + tn
    return {
        "samples": int(len(labels)), "TP": tp, "FN": fn, "FP": fp, "TN": tn,
        "recall": tp / attacks if attacks else None,
        "fpr": fp / benign if benign else None,
        "flagged_total": tp + fp,
    }


def _gated_metrics(
    labels: np.ndarray, true_categories: np.ndarray, tier1_flags: np.ndarray,
    predicted_categories: np.ndarray, all_categories: list[str],
) -> dict[str, Any]:
    labels = np.asarray(labels, dtype=int)
    true_categories = np.asarray(true_categories, dtype=str)
    flags = np.asarray(tier1_flags, dtype=bool)
    pred = np.asarray(predicted_categories, dtype=str)
    true_attack = labels == 1
    routed_attack = true_attack & flags
    routed_benign = (labels == 0) & flags
    routed_metrics = classification_metrics(
        true_categories[routed_attack], pred[routed_attack], all_categories
    )
    correct_e2e = int(np.sum(routed_attack & (true_categories == pred)))
    attack_total = int(true_attack.sum())
    return {
        "tier1": _binary_counts(labels, flags),
        "tier2_routed_total": int(flags.sum()),
        "true_attacks_routed_to_tier2": int(routed_attack.sum()),
        "benign_false_positives_routed_to_tier2": int(routed_benign.sum()),
        "category_metrics_given_tier1_true_positive": routed_metrics,
        "end_to_end_correct_category_recall_over_all_attacks": (
            correct_e2e / attack_total if attack_total else None
        ),
        "end_to_end_correct_category_count": correct_e2e,
        "all_attack_support": attack_total,
        "stage1_missed_attacks_without_category": int(np.sum(true_attack & ~flags)),
        "warning": "Category predictions on benign tier-1 false positives are model guesses, not ground truth.",
    }


def _selective_curve(
    true_categories: np.ndarray, predicted_categories: np.ndarray,
    scores: np.ndarray, tier1_flags: np.ndarray, labels: np.ndarray,
    thresholds: list[float],
) -> list[dict[str, Any]]:
    true_attack_flagged = (np.asarray(labels) == 1) & np.asarray(tier1_flags, dtype=bool)
    benign_flagged = (np.asarray(labels) == 0) & np.asarray(tier1_flags, dtype=bool)
    truth = np.asarray(true_categories, dtype=str)
    pred = np.asarray(predicted_categories, dtype=str)
    score = np.asarray(scores, dtype=float)
    rows = []
    for threshold in thresholds:
        accepted = score >= threshold
        attack_accepted = true_attack_flagged & accepted
        benign_accepted = benign_flagged & accepted
        total_attack_flagged = int(true_attack_flagged.sum())
        accepted_attack = int(attack_accepted.sum())
        correct = int(np.sum(attack_accepted & (truth == pred)))
        rows.append({
            "min_top1_score": float(threshold),
            "true_attack_flagged_total": total_attack_flagged,
            "true_attack_accepted": accepted_attack,
            "coverage_among_tier1_true_positives": (
                accepted_attack / total_attack_flagged if total_attack_flagged else None
            ),
            "coverage_over_all_true_attacks": (
                accepted_attack / int((np.asarray(labels) == 1).sum())
                if int((np.asarray(labels) == 1).sum()) else None
            ),
            "selective_accuracy": correct / accepted_attack if accepted_attack else None,
            "selective_accuracy_wilson_95": (
                [float(x) for x in _wilson_local(correct, accepted_attack)]
                if accepted_attack else None
            ),
            "benign_false_positives_accepted_for_rag": int(benign_accepted.sum()),
            "benign_flagged_accepted_rate": (
                int(benign_accepted.sum()) / int(benign_flagged.sum())
                if benign_flagged.any() else None
            ),
        })
    return rows


def _wilson_local(successes: int, total: int):
    if total <= 0:
        return None
    z = 1.959963984540054
    rate = successes / total
    denominator = 1 + z * z / total
    centre = (rate + z * z / (2 * total)) / denominator
    half = z * np.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, float(centre - half)), min(1.0, float(centre + half))]


def run_experiment(
    dataset_root: Path, stage1_bundle_dir: Path, output_root: Path, *,
    seed: int = 42, max_iter: int = 100, tier1_threshold: float = DEFAULT_TIER1_THRESHOLD,
) -> Path:
    dataset_root, stage1_bundle_dir, output_root = map(Path, (dataset_root, stage1_bundle_dir, output_root))
    # Snapshot provenance before the run directory and its artifacts are created.
    working_tree_status, working_tree_changes = git_working_tree_status()
    if not np.isfinite(tier1_threshold) or not 0 <= tier1_threshold <= 1:
        raise ValueError("tier1_threshold must be finite and in [0, 1]")
    input_hashes, split_manifest = verify_training_data(dataset_root, stage1_bundle_dir)
    event_features = validate_feature_columns(split_manifest.get("feature_columns"))

    X_train, y_train, ids_train = load_split(dataset_root, "train", with_labels=True)
    X_val, y_val, ids_val = load_split(dataset_root, "validation", with_labels=True)
    for split_name, frame in (("train", X_train), ("validation", X_val)):
        if list(frame.columns) != event_features:
            raise ValueError(f"{split_name} feature schema/order differs from split_manifest")
    train_truth = read_ground_truth(dataset_root, "train", ids_train, y_train)
    val_truth = read_ground_truth(dataset_root, "validation", ids_val, y_val)

    stage1 = PredictionAdapter(stage1_bundle_dir, threshold_override=float(tier1_threshold))
    if stage1.model_version != "v0.2.0-baseline-seed-42":
        raise ValueError("Tier-2 training is pinned to the frozen Baseline seed-42 Tier-1 bundle")
    if stage1.preprocessing_version != "preproc-v0.2.0-paired-train-only":
        raise ValueError("Unexpected Tier-1 preprocessing version")
    if len(stage1.event_feature_columns) != 43 or len(stage1.model_feature_columns) != 43:
        raise ValueError("Frozen tier-1 bundle must use exactly 43 event/model features")
    if list(stage1.event_feature_columns) != event_features:
        raise ValueError("Tier-1 event schema differs from dataset feature schema")
    if list(stage1.model_feature_columns) != event_features:
        raise ValueError("Tier-1 model feature schema/order differs from canonical 43 features")
    if set(stage1.model_feature_columns) & FORBIDDEN_FEATURES:
        raise ValueError("Target leakage: tier-1 model feature list includes forbidden fields")

    train_labels = train_truth["label"].to_numpy(dtype=int)
    train_categories = train_truth["attack_cat"].astype(str).to_numpy()
    positive_train = train_labels == 1
    X_attack = X_train.loc[positive_train, event_features].copy()
    y_category = train_categories[positive_train]
    if len(X_attack) == 0:
        raise ValueError("No positive training events available for tier-2")
    if set(y_category) & {"Normal", "", "nan", "None"}:
        raise ValueError("Tier-2 target contains an invalid/benign category")
    categories = sorted(set(y_category.tolist()))
    if len(categories) < 2:
        raise ValueError("Tier-2 requires at least two attack categories")

    # Reuse the frozen tier-1 preprocessor; never fit a second preprocessor.
    X_attack_model = transform_for_model(stage1.preprocessor, X_attack, stage1.model_feature_columns)
    model = build_category_model(seed=seed, max_iter=max_iter)
    model.fit(X_attack_model, y_category)
    model_classes = [str(value) for value in model.classes_]
    if model_classes != categories:
        raise ValueError("Training categories differ from fitted classifier classes")

    # V_A/V_B are derived only from record_id using the A-frozen SHA256 rule.
    val_ids_list = ids_val["record_id"].astype(str).tolist()
    cohorts = np.asarray([validation_cohort(record_id) for record_id in val_ids_list], dtype=str)
    val_labels = val_truth["label"].to_numpy(dtype=int)
    val_categories = val_truth["attack_cat"].astype(str).to_numpy()
    unknown_validation_categories = sorted(set(val_categories[val_labels == 1]) - set(categories))
    if unknown_validation_categories:
        raise ValueError("Validation has attack categories absent from Train: " + ", ".join(unknown_validation_categories))

    X_val_model = transform_for_model(stage1.preprocessor, X_val.loc[:, event_features], stage1.model_feature_columns)
    predicted_categories, category_scores = top1_predictions(model, X_val_model)
    tier1_scores = stage1.predict_proba_df(X_val.loc[:, event_features]).to_numpy(dtype=float)
    tier1_flags = tier1_scores >= float(tier1_threshold)

    thresholds = [0.0, 0.25, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99]
    cohort_reports = {}
    for cohort in ("V_A", "V_B"):
        mask = cohorts == cohort
        attack_mask = mask & (val_labels == 1)
        all_attack_metrics = classification_metrics(
            val_categories[attack_mask], predicted_categories[attack_mask], categories
        )
        cohort_reports[cohort] = {
            "rows": int(mask.sum()),
            "attack_rows": int((mask & (val_labels == 1)).sum()),
            "benign_rows": int((mask & (val_labels == 0)).sum()),
            "category_metrics_all_true_attacks_offline": all_attack_metrics,
            "tier1_gated_metrics": _gated_metrics(
                val_labels[mask], val_categories[mask], tier1_flags[mask],
                predicted_categories[mask], categories,
            ),
            "final_test_accessed": False,
        }
        if cohort == "V_A":
            cohort_reports[cohort]["selective_score_curve_for_rag_review"] = _selective_curve(
                val_categories[mask], predicted_categories[mask], category_scores[mask],
                tier1_flags[mask], val_labels[mask], thresholds,
            )
        else:
            cohort_reports[cohort]["threshold_selection"] = "V_B is confirmation only; no threshold selection/curve is performed here."

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_dir = output_root / timestamp
    bundle_dir = run_dir / "bundle"
    bundle_dir.mkdir(parents=True, exist_ok=False)
    model_path = bundle_dir / "model.joblib"
    joblib.dump(model, model_path)

    stage1_manifest_path = stage1_bundle_dir / "manifest.json"
    stage1_preprocessor_path = stage1_bundle_dir / "preprocessor.joblib"
    stage1_dependency = {
        "model_version": stage1.model_version,
        "manifest_sha256": sha256_file(stage1_manifest_path),
        "preprocessor_sha256": sha256_file(stage1_preprocessor_path),
        "threshold": float(tier1_threshold),
        "threshold_source": "frozen_DEC04_t_R_override; tier1 unchanged",
    }
    source_paths = [ROOT / p for p in (
        "ml/attack_category.py", "ml/train_attack_category.py", "ml/features.py",
        "ml/preprocess.py", "ml/adapter.py", "data/load_dataset.py",
    ) if (ROOT / p).is_file()]
    metadata = {
        "model_version": "v1.0.0-B-tier2-attack-category-seed-42" if seed == 42 else f"v1.0.0-B-tier2-attack-category-seed-{seed}",
        "model_type": "HistGradientBoostingClassifier",
        "model_role": "second_stage_attack_category_classifier",
        "milestone": "v1.0.0-B-attack-category-experiment",
        "seed": seed,
        "preprocessing_version": stage1.preprocessing_version,
        "feature_schema_version": stage1.feature_schema_version,
        "event_feature_columns": event_features,
        "model_feature_columns": list(stage1.model_feature_columns),
        "categories": model_classes,
        "target_column": "attack_cat",
        "training_filter": "label == 1; attack_cat used only as y, never as X",
        "score_type": SCORE_TYPE,
        "score_semantics": "raw uncalibrated top-1 predict_proba score; not a calibrated probability",
        "model_config": model.get_params(deep=True),
        "training_rows": int(len(X_attack)),
        "training_category_counts": {category: int((y_category == category).sum()) for category in categories},
        "tier1_dependency": stage1_dependency,
        "category_query_threshold": None,
        "category_query_threshold_status": "pending_V_A_team_selection_and_V_B_confirmation",
        "final_test_accessed": False,
        "deployment_eligible": False,
    }
    metadata_path = bundle_dir / "metadata.json"
    write_json(metadata_path, metadata)

    source_hashes = {str(path.relative_to(ROOT)).replace("\\", "/"): sha256_file(path) for path in source_paths}
    receipt = {
        "model_identification": {
            "model_name": "SOC_Prediction_Component_B_Tier2_AttackCategory",
            "model_version": metadata["model_version"],
            "training_timestamp": utc_now(),
            "model_type": metadata["model_type"],
            "artifact_role": metadata["model_role"],
        },
        "dataset_provenance": {
            "dataset_name": "UNSW-NB15", "dataset_version": split_manifest["dataset_version"],
            "train_samples": int(len(X_train)), "train_attack_samples": int(len(X_attack)),
            "validation_samples": int(len(X_val)), "input_file_sha256": input_hashes,
            "split_manifest_provenance": split_manifest.get("_tier2_manifest_provenance"),
            "train_category_counts": metadata["training_category_counts"],
        },
        "tier1_dependency": stage1_dependency,
        "training_configuration": {
            "git_commit": git_value(["git", "rev-parse", "HEAD"], "unknown"),
            "working_tree_status": working_tree_status,
            "working_tree_changes": working_tree_changes,
            "random_seed": seed, "hyperparameters": metadata["model_config"],
            "class_weighting": "balanced", "environment": package_versions(),
            "source_sha256": source_hashes,
        },
        "evaluation_provenance": {
            "split": "validation_only", "V_A": cohort_reports["V_A"], "V_B": cohort_reports["V_B"],
            "V_A_role": "selection only", "V_B_role": "confirmation only",
            "final_test_accessed": False,
        },
    }
    receipt_path = bundle_dir / "training_receipt.json"
    write_json(receipt_path, receipt)

    manifest = {
        "manifest_format_version": 1,
        "milestone": metadata["milestone"],
        "artifact_role": metadata["model_role"],
        "model_version": metadata["model_version"],
        "preprocessing_version": metadata["preprocessing_version"],
        "dataset_version": split_manifest["dataset_version"],
        "split": {"training": "train_attack_rows_only", "validation_selection": "V_A", "validation_confirmation": "V_B", "final_test_accessed": False},
        "seed": seed,
        "model_type": metadata["model_type"],
        "model_config": metadata["model_config"],
        "event_feature_count": len(event_features), "model_feature_count": len(stage1.model_feature_columns),
        "event_feature_columns": event_features, "model_feature_columns": list(stage1.model_feature_columns),
        "forbidden_model_features": sorted(FORBIDDEN_FEATURES),
        "feature_schema_version": stage1.feature_schema_version,
        "score_type": SCORE_TYPE,
        "score_semantics": metadata["score_semantics"],
        "tier1_dependency": stage1_dependency,
        "category_query_threshold": None,
        "category_query_threshold_status": metadata["category_query_threshold_status"],
        "compatibility": {"runtime_integration": "pending C Prediction contract and D retrieval review", "deployment_eligible": False},
        "artifacts": {
            name: {"sha256": sha256_file(bundle_dir / name), "size_bytes": (bundle_dir / name).stat().st_size}
            for name in ("model.joblib", "metadata.json", "training_receipt.json")
        },
    }
    write_json(bundle_dir / "manifest.json", manifest)

    # Keep detailed evaluation separate from the frozen model manifest.
    report = {
        "status": "validation_experiment_not_accepted",
        "created_at_utc": utc_now(),
        "model_version": metadata["model_version"],
        "training_rows": int(len(X_attack)),
        "training_category_counts": metadata["training_category_counts"],
        "tier1_dependency": stage1_dependency,
        "validation_cohort_rule": "int(sha256(record_id.encode('utf-8')).hexdigest(), 16) % 2; even=V_A; odd=V_B",
        "cohorts": cohort_reports,
        "selective_threshold_selection": {
            "status": "pending_team_target_and_V_A_review",
            "selected_threshold": None,
            "reason": "No agreed minimum selective accuracy/coverage target was supplied; no threshold is invented.",
        },
        "runtime_integration": "not_enabled; waiting C contract and D retrieval query integration",
        "final_test_accessed": False,
        "deployment_eligible": False,
    }
    report_path = run_dir / "validation-report.json"
    write_json(report_path, report)
    prediction_path = run_dir / "validation-predictions.csv"
    pd.DataFrame({
        "record_id": val_ids_list, "cohort": cohorts, "label": val_labels,
        "attack_cat": val_categories, "tier1_score": tier1_scores,
        "tier1_flagged": tier1_flags.astype(int),
        "predicted_attack_category": predicted_categories,
        "top1_score": category_scores,
    }).to_csv(prediction_path, index=False)
    print(json.dumps({
        "status": report["status"], "run_dir": str(run_dir),
        "model_version": metadata["model_version"],
        "V_A": {"rows": cohort_reports["V_A"]["rows"], "attack_rows": cohort_reports["V_A"]["attack_rows"]},
        "V_B": {"rows": cohort_reports["V_B"]["rows"], "attack_rows": cohort_reports["V_B"]["attack_rows"]},
        "final_test_accessed": False,
    }, ensure_ascii=False))
    return run_dir


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=ROOT / "data/processed/unsw-dataset-v2")
    parser.add_argument("--stage1-bundle", type=Path, default=DEFAULT_STAGE1)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-iter", type=int, default=100)
    parser.add_argument("--tier1-threshold", type=float, default=DEFAULT_TIER1_THRESHOLD)
    args = parser.parse_args(argv)
    run_experiment(args.dataset_root, args.stage1_bundle, args.output_root,
                   seed=args.seed, max_iter=args.max_iter, tier1_threshold=args.tier1_threshold)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
