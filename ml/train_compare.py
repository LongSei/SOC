"""Train paired v0.2.0-B baseline/candidate models on train + validation only.

This command deliberately writes experiment artifacts under runs/ and never
mutates ml/bundle (the serving bundle used by the application). Threshold and
winner selection remain blocked until DEC04 is approved by A+B.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
import time
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data.load_dataset import load_split  # noqa: E402
from ml.features import transform_for_model  # noqa: E402
from ml.metrics import attack_recall_slices, binary_metrics  # noqa: E402
from ml.preprocess import Preprocessor  # noqa: E402
from ml.schema import validate_feature_columns  # noqa: E402
from ml.provenance import generate_training_receipt  # noqa: E402

REFERENCE_THRESHOLD = 0.5  # diagnostic only; not a DEC04-approved policy threshold
THRESHOLDS = tuple(round(x, 2) for x in np.arange(0.10, 0.901, 0.05))
REQUIRED_DATASET_FILES = (
    "split_manifest.json",
    "train_features.csv",
    "train_ids.csv",
    "train_ground_truth.csv",
    "validation_features.csv",
    "validation_ids.csv",
    "validation_ground_truth.csv",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False, default=str)
        stream.write("\n")


def package_versions() -> dict[str, str]:
    packages = ("numpy", "pandas", "scipy", "scikit-learn", "joblib", "threadpoolctl", "PyYAML")
    result = {"python": platform.python_version(), "platform": platform.platform()}
    for package in packages:
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            result[package] = "not-installed"
    return result


def parse_seeds(raw: str) -> list[int]:
    try:
        seeds = [int(piece.strip()) for piece in raw.split(",") if piece.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Seeds must be comma-separated integers") from exc
    if not seeds or len(seeds) != len(set(seeds)) or any(seed < 0 for seed in seeds):
        raise argparse.ArgumentTypeError("Provide unique non-negative seeds")
    return seeds


def validate_binary_labels(values: Any, name: str) -> np.ndarray:
    labels = np.asarray(values)
    if labels.ndim != 1 or len(labels) == 0 or not np.isin(labels, [0, 1]).all():
        raise ValueError(f"{name} must be a non-empty one-dimensional binary label array")
    labels = labels.astype(int, copy=False)
    if set(np.unique(labels).tolist()) != {0, 1}:
        raise ValueError(f"{name} must contain both classes 0 and 1")
    return labels


def record_ids(ids_frame: pd.DataFrame, expected_length: int) -> list[str]:
    if not isinstance(ids_frame, pd.DataFrame) or "record_id" not in ids_frame.columns:
        raise ValueError("Dataset loader must return an IDs DataFrame with record_id")
    if len(ids_frame) != expected_length:
        raise ValueError("Feature/label/ID row counts do not align")
    ids = ids_frame["record_id"].astype(str).tolist()
    if any(not value.strip() or value.lower() in {"nan", "none"} for value in ids):
        raise ValueError("record_id contains an empty or null value")
    if len(ids) != len(set(ids)):
        raise ValueError("record_id must be unique within a split")
    return ids


def ranking_at_k(labels: Any, scores: Any, ids: list[str], ks: list[int]) -> dict[str, Any]:
    """Provisional score-only ranking; deliberately not the DEC04 final ranking."""
    y = validate_binary_labels(labels, "ranking labels")
    values = np.asarray(scores, dtype=float)
    if values.ndim != 1 or len(values) != len(y) or not np.isfinite(values).all():
        raise ValueError("Ranking scores must be finite and aligned with labels")
    if len(ids) != len(y) or len(ids) != len(set(ids)):
        raise ValueError("Ranking IDs must be unique and aligned with labels")
    n = len(y)
    if not ks:
        return {
            "status": "blocked_no_approved_k",
            "n": n,
            "positive_total": int(y.sum()),
            "ordering_rule": "score DESC, record_id ASC (provisional only)",
            "results": [],
        }
    if any(isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= n for k in ks):
        raise ValueError(f"Each K must be an integer in [1, N={n}]; K is never clamped")
    order = sorted(range(n), key=lambda index: (-float(values[index]), ids[index]))
    positive_total = int(y.sum())
    results = []
    for k in sorted(set(ks)):
        hits = int(y[order[:k]].sum())
        results.append({
            "k": k,
            "n": n,
            "positive_total": positive_total,
            "positive_in_top_k": hits,
            "precision_at_k": hits / k,
            "recall_at_k": (hits / positive_total) if positive_total else None,
            "unused_budget": 0,
        })
    return {
        "status": "provisional_not_dec04",
        "n": n,
        "positive_total": positive_total,
        "ordering_rule": "score DESC, record_id ASC (provisional only; no C priority yet)",
        "results": results,
    }


def threshold_report(labels: np.ndarray, scores: np.ndarray, categories: np.ndarray) -> list[dict[str, Any]]:
    results = []
    for threshold in THRESHOLDS:
        metrics = binary_metrics(labels, scores, threshold)
        predictions = (scores >= threshold).astype(int)
        results.append({
            "threshold": threshold,
            "metrics": metrics,
            "rare_attack_category_slices": attack_recall_slices(labels, predictions, categories),
        })
    return results


def estimator_pair(seed: int, candidate_max_iter: int) -> dict[str, HistGradientBoostingClassifier]:
    # Baseline reproduces the existing declared HGB settings. Candidate changes
    # learning rate, iteration budget and L2; both use the same feature matrix.
    return {
        "baseline": HistGradientBoostingClassifier(
            max_iter=100,
            learning_rate=0.1,
            max_leaf_nodes=31,
            l2_regularization=0.0,
            random_state=seed,
            class_weight="balanced",
        ),
        "candidate": HistGradientBoostingClassifier(
            max_iter=candidate_max_iter,
            learning_rate=0.05,
            max_leaf_nodes=31,
            l2_regularization=1.0,
            random_state=seed,
            class_weight="balanced",
        ),
    }


def verify_dataset_inputs(dataset_root: Path) -> tuple[dict[str, str], dict[str, Any]]:
    missing = [name for name in REQUIRED_DATASET_FILES if not (dataset_root / name).is_file()]
    if missing:
        raise FileNotFoundError(
            "Missing required train/validation protocol files: " + ", ".join(missing)
        )
    hashes = {name: sha256_file(dataset_root / name) for name in REQUIRED_DATASET_FILES}
    split_manifest = json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8"))
    if not split_manifest.get("dataset_version"):
        raise ValueError("split_manifest.json is missing dataset_version")
    return hashes, split_manifest


def _artifact_manifest(bundle_dir: Path, *, role: str, seed: int,
                        model_version: str, preprocessing_version: str,
                        dataset_version: str, split_manifest_sha256: str,
                        input_features: list[str], model_features: list[str],
                        model_config: dict[str, Any]) -> dict[str, Any]:
    artifact_names = ("model.joblib", "preprocessor.joblib", "metadata.json", "training_receipt.json")
    artifacts = {
        name: {"sha256": sha256_file(bundle_dir / name), "size_bytes": (bundle_dir / name).stat().st_size}
        for name in artifact_names
    }
    schema_payload = json.dumps({"event_features": input_features, "model_features": model_features}, separators=(",", ":"), ensure_ascii=False)
    feature_schema_sha256 = hashlib.sha256(schema_payload.encode("utf-8")).hexdigest()
    policy_proposal_path = ROOT / "ml" / "policy.v0.2.0.proposed.json"
    return {
        "manifest_format_version": 1,
        "milestone": "v0.3.0-B",
        "artifact_role": role,
        "model_version": model_version,
        "preprocessing_version": preprocessing_version,
        "dataset_version": dataset_version,
        "split_manifest_sha256": split_manifest_sha256,
        "split": {"training": "train", "threshold_evaluation": "validation", "final_test_accessed": False},
        "seed": seed,
        "model_type": "HistGradientBoostingClassifier",
        "model_config": model_config,
        "event_feature_count": len(input_features),
        "model_feature_count": len(model_features),
        "event_feature_columns": input_features,
        "model_feature_columns": model_features,
        "excluded_from_model_features": [name for name in input_features if name not in model_features],
        "prediction_contract_version": "1.0.0",
        "event_schema_version": "1.0.0",
        "feature_schema_version": f"unsw-nb15-v{dataset_version}-{len(input_features)}f",
        "score_type": "uncalibrated_predict_proba",
        "score_semantics": "uncalibrated predict_proba for binary class 1; not calibrated attack probability or business severity",
        "threshold_selection": {
            "status": "blocked_DEC04",
            "selected_threshold": None,
            "source_split": "validation",
            "reason": "A+B have not approved DEC04 selection objective and boundary semantics",
        },
        "policy": {
            "status": "proposed",
            "policy_version": "v0.2.0-proposed",
            "proposal_sha256": sha256_file(policy_proposal_path) if policy_proposal_path.is_file() else None,
        },
        "compatibility": {
            "prediction_contract_version": "1.0.0",
            "event_feature_count": len(input_features),
            "model_feature_count": len(model_features),
            "model_feature_schema_sha256": feature_schema_sha256,
            "policy_version": "v0.2.0-proposed",
            "runtime_usable": False,
        },
        "artifacts": artifacts,
    }


def save_model_bundle(bundle_dir: Path, *, role: str, seed: int,
                      model: HistGradientBoostingClassifier, preprocessor: Preprocessor,
                      model_version: str, preprocessing_version: str,
                      dataset_info: dict[str, Any], config: dict[str, Any],
                      eval_info: dict[str, Any], dataset_version: str,
                      split_manifest_sha256: str, input_features: list[str],
                      model_features: list[str]) -> dict[str, Any]:
    bundle_dir.mkdir(parents=True, exist_ok=False)
    joblib.dump(model, bundle_dir / "model.joblib")
    joblib.dump(preprocessor, bundle_dir / "preprocessor.joblib")
    metadata = {
        "model_version": model_version,
        "preprocessing_version": preprocessing_version,
        "event_schema_version": "1.0.0",
        "feature_schema_version": f"unsw-nb15-v{dataset_version}-{len(input_features)}f",
        "event_feature_columns": input_features,
        "model_feature_columns": model_features,
        "score_type": "uncalibrated_predict_proba",
        "algorithm": "HistGradientBoostingClassifier",
        "model_role": role,
        "seed": seed,
        "model_config": config,
        "threshold": None,
        "threshold_selection_status": "blocked_DEC04",
        "score_semantics": "uncalibrated predict_proba for binary class 1",
        "evaluation": eval_info,
    }
    write_json(bundle_dir / "metadata.json", metadata)
    receipt = generate_training_receipt(
        model_version=model_version,
        output_dir=str(bundle_dir),
        dataset_info=dataset_info,
        config_info={
            "model_type": "HistGradientBoostingClassifier",
            "random_seed": seed,
            "hyperparameters": config,
            "class_weighting": "balanced",
        },
        eval_info=eval_info,
    )
    # The provenance helper writes receipt JSON with standard json; rewrite it
    # with strict finite JSON after adding role-specific context.
    receipt["model_identification"]["artifact_role"] = role
    receipt["model_identification"]["preprocessing_version"] = preprocessing_version
    receipt["training_configuration"]["dependencies"] = package_versions()
    receipt["training_configuration"]["source_sha256"] = {
        name: sha256_file(ROOT / name)
        for name in ("ml/train_compare.py", "ml/preprocess.py", "ml/features.py", "ml/metrics.py", "ml/provenance.py")
        if (ROOT / name).is_file()
    }
    receipt_path = bundle_dir / "training_receipt.json"
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False, default=str) + "\n", encoding="utf-8")
    manifest = _artifact_manifest(
        bundle_dir, role=role, seed=seed, model_version=model_version,
        preprocessing_version=preprocessing_version, dataset_version=dataset_version,
        split_manifest_sha256=split_manifest_sha256, input_features=input_features,
        model_features=model_features, model_config=config,
    )
    write_json(bundle_dir / "manifest.json", manifest)
    return manifest


def run_experiment(dataset_root: Path, output_root: Path, seeds: list[int], ranking_ks: list[int],
                   candidate_max_iter: int) -> Path:
    dataset_root = Path(dataset_root)
    output_root = Path(output_root)
    if candidate_max_iter <= 100:
        raise ValueError("candidate_max_iter must be > 100 to differ from the current baseline")
    input_hashes, split_manifest = verify_dataset_inputs(dataset_root)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_dir = output_root / timestamp
    run_dir.mkdir(parents=True, exist_ok=False)

    X_train, y_train_raw, train_ids_frame = load_split(dataset_root, "train", with_labels=True)
    X_val, y_val_raw, val_ids_frame = load_split(dataset_root, "validation", with_labels=True)
    y_train = validate_binary_labels(y_train_raw, "training labels")
    y_val = validate_binary_labels(y_val_raw, "validation labels")
    train_ids = record_ids(train_ids_frame, len(X_train))
    val_ids = record_ids(val_ids_frame, len(X_val))

    truth = pd.read_csv(dataset_root / "validation_ground_truth.csv", keep_default_na=False)
    if "record_id" not in truth.columns or "attack_cat" not in truth.columns:
        raise ValueError("validation_ground_truth.csv must contain record_id and attack_cat")
    if not truth["record_id"].astype(str).tolist() == val_ids:
        raise ValueError("Validation ground truth record_id order does not align with validation IDs")
    categories = truth["attack_cat"].astype(str).to_numpy()

    # Schema chu?n l?y t? manifest A, kh?ng suy lu?n ch? t? s? l??ng c?t.
    event_input_features = validate_feature_columns(
        split_manifest.get("feature_columns")
    )

    for split_name, frame in (("train", X_train), ("validation", X_val)):
        if frame.columns.duplicated().any():
            raise ValueError(f"{split_name} contains duplicate feature columns")

        if set(frame.columns) != set(event_input_features):
            missing = sorted(set(event_input_features) - set(frame.columns))
            extra = sorted(set(frame.columns) - set(event_input_features))
            raise ValueError(
                f"{split_name} feature schema mismatch; "
                f"missing={missing}, extra={extra}"
            )

    X_train = X_train.loc[:, event_input_features].copy()
    X_val = X_val.loc[:, event_input_features].copy()
    model_source_features = list(event_input_features)

    dataset_info = {
        "dataset_name": "UNSW-NB15",
        "dataset_version": split_manifest["dataset_version"],
        "train_samples": len(X_train),
        "validation_samples": len(X_val),
        "training_label_counts": {str(int(k)): int(v) for k, v in pd.Series(y_train).value_counts().items()},
        "validation_label_counts": {str(int(k)): int(v) for k, v in pd.Series(y_val).value_counts().items()},
        "positive_class": 1,
        "positive_class_description": "malicious/attack",
        "input_file_sha256": input_hashes,
    }

    run_records = []
    for seed in seeds:
        preprocessor = Preprocessor(
            forbidden_columns=Preprocessor.EVENT_43_FORBIDDEN_COLUMNS
        )
        preprocessor.fit(X_train)  # fit train-only once; shared by paired models for this seed
        X_train_model = transform_for_model(preprocessor, X_train)
        model_features = list(X_train_model.columns)
        X_val_model = transform_for_model(preprocessor, X_val, model_features)
        estimators = estimator_pair(seed, candidate_max_iter)
        pair_results: dict[str, dict[str, Any]] = {}

        for role, estimator in estimators.items():
            started_at = utc_now()
            started = time.perf_counter()
            estimator.fit(X_train_model, y_train)
            training_seconds = time.perf_counter() - started
            scores = estimator.predict_proba(X_val_model)[:, list(estimator.classes_).index(1)].astype(float)
            if not np.isfinite(scores).all() or ((scores < 0) | (scores > 1)).any():
                raise ValueError(f"{role} produced invalid validation scores")
            sweep = threshold_report(y_val, scores, categories)
            ranking = ranking_at_k(y_val, scores, val_ids, ranking_ks)
            reference_metrics = binary_metrics(y_val, scores, REFERENCE_THRESHOLD)
            model_config = estimator.get_params(deep=True)
            model_version = f"v0.3.0-{role}-seed-{seed}"
            preprocessing_version = "preproc-v0.3.0-a-v2-43f"
            eval_info = {
                "split": "validation",
                "reference_threshold": REFERENCE_THRESHOLD,
                "reference_threshold_is_selection": False,
                "reference_metrics": reference_metrics,
                "threshold_sweep": sweep,
                "threshold_selection_status": "blocked_DEC04",
                "ranking": ranking,
                "rare_attack_category_slices_thresholds": [row["threshold"] for row in sweep],
                "final_test_accessed": False,
            }
            model_dir = run_dir / "bundles" / role / f"seed-{seed}"
            manifest = save_model_bundle(
                model_dir, role=role, seed=seed, model=estimator, preprocessor=preprocessor,
                model_version=model_version, preprocessing_version=preprocessing_version,
                dataset_info=dataset_info,
                config={key: value for key, value in model_config.items()},
                eval_info=eval_info, dataset_version=split_manifest["dataset_version"],
                split_manifest_sha256=input_hashes["split_manifest.json"],
                input_features=event_input_features, model_features=model_features,
            )
            score_path = run_dir / "predictions" / role / f"seed-{seed}.csv"
            score_path.parent.mkdir(parents=True, exist_ok=True)
            pd.DataFrame({"record_id": val_ids, "score": scores}).to_csv(score_path, index=False)
            report = {
                "status": "validation_development_not_accepted",
                "milestone": "v0.3.0-B",
                "role": role,
                "seed": seed,
                "started_at_utc": started_at,
                "completed_at_utc": utc_now(),
                "training_seconds": training_seconds,
                "dataset_version": split_manifest["dataset_version"],
                "input_file_sha256": input_hashes,
                "split": "train_fit_validation_evaluate",
                "train_samples": len(X_train),
                "validation_samples": len(X_val),
                "feature_schema": {
                    "event_input_count": len(event_input_features),
                    "model_source_count": len(model_source_features),
                    "model_input_count": len(model_features),
                    "event_input_columns": event_input_features,
                    "model_source_columns": model_source_features,
                    "model_feature_columns": model_features,
                    "excluded_from_model_features": [name for name in event_input_features if name not in model_features],
                },
                "model_version": model_version,
                "preprocessing_version": preprocessing_version,
                "model_config": model_config,
                "environment": package_versions(),
                "bundle_manifest_sha256": sha256_file(model_dir / "manifest.json"),
                "validation_scores_file": str(score_path.relative_to(run_dir)),
                "validation_scores_sha256": sha256_file(score_path),
                "reference_metrics": reference_metrics,
                "threshold_sweep": sweep,
                "ranking": ranking,
                "threshold_selection": {"status": "blocked_DEC04", "selected_threshold": None, "source": "validation"},
                "winner_selection": {"status": "blocked_DEC04", "winner": None},
                "final_test_accessed": False,
                "release_acceptance": False,
            }
            report_path = run_dir / "reports" / role / f"seed-{seed}.json"
            write_json(report_path, report)
            pair_results[role] = {
                "report": str(report_path.relative_to(run_dir)),
                "report_sha256": sha256_file(report_path),
                "model_version": model_version,
                "reference_metrics": reference_metrics,
                "threshold_sweep": sweep,
                "ranking": ranking,
                "ranking_status": ranking["status"],
                "bundle_manifest_sha256": sha256_file(model_dir / "manifest.json"),
                "model_artifact_sha256": manifest["artifacts"]["model.joblib"]["sha256"],
            }

        baseline_metrics = pair_results["baseline"]["reference_metrics"]
        candidate_metrics = pair_results["candidate"]["reference_metrics"]
        delta_fields = ("precision", "recall", "fpr", "f1", "f2", "average_precision", "pr_auc_trapezoid")
        deltas = {
            field: (candidate_metrics[field] - baseline_metrics[field]
                    if isinstance(candidate_metrics.get(field), (int, float))
                    and isinstance(baseline_metrics.get(field), (int, float)) else None)
            for field in delta_fields
        }
        comparison = {
            "status": "paired_validation_comparison_not_selected",
            "seed": seed,
            "same_train_split": True,
            "same_validation_cohort": True,
            "same_preprocessor_fit_on_train": True,
            "same_feature_projection": True,
            "reference_threshold": REFERENCE_THRESHOLD,
            "reference_threshold_is_selection": False,
            "baseline": {
                "report": pair_results["baseline"]["report"],
                "report_sha256": pair_results["baseline"]["report_sha256"],
                "metrics": baseline_metrics,
                "threshold_sweep": pair_results["baseline"]["threshold_sweep"],
                "ranking": pair_results["baseline"]["ranking"],
            },
            "candidate": {
                "report": pair_results["candidate"]["report"],
                "report_sha256": pair_results["candidate"]["report_sha256"],
                "metrics": candidate_metrics,
                "threshold_sweep": pair_results["candidate"]["threshold_sweep"],
                "ranking": pair_results["candidate"]["ranking"],
            },
            "candidate_minus_baseline_at_reference_threshold": deltas,
            "winner": None,
            "selection_status": "blocked_DEC04",
            "final_test_accessed": False,
            "release_acceptance": False,
        }
        comparison_path = run_dir / "comparisons" / f"seed-{seed}.json"
        write_json(comparison_path, comparison)
        run_records.append({
            "seed": seed,
            "same_train_validation_protocol": True,
            "same_preprocessor_fit_on_train": True,
            "baseline": pair_results["baseline"],
            "candidate": pair_results["candidate"],
            "comparison": str(comparison_path.relative_to(run_dir)),
            "comparison_sha256": sha256_file(comparison_path),
            "candidate_minus_baseline_at_reference_threshold": deltas,
            "winner": None,
            "selection_status": "blocked_DEC04",
        })

    summary = {
        "status": "paired_validation_runs_completed_not_accepted",
        "milestone": "v0.3.0-B",
        "created_at_utc": utc_now(),
        "dataset_version": split_manifest["dataset_version"],
        "dataset_root": str(dataset_root),
        "input_file_sha256": input_hashes,
        "seeds": seeds,
        "candidate_max_iter": candidate_max_iter,
        "run_records": run_records,
        "fairness_controls": {
            "same_train_split": True,
            "same_validation_split": True,
            "same_preprocessor_fit_only_on_train": True,
            "same_model_feature_projection": True,
            "all_seed_results_retained": True,
            "final_test_loaded_or_used": False,
        },
        "selection": {
            "status": "blocked_DEC04",
            "winner": None,
            "threshold": None,
            "reason": "A+B have not approved positive class/ranking N-K/score direction/tie-break/selection rule.",
        },
        "known_limitations": [
            "Thứ tự xếp hạng hiện chỉ dựa trên điểm số; chưa áp dụng thứ tự ưu tiên cuối cùng của C và giá trị N/K được phê duyệt.",
            "Thí nghiệm ghép cặp sử dụng cùng 43 đặc trưng đầu vào v2 cho Baseline và Candidate. Bundle serving lịch sử gồm 37 đặc trưng là tạo tác riêng, không được dùng làm Baseline của thí nghiệm.",
            "Việc quét ngưỡng hỗ trợ xem xét DEC04; lượt chạy này không chọn ngưỡng cuối cùng.",
            "Lệnh này không đọc dữ liệu Test cuối cùng và không tạo policy dùng trong production.",
        ],
        "release_acceptance": False,
    }
    write_json(run_dir / "experiment.json", summary)
    return run_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=ROOT / "data/processed/unsw-dataset-v2")
    parser.add_argument("--output-root", type=Path, default=ROOT / "runs/v0.3.0-B")
    parser.add_argument("--seeds", type=str, default="42", help="Comma-separated unique seeds; all results are retained")
    parser.add_argument("--ranking-k", type=int, nargs="*", default=[], help="Optional provisional score-only K values; must be 1..N")
    parser.add_argument("--candidate-max-iter", type=int, default=200)
    args = parser.parse_args(argv)
    try:
        seeds = parse_seeds(args.seeds)
        run_dir = run_experiment(args.dataset_root, args.output_root, seeds, args.ranking_k, args.candidate_max_iter)
    except Exception as exc:
        parser.exit(1, f"[ERROR] {type(exc).__name__}: {exc}\n")
    print(json.dumps({"status": "completed_not_accepted", "output": str(run_dir), "seeds": seeds,
                      "release_acceptance": False}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
