"""Ablation TTL, cổng và mã hóa cột FTP/HTTP (protocol data/protocols/ml-ablation-shortcut.v1.json).

Train lại model baseline 43 feature của B (cùng siêu tham số, chỉ đổi random_state theo seed) với các cấu hình
bỏ hoặc mã hóa lại cột, chọn t_R/t_H trên V_A theo luật DEC04 của B, chấm trên V_B (gộp và theo đợt ghi P1/P2),
rồi lặp lại protocol temporal shift P1 -> P2 của #126 cho từng cấu hình. Chỉ đọc train/validation; không mở test.
Không sửa code trong ml/: dùng ml.preprocess.Preprocessor, ml.features.transform_for_model và hai hàm chọn ngưỡng
của ml/experiments/threshold_sweep_b2.py.

Chạy trên máy thuê:
    python -m evaluation.ml_ablation --dataset-root DS --template-bundle BUNDLE --output-dir OUT
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from evaluation import temporal_shift as ts

PROTOCOL_PATH = Path("data/protocols/ml-ablation-shortcut.v1.json")
SEEDS = (42, 43, 44)
T_R_TARGET_V_A = 0.998
T_R_CONFIRM_V_B = 0.995
FPR_ALPHA = 0.0025
TTL_COLUMNS = ("sttl", "dttl", "ct_state_ttl")
PORT_COLUMNS = ("sport", "dsport")
FTP_HTTP_COLUMNS = ("is_ftp_login", "ct_ftp_cmd", "ct_flw_http_mthd")
STTL_RULE_VALUES = (62, 63, 254, 255)
CONFIG_ORDER = ("full", "no_ttl", "no_ports", "no_ttl_ports", "ftp_http_flag", "ftp_http_drop")
EVAL_SETS = ("V_B", "V_B_P1", "V_B_P2")

# Luật kết luận khai báo trước (decision_rule_declared_now trong protocol).
WORSE = {"ap": -0.005, "recall_H": -0.02, "fpr_R": 0.0025}
NO_CHANGE = {"ap": 0.002, "recall_H": 0.005, "fpr_R": 0.001}
NOISE_FACTOR = 2.0
TRANSFER = {"fpr": 0.0025, "recall": 0.005, "ap": 0.005}
GAP_DELTA = 0.005


def _threshold_helpers():
    """Hai hàm chọn ngưỡng của B (DEC04), import từ ml/experiments, không chép lại."""
    from ml.experiments.threshold_sweep_b2 import max_recall_threshold, min_fpr_threshold

    return max_recall_threshold, min_fpr_threshold


def encode_ftp_http_flag(frame: pd.DataFrame) -> pd.DataFrame:
    """Cờ <cột>_blank (1 nếu trống), ô trống điền 0, is_ftp_login kẹp về 0/1. Không đọc nhãn, không học gì."""
    out = frame.copy()
    for column in FTP_HTTP_COLUMNS:
        values = pd.to_numeric(out[column], errors="raise")
        out[f"{column}_blank"] = values.isna().astype(int)
        values = values.fillna(0.0)
        if column == "is_ftp_login":
            values = (values > 0).astype(float)
        out[column] = values
    return out


def build_configs(base_features: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    base = ts.feature_columns_ok(base_features)
    missing = [c for c in TTL_COLUMNS + PORT_COLUMNS + FTP_HTTP_COLUMNS if c not in base]
    if missing:
        raise ValueError("Bundle mẫu thiếu cột cần ablation: " + ", ".join(missing))

    def without(columns):
        return [c for c in base if c not in set(columns)]

    flag_columns = list(base) + [f"{c}_blank" for c in FTP_HTTP_COLUMNS]
    configs = {
        "full": {"features": list(base), "encode": None, "removed": [], "added": []},
        "no_ttl": {"features": without(TTL_COLUMNS), "encode": None, "removed": list(TTL_COLUMNS), "added": []},
        "no_ports": {"features": without(PORT_COLUMNS), "encode": None, "removed": list(PORT_COLUMNS), "added": []},
        "no_ttl_ports": {"features": without(TTL_COLUMNS + PORT_COLUMNS), "encode": None,
                         "removed": list(TTL_COLUMNS + PORT_COLUMNS), "added": []},
        "ftp_http_flag": {"features": flag_columns, "encode": encode_ftp_http_flag, "removed": [],
                          "added": [f"{c}_blank" for c in FTP_HTTP_COLUMNS]},
        "ftp_http_drop": {"features": without(FTP_HTTP_COLUMNS), "encode": None,
                          "removed": list(FTP_HTTP_COLUMNS), "added": []},
    }
    for config in configs.values():
        ts.feature_columns_ok(config["features"])
    return configs


def prepare(frame: pd.DataFrame, encode: Optional[Callable]) -> pd.DataFrame:
    return encode(frame) if encode is not None else frame


def fit_preprocessor(X_train: pd.DataFrame, features: List[str], forbidden: Sequence[str]):
    from ml.preprocess import Preprocessor

    forbidden = list(forbidden)
    if not ts.FORBIDDEN_FEATURES.issubset(forbidden):
        raise ValueError("Preprocessor phải loại srcip, dstip, stime, ltime, label, attack_cat")
    preprocessor = Preprocessor(forbidden_columns=forbidden)
    preprocessor.fit(X_train.loc[:, features])
    if set(preprocessor.feature_columns) != set(features):
        raise ValueError("Preprocessor không giữ đúng feature list của cấu hình")
    return preprocessor


def to_matrix(preprocessor, X: pd.DataFrame, features: List[str]) -> pd.DataFrame:
    from ml.features import transform_for_model

    return transform_for_model(preprocessor, X.loc[:, features], features)


def fit_model(template_model, matrix: pd.DataFrame, labels: np.ndarray, seed: int):
    from sklearn.base import clone

    model = clone(template_model)
    model.set_params(random_state=int(seed))
    model.fit(matrix, np.asarray(labels, dtype=int))
    return model


def proba(model, matrix: pd.DataFrame) -> np.ndarray:
    classes = list(model.classes_)
    return np.asarray(model.predict_proba(matrix)[:, classes.index(1)], dtype=float)


def eval_metrics(labels: np.ndarray, scores: np.ndarray, threshold: float,
                 categories: Optional[np.ndarray] = None) -> Dict[str, Any]:
    report = ts.binary_metrics(labels, scores, threshold)
    if categories is not None:
        report["by_attack_cat"] = ts.category_recall(categories, labels, scores, threshold)
    return report


def summarize(values: Sequence[Optional[float]]) -> Dict[str, Optional[float]]:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return {"mean": None, "min": None, "max": None, "n": 0}
    return {"mean": float(np.mean(clean)), "min": float(min(clean)), "max": float(max(clean)), "n": len(clean)}


def pooled_arm(config: Dict[str, Any], data: Dict[str, Any], template_model, forbidden: Sequence[str],
               seeds: Sequence[int]) -> Dict[str, Any]:
    max_recall_threshold, min_fpr_threshold = _threshold_helpers()
    features = config["features"]
    tr_X = prepare(data["train_X"], config["encode"])
    va_X = prepare(data["validation_X"], config["encode"])
    tr_i, va_i = data["train_info"], data["validation_info"]
    started = time.time()
    preprocessor = fit_preprocessor(tr_X, features, forbidden)
    train_matrix = to_matrix(preprocessor, tr_X, features)
    val_matrix = to_matrix(preprocessor, va_X, features)
    labels = va_i["label"].to_numpy(dtype=int)
    masks = {
        "V_A": (va_i["half"] == "V_A").to_numpy(),
        "V_B": (va_i["half"] == "V_B").to_numpy(),
        "V_B_P1": ((va_i["half"] == "V_B") & (va_i["period"] == "P1")).to_numpy(),
        "V_B_P2": ((va_i["half"] == "V_B") & (va_i["period"] == "P2")).to_numpy(),
    }
    per_seed_scores, models_info = {}, {}
    for seed in seeds:
        t0 = time.time()
        model = fit_model(template_model, train_matrix, tr_i["label"].to_numpy(dtype=int), seed)
        per_seed_scores[seed] = proba(model, val_matrix)
        models_info[str(seed)] = {"n_iter": int(getattr(model, "n_iter_", -1)), "fit_seconds": round(time.time() - t0, 1)}
    va_mask = masks["V_A"]
    per_seed_t_R = {s: float(max_recall_threshold(per_seed_scores[s][va_mask], labels[va_mask], T_R_TARGET_V_A))
                    for s in seeds}
    per_seed_t_H = {s: float(min_fpr_threshold(per_seed_scores[s][va_mask], labels[va_mask], FPR_ALPHA)[0])
                    for s in seeds}
    t_R = min(per_seed_t_R.values())
    t_H = max(per_seed_t_H.values())
    cats = va_i["attack_cat"].to_numpy()
    seeds_out = {}
    for seed in seeds:
        scores = per_seed_scores[seed]
        entry = {"model": models_info[str(seed)], "per_seed_t_R_on_V_A": per_seed_t_R[seed],
                 "per_seed_t_H_on_V_A": per_seed_t_H[seed], "sets": {}}
        for name in ("V_A",) + EVAL_SETS:
            mask = masks[name]
            entry["sets"][name] = {
                "average_precision": ts.average_precision(labels[mask], scores[mask]),
                "at_t_R": eval_metrics(labels[mask], scores[mask], t_R, cats[mask] if name == "V_B" else None),
                "at_t_H": eval_metrics(labels[mask], scores[mask], t_H),
            }
        p1 = entry["sets"]["V_B_P1"]["at_t_R"]["fpr"]
        p2 = entry["sets"]["V_B_P2"]["at_t_R"]["fpr"]
        entry["period_gap_fpr_at_t_R"] = None if p1 is None or p2 is None else p2 - p1
        entry["t_R_confirmed_on_V_B"] = bool(entry["sets"]["V_B"]["at_t_R"]["recall"] >= T_R_CONFIRM_V_B)
        seeds_out[str(seed)] = entry
    return {
        "t_R": t_R, "t_R_in_range": bool(0.5 <= t_R <= 0.9999),
        "t_H": t_H, "t_H_in_range": bool(0.5 <= t_H <= 0.9999),
        "seeds": seeds_out, "seconds": round(time.time() - started, 1),
        "_scores_seed": {int(s): per_seed_scores[s] for s in seeds},
    }


def temporal_arm(config: Dict[str, Any], data: Dict[str, Any], template_model, forbidden: Sequence[str],
                 seeds: Sequence[int]) -> Dict[str, Any]:
    """Protocol temporal-shift.v1 cho một cấu hình: train một đợt, ngưỡng recall 0.995 trên V_A cùng đợt."""
    features = config["features"]
    tr_X = prepare(data["train_X"], config["encode"])
    va_X = prepare(data["validation_X"], config["encode"])
    tr_i, va_i = data["train_info"], data["validation_info"]
    labels = va_i["label"].to_numpy(dtype=int)
    cats = va_i["attack_cat"].to_numpy()
    out: Dict[str, Any] = {str(s): {"directions": {}} for s in seeds}
    for own in ts.PERIODS:
        other = "P2" if own == "P1" else "P1"
        train_mask = (tr_i["period"] == own).to_numpy()
        preprocessor = fit_preprocessor(tr_X.loc[train_mask], features, forbidden)
        train_matrix = to_matrix(preprocessor, tr_X.loc[train_mask], features)
        sel = ((va_i["period"] == own) & (va_i["half"] == "V_A")).to_numpy()
        in_mask = ((va_i["period"] == own) & (va_i["half"] == "V_B")).to_numpy()
        cross = (va_i["period"] == other).to_numpy()
        needed = sel | in_mask | cross
        val_matrix = to_matrix(preprocessor, va_X.loc[needed], features)
        index_of = np.flatnonzero(needed)
        for seed in seeds:
            model = fit_model(template_model, train_matrix, tr_i.loc[train_mask, "label"].to_numpy(dtype=int), seed)
            scores_needed = proba(model, val_matrix)
            scores = np.full(len(va_i), np.nan)
            scores[index_of] = scores_needed
            threshold = ts.threshold_for_recall(labels[sel], scores[sel], ts.RECALL_TARGET)
            direction = {
                "train_period": own, "eval_other_period": other,
                "train_rows": int(train_mask.sum()), "train_attacks": int(tr_i.loc[train_mask, "label"].sum()),
                "selection_rows": int(sel.sum()), "selection_attacks": int(labels[sel].sum()),
                "threshold": threshold, "n_iter": int(getattr(model, "n_iter_", -1)),
                "selection_recall_at_threshold": ts.binary_metrics(labels[sel], scores[sel], threshold)["recall"],
                "in_period": ts.evaluate_set(labels[in_mask], cats[in_mask], scores[in_mask], threshold),
                "cross_period": ts.evaluate_set(labels[cross], cats[cross], scores[cross], threshold),
            }
            out[str(seed)]["directions"][f"train_{own}"] = direction
    for seed in seeds:
        out[str(seed)]["decision"] = ts.decide(out[str(seed)]["directions"])
    return out


def sttl_rule(data: Dict[str, Any]) -> Dict[str, Any]:
    va_X, va_i = data["validation_X"], data["validation_info"]
    sttl = pd.to_numeric(va_X["sttl"], errors="coerce")
    flags = sttl.isin(STTL_RULE_VALUES).to_numpy().astype(float)
    labels = va_i["label"].to_numpy(dtype=int)
    out = {}
    for name, mask in (("V_B", (va_i["half"] == "V_B").to_numpy()),
                       ("V_B_P1", ((va_i["half"] == "V_B") & (va_i["period"] == "P1")).to_numpy()),
                       ("V_B_P2", ((va_i["half"] == "V_B") & (va_i["period"] == "P2")).to_numpy())):
        metrics = ts.binary_metrics(labels[mask], flags[mask], 0.5)
        metrics.pop("average_precision", None)
        out[name] = metrics
    return {"rule": "sttl in {62,63,254,255} => attack", "values": list(STTL_RULE_VALUES), "sets": out}


def blank_counts(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    for split in ("train", "validation"):
        X, info = data[f"{split}_X"], data[f"{split}_info"]
        for period in ts.PERIODS:
            mask = (info["period"] == period).to_numpy()
            for column in FTP_HTTP_COLUMNS:
                values = pd.to_numeric(X.loc[mask, column], errors="coerce")
                rows.append({"split": split, "period": period, "column": column, "rows": int(mask.sum()),
                             "blank": int(values.isna().sum()), "zero": int((values == 0).sum())})
    return rows


def _seed_metric(pooled: Dict[str, Any], seed: str, name: str) -> Optional[float]:
    vb = pooled["seeds"][seed]["sets"]["V_B"]
    return {"ap": vb["average_precision"], "fpr_R": vb["at_t_R"]["fpr"], "recall_H": vb["at_t_H"]["recall"],
            "recall_R": vb["at_t_R"]["recall"]}[name]


def compare_pooled(full: Dict[str, Any], other: Dict[str, Any], seeds: Sequence[int]) -> Dict[str, Any]:
    deltas, noise = {}, {}
    for name in ("ap", "fpr_R", "recall_H", "recall_R"):
        diffs = [_seed_metric(other, str(s), name) - _seed_metric(full, str(s), name) for s in seeds]
        base = [_seed_metric(full, str(s), name) for s in seeds]
        deltas[name] = summarize(diffs)
        noise[name] = NOISE_FACTOR * (max(base) - min(base))
    d = {k: deltas[k]["mean"] for k in deltas}
    real = {k: abs(d[k]) > noise[k] for k in ("ap", "fpr_R", "recall_H")}
    worse = [k for k, hit in (("ap", d["ap"] <= WORSE["ap"]), ("recall_H", d["recall_H"] <= WORSE["recall_H"]),
                              ("fpr_R", d["fpr_R"] >= WORSE["fpr_R"])) if hit and real[k]]
    better = [k for k, hit in (("ap", d["ap"] >= -WORSE["ap"]), ("recall_H", d["recall_H"] >= -WORSE["recall_H"]),
                               ("fpr_R", d["fpr_R"] <= -WORSE["fpr_R"])) if hit and real[k]]
    if worse:
        verdict = "worse"
    elif better:
        verdict = "better"
    elif all(abs(d[k]) < NO_CHANGE[k] for k in NO_CHANGE):
        verdict = "no_material_change"
    else:
        verdict = "unclear"
    gap_full = summarize([full["seeds"][str(s)]["period_gap_fpr_at_t_R"] for s in seeds])["mean"]
    gap_other = summarize([other["seeds"][str(s)]["period_gap_fpr_at_t_R"] for s in seeds])["mean"]
    gap_delta = gap_other - gap_full
    gap = "gap_reduced" if gap_delta <= -GAP_DELTA else "gap_increased" if gap_delta >= GAP_DELTA else "gap_unchanged"
    unconfirmed = [s for s in seeds if not other["seeds"][str(s)]["t_R_confirmed_on_V_B"]]
    return {"deltas_vs_full": deltas, "noise_guard": noise, "passes_noise_guard": real,
            "worse_criteria_hit": worse, "better_criteria_hit": better, "verdict": verdict,
            "period_gap_mean": gap_other, "period_gap_full_mean": gap_full, "period_gap_delta": gap_delta,
            "period_gap_verdict": gap, "seeds_failing_t_R_confirmation_on_V_B": unconfirmed}


def compare_temporal(full: Dict[str, Any], other: Dict[str, Any], seeds: Sequence[int],
                     direction: str = "train_P1") -> Dict[str, Any]:
    def get(arm, seed, key):
        cross = arm[str(seed)]["directions"][direction]["cross_period"]
        return {"fpr": cross["fpr"], "recall": cross["recall"], "ap": cross["average_precision"]}[key]

    deltas = {k: summarize([get(other, s, k) - get(full, s, k) for s in seeds]) for k in ("fpr", "recall", "ap")}
    d = {k: v["mean"] for k, v in deltas.items()}
    good = d["fpr"] <= -TRANSFER["fpr"] or d["recall"] >= TRANSFER["recall"] or d["ap"] >= TRANSFER["ap"]
    bad = d["fpr"] >= TRANSFER["fpr"] or d["recall"] <= -TRANSFER["recall"] or d["ap"] <= -TRANSFER["ap"]
    verdict = "mixed" if good and bad else "transfer_better" if good else "transfer_worse" if bad else "no_material_change"
    return {"direction": direction, "deltas_vs_full_cross_period": deltas, "verdict": verdict}


def aggregate_pooled(pooled: Dict[str, Any], seeds: Sequence[int]) -> Dict[str, Any]:
    out = {}
    for name in ("V_A",) + EVAL_SETS:
        sets = [pooled["seeds"][str(s)]["sets"][name] for s in seeds]
        out[name] = {
            "average_precision": summarize([x["average_precision"] for x in sets]),
            "recall_at_t_R": summarize([x["at_t_R"]["recall"] for x in sets]),
            "fpr_at_t_R": summarize([x["at_t_R"]["fpr"] for x in sets]),
            "precision_at_t_R": summarize([x["at_t_R"]["precision"] for x in sets]),
            "recall_at_t_H": summarize([x["at_t_H"]["recall"] for x in sets]),
            "fpr_at_t_H": summarize([x["at_t_H"]["fpr"] for x in sets]),
            "rows": sets[0]["at_t_R"]["rows"], "attacks": sets[0]["at_t_R"]["attacks"],
        }
    out["period_gap_fpr_at_t_R"] = summarize([pooled["seeds"][str(s)]["period_gap_fpr_at_t_R"] for s in seeds])
    cats: Dict[str, Dict[str, Any]] = {}
    for s in seeds:
        for row in pooled["seeds"][str(s)]["sets"]["V_B"]["at_t_R"]["by_attack_cat"]:
            entry = cats.setdefault(row["attack_cat"], {"support": row["support"], "recall": []})
            entry["recall"].append(row["recall"])
    out["V_B_recall_by_attack_cat_at_t_R"] = {k: {"support": v["support"], **summarize(v["recall"])}
                                              for k, v in sorted(cats.items())}
    return out


def aggregate_temporal(temporal: Dict[str, Any], seeds: Sequence[int]) -> Dict[str, Any]:
    out = {}
    for direction in ("train_P1", "train_P2"):
        rows = [temporal[str(s)]["directions"][direction] for s in seeds]
        out[direction] = {
            "threshold": summarize([r["threshold"] for r in rows]),
            "in_period_recall": summarize([r["in_period"]["recall"] for r in rows]),
            "in_period_fpr": summarize([r["in_period"]["fpr"] for r in rows]),
            "in_period_ap": summarize([r["in_period"]["average_precision"] for r in rows]),
            "cross_recall": summarize([r["cross_period"]["recall"] for r in rows]),
            "cross_fpr": summarize([r["cross_period"]["fpr"] for r in rows]),
            "cross_ap": summarize([r["cross_period"]["average_precision"] for r in rows]),
            "cross_oracle_threshold": summarize([r["cross_period"]["oracle_threshold_for_recall_target"] for r in rows]),
        }
    out["verdicts"] = {str(s): temporal[str(s)]["decision"]["verdict"] for s in seeds}
    return out


def reproduction_checks(template, data: Dict[str, Any], full_pooled: Dict[str, Any],
                        full_temporal: Dict[str, Any]) -> Dict[str, Any]:
    va_X, va_i = data["validation_X"], data["validation_info"]
    vb = (va_i["half"] == "V_B").to_numpy()
    labels = va_i["label"].to_numpy(dtype=int)[vb]
    bundle_scores = template.predict_proba_df(va_X.loc[vb, template.event_feature_columns]).to_numpy(dtype=float)
    out: Dict[str, Any] = {"bundle_vs_full_seed42_on_V_B": None, "temporal_full_seed42_vs_pr126": None}
    if 42 in full_pooled["_scores_seed"]:
        ours = full_pooled["_scores_seed"][42][vb]
        out["bundle_vs_full_seed42_on_V_B"] = {
            "bundle_average_precision": ts.average_precision(labels, bundle_scores),
            "retrained_average_precision": ts.average_precision(labels, ours),
            "max_abs_score_diff": float(np.max(np.abs(bundle_scores - ours))),
            "mean_abs_score_diff": float(np.mean(np.abs(bundle_scores - ours))),
            "note": "Bundle mẫu dùng preprocessor đời cũ (không có vocabulary categorical cố định); bản train lại dùng "
                    "Preprocessor hiện tại như #126, nên không kỳ vọng trùng từng score.",
        }
    pr126 = Path("evaluation/reports/v1.0.0-A-temporal-shift/temporal-shift.json")
    if "42" in full_temporal and pr126.is_file():
        old = json.loads(pr126.read_text(encoding="utf-8"))["directions"]
        new = full_temporal["42"]["directions"]
        out["temporal_full_seed42_vs_pr126"] = {
            d: {"threshold_diff": new[d]["threshold"] - old[d]["threshold"],
                "cross_recall_diff": new[d]["cross_period"]["recall"] - old[d]["cross_period"]["recall"],
                "cross_fpr_diff": new[d]["cross_period"]["fpr"] - old[d]["cross_period"]["fpr"]}
            for d in ("train_P1", "train_P2") if d in old and d in new}
    return out


def run(dataset_root: Path, template_bundle: Path, output_dir: Path, commit: str = "unknown",
        seeds: Sequence[int] = SEEDS, configs: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    from ml.adapter import PredictionAdapter

    output_dir.mkdir(parents=True, exist_ok=True)
    protocol_sha = ts.sha256_file(PROTOCOL_PATH) if PROTOCOL_PATH.is_file() else None
    template = PredictionAdapter(template_bundle, threshold_override=ts.FROZEN_T_R)
    base = ts.feature_columns_ok(template.event_feature_columns)
    if list(template.model_feature_columns) != base:
        raise ValueError("Bundle mẫu phải có model features trùng event features (43F)")
    forbidden = list(template.preprocessor.forbidden_columns)
    all_configs = build_configs(base)
    names = list(configs) if configs else list(CONFIG_ORDER)
    if names[0] != "full":
        raise ValueError("Cấu hình đầu tiên phải là full (đối chứng)")

    data = ts.load_inputs(dataset_root)
    tr_i, va_i = data["train_info"], data["validation_info"]
    progress = output_dir / "progress.log"
    results: Dict[str, Any] = {}
    for name in names:
        config = all_configs[name]
        with progress.open("a", encoding="utf-8") as log:
            log.write(f"{datetime.now(timezone.utc).isoformat()} start {name}\n")
        pooled = pooled_arm(config, data, template.model, forbidden, seeds)
        temporal = temporal_arm(config, data, template.model, forbidden, seeds)
        results[name] = {"features": config["features"], "feature_count": len(config["features"]),
                         "removed": config["removed"], "added": config["added"],
                         "pooled": pooled, "temporal": temporal}
        with progress.open("a", encoding="utf-8") as log:
            log.write(f"{datetime.now(timezone.utc).isoformat()} done {name} pooled_s={pooled['seconds']}\n")

    repro = reproduction_checks(template, data, results["full"]["pooled"], results["full"]["temporal"])
    full = results["full"]
    for name in names:
        entry = results[name]
        entry["pooled_summary"] = aggregate_pooled(entry["pooled"], seeds)
        entry["temporal_summary"] = aggregate_temporal(entry["temporal"], seeds)
        if name != "full":
            entry["comparison"] = compare_pooled(full["pooled"], entry["pooled"], seeds)
            entry["temporal_comparison"] = {d: compare_temporal(full["temporal"], entry["temporal"], seeds, d)
                                            for d in ("train_P1", "train_P2")}
    for entry in results.values():
        entry["pooled"].pop("_scores_seed", None)

    report = {
        "protocol": str(PROTOCOL_PATH), "protocol_sha256": protocol_sha, "code_commit": commit,
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "dataset_manifest_sha256": ts.sha256_file(dataset_root / "split_manifest.json"),
        "template_bundle": {"model_version": template.model_version,
                            "preprocessing_version": template.preprocessing_version,
                            "preprocessor_forbidden_columns": forbidden,
                            "params": {k: (v if isinstance(v, (int, float, str, bool, type(None))) else str(v))
                                       for k, v in template.model.get_params().items()}},
        "seeds": list(seeds), "test_split_accessed": False,
        "threshold_rules": {"t_R": f"min over seeds of max threshold with V_A recall >= {T_R_TARGET_V_A}",
                            "t_R_confirmation_V_B": T_R_CONFIRM_V_B,
                            "t_H": f"max over seeds of min threshold with V_A FP <= floor({FPR_ALPHA} x benign)",
                            "temporal": f"per seed, max threshold with same-period V_A recall >= {ts.RECALL_TARGET}"},
        "counts": ts.counts_table(tr_i, "train") + ts.counts_table(va_i, "validation"),
        "unknown_period_rows_excluded": {"train": int((tr_i["period"] == "unknown").sum()),
                                         "validation": int((va_i["period"] == "unknown").sum())},
        "ftp_http_blank_counts": blank_counts(data),
        "sttl_rule_reference": sttl_rule(data),
        "reproduction_checks": repro,
        "configs": results,
        "environment": ts.environment(),
    }
    (output_dir / "ml-ablation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    return report


def _pct(value: Optional[float], digits: int = 2) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def _mm(stat: Dict[str, Optional[float]], digits: int = 2, pct: bool = True) -> str:
    if stat["mean"] is None:
        return "-"
    if pct:
        return f"{100 * stat['mean']:.{digits}f}% ({100 * stat['min']:.{digits}f}-{100 * stat['max']:.{digits}f})"
    return f"{stat['mean']:.4f} ({stat['min']:.4f}-{stat['max']:.4f})"


def _delta(value: Optional[float], pct: bool = True) -> str:
    if value is None:
        return "-"
    return f"{100 * value:+.3f} điểm %" if pct else f"{value:+.4f}"


def summary_markdown(report: Dict[str, Any]) -> str:
    configs = report["configs"]
    lines = [
        "# Ablation TTL, cổng và mã hóa cột FTP/HTTP",
        "",
        f"Protocol `{report['protocol']}` (sha256 `{report['protocol_sha256']}`), commit `{report['code_commit']}`. "
        f"Seed {', '.join(str(s) for s in report['seeds'])}. Không mở test. Số dạng trung bình (min-max qua seed).",
        "",
        "## 1. Pooled (train cả hai đợt), chấm trên V_B",
        "",
        "| Cấu hình | Số feature | t_R | t_H | AP V_B | Recall@t_R V_B | FPR@t_R V_B | Recall@t_H V_B | FPR@t_H V_B |",
        "|---|---:|---:|---:|---|---|---|---|---|",
    ]
    for name, entry in configs.items():
        s, p = entry["pooled_summary"]["V_B"], entry["pooled"]
        lines.append(f"| {name} | {entry['feature_count']} | {p['t_R']:.4f}{'' if p['t_R_in_range'] else ' (ngoài khoảng)'} | "
                     f"{p['t_H']:.4f}{'' if p['t_H_in_range'] else ' (ngoài khoảng)'} | "
                     f"{_mm(s['average_precision'], pct=False)} | {_mm(s['recall_at_t_R'])} | {_mm(s['fpr_at_t_R'], 3)} | "
                     f"{_mm(s['recall_at_t_H'])} | {_mm(s['fpr_at_t_H'], 3)} |")
    lines += ["", "## 2. Theo đợt ghi (V_B ∩ P1 và V_B ∩ P2), cùng t_R/t_H", "",
              "| Cấu hình | AP P1 | AP P2 | Recall@t_R P1 | Recall@t_R P2 | FPR@t_R P1 | FPR@t_R P2 | Khoảng cách FPR (P2-P1) | Recall@t_H P1 | Recall@t_H P2 |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for name, entry in configs.items():
        s1, s2 = entry["pooled_summary"]["V_B_P1"], entry["pooled_summary"]["V_B_P2"]
        lines.append(f"| {name} | {_mm(s1['average_precision'], pct=False)} | {_mm(s2['average_precision'], pct=False)} | "
                     f"{_mm(s1['recall_at_t_R'])} | {_mm(s2['recall_at_t_R'])} | {_mm(s1['fpr_at_t_R'], 3)} | "
                     f"{_mm(s2['fpr_at_t_R'], 3)} | {_mm(entry['pooled_summary']['period_gap_fpr_at_t_R'], 3)} | "
                     f"{_mm(s1['recall_at_t_H'])} | {_mm(s2['recall_at_t_H'])} |")
    lines += ["", "## 3. Temporal (protocol #126): train một đợt, chấm đợt còn lại", "",
              "| Cấu hình | Hướng | Ngưỡng (V_A cùng đợt) | Recall cùng đợt | FPR cùng đợt | Recall đợt khác | FPR đợt khác | AP đợt khác | Ngưỡng oracle đợt khác | Verdict #126 theo seed |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for name, entry in configs.items():
        t = entry["temporal_summary"]
        verdicts = ", ".join(f"{k}:{v}" for k, v in t["verdicts"].items())
        for direction, label in (("train_P1", "P1 -> P2"), ("train_P2", "P2 -> P1")):
            r = t[direction]
            lines.append(f"| {name} | {label} | {_mm(r['threshold'], pct=False)} | {_mm(r['in_period_recall'])} | "
                         f"{_mm(r['in_period_fpr'], 3)} | {_mm(r['cross_recall'])} | {_mm(r['cross_fpr'], 3)} | "
                         f"{_mm(r['cross_ap'], pct=False)} | {_mm(r['cross_oracle_threshold'], pct=False)} | "
                         f"{verdicts if direction == 'train_P1' else ''} |")
    lines += ["", "## 4. Kết luận theo luật khai báo trước (so với full, trung bình chênh lệch cùng seed)", "",
              "| Cấu hình | dAP V_B | dFPR@t_R V_B | dRecall@t_H V_B | Verdict V_B | Khoảng cách đợt | Temporal P1 -> P2 | Temporal P2 -> P1 | Seed không qua xác nhận t_R |",
              "|---|---|---|---|---|---|---|---|---|"]
    for name, entry in configs.items():
        if name == "full":
            continue
        c = entry["comparison"]
        d = c["deltas_vs_full"]
        tc = entry["temporal_comparison"]
        lines.append(f"| {name} | {_delta(d['ap']['mean'], pct=False)} | {_delta(d['fpr_R']['mean'])} | "
                     f"{_delta(d['recall_H']['mean'])} | **{c['verdict']}** | {c['period_gap_verdict']} "
                     f"({_delta(c['period_gap_delta'])}) | {tc['train_P1']['verdict']} | {tc['train_P2']['verdict']} | "
                     f"{', '.join(str(s) for s in c['seeds_failing_t_R_confirmation_on_V_B']) or 'không'} |")
    full_noise = next((e["comparison"]["noise_guard"] for n, e in configs.items() if n != "full"), None)
    if full_noise:
        lines += ["", f"Noise guard (2 x khoảng seed của full): AP {full_noise['ap']:.4f}, "
                      f"FPR@t_R {100 * full_noise['fpr_R']:.3f} điểm %, Recall@t_H {100 * full_noise['recall_H']:.3f} điểm %."]
    lines += ["", "## 5. Recall theo loại tấn công trên V_B tại t_R", ""]
    cats = sorted({c for e in configs.values() for c in e["pooled_summary"]["V_B_recall_by_attack_cat_at_t_R"]})
    lines += ["| attack_cat | Support | " + " | ".join(configs) + " |", "|---|---:|" + "---|" * len(configs)]
    for cat in cats:
        support = next(e["pooled_summary"]["V_B_recall_by_attack_cat_at_t_R"][cat]["support"]
                       for e in configs.values() if cat in e["pooled_summary"]["V_B_recall_by_attack_cat_at_t_R"])
        cells = []
        for entry in configs.values():
            row = entry["pooled_summary"]["V_B_recall_by_attack_cat_at_t_R"].get(cat)
            cells.append("-" if row is None else _pct(row["mean"]))
        lines.append(f"| {cat} | {support} | " + " | ".join(cells) + " |")
    rule = report["sttl_rule_reference"]
    lines += ["", f"## 6. Tham chiếu không train: luật {rule['rule']}", "",
              "| Tập | Attack | Benign | TP | FP | Recall | FPR | Precision |", "|---|---:|---:|---:|---:|---|---|---|"]
    for name, m in rule["sets"].items():
        lines.append(f"| {name} | {m['attacks']} | {m['benign']} | {m['TP']} | {m['FP']} | {_pct(m['recall'])} | "
                     f"{_pct(m['fpr'], 3)} | {_pct(m['precision'])} |")
    repro = report["reproduction_checks"]
    lines += ["", "## 7. Kiểm tái lập", ""]
    b = repro.get("bundle_vs_full_seed42_on_V_B")
    if b:
        lines.append(f"- Bundle mẫu so với full seed 42 train lại, trên V_B: AP {b['bundle_average_precision']:.4f} so với "
                     f"{b['retrained_average_precision']:.4f}; chênh score lớn nhất {b['max_abs_score_diff']:.4f}, "
                     f"trung bình {b['mean_abs_score_diff']:.5f}.")
    t = repro.get("temporal_full_seed42_vs_pr126")
    if t:
        for direction, diff in t.items():
            lines.append(f"- Temporal full seed 42 so với #126, {direction}: chênh ngưỡng {diff['threshold_diff']:+.6f}, "
                         f"recall đợt khác {diff['cross_recall_diff']:+.6f}, FPR đợt khác {diff['cross_fpr_diff']:+.6f}.")
    lines += ["", "## 8. Số dòng", "", "| Split | Đợt | Nửa | Dòng | Attack |", "|---|---|---|---:|---:|"]
    for row in report["counts"]:
        lines.append(f"| {row['split']} | {row['period']} | {row.get('half', '-')} | {row['rows']} | {row['attacks']} |")
    lines += ["", f"Dòng không xác định được đợt (đã loại khỏi phần theo đợt): {report['unknown_period_rows_excluded']}.",
              "", "Ô trống/0 của 3 cột FTP/HTTP theo đợt:", "", "| Split | Đợt | Cột | Dòng | Trống | 0 |",
              "|---|---|---|---:|---:|---:|"]
    for row in report["ftp_http_blank_counts"]:
        lines.append(f"| {row['split']} | {row['period']} | {row['column']} | {row['rows']} | {row['blank']} | {row['zero']} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--template-bundle", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--commit", default=None)
    args = parser.parse_args(argv)
    report = run(args.dataset_root, args.template_bundle, args.output_dir, commit=args.commit or ts.git_commit())
    print(json.dumps({name: entry.get("comparison", {}).get("verdict", "reference")
                      for name, entry in report["configs"].items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
