"""Candidate V3 bỏ TTL (protocol ml/experiments/v1.0.0-B-v3-candidate.prereg.json).

V3 bỏ sttl, dttl, ct_state_ttl (40 feature), được chọn ở #204. Lần chạy này train lại V0 (43 feature, recipe DEC04) và
V3 bằng đúng code của #204 (chỉ import từ ml/experiments/ttl_ablation/ttl_ablation_recal.py) với seed 42 và 5 seed mới
101-105, chọn t_R theo từng seed trên V_A, áp luật ghép cặp đã khai báo trên V_B (tái lập sau khi chọn, không phải
xác nhận), chạy CV theo khối thời gian trên train + V_A (mô tả), và xuất bundle V3 seed 42 đúng định dạng bundle DEC04.
Chỉ đọc train và validation; không mở test. Không sửa registry.

Chạy trên máy thuê (xem run_remote.sh):
    python ml/experiments/v3_candidate/v3_candidate.py --dataset-root DS --bundle DEC04_BUNDLE --output-dir OUT \
        --commit SHA [--restore-crlf]
Kiểm nhanh trên dữ liệu tổng hợp nhỏ (CI, không phải kết quả thí nghiệm):
    python ml/experiments/v3_candidate/v3_candidate.py --smoke --output-dir OUT
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ml.experiments import ttl_perturbation as tp  # noqa: E402
from ml.features import transform_for_model  # noqa: E402
from ml.metrics import attack_recall_slices  # noqa: E402
from ml.preprocess import Preprocessor  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "ttl_ablation_recal_v3_import", ROOT / "ml/experiments/ttl_ablation/ttl_ablation_recal.py")
tar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tar)

PROTOCOL_PATH = Path("ml/experiments/v1.0.0-B-v3-candidate.prereg.json")
VARIANTS = ("V0", "V3")
T_R_DEC04 = tar.T_R_DEC04
EXPECTED = {
    "t_R_V0_seed42": 0.6837831378644441,
    "t_R_V3_seed42": 0.7239787995642257,
    "V0_seed42_V_B_at_DEC04_t_R": {"TP": 5009, "FN": 8, "FP": 1350},
}
MODEL_VERSION = "v1.0.0-B-v3-nottl-seed-42"
PREPROCESSING_VERSION = "preproc-v1.0.0-a-v2-43in-40f-nottl"
PERTURBATIONS: Dict[str, Callable[[pd.DataFrame], pd.DataFrame]] = {
    "hop_shift_both_-1": lambda frame: tp.shift_ttl(frame, -1),
    "hop_shift_both_+1": lambda frame: tp.shift_ttl(frame, 1),
    "benign_swap_fixed": lambda frame: tp.swap_ttl(frame, tar.BENIGN_SWAP),
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "bundle_seed": 42,
    "primary_seeds": (101, 102, 103, 104, 105),
    "reference_seed": 42,
    "cv_seed": 101,
    "t_r_target": 0.998,
    "recall_target": 0.995,
    "d_recall_min": -0.0050,
    "d_fpr_max": 0.0015,
    "alert_ratio_max": 1.10,
    "n_boot": 2000,
    "boot_seed": 42,
    "cv_blocks_per_period": 3,
    "purge_seconds": 900.0,
    "smoke": False,
}
SMOKE_OVERRIDES: Dict[str, Any] = {"primary_seeds": (101, 102), "n_boot": 50, "smoke": True}


def config(smoke: bool) -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if smoke:
        cfg.update(SMOKE_OVERRIDES)
    return cfg


def all_seeds(cfg: Dict[str, Any]) -> List[int]:
    seeds = [int(cfg["reference_seed"])] + [int(s) for s in cfg["primary_seeds"]]
    if int(cfg["bundle_seed"]) not in seeds:
        seeds.append(int(cfg["bundle_seed"]))
    return seeds


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------- thống kê ghép cặp

def paired_cluster_bootstrap(labels: np.ndarray, alerts: Dict[str, Dict[int, np.ndarray]], cc: Dict[str, np.ndarray],
                             groups: Dict[str, Sequence[int]], n_boot: int, seed: int,
                             reference: str = "V0", candidate: str = "V3") -> Dict[str, Any]:
    """Bootstrap cụm phân tầng theo đợt, cùng mẫu cụm cho mọi (biến thể, seed). Với mỗi nhóm seed: trung bình qua
    seed của hiệu (candidate - reference) về recall và FPR, điểm ước lượng và CI percentile 95%."""
    labels = np.asarray(labels, dtype=int)
    codes, cper = cc["codes"], cc["cluster_period"]
    k = len(cper)
    att_c = np.bincount(codes, weights=(labels == 1).astype(float), minlength=k)
    ben_c = np.bincount(codes, weights=(labels == 0).astype(float), minlength=k)
    keys = [(v, int(s)) for v in (reference, candidate) for s in alerts[v]]
    tp_c = {key: np.bincount(codes, weights=(alerts[key[0]][key[1]] & (labels == 1)).astype(float), minlength=k)
            for key in keys}
    fp_c = {key: np.bincount(codes, weights=(alerts[key[0]][key[1]] & (labels == 0)).astype(float), minlength=k)
            for key in keys}

    def stats(w: np.ndarray) -> Dict[str, Dict[str, float]]:
        A, B = w @ att_c, w @ ben_c
        rec = {key: (w @ tp_c[key]) / A if A else np.nan for key in keys}
        fpr = {key: (w @ fp_c[key]) / B if B else np.nan for key in keys}
        out = {}
        for name, seeds in groups.items():
            out[name] = {
                "d_recall": float(np.mean([rec[(candidate, s)] - rec[(reference, s)] for s in seeds])),
                "d_fpr": float(np.mean([fpr[(candidate, s)] - fpr[(reference, s)] for s in seeds])),
            }
        return out

    point = stats(np.ones(k))
    rng = np.random.default_rng(seed)
    strata = [np.flatnonzero(cper == s) for s in np.unique(cper)]
    draws = {name: {"d_recall": np.empty(n_boot), "d_fpr": np.empty(n_boot)} for name in groups}
    for b in range(n_boot):
        w = np.zeros(k)
        for members in strata:
            w += np.bincount(members[rng.integers(0, len(members), size=len(members))], minlength=k)
        res = stats(w)
        for name in groups:
            draws[name]["d_recall"][b] = res[name]["d_recall"]
            draws[name]["d_fpr"][b] = res[name]["d_fpr"]

    def ci(x: np.ndarray) -> List[float]:
        return [float(np.nanpercentile(x, 2.5)), float(np.nanpercentile(x, 97.5))]

    out: Dict[str, Any] = {"clusters": int(k), "n_boot": int(n_boot), "seed": int(seed), "groups": {}}
    for name, seeds in groups.items():
        out["groups"][name] = {
            "seeds": [int(s) for s in seeds],
            "d_recall": point[name]["d_recall"], "d_recall_ci_95": ci(draws[name]["d_recall"]),
            "d_fpr": point[name]["d_fpr"], "d_fpr_ci_95": ci(draws[name]["d_fpr"]),
        }
    return out


def decide(paired: Dict[str, Any], alert_totals: Dict[str, int], bundle_recall_vb: Optional[float],
           invariance_ok: bool, cfg: Dict[str, Any]) -> Dict[str, Any]:
    g = paired["groups"]["primary"]
    ratio = (alert_totals["V3"] / alert_totals["V0"]) if alert_totals["V0"] else None
    checks = {
        "L1_recall": bool(g["d_recall_ci_95"][0] >= cfg["d_recall_min"]),
        "L2_fpr": bool(g["d_fpr_ci_95"][1] <= cfg["d_fpr_max"]),
        "L3_alerts": bool(ratio is not None and ratio <= cfg["alert_ratio_max"]),
        "L4_bundle_R3": bool(bundle_recall_vb is not None and bundle_recall_vb >= cfg["recall_target"]),
        "L5_ttl_invariance_E4": bool(invariance_ok),
    }
    passed = all(checks.values())
    return {
        "checks": checks,
        "values": {"d_recall_primary": g["d_recall"], "d_recall_ci_95": g["d_recall_ci_95"],
                   "d_fpr_primary": g["d_fpr"], "d_fpr_ci_95": g["d_fpr_ci_95"],
                   "alerts_V_B_primary_total": alert_totals, "alert_ratio_V3_over_V0": ratio,
                   "bundle_recall_V_B": bundle_recall_vb},
        "failed": [k for k, v in checks.items() if not v],
        "passed": passed,
        "verdict": ("đề xuất đưa V3 seed 42 vào stage shadow cạnh shadow DEC04; production vẫn bị chặn (R6) vì chưa "
                    "có xác nhận sạch" if passed else "giữ V3 ở stage experiment"),
        "v_b_role": "V_B đã dùng để chọn V3 ở #204: số V_B là tái lập sau khi chọn, không phải xác nhận độc lập.",
    }


# ---------------------------------------------------------------- bất biến TTL

def ttl_invariance(vb_raw: pd.DataFrame, labels_vb: np.ndarray, threshold: float, base_scores: np.ndarray,
                   score_fn: Callable[[pd.DataFrame], np.ndarray]) -> Dict[str, Any]:
    base = tar.counts(labels_vb, base_scores >= threshold)
    out: Dict[str, Any] = {"base": base, "perturbations": {}}
    ok = True
    for name, perturb in PERTURBATIONS.items():
        scores = np.asarray(score_fn(perturb(vb_raw)), dtype=float)
        entry = tar.counts(labels_vb, scores >= threshold)
        same = all(entry[k] == base[k] for k in ("TP", "FN", "FP", "TN", "alerts"))
        entry["max_abs_score_change"] = float(np.max(np.abs(scores - base_scores))) if len(scores) else 0.0
        entry["counts_unchanged"] = bool(same)
        ok = ok and same
        out["perturbations"][name] = entry
    out["all_unchanged"] = bool(ok)
    return out


# ---------------------------------------------------------------- CV theo khối thời gian (mô tả)

def time_blocks(period: np.ndarray, stime: np.ndarray, record_id: np.ndarray, per_period: int) -> np.ndarray:
    """Số fold (0..) cho mỗi dòng; -1 cho đợt unknown. Trong mỗi đợt P1, P2: sắp (stime, record_id), chia
    `per_period` khối liền nhau bằng số dòng (phần nguyên, dư vào khối cuối)."""
    fold = np.full(len(period), -1, dtype=np.int64)
    offset = 0
    for p in ("P1", "P2"):
        idx = np.flatnonzero(np.asarray(period, dtype=str) == p)
        if not len(idx):
            continue
        frame = pd.DataFrame({"i": idx, "t": np.asarray(stime, dtype=float)[idx],
                              "r": np.asarray(record_id, dtype=str)[idx]})
        order = frame.sort_values(["t", "r"], kind="mergesort")["i"].to_numpy()
        size = len(order) // per_period
        for b in range(per_period):
            start = b * size
            end = len(order) if b == per_period - 1 else (b + 1) * size
            fold[order[start:end]] = offset + b
        offset += per_period
    return fold


def row_group_hash(frame: pd.DataFrame) -> np.ndarray:
    """Hash 64 bit của bộ feature từng dòng (ô trống coi là bằng nhau), dùng loại dòng trùng chính xác."""
    return pd.util.hash_pandas_object(frame, index=False).to_numpy(dtype=np.uint64)


def time_block_cv(pool_X: pd.DataFrame, pool: pd.DataFrame, specs: Dict[str, Dict[str, Any]], cfg: Dict[str, Any],
                  log: Callable[[str], None]) -> Dict[str, Any]:
    labels = pool["label"].to_numpy(dtype=int)
    stime = pool["stime"].to_numpy(dtype=float)
    period = pool["period"].to_numpy(dtype=str)
    origin = pool["origin"].to_numpy(dtype=str)
    fold = time_blocks(period, stime, pool["record_id"].to_numpy(dtype=str), int(cfg["cv_blocks_per_period"]))
    hashes = row_group_hash(pool_X)
    n_folds = int(fold.max()) + 1 if (fold >= 0).any() else 0
    alerts = {v: np.zeros(len(pool), dtype=bool) for v in VARIANTS}
    evaluated = np.zeros(len(pool), dtype=bool)
    folds = []
    for k in range(n_folds):
        held = fold == k
        tmin, tmax = float(np.nanmin(stime[held])), float(np.nanmax(stime[held]))
        time_purge = (~held) & (stime >= tmin - cfg["purge_seconds"]) & (stime <= tmax + cfg["purge_seconds"])
        dup_purge = (~held) & np.isin(hashes, np.unique(hashes[held]))
        available = (~held) & (fold >= 0) & ~time_purge & ~dup_purge
        fit = available & (origin == "train")
        thr = available & (origin == "V_A")
        entry: Dict[str, Any] = {
            "fold": k + 1, "period": "+".join(sorted(set(period[held]))),
            "held_rows": int(held.sum()), "held_attacks": int(labels[held].sum()),
            "held_stime_range": [tmin, tmax],
            "purged_time_rows": int(time_purge.sum()), "purged_duplicate_rows": int((dup_purge & ~time_purge).sum()),
            "fit_rows": int(fit.sum()), "fit_attacks": int(labels[fit].sum()),
            "threshold_rows": int(thr.sum()), "threshold_attacks": int(labels[thr].sum()), "variants": {},
        }
        if entry["threshold_attacks"] == 0 or entry["fit_attacks"] == 0 or labels[fit].min() == labels[fit].max():
            entry["status"] = "bỏ qua: tập fit hoặc tập chọn ngưỡng thiếu attack"
            folds.append(entry)
            continue
        fit_X = pool_X.loc[fit].reset_index(drop=True)
        for v in VARIANTS:
            fitted = tar.fit_variant(fit_X, labels[fit], specs[v], (int(cfg["cv_seed"]),), log)
            t_k = tar.safe_threshold(tar.score_variant(fitted, pool_X.loc[thr], int(cfg["cv_seed"])),
                                     labels[thr], cfg["t_r_target"])
            s_h = tar.score_variant(fitted, pool_X.loc[held], int(cfg["cv_seed"]))
            a_h = s_h >= t_k
            alerts[v][held] = a_h
            entry["variants"][v] = {"t_R": t_k, **tar.counts(labels[held], a_h)}
        evaluated |= held
        r0, r3 = entry["variants"]["V0"], entry["variants"]["V3"]
        entry["d_recall"] = (r3["recall"] - r0["recall"]) if r0["recall"] is not None and r3["recall"] is not None \
            else None
        entry["d_fpr"] = (r3["fpr"] - r0["fpr"]) if r0["fpr"] is not None and r3["fpr"] is not None else None
        entry["status"] = "ok"
        folds.append(entry)
        log(f"cv_fold_done {k + 1}")

    pooled: Dict[str, Any] = {}
    ci = None
    if evaluated.any():
        for v in VARIANTS:
            pooled[v] = tar.counts(labels[evaluated], alerts[v][evaluated])
        info = pd.DataFrame({"period": period[evaluated], "stime": stime[evaluated]})
        cc = tar.cluster_codes(info, "time15")
        ci = paired_cluster_bootstrap(labels[evaluated], {v: {int(cfg["cv_seed"]): alerts[v][evaluated]}
                                                          for v in VARIANTS},
                                      cc, {"cv_seed": [int(cfg["cv_seed"])]}, cfg["n_boot"], cfg["boot_seed"])
    stability = {}
    for v in VARIANTS:
        ts = [f["variants"][v]["t_R"] for f in folds if f.get("status") == "ok"]
        stability[v] = {"t_R_per_fold": ts, "min": min(ts) if ts else None, "max": max(ts) if ts else None,
                        "range": (max(ts) - min(ts)) if ts else None}
    return {
        "design": {"pool": "train ∪ V_A", "blocks_per_period": int(cfg["cv_blocks_per_period"]),
                   "purge_seconds": cfg["purge_seconds"], "duplicate_purge": "bộ 43 feature, hash 64 bit",
                   "seed": int(cfg["cv_seed"]), "uses_V_B": False, "uses_test": False},
        "pool_rows": int(len(pool)), "unknown_period_rows_excluded": int((fold < 0).sum()),
        "folds": folds, "pooled": pooled, "pooled_cluster_ci_time15": ci, "threshold_stability": stability,
    }


# ---------------------------------------------------------------- bundle

def build_bundle(bundle_dir: Path, *, model: Any, train_X43: pd.DataFrame, v3_features: List[str],
                 study_preprocessor: Preprocessor, threshold: float, evaluation: Dict[str, Any],
                 dataset_info: Dict[str, Any], dataset_version: str, split_manifest_sha256: str,
                 commit: str, seed: int) -> Dict[str, Any]:
    """Bundle định dạng DEC04: Event 43 feature vào adapter, model dùng 40 feature của V3."""
    from ml import train_compare as tc
    from ml.provenance import generate_training_receipt

    event_features = list(train_X43.columns)
    prep = Preprocessor(forbidden_columns=Preprocessor.EVENT_43_FORBIDDEN_COLUMNS)
    prep.fit(train_X43)
    if list(prep.feature_columns) != event_features:
        raise ValueError("Preprocessor của bundle không giữ đúng 43 feature Event")
    bundle_matrix = transform_for_model(prep, train_X43, v3_features)
    study_matrix = transform_for_model(study_preprocessor, train_X43.loc[:, v3_features], v3_features)
    pd.testing.assert_frame_equal(bundle_matrix, study_matrix, check_exact=True)
    if list(getattr(model, "feature_names_in_", v3_features)) != list(v3_features):
        raise ValueError("Model V3 không có đúng 40 feature")

    bundle_dir.mkdir(parents=True, exist_ok=False)
    joblib.dump(model, bundle_dir / "model.joblib")
    joblib.dump(prep, bundle_dir / "preprocessor.joblib")
    model_config = {k: v for k, v in model.get_params(deep=True).items()}
    dataset_version = str(dataset_version)
    metadata = {
        "model_version": MODEL_VERSION,
        "preprocessing_version": PREPROCESSING_VERSION,
        "event_schema_version": "1.0.0",
        "feature_schema_version": f"unsw-nb15-v{dataset_version}-{len(event_features)}f",
        "event_feature_columns": event_features,
        "model_feature_columns": list(v3_features),
        "excluded_from_model_features": [c for c in event_features if c not in v3_features],
        "score_type": "uncalibrated_predict_proba",
        "algorithm": "HistGradientBoostingClassifier",
        "model_role": "candidate_v3_no_ttl",
        "seed": int(seed),
        "model_config": model_config,
        "threshold": float(threshold),
        "threshold_selection_status": "t_R theo seed trên V_A (max_recall_threshold 0.998), protocol soc-v3-candidate-v1",
        "score_semantics": "uncalibrated predict_proba for binary class 1",
        "protocol": str(PROTOCOL_PATH),
        "stage_note": "experiment; registry chưa đổi. Production bị chặn (R6) cho đến khi có xác nhận sạch.",
        "evaluation": evaluation,
    }
    tc.write_json(bundle_dir / "metadata.json", metadata)
    receipt = generate_training_receipt(
        model_version=MODEL_VERSION, output_dir=str(bundle_dir), dataset_info=dataset_info,
        config_info={"model_type": "HistGradientBoostingClassifier", "random_seed": int(seed),
                     "hyperparameters": model_config, "class_weighting": "balanced"},
        eval_info={"protocol": str(PROTOCOL_PATH), "threshold": float(threshold),
                   "metadata_pointer_V_B": "/evaluation/at_threshold/V_B", "final_test_accessed": False})
    receipt["model_identification"]["artifact_role"] = "candidate_v3_no_ttl"
    receipt["model_identification"]["preprocessing_version"] = PREPROCESSING_VERSION
    receipt["environment"]["os_platform"] = "linux (máy thuê CPU)" if not dataset_info.get("synthetic") else "smoke"
    receipt["training_configuration"]["git_commit"] = commit
    receipt["training_configuration"]["working_tree_status"] = "git archive của commit đã push"
    receipt["training_configuration"]["dependencies"] = {
        k: v for k, v in tc.package_versions().items() if k != "platform"}
    receipt["training_configuration"]["source_sha256"] = {
        name: tc.sha256_file(ROOT / name)
        for name in ("ml/experiments/v3_candidate/v3_candidate.py", "ml/experiments/ttl_ablation/ttl_ablation_recal.py",
                     "ml/train_compare.py", "ml/preprocess.py", "ml/features.py", "ml/metrics.py",
                     "ml/provenance.py", str(PROTOCOL_PATH))
        if (ROOT / name).is_file()}
    (bundle_dir / "training_receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False, default=str) + "\n", encoding="utf-8")
    manifest = tc._artifact_manifest(
        bundle_dir, role="candidate_v3_no_ttl", seed=int(seed), model_version=MODEL_VERSION,
        preprocessing_version=PREPROCESSING_VERSION, dataset_version=dataset_version,
        split_manifest_sha256=split_manifest_sha256, input_features=event_features, model_features=list(v3_features),
        model_config=model_config)
    manifest["milestone"] = "v1.0.0-B"
    manifest["protocol"] = str(PROTOCOL_PATH)
    manifest["threshold_selection"] = {
        "status": "selected_on_V_A_per_seed", "selected_threshold": float(threshold), "source_split": "V_A",
        "rule": "max_recall_threshold(V_A, 0.998), seed 42; V_B là tái lập sau khi chọn (đã dùng ở #204)"}
    tc.write_json(bundle_dir / "manifest.json", manifest)
    return manifest


def verify_bundle(bundle_dir: Path, va_X43: pd.DataFrame, expected_scores: np.ndarray, vb: np.ndarray,
                  labels: np.ndarray) -> Dict[str, Any]:
    from ml.adapter import PredictionAdapter

    adapter = PredictionAdapter(bundle_dir)
    scores = adapter.predict_proba_df(va_X43).to_numpy(dtype=float)
    vb_raw = va_X43.loc[vb].reset_index(drop=True)
    invariance = ttl_invariance(vb_raw, labels[vb], adapter.threshold, scores[vb],
                                lambda frame: adapter.predict_proba_df(frame).to_numpy(dtype=float))
    first = {name: (None if pd.isna(value) else (value.item() if hasattr(value, "item") else value))
             for name, value in va_X43.iloc[0].items()}
    event = {"run_id": "verify", "event_id": "verify-0", "schema_version": "1.0.0", "features": first}
    single = adapter.predict(event)
    vb_counts = tar.counts(labels[vb], scores[vb] >= adapter.threshold)
    return {
        "model_version": adapter.model_version, "threshold": adapter.threshold,
        "threshold_source": adapter.threshold_source,
        "event_feature_count": len(adapter.event_feature_columns),
        "model_feature_count": len(adapter.model_feature_columns),
        "max_abs_score_diff_vs_run": float(np.max(np.abs(scores - expected_scores))) if len(scores) else 0.0,
        "V_B_at_threshold": vb_counts,
        "ttl_invariance_V_B": invariance,
        "single_event_predict_status": single.get("status"),
        "single_event_score_matches": bool(single.get("score") is not None
                                           and abs(single["score"] - float(scores[0])) <= 1e-12),
        "manifest_sha256": tp.sha256_file(bundle_dir / "manifest.json"),
        "artifact_sha256": {n: tp.sha256_file(bundle_dir / n) for n in
                            ("manifest.json", "metadata.json", "model.joblib", "preprocessor.joblib",
                             "training_receipt.json")},
    }


# ---------------------------------------------------------------- chạy lõi

def run_core(data: Dict[str, Any], cfg: Dict[str, Any], output_dir: Path, *,
             dataset_info: Dict[str, Any], dataset_version: str, split_manifest_sha256: str, commit: str,
             dec04_scorer: Optional[Callable[[pd.DataFrame], np.ndarray]] = None,
             meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    progress = output_dir / "progress.log"

    def log(message: str) -> None:
        with progress.open("a", encoding="utf-8") as stream:
            stream.write(f"{utc_now()} {message}\n")

    tr_X, tr_i = data["train_X"], data["train_info"]
    va_X, va_i = data["validation_X"], data["validation_info"].reset_index(drop=True)
    base = list(tr_X.columns)
    specs_all = tar.variant_specs(base)
    specs = {v: specs_all[v] for v in VARIANTS}
    tr_y = tr_i["label"].to_numpy(dtype=int)
    labels = va_i["label"].to_numpy(dtype=int)
    cats = va_i["attack_cat"].to_numpy(dtype=str)
    masks = tar.eval_masks(va_i)
    vb, va_mask = masks["V_B"], masks["V_A"]
    vb_raw = va_X.loc[vb].reset_index(drop=True)
    seeds = all_seeds(cfg)
    primary = [int(s) for s in cfg["primary_seeds"]]

    fitted: Dict[str, Any] = {}
    scores: Dict[str, Dict[int, np.ndarray]] = {}
    thresholds: Dict[str, Dict[int, float]] = {}
    per_seed: Dict[str, Dict[str, Any]] = {}
    invariance: Dict[str, Any] = {}
    for v in VARIANTS:
        log(f"variant_start {v} features={len(specs[v]['features'])}")
        fitted[v] = tar.fit_variant(tr_X, tr_y, specs[v], seeds, log)
        scores[v] = {s: tar.score_variant(fitted[v], va_X, s) for s in seeds}
        thresholds[v] = {s: tar.safe_threshold(scores[v][s][va_mask], labels[va_mask], cfg["t_r_target"])
                         for s in seeds}
        per_seed[v] = {}
        for s in seeds:
            t = thresholds[v][s]
            per_seed[v][str(s)] = {"t_R": t, **{k: tar.metrics(labels[m], scores[v][s][m], t)
                                               for k, m in masks.items()}}
        if v == "V3":
            for s in seeds:
                invariance[str(s)] = ttl_invariance(
                    vb_raw, labels[vb], thresholds[v][s], scores[v][s][vb],
                    lambda frame, s=s: tar.score_variant(fitted["V3"], frame, s))
        log(f"variant_done {v}")

    # Thống kê ghép cặp trên V_B
    log("paired_bootstrap")
    vb_info = pd.DataFrame({"period": va_i.loc[vb, "period"].to_numpy(dtype=str),
                            "stime": np.asarray(va_i.loc[vb, "stime"], dtype=float)})
    cc = tar.cluster_codes(vb_info, "time15")
    alerts_vb = {v: {s: scores[v][s][vb] >= thresholds[v][s] for s in seeds} for v in VARIANTS}
    groups = {"primary": primary, "seed42": [int(cfg["reference_seed"])],
              "all6": [int(cfg["reference_seed"])] + primary}
    paired = paired_cluster_bootstrap(labels[vb], alerts_vb, cc, groups, cfg["n_boot"], cfg["boot_seed"])
    alert_totals = {v: int(sum(int(alerts_vb[v][s].sum()) for s in primary)) for v in VARIANTS}
    per_seed_diff = {str(s): {
        "d_recall": per_seed["V3"][str(s)]["V_B"]["recall"] - per_seed["V0"][str(s)]["V_B"]["recall"],
        "d_fpr": per_seed["V3"][str(s)]["V_B"]["fpr"] - per_seed["V0"][str(s)]["V_B"]["fpr"],
        "alerts_V0": per_seed["V0"][str(s)]["V_B"]["alerts"], "alerts_V3": per_seed["V3"][str(s)]["V_B"]["alerts"],
    } for s in seeds}

    # Bundle V3 seed 42
    bseed = int(cfg["bundle_seed"])
    t_b = thresholds["V3"][bseed]
    bundle_eval = {
        "protocol": str(PROTOCOL_PATH),
        "threshold_rule": "t_R = max_recall_threshold(score V_A, nhãn V_A, 0.998), so sánh score >= t_R",
        "V_B_role": "tái lập sau khi chọn: V_B đã dùng để chọn V3 ở #204, không phải xác nhận độc lập",
        "at_threshold": {k: tar.metrics(labels[m], scores["V3"][bseed][m], t_b) for k, m in masks.items()},
        "by_attack_cat_V_B": attack_recall_slices(labels[vb], (scores["V3"][bseed][vb] >= t_b).astype(int), cats[vb]),
        "final_test_accessed": False,
    }
    bundle_dir = output_dir / "bundle-v3-seed-42"
    log("bundle_build")
    build_bundle(bundle_dir, model=fitted["V3"]["models"][bseed], train_X43=tr_X, v3_features=specs["V3"]["features"],
                 study_preprocessor=fitted["V3"]["preprocessor"], threshold=t_b, evaluation=bundle_eval,
                 dataset_info=dataset_info, dataset_version=dataset_version,
                 split_manifest_sha256=split_manifest_sha256, commit=commit, seed=bseed)
    bundle_check = verify_bundle(bundle_dir, va_X, scores["V3"][bseed], vb, labels)
    log("bundle_verified")

    invariance_ok = all(invariance[str(s)]["all_unchanged"] for s in seeds) and \
        bundle_check["ttl_invariance_V_B"]["all_unchanged"] and \
        all(e["max_abs_score_change"] == 0.0 for e in bundle_check["ttl_invariance_V_B"]["perturbations"].values())
    bundle_ok = (bundle_check["max_abs_score_diff_vs_run"] == 0.0
                 and bundle_check["single_event_predict_status"] == "success")
    decision = decide(paired, alert_totals,
                      bundle_check["V_B_at_threshold"]["recall"] if bundle_ok else None, invariance_ok, cfg)

    # Kiểm tái lập
    ref = int(cfg["reference_seed"])
    v0_at_dec04 = tar.counts(labels[vb], scores["V0"][ref][vb] >= T_R_DEC04)
    reproduction: Dict[str, Any] = {
        "t_R_V0_seed42": thresholds["V0"].get(ref), "t_R_V3_seed42": thresholds["V3"].get(ref),
        "expected": EXPECTED,
        "t_R_V0_seed42_matches": thresholds["V0"].get(ref) == EXPECTED["t_R_V0_seed42"],
        "t_R_V3_seed42_matches": thresholds["V3"].get(ref) == EXPECTED["t_R_V3_seed42"],
        "V0_seed42_V_B_at_DEC04_t_R": {k: v0_at_dec04[k] for k in ("TP", "FN", "FP")},
        "V0_seed42_matches_expected_counts": all(v0_at_dec04[k] == val for k, val in
                                                 EXPECTED["V0_seed42_V_B_at_DEC04_t_R"].items()),
    }
    if dec04_scorer is not None:
        b_scores = np.asarray(dec04_scorer(va_X), dtype=float)
        reproduction["V0_seed42_vs_dec04_bundle_max_abs_score_diff"] = float(np.max(np.abs(b_scores - scores["V0"][ref])))

    # CV theo khối thời gian (mô tả)
    log("cv_start")
    keep_va = va_mask
    pool_X = pd.concat([tr_X, va_X.loc[keep_va]], ignore_index=True)
    pool = pd.DataFrame({
        "record_id": np.concatenate([tr_i["record_id"].astype(str).to_numpy(),
                                     va_i.loc[keep_va, "record_id"].astype(str).to_numpy()]),
        "label": np.concatenate([tr_y, labels[keep_va]]),
        "period": np.concatenate([tr_i["period"].to_numpy(dtype=str), va_i.loc[keep_va, "period"].to_numpy(dtype=str)]),
        "stime": np.concatenate([np.asarray(tr_i["stime"], dtype=float), np.asarray(va_i.loc[keep_va, "stime"],
                                                                                    dtype=float)]),
        "origin": np.concatenate([np.full(len(tr_i), "train"), np.full(int(keep_va.sum()), "V_A")]),
    })
    cv = time_block_cv(pool_X, pool, specs, cfg, log)
    log("cv_done")

    seed_summary = {}
    for v in VARIANTS:
        rec = [per_seed[v][str(s)]["V_B"]["recall"] for s in primary]
        fpr = [per_seed[v][str(s)]["V_B"]["fpr"] for s in primary]
        seed_summary[v] = {"recall_primary": {"mean": float(np.mean(rec)), "min": float(min(rec)), "max": float(max(rec))},
                           "fpr_primary": {"mean": float(np.mean(fpr)), "min": float(min(fpr)), "max": float(max(fpr))}}

    report = {
        **(meta or {}),
        "protocol": str(PROTOCOL_PATH),
        "protocol_sha256": tp.sha256_file(ROOT / PROTOCOL_PATH) if (ROOT / PROTOCOL_PATH).is_file() else None,
        "code_commit": commit,
        "created_at_utc": utc_now(),
        "smoke": bool(cfg["smoke"]),
        "status": ("đề xuất, chờ B duyệt" if not cfg["smoke"] else "smoke: dữ liệu tổng hợp, không phải kết quả"),
        "test_split_accessed": False,
        "config": {k: (list(v) if isinstance(v, tuple) else v) for k, v in cfg.items()},
        "counts": {
            "train_rows": int(len(tr_i)), "train_attacks": int(tr_y.sum()),
            "validation_rows": int(len(va_i)),
            "by_set": {k: {"rows": int(m.sum()), "attacks": int(labels[m].sum())} for k, m in masks.items()},
        },
        "features": {v: specs[v]["features"] for v in VARIANTS},
        "fit": {v: fitted[v]["fit"] for v in VARIANTS},
        "per_seed": per_seed,
        "per_seed_diff_V_B": per_seed_diff,
        "seed_summary_V_B": seed_summary,
        "paired_cluster_ci_time15_V_B": paired,
        "alerts_V_B_primary_total": alert_totals,
        "ttl_invariance_V3_V_B": invariance,
        "bundle": {"dir_in_output": bundle_dir.name, "model_version": MODEL_VERSION, "threshold": t_b,
                   "verification": bundle_check},
        "decision": decision,
        "reproduction_checks": reproduction,
        "time_block_cv": cv,
        "environment": tp.environment(),
    }
    (output_dir / "v3-candidate.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    write_cv_csv(output_dir / "cv-folds.csv", cv)
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    log("done")
    return report


def write_cv_csv(path: Path, cv: Dict[str, Any]) -> None:
    fields = ["fold", "period", "status", "held_rows", "held_attacks", "fit_rows", "threshold_rows",
              "threshold_attacks", "purged_time_rows", "purged_duplicate_rows", "variant", "t_R", "TP", "FN", "FP",
              "TN", "alerts", "recall", "fpr"]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for f in cv["folds"]:
            base = {k: f.get(k) for k in fields[:10]}
            if not f.get("variants"):
                writer.writerow({**base, "variant": ""})
            for v, e in f.get("variants", {}).items():
                writer.writerow({**base, "variant": v, **{k: e.get(k) for k in fields[11:]}, "t_R": e["t_R"]})


# ---------------------------------------------------------------- báo cáo

def _pct(value: Optional[float], digits: int = 2) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def _pts(value: Optional[float], digits: int = 3) -> str:
    return "-" if value is None else f"{100 * value:+.{digits}f}"


def _ci_pts(interval: Optional[Sequence[float]], digits: int = 3) -> str:
    return "-" if not interval else f"[{100 * interval[0]:+.{digits}f}; {100 * interval[1]:+.{digits}f}]"


def summary_markdown(report: Dict[str, Any]) -> str:
    d = report["decision"]
    lines = [
        "# Candidate V3 bỏ TTL: kết quả theo luật khai báo trước (đề xuất, chờ B duyệt)", "",
        f"Protocol `{report['protocol']}` (sha256 `{report['protocol_sha256']}`), commit `{report['code_commit']}`. "
        "Chỉ train và validation; không mở test. " + d["v_b_role"], "",
        f"## Kết luận theo luật: **{d['verdict']}**", "",
        "| Điều kiện | Giá trị | Ngưỡng | Đạt |", "|---|---|---|---|",
    ]
    val = d["values"]
    cfg = report["config"]
    rows = [
        ("L1 dRecall V3-V0 (5 seed mới, CI cụm 95%)",
         f"{_pts(val['d_recall_primary'])} điểm {_ci_pts(val['d_recall_ci_95'])}", f"cận dưới >= {100 * cfg['d_recall_min']:+.2f}",
         "L1_recall"),
        ("L2 dFPR V3-V0 (5 seed mới, CI cụm 95%)",
         f"{_pts(val['d_fpr_primary'])} điểm {_ci_pts(val['d_fpr_ci_95'])}", f"cận trên <= {100 * cfg['d_fpr_max']:+.2f}",
         "L2_fpr"),
        ("L3 alert V_B (tổng 5 seed) V3/V0",
         f"{val['alerts_V_B_primary_total']['V3']}/{val['alerts_V_B_primary_total']['V0']} = "
         f"{val['alert_ratio_V3_over_V0']:.4f}" if val["alert_ratio_V3_over_V0"] is not None else "-",
         f"<= {cfg['alert_ratio_max']}", "L3_alerts"),
        ("L4 recall V_B của bundle seed 42 (qua adapter)", _pct(val["bundle_recall_V_B"], 3),
         f">= {cfg['recall_target']}", "L4_bundle_R3"),
        ("L5 TTL +-1 và TTL benign không đổi số đếm V3 (6 seed + bundle)", "xem bảng bất biến", "không đổi",
         "L5_ttl_invariance_E4"),
    ]
    for name, value, limit, key in rows:
        lines.append(f"| {name} | {value} | {limit} | {'đạt' if d['checks'][key] else 'trượt'} |")

    lines += ["", "## Theo seed (V_B, mỗi seed dùng t_R riêng chọn trên V_A)", "",
              "| Seed | t_R V0 | t_R V3 | Recall V0 | Recall V3 | FPR V0 | FPR V3 | Alert V0 | Alert V3 | dRecall (điểm) | "
              "dFPR (điểm) |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    ps = report["per_seed"]
    for s, diff in report["per_seed_diff_V_B"].items():
        a, b = ps["V0"][s], ps["V3"][s]
        lines.append(f"| {s} | {a['t_R']:.6f} | {b['t_R']:.6f} | {_pct(a['V_B']['recall'], 3)} | "
                     f"{_pct(b['V_B']['recall'], 3)} | {_pct(a['V_B']['fpr'], 3)} | {_pct(b['V_B']['fpr'], 3)} | "
                     f"{a['V_B']['alerts']} | {b['V_B']['alerts']} | {_pts(diff['d_recall'])} | {_pts(diff['d_fpr'])} |")
    lines += ["", "CI cụm time15 của trung bình hiệu V3 - V0 theo nhóm seed (điểm %):", "",
              "| Nhóm | Seed | dRecall | CI 95% | dFPR | CI 95% |", "|---|---|---:|---|---:|---|"]
    for name, g in report["paired_cluster_ci_time15_V_B"]["groups"].items():
        lines.append(f"| {name} | {','.join(str(x) for x in g['seeds'])} | {_pts(g['d_recall'])} | "
                     f"{_ci_pts(g['d_recall_ci_95'])} | {_pts(g['d_fpr'])} | {_ci_pts(g['d_fpr_ci_95'])} |")

    lines += ["", "## Bất biến TTL của V3 (V_B)", "",
              "| Seed | Nhiễu | Recall | FPR | Alert | Chênh score lớn nhất | Số đếm không đổi |",
              "|---|---|---:|---:|---:|---:|---|"]
    for s, inv in report["ttl_invariance_V3_V_B"].items():
        lines.append(f"| {s} | không nhiễu | {_pct(inv['base']['recall'], 3)} | {_pct(inv['base']['fpr'], 3)} | "
                     f"{inv['base']['alerts']} | - | - |")
        for name, e in inv["perturbations"].items():
            lines.append(f"| {s} | {name} | {_pct(e['recall'], 3)} | {_pct(e['fpr'], 3)} | {e['alerts']} | "
                         f"{e['max_abs_score_change']:.3g} | {'có' if e['counts_unchanged'] else 'không'} |")
    bv = report["bundle"]["verification"]
    lines += ["", "## Bundle V3 seed 42", "",
              f"- model_version `{bv['model_version']}`, ngưỡng {bv['threshold']} ({bv['threshold_source']}), "
              f"Event {bv['event_feature_count']} feature, model {bv['model_feature_count']} feature.",
              f"- manifest.json sha256 `{bv['manifest_sha256']}`.",
              f"- Score qua adapter so với model trong lần chạy: chênh lớn nhất {bv['max_abs_score_diff_vs_run']:.3g}; "
              f"predict() một Event: {bv['single_event_predict_status']} (score khớp: {bv['single_event_score_matches']}).",
              f"- V_B tại ngưỡng: TP {bv['V_B_at_threshold']['TP']}, FN {bv['V_B_at_threshold']['FN']}, "
              f"FP {bv['V_B_at_threshold']['FP']}, recall {_pct(bv['V_B_at_threshold']['recall'], 3)}, "
              f"FPR {_pct(bv['V_B_at_threshold']['fpr'], 3)}.",
              "- Nhiễu TTL qua adapter (43 feature Event): " + ", ".join(
                  f"{n} chênh score {e['max_abs_score_change']:.3g}"
                  for n, e in bv["ttl_invariance_V_B"]["perturbations"].items()) + "."]

    cv = report["time_block_cv"]
    lines += ["", "## CV theo khối thời gian trên train + V_A (mô tả, không thuộc luật, không dùng V_B)", "",
              "| Fold | Đợt | Dòng giữ lại (attack) | Fit (attack) | Chọn ngưỡng (attack) | t_R V0 | t_R V3 | Recall V0 | "
              "Recall V3 | FPR V0 | FPR V3 | Alert V0 | Alert V3 |",
              "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for f in cv["folds"]:
        if f.get("status") != "ok":
            lines.append(f"| {f['fold']} | {f['period']} | {f['held_rows']} ({f['held_attacks']}) | {f['status']} "
                         "| | | | | | | | | |")
            continue
        a, b = f["variants"]["V0"], f["variants"]["V3"]
        lines.append(f"| {f['fold']} | {f['period']} | {f['held_rows']} ({f['held_attacks']}) | "
                     f"{f['fit_rows']} ({f['fit_attacks']}) | {f['threshold_rows']} ({f['threshold_attacks']}) | "
                     f"{a['t_R']:.4f} | {b['t_R']:.4f} | {_pct(a['recall'], 2)} | {_pct(b['recall'], 2)} | "
                     f"{_pct(a['fpr'], 3)} | {_pct(b['fpr'], 3)} | {a['alerts']} | {b['alerts']} |")
    if cv["pooled"]:
        p0, p3 = cv["pooled"]["V0"], cv["pooled"]["V3"]
        g = cv["pooled_cluster_ci_time15"]["groups"]["cv_seed"]
        lines += ["", f"Gộp các fold: recall V0 {_pct(p0['recall'], 3)} ({p0['TP']}/{p0['attacks']}), "
                  f"V3 {_pct(p3['recall'], 3)} ({p3['TP']}/{p3['attacks']}); FPR V0 {_pct(p0['fpr'], 3)}, "
                  f"V3 {_pct(p3['fpr'], 3)}; alert V0 {p0['alerts']}, V3 {p3['alerts']}. "
                  f"dRecall {_pts(g['d_recall'])} {_ci_pts(g['d_recall_ci_95'])}, "
                  f"dFPR {_pts(g['d_fpr'])} {_ci_pts(g['d_fpr_ci_95'])} (điểm, CI cụm time15)."]
    st = cv["threshold_stability"]
    lines += ["", "Độ ổn định t_R qua fold: " + "; ".join(
        f"{v} min {_num(st[v]['min'])}, max {_num(st[v]['max'])}" for v in VARIANTS) + "."]
    rc = report["reproduction_checks"]
    lines += ["", "## Kiểm tái lập", "",
              f"- t_R V0 seed 42: {rc['t_R_V0_seed42']} (kỳ vọng {EXPECTED['t_R_V0_seed42']}, khớp: "
              f"{rc['t_R_V0_seed42_matches']}).",
              f"- t_R V3 seed 42: {rc['t_R_V3_seed42']} (kỳ vọng {EXPECTED['t_R_V3_seed42']}, khớp: "
              f"{rc['t_R_V3_seed42_matches']}).",
              f"- V0 seed 42 tại t_R DEC04 trên V_B: {rc['V0_seed42_V_B_at_DEC04_t_R']} (khớp: "
              f"{rc['V0_seed42_matches_expected_counts']})."]
    if "V0_seed42_vs_dec04_bundle_max_abs_score_diff" in rc:
        lines.append(f"- V0 seed 42 so với bundle DEC04: chênh score lớn nhất "
                     f"{rc['V0_seed42_vs_dec04_bundle_max_abs_score_diff']:.3g}.")
    lines += ["", "Đếm: " + json.dumps(report["counts"], ensure_ascii=False), ""]
    return "\n".join(lines)


def _num(value: Optional[float], digits: int = 4) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


# ---------------------------------------------------------------- dữ liệu

def load_real(dataset_root: Path) -> Dict[str, Any]:
    """Train/validation qua loader của #204 (kiểm hash), thêm stime số cho train (CV theo khối thời gian)."""
    data = tar.load_real(dataset_root)
    meta = pd.read_csv(dataset_root / "train_metadata.csv", usecols=["record_id", "stime"], dtype="string",
                       keep_default_na=False)
    info = data["train_info"]
    if not meta["record_id"].astype(str).reset_index(drop=True).equals(info["record_id"].astype(str)):
        raise ValueError("train_metadata không thẳng hàng với train_info")
    info["stime"] = pd.to_numeric(meta["stime"].str.strip(), errors="coerce").to_numpy(dtype=float)
    return data


def make_synthetic(seed: int = 20261212) -> Dict[str, Any]:
    """Dữ liệu tổng hợp nhỏ của #204, thêm stime cho train theo đợt (rng riêng, khác seed 0 của #204 để stime không
    tương quan với nhãn). Không phải UNSW-NB15."""
    data = tar.make_synthetic()
    rng = np.random.default_rng(seed)
    info = data["train_info"]
    start = np.where(info["period"].to_numpy(dtype=str) == "P1", 1421884800.0, 1424131200.0)
    info["stime"] = start + rng.uniform(0, 86400, size=len(info))
    return data


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-root", type=Path)
    parser.add_argument("--bundle", type=Path, help="Bundle DEC04 seed 42 (đối chiếu V0)")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--commit", default=None)
    parser.add_argument("--restore-crlf", action="store_true",
                        help="Khôi phục CRLF trên bản sao bundle DEC04, chỉ khi hash sau khôi phục khớp manifest")
    parser.add_argument("--smoke", "--dry-run", dest="smoke", action="store_true",
                        help="Chạy trên dữ liệu tổng hợp nhỏ để kiểm code; không phải kết quả thí nghiệm")
    args = parser.parse_args(argv)
    cfg = config(args.smoke)
    commit = args.commit or tp.git_commit()
    meta: Dict[str, Any] = {}
    if args.smoke:
        report = run_core(make_synthetic(), cfg, args.output_dir,
                          dataset_info={"dataset_name": "synthetic-smoke", "synthetic": True},
                          dataset_version="smoke", split_manifest_sha256="smoke", commit=commit, meta=meta)
    else:
        if args.dataset_root is None or args.bundle is None:
            parser.error("--dataset-root và --bundle bắt buộc khi không dùng --smoke")
        from ml import train_compare as tc
        from ml.adapter import PredictionAdapter

        bundle_dir, bundle_restore = args.bundle, None
        if args.restore_crlf:
            bundle_dir = args.output_dir / "dec04-bundle-restored"
            bundle_restore = tp.restore_crlf_if_matches(args.bundle, bundle_dir)
        adapter = PredictionAdapter(bundle_dir, threshold_override=T_R_DEC04)
        base = list(adapter.event_feature_columns)
        if len(base) != 43 or list(adapter.model_feature_columns) != base:
            raise ValueError("Bundle DEC04 phải có 43 feature, model features trùng event features")
        hashes, split_manifest = tc.verify_dataset_inputs(args.dataset_root)
        data = load_real(args.dataset_root)
        if list(data["train_X"].columns) != base:
            raise ValueError("Thứ tự feature của dataset khác bundle DEC04")
        tr_y = data["train_info"]["label"].to_numpy(dtype=int)
        va_y = data["validation_info"]["label"].to_numpy(dtype=int)
        dataset_info = {
            "dataset_name": "UNSW-NB15", "dataset_version": split_manifest["dataset_version"],
            "train_samples": int(len(tr_y)), "validation_samples": int(len(va_y)),
            "training_label_counts": {"0": int((tr_y == 0).sum()), "1": int((tr_y == 1).sum())},
            "validation_label_counts": {"0": int((va_y == 0).sum()), "1": int((va_y == 1).sum())},
            "positive_class": 1, "positive_class_description": "malicious/attack",
            "input_file_sha256": hashes,
        }
        meta.update({"dataset_manifest_sha256": hashes["split_manifest.json"], "dec04_bundle_restore": bundle_restore,
                     "dec04_bundle_manifest_sha256": tp.sha256_file(bundle_dir / "manifest.json")})
        report = run_core(data, cfg, args.output_dir, dataset_info=dataset_info,
                          dataset_version=split_manifest["dataset_version"],
                          split_manifest_sha256=hashes["split_manifest.json"], commit=commit,
                          dec04_scorer=lambda frame: adapter.predict_proba_df(frame.loc[:, base]).to_numpy(dtype=float),
                          meta=meta)
    print(json.dumps({"smoke": report["smoke"], "verdict": report["decision"]["verdict"],
                      "checks": report["decision"]["checks"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
