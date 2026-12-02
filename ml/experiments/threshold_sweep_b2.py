#!/usr/bin/env python3
"""B-2 baseline 43-feature threshold sweep on frozen V_A/V_B validation split.

Reads validation IDs/ground truth and baseline score exports for seeds 42/43/44.
Never reads test files, never selects a model, and never creates/runs a queue.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

SEEDS = (42, 43, 44)
RARE_CATEGORIES = ("Fuzzers", "Worms", "Shellcode", "Backdoor", "Analysis")
FPR_LEVELS = (0.001, 0.0025, 0.005, 0.01)
T_R_TARGET = 0.998
T_R_VB_TARGET = 0.995
T_H_RECALL_TARGET = 0.90
Z95 = 1.959963984540054


def sha256_file(path: Path) -> str:
    """Hash exact file bytes; retain for CSVs, bundles, and score artifacts."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_file_lf_normalized(path: Path) -> str:
    """Hash text after normalizing CRLF and CR line endings to LF."""
    content = path.read_bytes()
    content = content.replace(b"\r\n", b"\n")
    content = content.replace(b"\r", b"\n")
    return hashlib.sha256(content).hexdigest()


def manifest_hash_matches_canonical(source_sha: Any, canonical_sha: str) -> bool:
    """Compare recorded source digest without rewriting or guessing its provenance."""
    return (
        isinstance(source_sha, str)
        and isinstance(canonical_sha, str)
        and len(source_sha) == 64
        and source_sha.lower() == canonical_sha.lower()
    )


def all_source_manifest_hashes_match_canonical(
    source_hashes: list[Any], canonical_sha: str
) -> bool:
    """True only when every supplied source digest matches the canonical digest."""
    return bool(source_hashes) and all(
        manifest_hash_matches_canonical(value, canonical_sha)
        for value in source_hashes
    )


def wilson(successes: int, trials: int) -> tuple[float | None, float | None]:
    if trials <= 0:
        return None, None
    p = successes / trials
    z2 = Z95 * Z95
    den = 1.0 + z2 / trials
    center = (p + z2 / (2 * trials)) / den
    half = Z95 * math.sqrt((p * (1 - p) / trials) + (z2 / (4 * trials * trials))) / den
    return max(0.0, center - half), min(1.0, center + half)


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def build_threshold_grid() -> list[float]:
    # Coarse lower range, dense upper range, and all specifically requested points.
    vals = [round(float(x), 6) for x in np.arange(0.50, 0.9000001, 0.01)]
    vals += [round(float(x), 6) for x in np.arange(0.90, 0.9900001, 0.005)]
    vals += [0.995, 0.999, 0.9999]
    vals += [0.90, 0.95, 0.98, 0.99]
    return sorted(set(v for v in vals if 0.5 <= v <= 0.9999))


def evaluate(scores: np.ndarray, y: np.ndarray, cats: np.ndarray, threshold: float,
             split: str, seed: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    pred = scores >= threshold
    pos = y == 1
    neg = y == 0
    tp = int(np.count_nonzero(pred & pos))
    fn = int(np.count_nonzero((~pred) & pos))
    fp = int(np.count_nonzero(pred & neg))
    tn = int(np.count_nonzero((~pred) & neg))
    p_lo, p_hi = wilson(tp, tp + fn)
    n_alert = tp + fp
    row = {
        "split": split,
        "seed": seed,
        "threshold": float(threshold),
        "samples": int(len(y)),
        "attack_support": int(pos.sum()),
        "benign_support": int(neg.sum()),
        "TP": tp,
        "FN": fn,
        "FP": fp,
        "TN": tn,
        "recall": tp / (tp + fn) if (tp + fn) else None,
        "recall_wilson_95_lower": p_lo,
        "recall_wilson_95_upper": p_hi,
        "FPR": fp / (fp + tn) if (fp + tn) else None,
        "FP_per_1000_benign": (fp / (fp + tn) * 1000) if (fp + tn) else None,
        "precision": tp / n_alert if n_alert else None,
        "alert_count": n_alert,
        "tied_score_rows": int(np.count_nonzero(scores == threshold)),
        "tied_attack_rows": int(np.count_nonzero((scores == threshold) & pos)),
        "tied_benign_rows": int(np.count_nonzero((scores == threshold) & neg)),
    }
    slices: list[dict[str, Any]] = []
    for category in RARE_CATEGORIES:
        m = pos & (cats == category)
        support = int(m.sum())
        if support == 0:
            tp_cat = 0
            fn_cat = 0
            rec = None
            lo = hi = None
        else:
            tp_cat = int(np.count_nonzero(pred & m))
            fn_cat = support - tp_cat
            rec = tp_cat / support
            lo, hi = wilson(tp_cat, support)
        slices.append({
            "split": split,
            "seed": seed,
            "threshold": float(threshold),
            "attack_cat": category,
            "support": support,
            "TP": tp_cat,
            "FN": fn_cat,
            "recall": rec,
            "recall_wilson_95_lower": lo,
            "recall_wilson_95_upper": hi,
        })
    return row, slices


def max_recall_threshold(scores: np.ndarray, y: np.ndarray, target: float) -> float:
    """Highest inclusive score threshold preserving at least target recall."""
    positives = scores[y == 1]
    if not len(positives):
        raise ValueError("No positive labels in subset")
    required_tp = int(math.ceil(target * len(positives)))
    # kth-largest score; >= includes the entire tie group at this boundary.
    threshold = float(np.partition(positives, len(positives) - required_tp)[len(positives) - required_tp])
    return threshold


def min_fpr_threshold(scores: np.ndarray, y: np.ndarray, alpha: float) -> tuple[float, float, int, int]:
    """Smallest threshold that keeps empirical FP <= floor(alpha * benign support).

    The threshold is nextafter the (cap+1)-th largest benign score so the entire
    boundary tie is excluded under the inclusive score >= threshold rule.
    """
    benign = scores[y == 0]
    if not len(benign):
        raise ValueError("No benign labels in subset")
    cap = int(math.floor(alpha * len(benign)))
    if cap >= len(benign):
        return 0.5, 0.5, cap, 0
    ordered = np.sort(benign)[::-1]
    boundary = float(ordered[cap])  # first score that must be excluded
    threshold = float(np.nextafter(boundary, math.inf))
    tied = int(np.count_nonzero(benign == boundary))
    return threshold, boundary, cap, tied


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise ValueError(f"Refusing to write empty CSV: {path}")
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8", lineterminator="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path,
                        default=Path("ml/experiments/v0.4.0-B-threshold-sweep-v1"))
    args = parser.parse_args()
    root = args.source_root.resolve()
    out = (root / args.output_dir).resolve() if not args.output_dir.is_absolute() else args.output_dir.resolve()
    if out.exists():
        raise FileExistsError(f"Output exists; refusing overwrite: {out}")

    data = root / "data/processed/unsw-dataset-v2"
    report_root = root / "ml/reports/v0.4.0-B-error-analysis-fixed"
    ids_path = data / "validation_ids.csv"
    truth_path = data / "validation_ground_truth.csv"
    if not ids_path.is_file() or not truth_path.is_file():
        raise FileNotFoundError("Canonical validation IDs/ground truth not found")

    print("[1/5] Loading canonical validation IDs/ground truth only...", flush=True)
    ids_df = pd.read_csv(ids_path, dtype={"record_id": "string"}, keep_default_na=False)
    truth_df = pd.read_csv(truth_path, dtype={"record_id": "string", "attack_cat": "string"}, keep_default_na=False)
    if not ids_df["record_id"].equals(truth_df["record_id"]):
        raise ValueError("Canonical validation IDs and ground-truth record_id order mismatch")
    if not truth_df["label"].isin([0, 1, "0", "1"]).all():
        raise ValueError("Unexpected validation labels")
    record_ids = ids_df["record_id"].astype(str).to_numpy()
    y_all = pd.to_numeric(truth_df["label"], errors="raise").to_numpy(dtype=np.int8)
    cats_all = truth_df["attack_cat"].astype(str).to_numpy()
    if len(record_ids) != 205941:
        raise ValueError(f"Expected 205941 validation rows, got {len(record_ids)}")
    canonical_manifest_path = (
        root / "data/reports/unsw-nb15-dataset-v2/split_manifest.json"
    )
    load_json(canonical_manifest_path)  # Validate the authoritative A v2 manifest.
    canonical_manifest_raw_sha = sha256_file(canonical_manifest_path)
    canonical_manifest_sha = sha256_file_lf_normalized(canonical_manifest_path)

    print("[2/5] Freezing V_A/V_B using the agreed SHA-256 parity mapping...", flush=True)
    parity = np.fromiter(
        (int(hashlib.sha256(rid.encode("utf-8")).hexdigest(), 16) % 2 for rid in record_ids),
        dtype=np.int8, count=len(record_ids)
    )
    masks = {"V_A": parity == 0, "V_B": parity == 1}
    split_counts = {
        name: {
            "rows": int(mask.sum()),
            "attacks": int(np.count_nonzero(mask & (y_all == 1))),
            "benign": int(np.count_nonzero(mask & (y_all == 0))),
        } for name, mask in masks.items()
    }
    if split_counts["V_A"]["rows"] != 103124 or split_counts["V_B"]["rows"] != 102817:
        raise ValueError(f"Hash split differs from frozen B-1 mapping: {split_counts}")

    print("[3/5] Verifying baseline 43-feature manifests, reports, and score exports...", flush=True)
    arrays: dict[int, dict[str, Any]] = {}
    provenance: dict[str, Any] = {}
    for seed in SEEDS:
        manifest_path = report_root / f"bundles/baseline/seed-{seed}/manifest.json"
        score_path = report_root / f"validation/scores/baseline/seed-{seed}.csv"
        report_path = report_root / f"validation/reports/baseline/seed-{seed}.json"
        for p in (manifest_path, score_path, report_path):
            if not p.is_file():
                raise FileNotFoundError(p)
        manifest = load_json(manifest_path)
        report = load_json(report_path)
        cols = manifest.get("model_feature_columns", [])
        model_feature_count = manifest.get("model_feature_count", manifest.get("compatibility", {}).get("model_feature_count"))
        if manifest.get("seed") != seed or model_feature_count != 43 or len(cols) != 43:
            raise ValueError(f"Baseline seed-{seed} is not a verified 43-feature bundle")
        if report.get("seed") != seed:
            raise ValueError(f"Validation report seed mismatch for seed-{seed}")
        expected_bundle_sha = report.get("bundle_manifest_sha256")
        actual_bundle_sha = sha256_file(manifest_path)
        if expected_bundle_sha and actual_bundle_sha != expected_bundle_sha:
            raise ValueError(f"Bundle manifest SHA mismatch for baseline seed-{seed}")
        expected_score_sha = report.get("validation_scores_sha256")
        actual_score_sha = sha256_file(score_path)
        if not expected_score_sha or actual_score_sha != expected_score_sha:
            raise ValueError(f"Score SHA mismatch for baseline seed-{seed}: {actual_score_sha} != {expected_score_sha}")
        scores_df = pd.read_csv(score_path, dtype={"record_id": "string"}, keep_default_na=False)
        if list(scores_df.columns) != ["record_id", "score"]:
            raise ValueError(f"Unexpected score schema: {score_path}")
        if not scores_df["record_id"].astype(str).equals(ids_df["record_id"].astype(str)):
            raise ValueError(f"Score record_id order does not align with canonical validation IDs: seed-{seed}")
        scores = pd.to_numeric(scores_df["score"], errors="raise").to_numpy(dtype=np.float64)
        if len(scores) != len(y_all) or not np.isfinite(scores).all() or np.any((scores < 0) | (scores > 1)):
            raise ValueError(f"Invalid score values for seed-{seed}")
        arrays[seed] = {"scores": scores}
        provenance[str(seed)] = {
            "bundle_manifest_path": manifest_path.relative_to(root).as_posix(),
            "bundle_manifest_sha256": sha256_file(manifest_path),
            "model_feature_count": 43,
            "model_feature_schema_sha256": manifest.get("compatibility", {}).get("model_feature_schema_sha256"),
            "source_split_manifest_sha256": manifest.get("split_manifest_sha256"),
            "score_path": score_path.relative_to(root).as_posix(),
            "score_sha256": actual_score_sha,
            "validation_report_sha256": sha256_file(report_path),
            "model_artifact_sha256": manifest.get("artifacts", {}).get("model.joblib", {}).get("sha256"),
        }
        print(f"   baseline seed-{seed}: 43 features, score SHA PASS", flush=True)

    print("[4/5] Sweeping thresholds on V_A and confirming the same thresholds on V_B...", flush=True)
    grid = build_threshold_grid()
    sweep_rows: list[dict[str, Any]] = []
    slice_rows: list[dict[str, Any]] = []
    evaluated: dict[tuple[str, int, float], dict[str, Any]] = {}
    for split, mask in masks.items():
        y = y_all[mask]
        cats = cats_all[mask]
        for seed in SEEDS:
            scores = arrays[seed]["scores"][mask]
            for threshold in grid:
                metric, slices = evaluate(scores, y, cats, threshold, split, seed)
                metric["threshold_source"] = "predeclared_grid"
                sweep_rows.append(metric)
                slice_rows.extend(slices)
                evaluated[(split, seed, float(threshold))] = metric

    # t_R: highest single common threshold that preserves >=99.8% recall in every V_A seed.
    tr_per_seed = {
        seed: max_recall_threshold(arrays[seed]["scores"][masks["V_A"]], y_all[masks["V_A"]], T_R_TARGET)
        for seed in SEEDS
    }
    tr_common = min(tr_per_seed.values())
    tr_in_range = 0.5 <= tr_common <= 0.9999
    tr_va_rows = []
    tr_vb_rows = []
    if tr_in_range:
        for seed in SEEDS:
            for split, mask, target_rows in (("V_A", masks["V_A"], tr_va_rows), ("V_B", masks["V_B"], tr_vb_rows)):
                metric, slices = evaluate(arrays[seed]["scores"][mask], y_all[mask], cats_all[mask], tr_common, split, seed)
                metric["threshold_source"] = "selected_t_R_common_from_V_A"
                target_rows.append(metric)
                slice_rows.extend(slices)
                evaluated[(split, seed, float(tr_common))] = metric

    tr_va_pass = tr_in_range and all(x["recall"] is not None and x["recall"] >= T_R_TARGET for x in tr_va_rows)
    tr_vb_pass = tr_in_range and all(x["recall"] is not None and x["recall"] >= T_R_VB_TARGET for x in tr_vb_rows)

    # t_H: use the smallest FPR alpha that yields >=90% recall and nonzero TP in all rare slices,
    # requiring all three seeds to pass on V_A. Common threshold is the max seed-specific cap threshold.
    th_candidates: list[dict[str, Any]] = []
    selected_th: dict[str, Any] | None = None
    for alpha in FPR_LEVELS:
        per_seed = {}
        for seed in SEEDS:
            scores_va = arrays[seed]["scores"][masks["V_A"]]
            y_va = y_all[masks["V_A"]]
            th_seed, boundary, cap, boundary_ties = min_fpr_threshold(scores_va, y_va, alpha)
            per_seed[seed] = {
                "threshold": th_seed,
                "benign_boundary_score_excluded": boundary,
                "max_fp_allowed": cap,
                "boundary_tie_rows": boundary_ties,
            }
        common_th = max(v["threshold"] for v in per_seed.values())
        in_range = 0.5 <= common_th <= 0.9999
        va_metrics = []
        vb_metrics = []
        rare_all_present = True
        if in_range:
            for seed in SEEDS:
                va_metric, va_slices = evaluate(arrays[seed]["scores"][masks["V_A"]], y_all[masks["V_A"]], cats_all[masks["V_A"]], common_th, "V_A", seed)
                vb_metric, vb_slices = evaluate(arrays[seed]["scores"][masks["V_B"]], y_all[masks["V_B"]], cats_all[masks["V_B"]], common_th, "V_B", seed)
                va_metrics.append(va_metric)
                vb_metrics.append(vb_metric)
                slice_rows.extend(va_slices)
                slice_rows.extend(vb_slices)
                for s in va_slices:
                    if s["support"] > 0 and s["TP"] == 0:
                        rare_all_present = False
        recall_pass = in_range and all(m["recall"] is not None and m["recall"] >= T_H_RECALL_TARGET for m in va_metrics)
        fpr_pass = in_range and all(m["FPR"] is not None and m["FPR"] <= alpha + 1e-12 for m in va_metrics)
        feasible = bool(recall_pass and fpr_pass and rare_all_present)
        row = {
            "fpr_alpha": alpha,
            "common_threshold": common_th,
            "in_threshold_range": in_range,
            "per_seed_thresholds": per_seed,
            "V_A_recall_min": min((m["recall"] for m in va_metrics), default=None),
            "V_A_FPR_max": max((m["FPR"] for m in va_metrics), default=None),
            "V_A_FP_max": max((m["FP"] for m in va_metrics), default=None),
            "V_A_rare_categories_all_have_TP": rare_all_present,
            "V_A_all_seed_recall_at_least_90pct": recall_pass,
            "V_A_all_seed_FPR_within_alpha": fpr_pass,
            "feasible_on_V_A": feasible,
            "V_B_recall_min_confirmation": min((m["recall"] for m in vb_metrics), default=None),
            "V_B_FPR_max_confirmation": max((m["FPR"] for m in vb_metrics), default=None),
        }
        th_candidates.append(row)
        if feasible and selected_th is None:
            selected_th = row
        for metric in va_metrics + vb_metrics:
            metric["threshold_source"] = f"t_H_candidate_fpr_{alpha}"
            evaluated[(metric["split"], metric["seed"], float(common_th))] = metric

    print("[5/5] Writing threshold sweep, attack slices, selection and provenance...", flush=True)
    out.mkdir(parents=True, exist_ok=False)
    write_csv(out / "threshold-sweep.csv", sweep_rows)
    write_csv(out / "attack-slices.csv", slice_rows)
    (out / "tH-candidates.json").write_text(json.dumps(th_candidates, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    t_r_result = {
        "target_V_A_recall_each_seed": T_R_TARGET,
        "V_B_confirmation_target_each_seed": T_R_VB_TARGET,
        "per_seed_max_thresholds_on_V_A": {str(k): v for k, v in tr_per_seed.items()},
        "selected_common_threshold": tr_common if tr_in_range else None,
        "V_A_per_seed_metrics": tr_va_rows,
        "V_B_per_seed_confirmation": tr_vb_rows,
        "V_A_pass": bool(tr_va_pass),
        "V_B_confirmation_pass": bool(tr_vb_pass),
        "status": "selected_on_V_A_confirmed_on_V_B" if tr_va_pass and tr_vb_pass else (
            "selected_on_V_A_V_B_confirmation_failed" if tr_va_pass else "no_common_t_R_meets_V_A_target_in_range"
        ),
    }
    selection = {
        "selection_status": "analysis_only_no_release_policy_selected",
        "model": "baseline only",
        "feature_count": 43,
        "seeds": list(SEEDS),
        "split": {
            "formula": "int(sha256(record_id.encode('utf-8')).hexdigest(), 16) % 2",
            "even": "V_A",
            "odd": "V_B",
            "counts": split_counts,
            "selection_subset": "V_A",
            "confirmation_subset": "V_B",
        },
        "t_R": t_r_result,
        "t_H": {
            "candidate_fpr_levels": list(FPR_LEVELS),
            "recall_target_each_seed_on_V_A": T_H_RECALL_TARGET,
            "rare_categories": list(RARE_CATEGORIES),
            "candidate_results": th_candidates,
            "selected_candidate": selected_th,
            "status": "feasible_on_V_A" if selected_th else "no_feasible_candidate_on_V_A",
            "V_B_is_confirmation_only": True,
        },
        "final_test_accessed": False,
        "queue_experiment_executed": False,
        "production_policy_created": False,
    }
    (out / "selection.json").write_text(json.dumps(selection, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    provenance = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "source_root": str(root),
        "validation_inputs": {
            "validation_ids": {"path": ids_path.relative_to(root).as_posix(), "sha256": sha256_file(ids_path)},
            "validation_ground_truth": {"path": truth_path.relative_to(root).as_posix(), "sha256": sha256_file(truth_path)},
            "canonical_split_manifest": {
                "path": canonical_manifest_path.relative_to(root).as_posix(),
                "sha256": canonical_manifest_sha,
                "sha256_raw": canonical_manifest_raw_sha,
                "normalization": "CRLF/CR converted to LF before SHA-256",
            },
        },
        "split_manifest_provenance_caveat": {
            "canonical_split_manifest_path": canonical_manifest_path.relative_to(root).as_posix(),
            "canonical_split_manifest_sha256": canonical_manifest_sha,
            "canonical_split_manifest_raw_sha256": canonical_manifest_raw_sha,
            "canonical_hash_normalization": "CRLF/CR converted to LF",
            "per_seed_source_split_manifest_sha256": {
                str(seed): provenance[str(seed)]["source_split_manifest_sha256"]
                for seed in SEEDS
            },
            "matches_canonical": all_source_manifest_hashes_match_canonical(
                [
                    provenance[str(seed)]["source_split_manifest_sha256"]
                    for seed in SEEDS
                ],
                canonical_manifest_sha,
            ),
            "note": (
                "The authoritative manifest is read from "
                "data/reports/unsw-nb15-dataset-v2/split_manifest.json. "
                "Its SHA-256 is computed after LF normalization. Per-seed "
                "source_split_manifest_sha256 values are compared exactly as "
                "recorded; they are never rewritten or inferred. "
                "matches_canonical is true only if every seed digest equals "
                "the canonical LF-normalized digest. A mismatch remains "
                "explicit and does not establish equivalent provenance."
            ),
        },
        "split": selection["split"],
        "baseline_seed_provenance": provenance,
        "threshold_grid": grid,
        "threshold_grid_rule": "0.50-0.90 step 0.01; 0.90-0.99 step 0.005; plus 0.995, 0.999, 0.9999",
        "t_R_rule": "Highest common inclusive threshold preserving recall >=99.8% on V_A for all three baseline seeds; V_B confirmation >=99.5%.",
        "t_H_rule": "For each alpha, derive per-seed minimum threshold meeting FPR cap; use common maximum threshold; choose lowest alpha where all V_A seeds have recall >=90% and every rare category has at least one TP.",
        "score_semantics": "uncalibrated predict_proba for binary class 1",
        "score_rule": "alert if score >= threshold",
        "final_test_accessed": False,
        "queue_experiment_executed": False,
    }
    (out / "run-manifest.json").write_text(json.dumps(provenance, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = [
        "# B-2 baseline threshold sweep",
        "",
        "- Scope: baseline 43-feature bundles, seeds 42/43/44.",
        f"- Validation split: V_A={split_counts['V_A']['rows']:,}, V_B={split_counts['V_B']['rows']:,}; even SHA-256 parity is V_A.",
        "- Selection uses V_A only; V_B is confirmation only.",
        "- Score semantics: uncalibrated class-1 `predict_proba`; alert rule `score >= threshold`.",
        "- Provenance caveat: inspect `run-manifest.json` for any per-seed source split-manifest hash mismatch against the canonical data manifest; retain for A review.",
        "- Final Test: not accessed. Queue: not executed.",
        "",
        "## t_R result",
        "",
        f"- Common t_R: `{t_r_result['selected_common_threshold']}`",
        f"- V_A status: **{t_r_result['V_A_pass']}** (recall >=99.8% for all seeds)",
        f"- V_B confirmation: **{t_r_result['V_B_confirmation_pass']}** (recall >=99.5% for all seeds)",
        "",
        "| Seed | V_A max threshold | V_A recall | V_A FN | V_A recall Wilson 95% | V_B recall | V_B FN | V_B recall Wilson 95% |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for va, vb in zip(tr_va_rows, tr_vb_rows):
        summary.append(
            f"| {va['seed']} | {tr_per_seed[va['seed']]:.10g} | {va['recall']:.6%} | {va['FN']} | "
            f"[{va['recall_wilson_95_lower']:.6%}, {va['recall_wilson_95_upper']:.6%}] | "
            f"{vb['recall']:.6%} | {vb['FN']} | [{vb['recall_wilson_95_lower']:.6%}, {vb['recall_wilson_95_upper']:.6%}] |"
        )
    summary += ["", "## t_H FPR candidates", "", "| FPR cap | Common threshold | V_A min recall | V_A max FPR | All rare categories represented | Feasible V_A | V_B min recall | V_B max FPR |", "|---:|---:|---:|---:|---|---|---:|---:|"]
    for row in th_candidates:
        summary.append(
            f"| {row['fpr_alpha']:.2%} | {row['common_threshold']:.10g} | "
            f"{row['V_A_recall_min']:.6%} | {row['V_A_FPR_max']:.6%} | "
            f"{row['V_A_rare_categories_all_have_TP']} | {row['feasible_on_V_A']} | "
            f"{row['V_B_recall_min_confirmation']:.6%} | {row['V_B_FPR_max_confirmation']:.6%} |"
        )
    summary += ["", f"## t_H conclusion", "", (
        f"Selected lowest feasible FPR cap: **{selected_th['fpr_alpha']:.2%}** at common threshold `{selected_th['common_threshold']:.10g}`."
        if selected_th else "**No feasible t_H candidate** met all V_A conditions. Do not relax the preregistered criteria."
    ), "", "## Files", "", "- `threshold-sweep.csv`: overall metrics for each threshold, split, and seed.", "- `attack-slices.csv`: support, TP/FN, recall, and Wilson 95% CI for rare attack categories.", "- `tH-candidates.json`: per-alpha common-threshold feasibility details.", "- `selection.json`: V_A selection and V_B confirmation status.", "- `run-manifest.json`: input hashes, per-seed bundle provenance, and frozen split.", ""]
    (out / "summary.md").write_text("\n".join(summary), encoding="utf-8", newline="\n")

    # Ensure output JSON is parseable and no test artefact was opened/used.
    for name in ("selection.json", "run-manifest.json", "tH-candidates.json"):
        json.loads((out / name).read_text(encoding="utf-8"))
    if selection["final_test_accessed"] or selection["queue_experiment_executed"]:
        raise AssertionError("Safety invariant failed")
    print("B-2 THRESHOLD SWEEP COMPLETE")
    print("Output:", out)
    print("Grid rows:", len(sweep_rows), "Attack-slice rows:", len(slice_rows))
    print("t_R:", t_r_result["status"], "common_threshold=", t_r_result["selected_common_threshold"])
    print("t_H:", selection["t_H"]["status"], "selected=", (selected_th or {}).get("fpr_alpha"))
    print("Final Test accessed: False; queue experiment executed: False; production policy created: False")
    print("SUMMARY:", out / "summary.md")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
