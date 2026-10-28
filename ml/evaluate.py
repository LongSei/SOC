"""Báo cáo validation của bundle đã khóa; không train, chọn ngưỡng hoặc đọc final test."""
import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform

import pandas as pd

from data.load_dataset import load_split
from ml.adapter import PredictionAdapter
from ml.metrics import attack_recall_slices, binary_metrics

ROOT = Path(__file__).resolve().parents[1]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validation_report(dataset_root, bundle_dir, fpr_max_alpha=None):
    if fpr_max_alpha is not None and not 0 <= fpr_max_alpha <= 1:
        raise ValueError("FPR target must be in [0,1]")
    dataset_root, bundle_dir = Path(dataset_root), Path(bundle_dir)
    features, labels, ids = load_split(dataset_root, "validation", with_labels=True)
    truth = pd.read_csv(dataset_root / "validation_ground_truth.csv", keep_default_na=False)
    if not truth.record_id.equals(ids.record_id):
        raise ValueError("Ground-truth IDs do not align")
    adapter = PredictionAdapter(bundle_dir)
    scores = adapter.predict_proba_df(features).to_numpy()
    metrics = binary_metrics(labels, scores, adapter.threshold)
    preds = scores >= adapter.threshold
    dataset_manifest = json.loads((dataset_root / "split_manifest.json").read_text())
    columns = list(adapter.model.feature_names_in_)
    relative_sources = ["ml/adapter.py", "ml/features.py", "ml/preprocess.py", "ml/metrics.py", "ml/evaluate.py"]
    return {
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(), "split": "validation",
        "model_version": adapter.model_version, "preprocessing_version": adapter.preprocessing_version,
        "threshold_selection": "unchanged value from existing bundle metadata; not tuned in this run",
        "dataset_version": dataset_manifest["dataset_version"],
        "split_manifest_sha256": sha256(dataset_root / "split_manifest.json"),
        "input_artifacts": {f"validation_{suffix}.csv": sha256(dataset_root / f"validation_{suffix}.csv")
                            for suffix in ["features", "ids", "ground_truth"]},
        "bundle_sha256": {name: sha256(bundle_dir / name)
                          for name in ["model.joblib", "preprocessor.joblib", "metadata.json"]},
        "source_sha256": {p: sha256(ROOT / p) for p in relative_sources},
        "model_feature_columns": columns,
        "unused_A_feature_columns": [p for p in features.columns if p not in columns],
        "environment": {"python": platform.python_version(), **{p: version(p) for p in
                        ["numpy", "pandas", "scipy", "scikit-learn", "joblib", "threadpoolctl", "pyarrow", "PyYAML"]}},
        "metrics": metrics,
        "metric_definitions": {"average_precision": "sklearn average_precision_score; non-interpolated AP",
                               "pr_auc_trapezoid": "precision_recall_curve then trapezoidal auc on reversed recall/precision",
                               "zero_denominators": "null (not evaluated), not fabricated as 0 or 1"},
        "attack_recall_slices": attack_recall_slices(labels, preds, truth.attack_cat),
        "slice_interval": "95% Wilson binomial interval; descriptive validation slices, not a future-performance guarantee",
        "fpr_max_alpha": fpr_max_alpha,
        "fpr_target_status": ("not_assessed" if fpr_max_alpha is None else
                              ("pass" if metrics["fpr"] is not None and metrics["fpr"] <= fpr_max_alpha else "fail")),
        "pending": ["baseline/candidate comparison", "ranking: N/K and policy protocol not confirmed",
                    "locked final-test evaluation", "producer/consumer review and milestone acceptance"],
        "milestone_accepted": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=ROOT / "data/processed/unsw-dataset-v2")
    parser.add_argument("--bundle-dir", type=Path, default=ROOT / "ml/bundle")
    parser.add_argument("--fpr-max-alpha", type=float, help="Only supply a documented, agreed target; no default 5%%")
    default_output = ROOT / "runs" / ("ml-validation-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    parser.add_argument("--output", type=Path, default=default_output)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output exists; choose a new report path")
    report = validation_report(args.dataset_root, args.bundle_dir, args.fpr_max_alpha)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"split": report["split"], "metrics": report["metrics"], "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
