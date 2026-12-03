from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, auc, precision_recall_curve

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUN = ROOT / "runs/v0.2.0-B/20261123T051412018264Z"
DEFAULT_OUTPUT = ROOT / "ml/reports/v0.4.0-B"

ROLES = ("baseline", "candidate")
SEEDS = (42, 43, 44)
THRESHOLDS = tuple(round(0.10 + i * 0.05, 2) for i in range(17))
REFERENCE_THRESHOLD = 0.50
PROPOSED_THRESHOLDS = {"baseline": 0.55, "candidate": 0.60}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def safe_div(a: float, b: float):
    return float(a / b) if b else 0.0


def compute_metrics(labels, scores, threshold: float) -> dict:
    y = np.asarray(labels, dtype=int)
    s = np.asarray(scores, dtype=float)

    if y.ndim != 1 or s.ndim != 1 or len(y) != len(s) or len(y) == 0:
        raise ValueError("Labels and scores must be non-empty aligned arrays")
    if not np.isin(y, [0, 1]).all() or set(np.unique(y)) != {0, 1}:
        raise ValueError("Validation labels must contain both binary classes")
    if not np.isfinite(s).all() or ((s < 0) | (s > 1)).any():
        raise ValueError("Scores must be finite and in [0,1]")

    pred = (s >= threshold).astype(int)
    tp = int(((y == 1) & (pred == 1)).sum())
    fp = int(((y == 0) & (pred == 1)).sum())
    tn = int(((y == 0) & (pred == 0)).sum())
    fn = int(((y == 1) & (pred == 0)).sum())

    precision = safe_div(tp, tp + fp)
    recall = safe_div(tp, tp + fn)
    fpr = safe_div(fp, fp + tn)
    f1 = safe_div(2 * precision * recall, precision + recall)
    f2 = safe_div(5 * precision * recall, 4 * precision + recall)

    ap = float(average_precision_score(y, s))
    pr_precision, pr_recall, _ = precision_recall_curve(y, s)
    pr_auc = float(auc(pr_recall, pr_precision))

    return {
        "threshold": float(threshold),
        "n": int(len(y)),
        "positive_total": int(y.sum()),
        "negative_total": int((y == 0).sum()),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "fpr": fpr,
        "f1": f1,
        "f2": f2,
        "average_precision": ap,
        "pr_auc_trapezoid": pr_auc,
    }


def category_breakdown(labels, scores, categories, threshold: float) -> list[dict]:
    y = np.asarray(labels, dtype=int)
    s = np.asarray(scores, dtype=float)
    raw_categories = [str(value).strip() for value in categories]

    if not (len(y) == len(s) == len(raw_categories)):
        raise ValueError("Category data is not aligned with validation arrays")

    # Nhãn âm luôn thuộc lớp Normal; không diễn giải lại category nguồn.
    normalized = []
    for label, category in zip(y, raw_categories):
        if label == 0:
            normalized.append("Normal")
        elif not category or category.lower() in {"nan", "none"}:
            normalized.append("MISSING_ATTACK_CATEGORY")
        else:
            normalized.append(category)

    pred = (s >= threshold).astype(int)
    output = []

    for category in sorted(set(normalized)):
        mask = np.asarray([item == category for item in normalized])
        cy = y[mask]
        cp = pred[mask]

        positives = int((cy == 1).sum())
        negatives = int((cy == 0).sum())
        fn = int(((cy == 1) & (cp == 0)).sum())
        fp = int(((cy == 0) & (cp == 1)).sum())

        output.append({
            "attack_cat": category,
            "samples": int(mask.sum()),
            "positive_samples": positives,
            "negative_samples": negatives,
            "false_negatives": fn,
            "false_positives": fp,
            "recall": safe_div(positives - fn, positives) if positives else None,
            "fpr": safe_div(fp, negatives) if negatives else None,
        })

    return output


def error_frame(ids, labels, scores, categories, threshold):
    y = np.asarray(labels, dtype=int)
    s = np.asarray(scores, dtype=float)
    pred = (s >= threshold).astype(int)

    frame = pd.DataFrame({
        "record_id": list(ids),
        "label": y,
        "attack_cat": list(categories),
        "score": s,
        "binary_prediction": pred,
        "threshold": threshold,
    })

    frame["error_type"] = np.select(
        [(y == 1) & (pred == 0), (y == 0) & (pred == 1)],
        ["false_negative", "false_positive"],
        default="",
    )

    return frame[frame["error_type"] != ""].copy()


def validate_bundle(bundle_dir: Path, role: str, seed: int) -> dict:
    manifest_path = bundle_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if manifest.get("event_feature_count") != 43:
        raise ValueError(f"{role} seed {seed}: event feature count is not 43")
    if manifest.get("model_feature_count") != 43:
        raise ValueError(f"{role} seed {seed}: model feature count is not 43")

    artifact_hashes = {}
    for name, detail in manifest.get("artifacts", {}).items():
        artifact_path = bundle_dir / name
        if not artifact_path.is_file():
            raise FileNotFoundError(artifact_path)

        actual = sha256(artifact_path)
        expected = detail.get("sha256")
        if expected and actual != expected:
            raise ValueError(f"Bundle checksum mismatch: {role} seed {seed} {name}")
        artifact_hashes[name] = actual

    return {
        "model_version": manifest.get("model_version"),
        "preprocessing_version": manifest.get("preprocessing_version"),
        "dataset_version": manifest.get("dataset_version"),
        "event_feature_count": manifest.get("event_feature_count"),
        "model_feature_count": manifest.get("model_feature_count"),
        "model_feature_columns": manifest.get("model_feature_columns"),
        "event_feature_columns": manifest.get("event_feature_columns"),
        "bundle_manifest_sha256": sha256(manifest_path),
        "artifact_sha256": artifact_hashes,
    }


def analyze_run(root: Path = ROOT, run_dir: Path = DEFAULT_RUN,
                output_dir: Path = DEFAULT_OUTPUT) -> dict:
    root = Path(root)
    run_dir = Path(run_dir)
    output_dir = Path(output_dir)

    if output_dir.exists():
        raise FileExistsError(
            f"Output already exists: {output_dir}. "
            "Inspect it before choosing a new output location."
        )

    data_dir = root / "data/processed/unsw-dataset-v2"
    ids_path = data_dir / "validation_ids.csv"
    gt_path = data_dir / "validation_ground_truth.csv"
    split_path = data_dir / "split_manifest.json"
    experiment_path = run_dir / "experiment.json"

    for path in (ids_path, gt_path, split_path, experiment_path):
        if not path.is_file():
            raise FileNotFoundError(path)

    ids_df = pd.read_csv(ids_path, dtype={"record_id": str})
    gt_df = pd.read_csv(
        gt_path, dtype={"record_id": str}, keep_default_na=False
    )
    experiment = json.loads(experiment_path.read_text(encoding="utf-8"))
    split_manifest = json.loads(split_path.read_text(encoding="utf-8"))

    if "record_id" not in ids_df or not {"record_id", "label", "attack_cat"} <= set(gt_df):
        raise ValueError("Validation IDs/ground truth schema is invalid")

    ids = ids_df["record_id"].tolist()
    gt_ids = gt_df["record_id"].tolist()

    if len(ids) != len(set(ids)) or ids != gt_ids:
        raise ValueError("Validation IDs and ground truth are not unique/aligned")

    labels = pd.to_numeric(gt_df["label"], errors="raise").to_numpy(dtype=int)
    if set(np.unique(labels)) != {0, 1}:
        raise ValueError("Validation ground truth must contain both classes")

    categories = gt_df["attack_cat"].astype(str).tolist()
    n = len(ids)

    input_hashes = {
        "validation_ids.csv": sha256(ids_path),
        "validation_ground_truth.csv": sha256(gt_path),
        "split_manifest.json": sha256(split_path),
        "experiment.json": sha256(experiment_path),
    }

    if experiment.get("final_test_accessed") is True:
        raise ValueError("Experiment indicates final Test was accessed")

    # Kiểm tra và phân tích đủ 6 model/seed trước khi tạo output.
    result_models = {}
    source_files = {}
    source_bundles = {}

    for role in ROLES:
        for seed in SEEDS:
            key = f"{role}-seed-{seed}"
            bundle_dir = run_dir / "bundles" / role / f"seed-{seed}"
            report_path = run_dir / "reports" / role / f"seed-{seed}.json"
            score_path = run_dir / "predictions" / role / f"seed-{seed}.csv"

            for path in (report_path, score_path):
                if not path.is_file():
                    raise FileNotFoundError(path)

            source_report = json.loads(report_path.read_text(encoding="utf-8"))
            if source_report.get("final_test_accessed") is True:
                raise ValueError(f"{key}: source report says final Test was accessed")

            score_df = pd.read_csv(score_path, dtype={"record_id": str})
            if not {"record_id", "score"} <= set(score_df.columns):
                raise ValueError(f"{key}: invalid score CSV columns")
            if score_df["record_id"].tolist() != ids:
                raise ValueError(f"{key}: score IDs do not align with Validation")
            if not score_df["record_id"].is_unique:
                raise ValueError(f"{key}: duplicate score IDs")

            scores = pd.to_numeric(score_df["score"], errors="raise").to_numpy(float)
            if not np.isfinite(scores).all() or ((scores < 0) | (scores > 1)).any():
                raise ValueError(f"{key}: non-finite/out-of-range scores")

            bundle_info = validate_bundle(bundle_dir, role, seed)
            report_hash = sha256(report_path)
            score_hash = sha256(score_path)

            ref = compute_metrics(labels, scores, REFERENCE_THRESHOLD)
            proposed_threshold = PROPOSED_THRESHOLDS[role]
            proposed = compute_metrics(labels, scores, proposed_threshold)

            sweep = [
                compute_metrics(labels, scores, threshold)
                for threshold in THRESHOLDS
            ]

            categories_ref = category_breakdown(
                labels, scores, categories, REFERENCE_THRESHOLD
            )
            categories_proposed = category_breakdown(
                labels, scores, categories, proposed_threshold
            )

            errors = error_frame(
                ids, labels, scores, categories, proposed_threshold
            )
            fp = errors[errors["error_type"] == "false_positive"]
            fn = errors[errors["error_type"] == "false_negative"]

            result_models[key] = {
                "role": role,
                "seed": seed,
                "model": bundle_info,
                "source_report": {
                    "path": str(report_path.resolve().relative_to(root.resolve())),
                    "sha256": report_hash,
                },
                "source_score_csv": {
                    "path": str(score_path.resolve().relative_to(root.resolve())),
                    "sha256": score_hash,
                },
                "validation_rows": n,
                "reference_threshold_0_50": ref,
                "historical_proposal": {
                    "threshold": proposed_threshold,
                    "approval_status": "not_DEC04_approved",
                    "metrics": proposed,
                },
                "threshold_sweep": sweep,
                "attack_category_reference": categories_ref,
                "attack_category_historical_proposal": categories_proposed,
                "error_counts_historical_proposal": {
                    "false_positives": int(len(fp)),
                    "false_negatives": int(len(fn)),
                },
            }

            source_files[key] = (report_path, score_path)
            source_bundles[key] = bundle_dir

    # So sánh paired trên cùng threshold 0.50, không chọn winner.
    paired = {}
    metric_names = (
        "precision", "recall", "fpr", "f1", "f2",
        "average_precision", "pr_auc_trapezoid",
    )

    for seed in SEEDS:
        baseline = result_models[f"baseline-seed-{seed}"]["reference_threshold_0_50"]
        candidate = result_models[f"candidate-seed-{seed}"]["reference_threshold_0_50"]
        paired[str(seed)] = {
            "same_validation_cohort": True,
            "same_reference_threshold": REFERENCE_THRESHOLD,
            "baseline": baseline,
            "candidate": candidate,
            "candidate_minus_baseline": {
                name: candidate[name] - baseline[name]
                for name in metric_names
            },
            "winner": None,
            "selection_status": "blocked_DEC04",
        }

    role_averages = {}
    for role in ROLES:
        rows = [
            result_models[f"{role}-seed-{seed}"]["historical_proposal"]["metrics"]
            for seed in SEEDS
        ]
        role_averages[role] = {
            "threshold": PROPOSED_THRESHOLDS[role],
            "status": "historical_validation_proposal_not_approved",
            "seed_count": len(rows),
            "means_across_seeds_same_validation_cohort": {
                name: float(np.mean([row[name] for row in rows]))
                for name in metric_names
            },
            "per_seed": {
                str(seed): result_models[f"{role}-seed-{seed}"]["historical_proposal"]["metrics"]
                for seed in SEEDS
            },
        }

    try:
        source_commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True
        ).strip()
    except Exception:
        source_commit = "unavailable"

    analysis = {
        "milestone": "v0.4.0-B",
        "task": "Khóa model và policy",
        "status": "development_error_analysis_completed_selection_blocked",
        "source_commit": source_commit,
        "source_experiment": str(experiment_path.resolve().relative_to(root.resolve())),
        "experiment_run_id": run_dir.name,
        "dataset_version": split_manifest.get("dataset_version"),
        "validation_cohort": {
            "n": n,
            "positive": int(labels.sum()),
            "negative": int((labels == 0).sum()),
            "ids_unique": True,
            "ground_truth_unique": True,
            "ids_ground_truth_order_aligned": True,
            "score_exports_all_aligned": True,
            "ids_sha256": input_hashes["validation_ids.csv"],
            "ground_truth_sha256": input_hashes["validation_ground_truth.csv"],
        },
        "input_sha256": input_hashes,
        "analysis_convention": {
            "positive_label": 1,
            "negative_label": 0,
            "prediction_rule_for_diagnostics": "score >= threshold",
            "score_semantics": "uncalibrated predict_proba for binary class 1",
            "reference_threshold": REFERENCE_THRESHOLD,
            "historical_proposal_thresholds": PROPOSED_THRESHOLDS,
            "historical_thresholds_are_approved": False,
            "final_test_accessed": False,
        },
        "models": result_models,
        "paired_comparison_at_common_threshold_0_50": paired,
        "historical_proposal_averages": role_averages,
        "decision_status": {
            "DEC01": "open_in_shared_decision_record",
            "DEC04": "open",
            "winner": None,
            "production_threshold": None,
            "policy_runtime_usable": False,
            "reason": "A+B and C reviews/decisions remain required",
        },
        "known_limitations": [
            "All three seeds use the same Validation cohort; they are not independent cohorts.",
            "Threshold 0.55/0.60 is a historical proposal, not an approved production policy.",
            "No FPR cap, analyst K, ranking priority or three-state boundaries are approved.",
            "Error analysis is limited to development Validation outputs.",
            "No final Test labels or scores were used.",
        ],
    }

    # Tạo gói bàn giao sau khi toàn bộ đầu vào đã được xác minh.
    output_dir.mkdir(parents=True)
    validation_dir = output_dir / "validation"
    (validation_dir / "scores").mkdir(parents=True)
    (validation_dir / "reports").mkdir(parents=True)
    # Create per-role export folders before copying reports and scores.
    for role_dir in ("baseline", "candidate"):
        (validation_dir / "scores" / role_dir).mkdir(parents=True, exist_ok=True)
        (validation_dir / "reports" / role_dir).mkdir(parents=True, exist_ok=True)
    (output_dir / "bundles").mkdir(parents=True)
    (output_dir / "comparisons").mkdir(parents=True)
    (output_dir / "errors").mkdir(parents=True)

    shutil.copy2(ids_path, validation_dir / "validation_ids.csv")
    shutil.copy2(gt_path, validation_dir / "validation_ground_truth.csv")
    shutil.copy2(split_path, validation_dir / "split_manifest.json")
    shutil.copy2(experiment_path, output_dir / "source-experiment.json")

    for role in ROLES:
        for seed in SEEDS:
            key = f"{role}-seed-{seed}"
            report_path, score_path = source_files[key]

            shutil.copytree(
                source_bundles[key],
                output_dir / "bundles" / role / f"seed-{seed}",
            )
            shutil.copy2(
                report_path,
                validation_dir / "reports" / role / f"seed-{seed}.json",
            )
            shutil.copy2(
                score_path,
                validation_dir / "scores" / role / f"seed-{seed}.csv",
            )

            comparison_src = run_dir / "comparisons" / f"seed-{seed}.json"
            if comparison_src.is_file():
                shutil.copy2(
                    comparison_src,
                    output_dir / "comparisons" / f"seed-{seed}.json",
                )

            scores_df = pd.read_csv(score_path, dtype={"record_id": str})
            scores = scores_df["score"].to_numpy(float)
            errors = error_frame(
                ids, labels, scores, categories, PROPOSED_THRESHOLDS[role]
            )

            error_dir = output_dir / "errors" / role
            error_dir.mkdir(parents=True, exist_ok=True)
            errors.to_csv(
                error_dir / f"seed-{seed}-errors-at-{PROPOSED_THRESHOLDS[role]:.2f}.csv",
                index=False,
                encoding="utf-8",
            )

    analysis_path = output_dir / "development-error-analysis.json"
    write_json(analysis_path, analysis)

    lines = [
        "# v0.4.0-B – Development error analysis",
        "",
        f"- Experiment: `{run_dir.name}`",
        f"- Dataset version: `{analysis['dataset_version']}`",
        f"- Validation N: {n:,}",
        f"- Positive: {int(labels.sum()):,}; negative: {int((labels == 0).sum()):,}",
        "- Six score exports align exactly with Validation IDs and ground truth.",
        "- All six bundles passed artifact checksum verification and contain 43/43 features.",
        "- Final Test was not accessed.",
        "",
        "## Per-model results",
        "",
        "| Model | Seed | Threshold | TP | FP | TN | FN | Recall | FPR | AP | PR-AUC |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    for role in ROLES:
        for seed in SEEDS:
            item = result_models[f"{role}-seed-{seed}"]
            metric = item["historical_proposal"]["metrics"]
            lines.append(
                f"| {role} | {seed} | {metric['threshold']:.2f} | "
                f"{metric['tp']} | {metric['fp']} | {metric['tn']} | {metric['fn']} | "
                f"{metric['recall']:.6f} | {metric['fpr']:.6f} | "
                f"{metric['average_precision']:.6f} | "
                f"{metric['pr_auc_trapezoid']:.6f} |"
            )

    lines.extend([
        "",
        "## Paired comparison at common threshold 0.50",
        "",
        "| Seed | Baseline Recall | Candidate Recall | Delta Recall | Baseline FPR | Candidate FPR |",
        "|---:|---:|---:|---:|---:|---:|",
    ])

    for seed in SEEDS:
        row = paired[str(seed)]
        b = row["baseline"]
        c = row["candidate"]
        lines.append(
            f"| {seed} | {b['recall']:.6f} | {c['recall']:.6f} | "
            f"{row['candidate_minus_baseline']['recall']:+.6f} | "
            f"{b['fpr']:.6f} | {c['fpr']:.6f} |"
        )

    lines.extend([
        "",
        "## Decision and limits",
        "",
        "- The common 0.50 threshold is diagnostic only.",
        "- Baseline 0.55 and Candidate 0.60 are historical Validation proposals, not approvals.",
        "- No winner is declared; selection remains `blocked_DEC04`.",
        "- Seeds share one Validation cohort and are not independent cohorts.",
        "- Recall@K is not evaluated because K and ranking priorities are not approved.",
        "- This package contains IDs, ground truth, six score exports, six model bundles, reports and error CSVs.",
        "",
        "## Error category details",
        "",
        "See `development-error-analysis.json` for category breakdowns at the reference and historical proposal thresholds.",
        "See `errors/` for record-level false-positive and false-negative exports.",
    ])

    (output_dir / "development-error-analysis.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )

    # Hash all packaged files except the manifest itself.
    packaged_files = []
    for path in sorted(output_dir.rglob("*")):
        if path.is_file() and path.name != "artifacts-manifest.json":
            packaged_files.append({
                "path": str(path.relative_to(output_dir)).replace("\\", "/"),
                "size_bytes": path.stat().st_size,
                "sha256": sha256(path),
            })

    manifest = {
        "format_version": 1,
        "milestone": "v0.4.0-B",
        "status": "development_artifacts_ready_for_review",
        "source_commit": source_commit,
        "source_run_id": run_dir.name,
        "dataset_version": split_manifest.get("dataset_version"),
        "validation_records": n,
        "model_count": 6,
        "feature_count": 43,
        "final_test_accessed": False,
        "decision_status": "blocked_DEC04",
        "files": packaged_files,
        "source_inputs": {
            name: {"path": str(path.resolve().relative_to(root.resolve())), "sha256": input_hashes[name]}
            for name, path in {
                "validation_ids.csv": ids_path,
                "validation_ground_truth.csv": gt_path,
                "split_manifest.json": split_path,
                "experiment.json": experiment_path,
            }.items()
        },
    }
    write_json(output_dir / "artifacts-manifest.json", manifest)

    total_bytes = sum(item["size_bytes"] for item in packaged_files)
    print("OUTPUT:", output_dir)
    print("VALIDATION N:", n)
    print("MODELS PACKAGED:", len(result_models))
    print("FILES PACKAGED:", len(packaged_files))
    print("PACKAGE SIZE MB:", round(total_bytes / 1024 / 1024, 2))
    print("DEC04:", "blocked")
    return analysis


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    try:
        analyze_run(ROOT, args.run_dir, args.output_dir)
    except Exception as exc:
        parser.exit(1, f"[ERROR] {type(exc).__name__}: {exc}\n")
