"""Phân tích ML không train lại (protocol data/protocols/ml-slices.v1.json).

M1: recall/FPR theo đợt ghi (P1/P2) và theo file raw, Wilson 95%, Newcombe cho chênh lệch P2 - P1.
M2: đặc trưng của FP (sttl/dttl/ct_state_ttl/service/state/proto), kiểm giả thuyết FP là benign mang TTL kiểu attack.
M5: chọn t_H có biên an toàn (cận trên Wilson của FPR trên V_A <= 0,0025), báo FPR trên V_B.
M6: hiệu chuẩn isotonic/Platt fit trên V_A, Brier/ECE trên V_B; EM điều chỉnh prior theo đợt (Saerens 2002);
sai số chuyển ngưỡng P1 -> P2 và P2 -> P1.

Chỉ đọc validation. Không đọc train, không mở test. Không fit lại preprocessor hay model.

Chạy trên máy thuê:
    python -m evaluation.ml_slices --dataset-root DS --output-dir OUT
"""
from __future__ import annotations

import argparse
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from evaluation.temporal_shift import (Z95, environment, git_commit, period_of, sha256_file,
                                       threshold_for_recall, validation_half, wilson)

PROTOCOL_PATH = Path("data/protocols/ml-slices.v1.json")
T_R = 0.617296224162088
T_H = 0.9496288076093665
ALPHA = 0.0025
RECALL_TARGET = 0.995
DEC04_ROOT = "ml/reports/v0.4.0-B-error-analysis-fixed"
DEC04_SEEDS = (42, 43, 44)
PRIMARY = "dec04_seed42"
APP_BUNDLE = "ml/bundle"
FP_COLUMNS = ("sttl", "dttl", "ct_state_ttl", "service", "state", "proto")
CATEGORICAL = ("proto", "state", "service")
RARE = ("Analysis", "Backdoor", "Fuzzers", "Shellcode", "Worms")
TTL_PRIMARY_STTL = (62, 254)
TTL_PRIMARY_DTTL = (252,)
TTL_SECONDARY_STTL = (62, 63, 254, 255)
SHARE_SUPPORTED = 0.80
SHARE_PARTIAL = 0.50
LIFT_SUPPORTED = 10.0
ECE_BINS = 15
CLIP = 1e-6
FORBIDDEN_FEATURES = {"srcip", "dstip", "stime", "ltime", "label", "attack_cat", "record_id"}
RAW_ID = re.compile(r"^unsw-v1-([1-4])-\d+$")
HALVES = ("V_A", "V_B", "all")


# ---------------------------------------------------------------- thống kê cơ bản

def wilson_upper(successes: int, total: int, z: float = Z95) -> float:
    if total <= 0:
        return 1.0
    rate = successes / total
    denominator = 1 + z * z / total
    centre = (rate + z * z / (2 * total)) / denominator
    half = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / denominator
    return min(1.0, centre + half)


def newcombe_difference(k1: int, n1: int, k2: int, n2: int) -> Optional[Dict[str, Any]]:
    """Khoảng Newcombe hybrid score 95% (phương pháp 10) cho p2 - p1, hai mẫu độc lập."""
    if n1 <= 0 or n2 <= 0:
        return None
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    diff = p2 - p1
    lower = diff - math.sqrt((p2 - l2) ** 2 + (u1 - p1) ** 2)
    upper = diff + math.sqrt((u2 - p2) ** 2 + (p1 - l1) ** 2)
    return {"difference": diff, "newcombe_95": [lower, upper], "excludes_zero": bool(lower > 0 or upper < 0)}


def confusion(labels: np.ndarray, scores: np.ndarray, threshold: float) -> Dict[str, Any]:
    labels = np.asarray(labels, dtype=int)
    flags = np.asarray(scores, dtype=float) >= threshold
    tp = int(np.sum((labels == 1) & flags))
    fn = int(np.sum((labels == 1) & ~flags))
    fp = int(np.sum((labels == 0) & flags))
    tn = int(np.sum((labels == 0) & ~flags))
    return {
        "rows": int(len(labels)), "attacks": tp + fn, "benign": fp + tn, "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "recall": tp / (tp + fn) if tp + fn else None, "recall_wilson_95": wilson(tp, tp + fn),
        "fpr": fp / (fp + tn) if fp + tn else None, "fpr_wilson_95": wilson(fp, fp + tn),
        "precision": tp / (tp + fp) if tp + fp else None, "precision_wilson_95": wilson(tp, tp + fp),
        "alerts": tp + fp,
    }


def raw_file_of(record_ids: Sequence[str]) -> np.ndarray:
    out = []
    for record_id in record_ids:
        match = RAW_ID.match(str(record_id))
        out.append(f"file_{match.group(1)}" if match else "unknown")
    return np.asarray(out, dtype=str)


def half_mask(info: pd.DataFrame, half: str) -> np.ndarray:
    if half == "all":
        return np.ones(len(info), dtype=bool)
    return (info["half"] == half).to_numpy()


# ---------------------------------------------------------------- M1

def m1_slices(info: pd.DataFrame, scores: np.ndarray, threshold: float) -> Dict[str, Any]:
    labels = info["label"].to_numpy()
    rows = []
    groupings = [("all", None), ("period", ["period"]), ("raw_file", ["raw_file"]),
                 ("period_x_raw_file", ["period", "raw_file"])]
    for half in HALVES:
        hmask = half_mask(info, half)
        for name, keys in groupings:
            if keys is None:
                rows.append({"half": half, "grouping": name, "slice": "all",
                             **confusion(labels[hmask], scores[hmask], threshold)})
                continue
            sub = info.loc[hmask, keys].astype(str)
            group_key = sub.agg("|".join, axis=1) if len(keys) > 1 else sub[keys[0]]
            for value in sorted(group_key.unique()):
                mask = np.zeros(len(info), dtype=bool)
                mask[np.flatnonzero(hmask)[(group_key == value).to_numpy()]] = True
                rows.append({"half": half, "grouping": name, "slice": value,
                             **confusion(labels[mask], scores[mask], threshold)})
    differences = {}
    for half in HALVES:
        hmask = half_mask(info, half)
        p1 = hmask & (info["period"] == "P1").to_numpy()
        p2 = hmask & (info["period"] == "P2").to_numpy()
        c1, c2 = confusion(labels[p1], scores[p1], threshold), confusion(labels[p2], scores[p2], threshold)
        differences[half] = {
            "fpr_P2_minus_P1": newcombe_difference(c1["FP"], c1["benign"], c2["FP"], c2["benign"]),
            "recall_P2_minus_P1": newcombe_difference(c1["TP"], c1["attacks"], c2["TP"], c2["attacks"]),
        }
    return {"threshold": float(threshold), "slices": rows, "differences": differences,
            "by_attack_cat_and_period": category_by_period(info, scores, threshold)}


def category_by_period(info: pd.DataFrame, scores: np.ndarray, threshold: float) -> List[Dict[str, Any]]:
    flags = scores >= threshold
    rows = []
    for half in ("V_B", "all"):
        hmask = half_mask(info, half)
        for period in ("P1", "P2", "all"):
            pmask = hmask if period == "all" else hmask & (info["period"] == period).to_numpy()
            attacks = pmask & (info["label"] == 1).to_numpy()
            for category in sorted(set(info.loc[attacks, "attack_cat"])):
                mask = attacks & (info["attack_cat"] == category).to_numpy()
                support, detected = int(mask.sum()), int((mask & flags).sum())
                rows.append({"half": half, "period": period, "attack_cat": category, "support": support,
                             "detected": detected, "recall": detected / support,
                             "recall_wilson_95": wilson(detected, support)})
    return rows


# ---------------------------------------------------------------- M2

def ttl_attack_like(X: pd.DataFrame, sttl_values: Sequence[int], dttl_values: Sequence[int] = ()) -> np.ndarray:
    sttl = pd.to_numeric(X["sttl"], errors="coerce").to_numpy()
    out = np.isin(sttl, np.asarray(sttl_values, dtype=float))
    if len(dttl_values):
        dttl = pd.to_numeric(X["dttl"], errors="coerce").to_numpy()
        out = out | np.isin(dttl, np.asarray(dttl_values, dtype=float))
    return out


def _value_key(value: Any) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "<blank>"
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    return str(value)


def value_table(column: pd.Series, labels: np.ndarray, flags: np.ndarray, top: int = 10) -> List[Dict[str, Any]]:
    keys = column.map(_value_key).to_numpy()
    benign = labels == 0
    fp = benign & flags
    total_fp, total_benign = int(fp.sum()), int(benign.sum())
    overall_fpr = total_fp / total_benign if total_benign else None
    frame = pd.DataFrame({"key": keys, "benign": benign, "fp": fp, "attack": labels == 1})
    grouped = frame.groupby("key", sort=False).agg(benign=("benign", "sum"), fp=("fp", "sum"),
                                                    attack=("attack", "sum"))
    grouped = grouped.sort_values(["fp", "benign"], ascending=False).head(top)
    rows = []
    for key, row in grouped.iterrows():
        n_benign, n_fp, n_attack = int(row["benign"]), int(row["fp"]), int(row["attack"])
        fpr = n_fp / n_benign if n_benign else None
        rows.append({
            "value": key, "fp": n_fp, "share_of_fp": n_fp / total_fp if total_fp else None,
            "benign": n_benign, "share_of_benign": n_benign / total_benign if total_benign else None,
            "fpr_in_value": fpr, "fpr_in_value_wilson_95": wilson(n_fp, n_benign),
            "lift": (fpr / overall_fpr) if fpr is not None and overall_fpr else None,
            "attack_rows": n_attack,
            "attack_share_of_value": n_attack / (n_attack + n_benign) if n_attack + n_benign else None,
        })
    return rows


def mann_whitney_auc(values: np.ndarray, positive: np.ndarray, negative: np.ndarray) -> Optional[float]:
    n_pos, n_neg = int(positive.sum()), int(negative.sum())
    if n_pos == 0 or n_neg == 0:
        return None
    pooled = np.concatenate([values[positive], values[negative]])
    ranks = pd.Series(pooled).rank(method="average").to_numpy()
    rank_sum = float(ranks[:n_pos].sum())
    return (rank_sum - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def auc_ranking(X: pd.DataFrame, labels: np.ndarray, flags: np.ndarray, top: int = 10) -> List[Dict[str, Any]]:
    benign = labels == 0
    fp, tn = benign & flags, benign & ~flags
    rows = []
    for column in X.columns:
        series = X[column]
        if column in CATEGORICAL or not pd.api.types.is_numeric_dtype(series):
            frequency = series[benign].astype(str).value_counts(normalize=True)
            values = series.astype(str).map(frequency).fillna(0.0).to_numpy(dtype=float)
            encoding = "frequency_in_benign"
        else:
            values = pd.to_numeric(series, errors="coerce").fillna(-1.0).to_numpy(dtype=float)
            encoding = "numeric_blank_as_-1"
        auc = mann_whitney_auc(values, fp, tn)
        if auc is None:
            continue
        rows.append({"feature": column, "auc_fp_vs_tn": auc, "separation": abs(auc - 0.5), "encoding": encoding,
                     "median_fp": float(np.median(values[fp])), "median_tn": float(np.median(values[tn]))})
    rows.sort(key=lambda row: -row["separation"])
    return rows[:top]


def ttl_hypothesis_stats(X: pd.DataFrame, labels: np.ndarray, flags: np.ndarray,
                         ttl_mask: np.ndarray) -> Dict[str, Any]:
    benign = labels == 0
    fp = benign & flags
    n_fp = int(fp.sum())
    fp_ttl = int((fp & ttl_mask).sum())
    benign_ttl, benign_other = int((benign & ttl_mask).sum()), int((benign & ~ttl_mask).sum())
    fp_other = n_fp - fp_ttl
    fpr_ttl = fp_ttl / benign_ttl if benign_ttl else None
    fpr_other = fp_other / benign_other if benign_other else None
    if fpr_ttl is None:
        lift = None
    elif fpr_other == 0:
        lift = math.inf if fp_ttl > 0 else None
    elif fpr_other is None:
        lift = None
    else:
        lift = fpr_ttl / fpr_other
    attacks = labels == 1
    return {
        "fp": n_fp, "fp_ttl_attack_like": fp_ttl, "share": fp_ttl / n_fp if n_fp else None,
        "share_wilson_95": wilson(fp_ttl, n_fp),
        "benign_ttl_attack_like": benign_ttl, "benign_other": benign_other,
        "fpr_ttl_attack_like": fpr_ttl, "fpr_ttl_attack_like_wilson_95": wilson(fp_ttl, benign_ttl),
        "fpr_other": fpr_other, "fpr_other_wilson_95": wilson(fp_other, benign_other),
        "lift_ttl": lift,
        "attacks_ttl_attack_like_share": (int((attacks & ttl_mask).sum()) / int(attacks.sum())
                                          if attacks.sum() else None),
    }


def ttl_verdict(per_half: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Luật M2 khai báo trước: xét V_A và V_B, định nghĩa chính, tại t_R."""
    def ok_share(stats, level):
        return stats["share"] is not None and stats["share"] >= level

    def ok_lift(stats):
        return stats["lift_ttl"] is not None and stats["lift_ttl"] >= LIFT_SUPPORTED

    halves = [per_half["V_A"], per_half["V_B"]]
    if all(ok_share(s, SHARE_SUPPORTED) and ok_lift(s) for s in halves):
        verdict = "supported"
    elif all(ok_share(s, SHARE_PARTIAL) for s in halves):
        verdict = "partially_supported"
    else:
        verdict = "rejected"
    return {"verdict": verdict,
            "share_V_A": per_half["V_A"]["share"], "share_V_B": per_half["V_B"]["share"],
            "lift_V_A": per_half["V_A"]["lift_ttl"], "lift_V_B": per_half["V_B"]["lift_ttl"]}


def m2_fp_profile(X: pd.DataFrame, info: pd.DataFrame, scores: np.ndarray, threshold: float) -> Dict[str, Any]:
    labels = info["label"].to_numpy()
    flags = scores >= threshold
    primary_ttl = ttl_attack_like(X, TTL_PRIMARY_STTL, TTL_PRIMARY_DTTL)
    secondary_ttl = ttl_attack_like(X, TTL_SECONDARY_STTL)
    out: Dict[str, Any] = {"threshold": float(threshold), "halves": {}}
    for half in HALVES:
        hmask = half_mask(info, half)
        Xh, lh, fh = X.loc[hmask], labels[hmask], flags[hmask]
        fp = (lh == 0) & fh
        sub = info.loc[hmask]
        out["halves"][half] = {
            "fp": int(fp.sum()), "benign": int((lh == 0).sum()),
            "value_tables": {col: value_table(Xh[col], lh, fh) for col in FP_COLUMNS if col in Xh.columns},
            "auc_ranking_top10": auc_ranking(Xh, lh, fh),
            "fp_by_period": {k: int(v) for k, v in sub.loc[fp, "period"].value_counts().sort_index().items()},
            "fp_by_raw_file": {k: int(v) for k, v in sub.loc[fp, "raw_file"].value_counts().sort_index().items()},
            "ttl_primary": ttl_hypothesis_stats(Xh, lh, fh, primary_ttl[hmask]),
            "ttl_secondary_d_rule": ttl_hypothesis_stats(Xh, lh, fh, secondary_ttl[hmask]),
        }
    return out


# ---------------------------------------------------------------- M5

def k_max_wilson(n: int, alpha: float = ALPHA) -> int:
    """Số FP lớn nhất k sao cho cận trên Wilson 95% của k/n <= alpha (-1 nếu không có)."""
    k = -1
    while k + 1 <= n and wilson_upper(k + 1, n) <= alpha:
        k += 1
    return k


def k_max_point(n: int, alpha: float = ALPHA) -> int:
    return int(math.floor(alpha * n + 1e-12))


def threshold_for_fp_budget(benign_scores: np.ndarray, k: int) -> float:
    """Ngưỡng nhỏ nhất (điểm giữa) sao cho số benign có score >= ngưỡng <= k."""
    values = np.sort(np.asarray(benign_scores, dtype=float))[::-1]
    if k < 0:
        raise ValueError("Không có số FP nào đạt điều kiện")
    if k >= len(values):
        return float(values[-1]) if len(values) else 0.0
    pivot = values[k]
    higher = values[values > pivot]
    if len(higher):
        return float((pivot + higher.min()) / 2)
    return float(np.nextafter(pivot, np.inf))


def m5_safe_threshold(info: pd.DataFrame, seed_scores: Dict[str, np.ndarray]) -> Dict[str, Any]:
    labels = info["label"].to_numpy()
    va = half_mask(info, "V_A")
    vb = half_mask(info, "V_B")
    per_seed = {}
    for name, scores in seed_scores.items():
        benign_va = scores[va & (labels == 0)]
        n = int(len(benign_va))
        k_safe, k_point = k_max_wilson(n), k_max_point(n)
        per_seed[name] = {"n_benign_V_A": n, "k_max_wilson": k_safe, "k_max_point": k_point,
                          "t_H_safe": threshold_for_fp_budget(benign_va, k_safe),
                          "t_H_point": threshold_for_fp_budget(benign_va, k_point)}
    common_safe = max(row["t_H_safe"] for row in per_seed.values())
    common_point = max(row["t_H_point"] for row in per_seed.values())
    candidates = {"t_H_safe_common": common_safe, "t_H_point_common_recomputed": common_point, "t_H_DEC04": T_H}
    evaluation = {}
    for cand_name, threshold in candidates.items():
        evaluation[cand_name] = {"threshold": threshold, "seeds": {}}
        for name, scores in seed_scores.items():
            on_va = confusion(labels[va], scores[va], threshold)
            on_vb = confusion(labels[vb], scores[vb], threshold)
            by_period = {}
            for period in ("P1", "P2"):
                pm = vb & (info["period"] == period).to_numpy()
                by_period[period] = confusion(labels[pm], scores[pm], threshold)
            rare = []
            for category in RARE:
                mask = vb & (labels == 1) & (info["attack_cat"] == category).to_numpy()
                support, detected = int(mask.sum()), int((mask & (scores >= threshold)).sum())
                rare.append({"attack_cat": category, "support": support, "detected": detected,
                             "recall": detected / support if support else None,
                             "recall_wilson_95": wilson(detected, support)})
            evaluation[cand_name]["seeds"][name] = {
                "V_A": on_va, "V_A_fpr_wilson_upper": wilson_upper(on_va["FP"], on_va["benign"]),
                "V_B": on_vb, "V_B_fpr_wilson_upper": wilson_upper(on_vb["FP"], on_vb["benign"]),
                "V_B_by_period": by_period, "V_B_rare": rare}
    safe = evaluation["t_H_safe_common"]["seeds"]
    passed = all(row["V_B"]["fpr"] is not None and row["V_B"]["fpr"] <= ALPHA for row in safe.values())
    secondary = all(row["V_B_fpr_wilson_upper"] <= ALPHA for row in safe.values())
    return {"alpha": ALPHA, "per_seed": per_seed, "candidates": candidates, "evaluation": evaluation,
            "decision": {"verdict": "pass" if passed else "fail", "t_H_safe": common_safe,
                         "V_B_wilson_upper_within_alpha_all_seeds": secondary,
                         "V_B_fpr_by_seed": {k: v["V_B"]["fpr"] for k, v in safe.items()}}}


def m5_per_period_diagnostic(info: pd.DataFrame, scores: np.ndarray) -> Dict[str, Any]:
    labels = info["label"].to_numpy()
    out = {}
    for period in ("P1", "P2"):
        pmask = (info["period"] == period).to_numpy()
        va = half_mask(info, "V_A") & pmask
        vb = half_mask(info, "V_B") & pmask
        benign_va = scores[va & (labels == 0)]
        k_safe = k_max_wilson(len(benign_va))
        if k_safe < 0 or not len(benign_va):
            out[period] = {"n_benign_V_A": int(len(benign_va)), "k_max_wilson": k_safe, "t_H_safe": None}
            continue
        threshold = threshold_for_fp_budget(benign_va, k_safe)
        out[period] = {"n_benign_V_A": int(len(benign_va)), "k_max_wilson": k_safe, "t_H_safe": threshold,
                       "V_B": confusion(labels[vb], scores[vb], threshold)}
    return out


# ---------------------------------------------------------------- M6

def brier(labels: np.ndarray, probs: np.ndarray) -> float:
    return float(np.mean((np.asarray(probs, float) - np.asarray(labels, float)) ** 2))


def log_loss(labels: np.ndarray, probs: np.ndarray) -> float:
    p = np.clip(np.asarray(probs, float), CLIP, 1 - CLIP)
    y = np.asarray(labels, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def _bins_equal_width(probs: np.ndarray, bins: int) -> np.ndarray:
    return np.minimum((np.asarray(probs, float) * bins).astype(int), bins - 1)


def _bins_equal_mass(probs: np.ndarray, bins: int) -> np.ndarray:
    """Biên theo phân vị; các giá trị bằng nhau luôn vào cùng bin (có thể ít hơn `bins` bin khi trùng nhiều)."""
    probs = np.asarray(probs, float)
    edges = np.quantile(probs, np.linspace(0, 1, bins + 1)[1:-1])
    return np.searchsorted(edges, probs, side="left")


def reliability(labels: np.ndarray, probs: np.ndarray, bins: int = ECE_BINS,
                scheme: str = "width") -> List[Dict[str, Any]]:
    labels, probs = np.asarray(labels, float), np.asarray(probs, float)
    assign = _bins_equal_width(probs, bins) if scheme == "width" else _bins_equal_mass(probs, bins)
    rows = []
    for index in range(bins):
        mask = assign == index
        count = int(mask.sum())
        if count == 0:
            continue
        rows.append({"bin": index, "count": count, "mean_prob": float(probs[mask].mean()),
                     "frac_positive": float(labels[mask].mean())})
    return rows


def ece(labels: np.ndarray, probs: np.ndarray, bins: int = ECE_BINS, scheme: str = "width") -> float:
    total = len(labels)
    if total == 0:
        return float("nan")
    return float(sum(row["count"] / total * abs(row["frac_positive"] - row["mean_prob"])
                     for row in reliability(labels, probs, bins, scheme)))


def calibration_measures(labels: np.ndarray, probs: np.ndarray) -> Dict[str, Any]:
    return {"rows": int(len(labels)), "positives": int(np.sum(labels)), "mean_prob": float(np.mean(probs)),
            "positive_rate": float(np.mean(labels)), "brier": brier(labels, probs), "log_loss": log_loss(labels, probs),
            "ece_width": ece(labels, probs, scheme="width"), "ece_mass": ece(labels, probs, scheme="mass")}


def _logit(scores: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(scores, float), CLIP, 1 - CLIP)
    return np.log(p) - np.log1p(-p)


def _sigmoid(values: np.ndarray) -> np.ndarray:
    return 0.5 * (1 + np.tanh(0.5 * np.asarray(values, float)))


class Platt:
    """Logistic 2 tham số trên logit(score), MLE bằng Newton có line search."""

    def __init__(self, a: float = 1.0, b: float = 0.0):
        self.a, self.b = float(a), float(b)

    def fit(self, scores: np.ndarray, labels: np.ndarray, max_iter: int = 200) -> "Platt":
        z, y = _logit(scores), np.asarray(labels, float)
        params = np.array([1.0, 0.0])

        def loss(theta):
            margin = theta[0] * z + theta[1]
            return float(np.mean(np.logaddexp(0, margin) - y * margin))

        current = loss(params)
        for _ in range(max_iter):
            p = _sigmoid(params[0] * z + params[1])
            residual = p - y
            grad = np.array([np.mean(residual * z), np.mean(residual)])
            weight = p * (1 - p)
            hess = np.array([[np.mean(weight * z * z), np.mean(weight * z)],
                             [np.mean(weight * z), np.mean(weight)]]) + 1e-12 * np.eye(2)
            step = np.linalg.solve(hess, grad)
            scale = 1.0
            while scale > 1e-8:
                candidate = params - scale * step
                value = loss(candidate)
                if value <= current:
                    break
                scale /= 2
            if scale <= 1e-8:
                break
            params, previous, current = candidate, current, value
            if abs(previous - current) < 1e-12 and np.max(np.abs(scale * step)) < 1e-9:
                break
        self.a, self.b = float(params[0]), float(params[1])
        if self.a <= 0:
            raise ValueError("Platt slope không dương; score không đơn điệu với nhãn")
        return self

    def predict(self, scores: np.ndarray) -> np.ndarray:
        return _sigmoid(self.a * _logit(scores) + self.b)

    def raw_threshold_for_logit(self, logit_value: float) -> float:
        """Score raw s sao cho a*logit(s)+b = logit_value."""
        return float(_sigmoid((logit_value - self.b) / self.a))


def fit_isotonic(scores: np.ndarray, labels: np.ndarray):
    from sklearn.isotonic import IsotonicRegression

    model = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0, increasing=True)
    model.fit(np.asarray(scores, float), np.asarray(labels, float))
    return model


def em_prior(posteriors: np.ndarray, pi_source: float, tol: float = 1e-8,
             max_iter: int = 1000) -> Tuple[float, np.ndarray, int]:
    """Saerens, Latinne, Decaestecker (2002): ước lượng prior đích và posterior đã chỉnh, không dùng nhãn."""
    p = np.clip(np.asarray(posteriors, float), CLIP, 1 - CLIP)
    pi = float(pi_source)
    adjusted = p
    for iteration in range(1, max_iter + 1):
        w1 = pi / pi_source * p
        w0 = (1 - pi) / (1 - pi_source) * (1 - p)
        adjusted = w1 / (w1 + w0)
        new_pi = float(adjusted.mean())
        if abs(new_pi - pi) < tol:
            return new_pi, adjusted, iteration
        pi = new_pi
    return pi, adjusted, max_iter


def m6_calibration(info: pd.DataFrame, scores: np.ndarray, with_transfer: bool = True) -> Dict[str, Any]:
    labels = info["label"].to_numpy()
    va, vb = half_mask(info, "V_A"), half_mask(info, "V_B")
    platt = Platt().fit(scores[va], labels[va])
    iso = fit_isotonic(scores[va], labels[va])
    methods: Dict[str, Callable[[np.ndarray], np.ndarray]] = {
        "raw": lambda s: np.asarray(s, float), "isotonic": lambda s: iso.predict(np.asarray(s, float)),
        "platt": platt.predict}
    measures: Dict[str, Dict[str, Any]] = {}
    for name, transform in methods.items():
        measures[name] = {}
        for subset in ("all", "P1", "P2"):
            mask = vb if subset == "all" else vb & (info["period"] == subset).to_numpy()
            measures[name][subset] = calibration_measures(labels[mask], transform(scores[mask]))
    raw = measures["raw"]["all"]
    verdicts = {}
    for name in ("isotonic", "platt"):
        cur = measures[name]["all"]
        verdicts[name] = {"useful": bool(cur["ece_width"] <= 0.5 * raw["ece_width"] and cur["brier"] <= raw["brier"]),
                          "ece_width_raw": raw["ece_width"], "ece_width_after": cur["ece_width"],
                          "brier_raw": raw["brier"], "brier_after": cur["brier"]}
    reliability_tables = {name: reliability(labels[vb], methods[name](scores[vb])) for name in methods}
    pi_source = float(labels[va].mean())
    em = {}
    for base in ("platt", "isotonic"):
        em[base] = {}
        for period in ("P1", "P2"):
            mask = vb & (info["period"] == period).to_numpy()
            post = methods[base](scores[mask])
            pi_hat, adjusted, iterations = em_prior(post, pi_source)
            em[base][period] = {"pi_source_V_A_pooled": pi_source, "pi_true_V_B": float(labels[mask].mean()),
                                "pi_em": pi_hat, "iterations": iterations,
                                "before": calibration_measures(labels[mask], np.clip(post, CLIP, 1 - CLIP)),
                                "after": calibration_measures(labels[mask], adjusted)}
    out = {"platt_params_V_A": {"a": platt.a, "b": platt.b}, "measures_V_B": measures, "decision": verdicts,
           "reliability_V_B_width": reliability_tables, "em_prior_per_period": em}
    if with_transfer:
        out["threshold_transfer"] = threshold_transfer(info, scores)
    return out


def _fpr_threshold(labels: np.ndarray, scores: np.ndarray) -> float:
    benign = scores[labels == 0]
    return threshold_for_fp_budget(benign, k_max_point(len(benign)))


def threshold_transfer(info: pd.DataFrame, scores: np.ndarray) -> Dict[str, Any]:
    labels = info["label"].to_numpy()
    out = {}
    for source, target in (("P1", "P2"), ("P2", "P1")):
        src = half_mask(info, "V_A") & (info["period"] == source).to_numpy()
        tgt = half_mask(info, "V_B") & (info["period"] == target).to_numpy()
        s_lab, s_sc, t_lab, t_sc = labels[src], scores[src], labels[tgt], scores[tgt]
        platt = Platt().fit(s_sc, s_lab)
        pi_source = float(s_lab.mean())
        post_target = platt.predict(t_sc)
        pi_hat, adjusted, iterations = em_prior(post_target, pi_source)
        log_ratio = (math.log(pi_hat / (1 - pi_hat)) - math.log(pi_source / (1 - pi_source)))
        direction = {"source": f"V_A {source}", "target": f"V_B {target}", "pi_source": pi_source,
                     "pi_target_true": float(t_lab.mean()), "pi_target_em": pi_hat, "em_iterations": iterations,
                     "platt_source": {"a": platt.a, "b": platt.b}, "targets": {}}
        for goal, chooser, error_key, goal_value in (
                ("recall_0.995", lambda l, s: threshold_for_recall(l, s, RECALL_TARGET), "recall", RECALL_TARGET),
                ("fpr_0.0025", _fpr_threshold, "fpr", ALPHA)):
            theta = chooser(s_lab, s_sc)
            c = float(platt.predict(np.array([theta]))[0])
            raw_eval = confusion(t_lab, t_sc, theta)
            em_flags = adjusted >= c
            em_eval = confusion(t_lab, em_flags.astype(float), 0.5)
            c_logit = float(_logit(np.array([c]))[0])
            equivalent = platt.raw_threshold_for_logit(c_logit - log_ratio)
            oracle = chooser(t_lab, t_sc)
            raw_error = raw_eval[error_key] - goal_value
            em_error = em_eval[error_key] - goal_value
            direction["targets"][goal] = {
                "source_threshold": theta, "source_eval": confusion(s_lab, s_sc, theta),
                "posterior_cut_c": c, "raw_transfer": raw_eval, "em_transfer": em_eval,
                "em_equivalent_raw_threshold": equivalent, "oracle_threshold_on_target": oracle,
                "primary_metric": error_key, "raw_error": raw_error, "em_error": em_error,
                "em_useful": bool(abs(em_error) <= 0.5 * abs(raw_error)),
            }
        out[f"{source}->{target}"] = direction
    return out


# ---------------------------------------------------------------- dữ liệu và bundle

def load_validation(dataset_root: Path) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Chỉ đọc validation (features, ids, ground truth, metadata); kiểm hash theo split_manifest."""
    from data.load_dataset import load_split

    manifest = json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))
    X, y, ids = load_split(dataset_root, "validation", with_labels=True)
    for name in ("validation_metadata.csv", "validation_ground_truth.csv"):
        if sha256_file(dataset_root / name) != manifest["artifacts"][name]["sha256"]:
            raise ValueError(f"Checksum mismatch: {name}")
    meta = pd.read_csv(dataset_root / "validation_metadata.csv", usecols=["record_id", "stime"], dtype="string",
                       keep_default_na=False)
    truth = pd.read_csv(dataset_root / "validation_ground_truth.csv", usecols=["record_id", "attack_cat"],
                        dtype="string", keep_default_na=False)
    record_ids = ids["record_id"].astype("string")
    if not meta["record_id"].equals(record_ids) or not truth["record_id"].equals(record_ids):
        raise ValueError("validation: record_id không thẳng hàng giữa ids/metadata/ground_truth")
    info = build_info(record_ids.astype(str).to_numpy(), np.asarray(y, dtype=int),
                      truth["attack_cat"].str.strip().to_numpy(), meta["stime"])
    return X, info


def build_info(record_ids, labels, attack_cats, stime) -> pd.DataFrame:
    info = pd.DataFrame({"record_id": np.asarray(record_ids, dtype=str), "label": np.asarray(labels, dtype=int),
                         "attack_cat": np.asarray(attack_cats, dtype=str), "period": period_of(pd.Series(stime))})
    info["half"] = validation_half(info["record_id"])
    info["raw_file"] = raw_file_of(info["record_id"])
    return info


def bundle_specs(repo_root: Path = Path(".")) -> Dict[str, Dict[str, Any]]:
    specs = {f"dec04_seed{seed}": {"path": repo_root / DEC04_ROOT / "bundles" / "baseline" / f"seed-{seed}",
                                   "thresholds": {"t_R": T_R, "t_H": T_H}, "seed": seed,
                                   "reference_scores": repo_root / DEC04_ROOT / "validation" / "scores" / "baseline"
                                   / f"seed-{seed}.csv"}
             for seed in DEC04_SEEDS}
    specs["app_bundle"] = {"path": repo_root / APP_BUNDLE, "thresholds": None, "seed": None, "reference_scores": None}
    return specs


def stage_bundle(path: Path, staging: Path) -> Tuple[Path, List[str]]:
    """Chép bundle sang thư mục tạm. File JSON bị chuẩn hóa LF trong Git được khôi phục CRLF chỉ khi bản CRLF
    khớp đúng sha256 trong manifest.json của bundle; file khác (model/preprocessor) phải khớp nguyên trạng."""
    import hashlib
    import shutil

    path = Path(path)
    target = Path(staging) / path.name
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(path, target)
    restored: List[str] = []
    manifest_path = path / "manifest.json"
    if not manifest_path.is_file():
        return target, restored
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name, details in manifest.get("artifacts", {}).items():
        expected = details.get("sha256")
        if not expected or not (path / name).is_file():
            continue
        data = (path / name).read_bytes()
        if hashlib.sha256(data).hexdigest() == expected:
            continue
        crlf = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if name.endswith(".json") and hashlib.sha256(crlf).hexdigest() == expected:
            (target / name).write_bytes(crlf)
            restored.append(name)
        else:
            raise ValueError(f"Bundle {path.name}: {name} không khớp manifest kể cả khi khôi phục CRLF")
    return target, restored


def score_bundle(path: Path, X: pd.DataFrame) -> Tuple[np.ndarray, Dict[str, Any]]:
    import tempfile

    from ml.adapter import PredictionAdapter

    with tempfile.TemporaryDirectory() as staging:
        staged, restored = stage_bundle(path, Path(staging))
        adapter = PredictionAdapter(staged)
    columns = list(adapter.event_feature_columns)
    leaked = sorted(set(columns) & FORBIDDEN_FEATURES)
    if leaked:
        raise ValueError("Bundle dùng cột cấm: " + ", ".join(leaked))
    missing = [c for c in columns if c not in X.columns]
    if missing:
        raise ValueError("Thiếu feature cho bundle: " + ", ".join(missing))
    scores = adapter.predict_proba_df(X.loc[:, columns]).to_numpy(dtype=float)
    meta = {"model_version": adapter.model_version, "preprocessing_version": adapter.preprocessing_version,
            "event_feature_count": len(columns), "bundle_threshold": adapter.threshold,
            "model_joblib_sha256": sha256_file(Path(path) / "model.joblib"),
            "crlf_restored_for_hash_check": restored}
    return scores, meta


def compare_reference(info: pd.DataFrame, scores: np.ndarray, reference: Optional[Path]) -> Optional[Dict[str, Any]]:
    if reference is None or not Path(reference).is_file():
        return None
    ref = pd.read_csv(reference, dtype={"record_id": str})
    merged = pd.DataFrame({"record_id": info["record_id"], "score": scores}).merge(
        ref, on="record_id", how="left", suffixes=("", "_ref"))
    matched = merged["score_ref"].notna()
    diff = np.abs(merged.loc[matched, "score"] - merged.loc[matched, "score_ref"])
    return {"reference": str(reference), "matched_rows": int(matched.sum()), "rows": int(len(merged)),
            "max_abs_diff": float(diff.max()) if len(diff) else None}


# ---------------------------------------------------------------- chạy

def run(dataset_root: Path, output_dir: Path, commit: str = "unknown", repo_root: Path = Path(".")) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    protocol_sha = sha256_file(repo_root / PROTOCOL_PATH) if (repo_root / PROTOCOL_PATH).is_file() else None
    X, info = load_validation(dataset_root)
    specs = bundle_specs(repo_root)
    scores: Dict[str, np.ndarray] = {}
    bundles: Dict[str, Any] = {}
    for name, spec in specs.items():
        scores[name], meta = score_bundle(spec["path"], X)
        thresholds = spec["thresholds"] or {"bundle_threshold": meta["bundle_threshold"]}
        bundles[name] = {"path": Path(spec["path"]).relative_to(repo_root).as_posix(), **meta, "thresholds": thresholds,
                         "reference_check": compare_reference(info, scores[name], spec["reference_scores"])}

    counts = (info.groupby(["period", "raw_file", "half"]).agg(rows=("label", "size"), attacks=("label", "sum"))
              .reset_index().to_dict(orient="records"))
    counts = [{k: (int(v) if isinstance(v, (np.integer,)) else v) for k, v in row.items()} for row in counts]

    m1 = {name: {tname: m1_slices(info, scores[name], tval) for tname, tval in bundles[name]["thresholds"].items()}
          for name in specs}
    prim = m1[PRIMARY]
    m1_decision = {}
    for tname in ("t_R", "t_H"):
        diff = prim[tname]["differences"]["V_B"]
        m1_decision[tname] = {"fpr_P2_differs_from_P1": diff["fpr_P2_minus_P1"]["excludes_zero"],
                              "recall_P2_differs_from_P1": diff["recall_P2_minus_P1"]["excludes_zero"],
                              "fpr_difference": diff["fpr_P2_minus_P1"], "recall_difference": diff["recall_P2_minus_P1"]}

    m2 = {PRIMARY: {"t_R": m2_fp_profile(X, info, scores[PRIMARY], T_R),
                    "t_H": m2_fp_profile(X, info, scores[PRIMARY], T_H)},
          "app_bundle": {"bundle_threshold": m2_fp_profile(X, info, scores["app_bundle"],
                                                           bundles["app_bundle"]["thresholds"]["bundle_threshold"])}}
    m2_decision = ttl_verdict({h: m2[PRIMARY]["t_R"]["halves"][h]["ttl_primary"] for h in ("V_A", "V_B")})

    seed_scores = {f"dec04_seed{s}": scores[f"dec04_seed{s}"] for s in DEC04_SEEDS}
    m5 = m5_safe_threshold(info, seed_scores)
    m5["per_period_diagnostic_seed42"] = m5_per_period_diagnostic(info, scores[PRIMARY])

    m6 = {PRIMARY: m6_calibration(info, scores[PRIMARY], with_transfer=True),
          "app_bundle": m6_calibration(info, scores["app_bundle"], with_transfer=False)}

    report = {
        "protocol": str(PROTOCOL_PATH), "protocol_sha256": protocol_sha, "code_commit": commit,
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "dataset_manifest_sha256": sha256_file(dataset_root / "split_manifest.json"),
        "splits_read": ["validation"], "train_split_accessed": False, "test_split_accessed": False,
        "bundles": bundles, "counts": counts,
        "unknown_period_rows": int((info["period"] == "unknown").sum()),
        "unknown_raw_file_rows": int((info["raw_file"] == "unknown").sum()),
        "M1": m1, "M2": m2, "M5": m5, "M6": m6,
        "decisions": {"M1": m1_decision, "M2_ttl_hypothesis": m2_decision, "M5": m5["decision"],
                      "M6_calibration": m6[PRIMARY]["decision"],
                      "M6_em_transfer": {d: {g: v["em_useful"] for g, v in row["targets"].items()}
                                         for d, row in m6[PRIMARY]["threshold_transfer"].items()}},
        "environment": environment(),
    }
    (output_dir / "ml-slices.json").write_text(
        json.dumps(_clean(report), ensure_ascii=False, indent=1, allow_nan=False, default=_json_default) + "\n",
        encoding="utf-8")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    return report


def _json_default(value):
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, np.bool_):
        return bool(value)
    raise TypeError(type(value))


def _clean(value):
    """JSON không cho inf/nan: inf thành chuỗi "inf", nan thành null."""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        value = float(value)
        if math.isnan(value):
            return None
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
    return value


# ---------------------------------------------------------------- summary

def _pct(value: Optional[float], digits: int = 2) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def _ci(interval: Optional[List[float]], digits: int = 2) -> str:
    return "-" if not interval else f"[{100 * interval[0]:.{digits}f}, {100 * interval[1]:.{digits}f}]"


def _num(value: Optional[float], digits: int = 4) -> str:
    if value is None:
        return "-"
    if isinstance(value, float) and math.isinf(value):
        return "vô hạn"
    return f"{value:.{digits}f}"


def _slice(m1_block: Dict[str, Any], half: str, grouping: str, value: str) -> Optional[Dict[str, Any]]:
    for row in m1_block["slices"]:
        if row["half"] == half and row["grouping"] == grouping and row["slice"] == value:
            return row
    return None


def summary_markdown(report: Dict[str, Any]) -> str:
    d = report["decisions"]
    lines = ["# Phân tích ML theo đợt ghi, FP, ngưỡng t_H và hiệu chuẩn (không train lại)", "",
             f"Protocol `{report['protocol']}` (sha256 `{report['protocol_sha256']}`), commit `{report['code_commit']}`. "
             "Chỉ đọc validation; không đọc train, không mở test.", "",
             "## Bundle và kiểm score", "", "| Bundle | Model | Feature | Ngưỡng | Khớp score B (max chênh) |",
             "|---|---|---:|---|---|"]
    for name, b in report["bundles"].items():
        ref = b["reference_check"]
        ref_txt = "-" if not ref else f"{ref['matched_rows']}/{ref['rows']}, {ref['max_abs_diff']:.2e}"
        thr = ", ".join(f"{k}={v:.6f}" for k, v in b["thresholds"].items())
        lines.append(f"| {name} | {b['model_version']} | {b['event_feature_count']} | {thr} | {ref_txt} |")

    lines += ["", "## M1: theo đợt ghi và file raw", ""]
    for name, block in report["M1"].items():
        for tname, m in block.items():
            lines += [f"**{name} @ {tname} = {m['threshold']:.6f}**", "",
                      "| Nửa | Lát | Dòng | Attack | Benign | Recall [Wilson 95%] | FPR [Wilson 95%] | Precision |",
                      "|---|---|---:|---:|---:|---|---|---:|"]
            for half in ("V_B", "all"):
                for grouping, value in [("all", "all"), ("period", "P1"), ("period", "P2"), ("raw_file", "file_1"),
                                        ("raw_file", "file_2"), ("raw_file", "file_3"), ("raw_file", "file_4")]:
                    row = _slice(m, half, grouping, value)
                    if row is None:
                        continue
                    lines.append(f"| {half} | {value} | {row['rows']} | {row['attacks']} | {row['benign']} | "
                                 f"{_pct(row['recall'])} {_ci(row['recall_wilson_95'])} | {_pct(row['fpr'], 3)} "
                                 f"{_ci(row['fpr_wilson_95'], 3)} | {_pct(row['precision'])} |")
            diff = m["differences"]["V_B"]
            f, r = diff["fpr_P2_minus_P1"], diff["recall_P2_minus_P1"]
            if f and r:
                lines.append("")
                lines.append(f"V_B, P2 - P1: FPR {_pct(f['difference'], 3)} {_ci(f['newcombe_95'], 3)}; "
                             f"recall {_pct(r['difference'])} {_ci(r['newcombe_95'])} (Newcombe 95%).")
            lines.append("")
    lines += ["**Luật M1 (seed 42, V_B):**", ""]
    for tname, row in d["M1"].items():
        lines.append(f"- {tname}: FPR P2 khác P1 = {row['fpr_P2_differs_from_P1']}; "
                     f"recall P2 khác P1 = {row['recall_P2_differs_from_P1']}")

    lines += ["", "## M2: FP của seed 42", ""]
    hyp = d["M2_ttl_hypothesis"]
    lines += [f"**Giả thuyết TTL (sttl thuộc {{62, 254}} hoặc dttl = 252), tại t_R: {hyp['verdict']}** "
              f"(share V_A {_pct(hyp['share_V_A'])}, V_B {_pct(hyp['share_V_B'])}; lift V_A {_num(hyp['lift_V_A'], 1)}, "
              f"V_B {_num(hyp['lift_V_B'], 1)})", ""]
    for tname in ("t_R", "t_H"):
        block = report["M2"][PRIMARY][tname]["halves"]["V_B"]
        lines += [f"### V_B @ {tname}: {block['fp']} FP / {block['benign']} benign", "",
                  f"FP theo đợt: {block['fp_by_period']}; theo file raw: {block['fp_by_raw_file']}.", ""]
        for label, key in (("chính", "ttl_primary"), ("luật D", "ttl_secondary_d_rule")):
            t = block[key]
            lines.append(f"- TTL ({label}): {t['fp_ttl_attack_like']}/{t['fp']} FP ({_pct(t['share'])}); "
                         f"FPR trong benign TTL kiểu attack {_pct(t['fpr_ttl_attack_like'], 3)} "
                         f"({t['benign_ttl_attack_like']} benign), còn lại {_pct(t['fpr_other'], 3)} "
                         f"({t['benign_other']} benign); lift {_num(t['lift_ttl'], 1)}; "
                         f"attack mang TTL này {_pct(t['attacks_ttl_attack_like_share'])}.")
        lines.append("")
        for col in FP_COLUMNS:
            table = block["value_tables"].get(col, [])[:5]
            lines += [f"`{col}` (top 5 theo FP):", "",
                      "| Giá trị | FP | % FP | Benign | FPR trong giá trị | Lift | % attack của giá trị |",
                      "|---|---:|---:|---:|---|---:|---:|"]
            for row in table:
                lines.append(f"| {row['value']} | {row['fp']} | {_pct(row['share_of_fp'])} | {row['benign']} | "
                             f"{_pct(row['fpr_in_value'], 3)} {_ci(row['fpr_in_value_wilson_95'], 3)} | "
                             f"{_num(row['lift'], 1)} | {_pct(row['attack_share_of_value'])} |")
            lines.append("")
        lines += ["Feature tách FP khỏi TN rõ nhất (|AUC - 0,5|):", "", "| Feature | AUC FP vs TN | Trung vị FP | Trung vị TN |",
                  "|---|---:|---:|---:|"]
        for row in block["auc_ranking_top10"]:
            lines.append(f"| {row['feature']} | {row['auc_fp_vs_tn']:.3f} | {row['median_fp']:.4g} | {row['median_tn']:.4g} |")
        lines.append("")

    m5 = report["M5"]
    lines += ["## M5: t_H có biên an toàn", "",
              f"**Kết luận: {m5['decision']['verdict']}**, t_H_safe = {m5['decision']['t_H_safe']:.10f}; "
              f"cận trên Wilson của FPR V_B <= 0,25% ở cả ba seed: {m5['decision']['V_B_wilson_upper_within_alpha_all_seeds']}.", "",
              "| Seed | Benign V_A | k_max Wilson | t_H_safe | k_max điểm | t_H điểm |", "|---|---:|---:|---:|---:|---:|"]
    for name, row in m5["per_seed"].items():
        lines.append(f"| {name} | {row['n_benign_V_A']} | {row['k_max_wilson']} | {row['t_H_safe']:.10f} | "
                     f"{row['k_max_point']} | {row['t_H_point']:.10f} |")
    lines += ["", "| Ngưỡng | Giá trị | Seed | FPR V_A | FPR V_B [Wilson 95%] | Recall V_B [Wilson 95%] | Alert V_B | FPR V_B P1 | FPR V_B P2 |",
              "|---|---:|---|---:|---|---|---:|---:|---:|"]
    for cand, block in m5["evaluation"].items():
        for name, row in block["seeds"].items():
            lines.append(f"| {cand} | {block['threshold']:.10f} | {name} | {_pct(row['V_A']['fpr'], 3)} | "
                         f"{_pct(row['V_B']['fpr'], 3)} {_ci(row['V_B']['fpr_wilson_95'], 3)} | "
                         f"{_pct(row['V_B']['recall'])} {_ci(row['V_B']['recall_wilson_95'])} | {row['V_B']['alerts']} | "
                         f"{_pct(row['V_B_by_period']['P1']['fpr'], 3)} | {_pct(row['V_B_by_period']['P2']['fpr'], 3)} |")
    lines += ["", "Recall lớp hiếm trên V_B (seed 42):", "", "| Ngưỡng | " + " | ".join(RARE) + " |",
              "|---|" + "---|" * len(RARE)]
    for cand, block in m5["evaluation"].items():
        rare = {r["attack_cat"]: r for r in block["seeds"][PRIMARY]["V_B_rare"]}
        lines.append(f"| {cand} | " + " | ".join(f"{rare[c]['detected']}/{rare[c]['support']}" for c in RARE) + " |")
    diag = m5["per_period_diagnostic_seed42"]
    lines += ["", "Chẩn đoán: ngưỡng an toàn tính riêng trên V_A từng đợt (seed 42, không đề xuất):", ""]
    for period, row in diag.items():
        if row.get("t_H_safe") is None:
            lines.append(f"- {period}: không có ngưỡng đạt (benign {row['n_benign_V_A']}).")
            continue
        lines.append(f"- {period}: benign V_A {row['n_benign_V_A']}, t_H_safe {row['t_H_safe']:.6f}, "
                     f"FPR V_B {_pct(row['V_B']['fpr'], 3)}, recall V_B {_pct(row['V_B']['recall'])}.")

    lines += ["", "## M6: hiệu chuẩn và điều chỉnh prior", ""]
    for name, block in report["M6"].items():
        lines += [f"**{name}** (Platt trên V_A: a={block['platt_params_V_A']['a']:.4f}, b={block['platt_params_V_A']['b']:.4f})", "",
                  "| Cách | Tập V_B | Dòng | Tỷ lệ attack | Score TB | Brier | Log loss | ECE bin đều | ECE bin đều số lượng |",
                  "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
        for method, subsets in block["measures_V_B"].items():
            for subset, m in subsets.items():
                lines.append(f"| {method} | {subset} | {m['rows']} | {_pct(m['positive_rate'])} | {_pct(m['mean_prob'])} | "
                             f"{m['brier']:.5f} | {m['log_loss']:.5f} | {m['ece_width']:.5f} | {m['ece_mass']:.5f} |")
        lines.append("")
        for method, v in block["decision"].items():
            lines.append(f"- {method}: có ích = {v['useful']} (ECE {v['ece_width_raw']:.5f} -> {v['ece_width_after']:.5f}, "
                         f"Brier {v['brier_raw']:.5f} -> {v['brier_after']:.5f})")
        lines += ["", "EM theo đợt (calibrator V_A gộp):", "",
                  "| Base | Đợt | pi nguồn | pi thật V_B | pi EM | Brier trước -> sau | ECE trước -> sau |",
                  "|---|---|---:|---:|---:|---|---|"]
        for base, periods in block["em_prior_per_period"].items():
            for period, e in periods.items():
                lines.append(f"| {base} | {period} | {_pct(e['pi_source_V_A_pooled'])} | {_pct(e['pi_true_V_B'])} | "
                             f"{_pct(e['pi_em'])} | {e['before']['brier']:.5f} -> {e['after']['brier']:.5f} | "
                             f"{e['before']['ece_width']:.5f} -> {e['after']['ece_width']:.5f} |")
        lines.append("")
        transfer = block.get("threshold_transfer")
        if transfer:
            lines += ["Chuyển ngưỡng giữa hai đợt (seed 42):", "",
                      "| Hướng | Mục tiêu | Ngưỡng nguồn | Raw: recall / FPR | EM: recall / FPR | Ngưỡng EM tương đương | Oracle đích | Sai số raw | Sai số EM | EM có ích |",
                      "|---|---|---:|---|---|---:|---:|---:|---:|---|"]
            for direction, row in transfer.items():
                for goal, t in row["targets"].items():
                    lines.append(f"| {direction} | {goal} | {t['source_threshold']:.4f} | "
                                 f"{_pct(t['raw_transfer']['recall'])} / {_pct(t['raw_transfer']['fpr'], 3)} | "
                                 f"{_pct(t['em_transfer']['recall'])} / {_pct(t['em_transfer']['fpr'], 3)} | "
                                 f"{t['em_equivalent_raw_threshold']:.4f} | {t['oracle_threshold_on_target']:.4f} | "
                                 f"{t['raw_error']:+.5f} | {t['em_error']:+.5f} | {t['em_useful']} |")
            lines.append("")
            for direction, row in transfer.items():
                lines.append(f"- {direction}: pi nguồn {_pct(row['pi_source'])}, pi đích thật {_pct(row['pi_target_true'])}, "
                             f"pi EM {_pct(row['pi_target_em'])}.")
            lines.append("")

    lines += ["## Số dòng", "", "| Đợt | File raw | Nửa | Dòng | Attack |", "|---|---|---|---:|---:|"]
    for row in report["counts"]:
        lines.append(f"| {row['period']} | {row['raw_file']} | {row['half']} | {row['rows']} | {row['attacks']} |")
    lines += ["", f"Dòng không xác định đợt: {report['unknown_period_rows']}; không xác định file raw: "
              f"{report['unknown_raw_file_rows']}.", ""]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--commit", default=None)
    args = parser.parse_args(argv)
    report = run(args.dataset_root, args.output_dir, commit=args.commit or git_commit())
    print(json.dumps(_clean({"decisions": report["decisions"], "output": str(args.output_dir)}), ensure_ascii=False,
                     default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
