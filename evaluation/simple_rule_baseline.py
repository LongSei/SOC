"""So DEC04 với luật đơn giản trên validation (protocol data/protocols/simple-rule-baseline.v1.json).

Luật R1 (ngưỡng TTL), R2 (cây nông chỉ TTL), R4 (logistic không TTL) fit chỉ trên train; R3 (dải nguồn tấn công
của testbed) chỉ minh họa. DEC04 dùng score đã lưu của B tại t_R cố định; bundle chỉ dùng để chấm lại validation
đã nhiễu TTL. Không mở test. srcip/dstip/stime chỉ dùng trong evaluator.

Nguồn sao chép (PR chưa merge vào main lúc viết):
- max_recall_threshold: ml/experiments/threshold_sweep_b2.py của B (có test so khớp).
- shift_ttl, swap_ttl, khôi phục CRLF bundle: ml/experiments/ttl_perturbation.py (#158).
- cluster_codes, bootstrap cụm phân tầng theo đợt: evaluation/dec04_cluster_ci.py (#159).
- validation_half, period_of, wilson: evaluation/base_rate_precision.py (#175).

    python -m evaluation.simple_rule_baseline --dataset-root DS --output-dir OUT
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "data/protocols/simple-rule-baseline.v1.json"
SPLIT_MANIFEST = "data/reports/unsw-nb15-dataset-v2/split_manifest.json"
VALIDATION_DIR = "ml/reports/v0.4.0-B-error-analysis-fixed/validation"
DEC04_SCORES = f"{VALIDATION_DIR}/scores/baseline/seed-42.csv"
DEC04_SCORES_SHA256 = "f324ebccfdce8c62a2c76fc9bd8db34d8a6a1b842b8f5057da4258da5246f5f2"
DEC04_BUNDLE = "ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42"
T_R = 0.617296224162088
RECALL_TARGET = 0.998
EXPECTED_V_B = {"tp": 5009, "fn": 8, "fp": 1350}
TTL_COLUMNS = ("sttl", "dttl", "ct_state_ttl")
# Protocol ghi smean/dmean (tên trong CSV Kaggle train/test); dataset v2 giữ tên raw smeansz/dmeansz, cùng đại lượng.
LOGREG_FEATURES = ("dur", "sbytes", "dbytes", "spkts", "dpkts", "smeansz", "dmeansz")
ATTACK_PREFIX = "175.45.176."
PERIOD_BOUNDARY = pd.Timestamp("2015-02-01", tz="UTC")
Z95 = 1.959963984540054
TTL_MIN, TTL_MAX = 0, 255
BENIGN_SWAP_FIXED = {"sttl": 31.0, "dttl": 29.0, "ct_state_ttl": 0.0}
PERTURBATIONS = ("baseline", "hop_shift_both_-1", "hop_shift_both_+1", "benign_swap_fixed")
N_BOOT = 2000
CLUSTER_SCHEMES = ("time15", "session")
SUBSETS = ("V_B", "V_A", "validation_all")
TTL_RULES = ("R1-sttl", "R1-dttl", "R1-or", "R2-d1", "R2-d2", "R2-d3")
MODEL_ORDER = ("DEC04",) + TTL_RULES + ("R4-logreg-nonttl", "R3-testbed-src")
VA_PARITY = ("R1-sttl", "R1-dttl", "R2-d1", "R2-d2", "R2-d3", "R4-logreg-nonttl")
NONINFERIOR_RECALL_MARGIN = 0.005
NONINFERIOR_FPR_MARGIN = 0.0025


# ---------------------------------------------------------------- tiện ích

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=REPO_ROOT).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def wilson(successes: int, total: int) -> Optional[List[float]]:
    if total <= 0:
        return None
    p = successes / total
    denominator = 1 + Z95 * Z95 / total
    centre = (p + Z95 * Z95 / (2 * total)) / denominator
    half = Z95 * math.sqrt(p * (1 - p) / total + Z95 * Z95 / (4 * total * total)) / denominator
    return [max(0.0, centre - half), min(1.0, centre + half)]


def validation_half(record_ids: Sequence[str]) -> np.ndarray:
    """V_A/V_B theo docs/decisions.yaml: sha256(record_id) mod 2, chẵn V_A."""
    return np.asarray(["V_A" if int(hashlib.sha256(str(r).encode("utf-8")).hexdigest(), 16) % 2 == 0 else "V_B"
                       for r in record_ids], dtype=object).astype(str)


def period_of(stime: pd.Series) -> np.ndarray:
    seconds = pd.to_numeric(pd.Series(stime).astype("string").str.strip(), errors="coerce")
    moments = pd.to_datetime(seconds, unit="s", utc=True, errors="coerce")
    out = np.where(moments < PERIOD_BOUNDARY, "P1", "P2").astype(object)
    out[moments.isna().to_numpy()] = "unknown"
    return out.astype(str)


# ---------------------------------------------------------------- chọn điểm vận hành

def max_recall_threshold(scores: np.ndarray, labels: np.ndarray, target: float = RECALL_TARGET) -> float:
    """Như B: ngưỡng lớn nhất (score >= ngưỡng) giữ recall >= target; kth-largest score của attack."""
    positives = np.asarray(scores, dtype=float)[np.asarray(labels) == 1]
    if not len(positives):
        raise ValueError("No positive labels in subset")
    required_tp = int(math.ceil(target * len(positives)))
    return float(np.partition(positives, len(positives) - required_tp)[len(positives) - required_tp])


def max_f1_threshold(scores: np.ndarray, labels: np.ndarray) -> float:
    """Ngưỡng (một giá trị score có trong dữ liệu) cho F1 lớn nhất với score >= ngưỡng; hòa lấy ngưỡng lớn hơn."""
    scores = np.asarray(scores, dtype=float)
    labels = np.asarray(labels, dtype=int)
    order = np.argsort(-scores, kind="mergesort")
    s, y = scores[order], labels[order]
    tp = np.cumsum(y == 1)
    fp = np.cumsum(y == 0)
    last = np.r_[np.flatnonzero(np.diff(s) != 0), len(s) - 1]
    positives = int(np.sum(labels == 1))
    f1 = 2 * tp[last] / (tp[last] + fp[last] + positives)
    best = int(np.flatnonzero(f1 == f1.max())[0])
    return float(s[last[best]])


def count_table(columns: Dict[str, np.ndarray], labels: np.ndarray) -> pd.DataFrame:
    frame = pd.DataFrame({k: np.asarray(v, dtype=float) for k, v in columns.items()})
    frame["pos"] = (np.asarray(labels) == 1).astype(np.int64)
    frame["neg"] = 1 - frame["pos"]
    return frame.groupby(list(columns), dropna=False, sort=True)[["pos", "neg"]].sum().reset_index()


def fit_or_rule(sttl: np.ndarray, dttl: np.ndarray, labels: np.ndarray, criterion: str = "recall") -> Dict[str, Any]:
    """R1-or: alert khi sttl >= a hoặc dttl >= b. Lưới = giá trị khác nhau trên train + inf (tắt nhánh).

    criterion 'recall': recall >= 0.998 và FPR nhỏ nhất (hòa: a lớn hơn, rồi b lớn hơn); không đạt thì recall lớn
    nhất rồi FPR nhỏ nhất. criterion 'f1': F1 lớn nhất (hòa: a lớn hơn, rồi b lớn hơn)."""
    table = count_table({"sttl": sttl, "dttl": dttl}, labels)
    P, N = int(table.pos.sum()), int(table.neg.sum())
    s_vals = np.r_[np.unique(table.sttl.dropna()), np.inf]
    d_vals = np.r_[np.unique(table.dttl.dropna()), np.inf]
    ts, td = table.sttl.to_numpy(), table.dttl.to_numpy()
    pos, neg = table.pos.to_numpy(), table.neg.to_numpy()
    rows = []
    for a in s_vals:
        hit_a = np.nan_to_num(ts, nan=-np.inf) >= a
        for b in d_vals:
            hit = hit_a | (np.nan_to_num(td, nan=-np.inf) >= b)
            tp, fp = int(pos[hit].sum()), int(neg[hit].sum())
            rows.append((float(a), float(b), tp, fp))
    grid = pd.DataFrame(rows, columns=["a", "b", "tp", "fp"])
    grid["recall"] = grid.tp / P
    grid["fpr"] = grid.fp / N
    grid["f1"] = 2 * grid.tp / (grid.tp + grid.fp + P)
    if criterion == "recall":
        ok = grid[grid.recall >= RECALL_TARGET]
        met = len(ok) > 0
        pool = ok if met else grid
        key = ["fpr", "a", "b"] if met else ["recall", "fpr", "a", "b"]
        asc = [True, False, False] if met else [False, True, False, False]
        best = pool.sort_values(key, ascending=asc, kind="mergesort").iloc[0]
    elif criterion == "f1":
        met = None
        best = grid.sort_values(["f1", "a", "b"], ascending=[False, False, False], kind="mergesort").iloc[0]
    else:
        raise ValueError(criterion)
    return {"a": float(best.a), "b": float(best.b), "train_recall": float(best.recall), "train_fpr": float(best.fpr),
            "train_tp": int(best.tp), "train_fp": int(best.fp), "target_met": met, "grid_size": int(len(grid))}


def or_alert(frame: pd.DataFrame, a: float, b: float) -> np.ndarray:
    s = pd.to_numeric(frame["sttl"], errors="coerce").to_numpy(dtype=float)
    d = pd.to_numeric(frame["dttl"], errors="coerce").to_numpy(dtype=float)
    return (np.nan_to_num(s, nan=-np.inf) >= a) | (np.nan_to_num(d, nan=-np.inf) >= b)


# ---------------------------------------------------------------- mô hình luật

class Rule:
    """Một ứng viên: score(frame) (None nếu nhị phân) và các điểm vận hành."""

    def __init__(self, name: str, score_fn: Optional[Callable[[pd.DataFrame], np.ndarray]],
                 alert_fn: Optional[Callable[[pd.DataFrame, Any], np.ndarray]] = None, uses_ttl: bool = True):
        self.name = name
        self.score_fn = score_fn
        self.alert_fn = alert_fn
        self.uses_ttl = uses_ttl
        self.ops: Dict[str, Any] = {}
        self.info: Dict[str, Any] = {}

    def score(self, frame: pd.DataFrame) -> Optional[np.ndarray]:
        return None if self.score_fn is None else np.asarray(self.score_fn(frame), dtype=float)

    def alert(self, frame: pd.DataFrame, op: str, score: Optional[np.ndarray] = None) -> np.ndarray:
        param = self.ops[op]
        if self.alert_fn is not None:
            return np.asarray(self.alert_fn(frame, param), dtype=bool)
        values = self.score(frame) if score is None else score
        return values >= float(param)


def ttl_frame(frame: pd.DataFrame, columns: Sequence[str] = TTL_COLUMNS) -> pd.DataFrame:
    extra = set(columns) - set(TTL_COLUMNS)
    if extra:
        raise ValueError(f"Luật TTL chỉ nhận {TTL_COLUMNS}, nhận thêm {sorted(extra)}")
    return frame.loc[:, list(columns)].apply(pd.to_numeric, errors="coerce").astype(float)


def column_rule(name: str, column: str) -> Rule:
    if column not in ("sttl", "dttl"):
        raise ValueError(column)
    return Rule(name, lambda f, c=column: ttl_frame(f, (c,))[c].to_numpy(dtype=float))


def fit_tree(train: pd.DataFrame, labels: np.ndarray, depth: int):
    from sklearn.tree import DecisionTreeClassifier

    model = DecisionTreeClassifier(criterion="gini", max_depth=depth, random_state=42)
    model.fit(ttl_frame(train), labels)
    return model


def tree_rule(name: str, model) -> Rule:
    positive = list(model.classes_).index(1)
    return Rule(name, lambda f: model.predict_proba(ttl_frame(f))[:, positive])


def logreg_matrix(frame: pd.DataFrame, medians: Dict[str, float]) -> np.ndarray:
    cols = []
    for c in LOGREG_FEATURES:
        if c in TTL_COLUMNS:
            raise ValueError("R4 không được dùng TTL")
        v = pd.to_numeric(frame[c], errors="coerce").astype(float).fillna(medians[c]).to_numpy()
        cols.append(np.log1p(np.clip(v, 0, None)))
    return np.column_stack(cols)


def fit_logreg(train: pd.DataFrame, labels: np.ndarray):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    medians = {c: float(pd.to_numeric(train[c], errors="coerce").median()) for c in LOGREG_FEATURES}
    model = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, solver="lbfgs", max_iter=2000))
    model.fit(logreg_matrix(train, medians), labels)
    return model, medians


def logreg_rule(name: str, model, medians: Dict[str, float]) -> Rule:
    positive = list(model.classes_).index(1)
    return Rule(name, lambda f: model.predict_proba(logreg_matrix(f, medians))[:, positive], uses_ttl=False)


def testbed_src_alert(srcip: Sequence[str]) -> np.ndarray:
    """R3 minh họa: nguồn thuộc 175.45.176.0/24. Không phải luật triển khai được."""
    return pd.Series(srcip, dtype="string").fillna("").str.strip().str.startswith(ATTACK_PREFIX).to_numpy(dtype=bool)


def fit_rules(train: pd.DataFrame, labels: np.ndarray) -> Dict[str, Rule]:
    """Fit R1/R2/R4 trên train; gán điểm vận hành train_recall998 (chính) và train_maxF1 (độ nhạy)."""
    from sklearn.metrics import roc_auc_score
    from sklearn.tree import export_text

    rules: Dict[str, Rule] = {}
    for name, column in (("R1-sttl", "sttl"), ("R1-dttl", "dttl")):
        rule = column_rule(name, column)
        s = rule.score(train)
        rule.ops["train_recall998"] = max_recall_threshold(s, labels)
        rule.ops["train_maxF1"] = max_f1_threshold(s, labels)
        rule.info["train_auc_direction_check"] = float(roc_auc_score(labels, np.nan_to_num(s, nan=-1.0)))
        rules[name] = rule
    sttl = ttl_frame(train, ("sttl",))["sttl"].to_numpy()
    dttl = ttl_frame(train, ("dttl",))["dttl"].to_numpy()
    orr = Rule("R1-or", None, alert_fn=lambda f, p: or_alert(f, p["a"], p["b"]))
    fit_recall, fit_f1 = fit_or_rule(sttl, dttl, labels, "recall"), fit_or_rule(sttl, dttl, labels, "f1")
    orr.ops["train_recall998"] = {"a": fit_recall["a"], "b": fit_recall["b"]}
    orr.ops["train_maxF1"] = {"a": fit_f1["a"], "b": fit_f1["b"]}
    orr.info["fit"] = {"train_recall998": fit_recall, "train_maxF1": fit_f1}
    rules["R1-or"] = orr
    for depth in (1, 2, 3):
        model = fit_tree(train, labels, depth)
        rule = tree_rule(f"R2-d{depth}", model)
        s = rule.score(train)
        rule.ops["train_recall998"] = max_recall_threshold(s, labels)
        rule.ops["train_maxF1"] = max_f1_threshold(s, labels)
        rule.info["tree_text"] = export_text(model, feature_names=list(TTL_COLUMNS), show_weights=True)
        rule.info["n_leaves"] = int(model.get_n_leaves())
        rules[rule.name] = rule
    model, medians = fit_logreg(train, labels)
    rule = logreg_rule("R4-logreg-nonttl", model, medians)
    s = rule.score(train)
    rule.ops["train_recall998"] = max_recall_threshold(s, labels)
    rule.ops["train_maxF1"] = max_f1_threshold(s, labels)
    lr = model[-1]
    rule.info["features"] = list(LOGREG_FEATURES)
    rule.info["coef_standardized_log1p"] = dict(zip(LOGREG_FEATURES, [float(c) for c in lr.coef_[0]]))
    rule.info["intercept"] = float(lr.intercept_[0])
    rule.info["train_medians"] = medians
    rules[rule.name] = rule
    for rule in rules.values():
        for op in ("train_recall998", "train_maxF1"):
            alert = rule.alert(train, op)
            tp, fp = int(np.sum(alert & (labels == 1))), int(np.sum(alert & (labels == 0)))
            rule.info.setdefault("train_at_op", {})[op] = {
                "param": rule.ops[op], "tp": tp, "fp": fp, "recall": tp / int(np.sum(labels == 1)),
                "fpr": fp / int(np.sum(labels == 0))}
    return rules


# ---------------------------------------------------------------- chỉ số

def average_precision(labels: np.ndarray, scores: Optional[np.ndarray]) -> Optional[float]:
    if scores is None or len(np.unique(labels)) < 2:
        return None
    from sklearn.metrics import average_precision_score

    return float(average_precision_score(labels, np.nan_to_num(scores, nan=-np.inf)))


def binary_metrics(labels: np.ndarray, alert: np.ndarray, scores: Optional[np.ndarray] = None) -> Dict[str, Any]:
    labels = np.asarray(labels, dtype=int)
    alert = np.asarray(alert, dtype=bool)
    attacks, benign = int(np.sum(labels == 1)), int(np.sum(labels == 0))
    tp, fp = int(np.sum(alert & (labels == 1))), int(np.sum(alert & (labels == 0)))
    alerts = tp + fp
    recall = tp / attacks if attacks else None
    precision = tp / alerts if alerts else None
    f1 = 2 * tp / (alerts + attacks) if (alerts + attacks) else None
    return {"rows": int(len(labels)), "attacks": attacks, "benign": benign, "tp": tp, "fn": attacks - tp, "fp": fp,
            "tn": benign - fp, "alerts": alerts,
            "recall": recall, "recall_wilson_95": wilson(tp, attacks),
            "fpr": fp / benign if benign else None, "fpr_wilson_95": wilson(fp, benign),
            "precision": precision, "precision_wilson_95": wilson(tp, alerts), "f1": f1,
            "ap": average_precision(labels, scores)}


def category_recall(categories: np.ndarray, labels: np.ndarray, alert: np.ndarray) -> Dict[str, Any]:
    out = {}
    for cat in sorted(set(categories[labels == 1])):
        mask = (categories == cat) & (labels == 1)
        n, hit = int(mask.sum()), int((mask & alert).sum())
        out[cat] = {"detected": hit, "support": n, "recall": hit / n if n else None, "wilson_95": wilson(hit, n)}
    return out


def period_metrics(periods: np.ndarray, labels: np.ndarray, alert: np.ndarray) -> Dict[str, Any]:
    out = {}
    for per in ("P1", "P2", "unknown"):
        mask = periods == per
        if per == "unknown" and not mask.any():
            out[per] = {"rows": 0}
            continue
        m = binary_metrics(labels[mask], alert[mask])
        out[per] = {k: m[k] for k in ("rows", "attacks", "benign", "tp", "fp", "recall", "recall_wilson_95", "fpr",
                                      "fpr_wilson_95", "alerts")}
    return out


# ---------------------------------------------------------------- CI theo cụm (như K5)

def _host_pair(info: pd.DataFrame) -> pd.Series:
    src = pd.Series(info["srcip"], dtype="string").fillna("").str.strip().reset_index(drop=True)
    dst = pd.Series(info["dstip"], dtype="string").fillna("").str.strip().reset_index(drop=True)
    lo = np.where(src <= dst, src, dst)
    hi = np.where(src <= dst, dst, src)
    pair = pd.Series(lo, dtype="string") + "|" + pd.Series(hi, dtype="string")
    missing = ((src == "") | (dst == "")).to_numpy()
    pair[missing] = "row" + pd.Series(np.arange(len(info))[missing]).astype(str).to_numpy()
    return pair


def cluster_codes(info: pd.DataFrame, scheme: str) -> Dict[str, np.ndarray]:
    """time15: khối 15 phút theo stime; session: cặp host không thứ tự x khối 15 phút. Khóa kèm đợt."""
    n = len(info)
    period = pd.Series(np.asarray(info["period"], dtype=str))
    row = pd.Series(np.arange(n)).astype(str)
    stime = pd.Series(np.asarray(info["stime"], dtype=float))
    if scheme not in ("time15", "session"):
        raise ValueError(scheme)
    block = np.floor(stime / (60.0 * 15))
    block_s = pd.Series(np.where(np.isfinite(block), block, -1).astype(np.int64)).astype(str)
    block_s[~np.isfinite(block)] = "row" + row[~np.isfinite(block)]
    key = period + "#" + block_s
    if scheme == "session":
        key = key + "#" + _host_pair(info)
    unknown = (period == "unknown").to_numpy()
    key[unknown] = "unknown#" + row[unknown]
    codes, uniques = pd.factorize(key)
    cluster_period = pd.Series(uniques).str.split("#", n=1).str[0].to_numpy(dtype=str)
    return {"codes": codes.astype(np.int64), "cluster_period": cluster_period}


def cluster_bootstrap(labels: np.ndarray, alerts: Dict[str, np.ndarray], cc: Dict[str, np.ndarray],
                      reference: str = "DEC04", n_boot: int = N_BOOT, seed: int = 42) -> Dict[str, Any]:
    """Bootstrap cụm phân tầng theo đợt; cùng mẫu cụm cho mọi mô hình. CI 95% percentile của recall, FPR và hiệu
    (mô hình - reference)."""
    codes, cper = cc["codes"], cc["cluster_period"]
    k = len(cper)
    att_c = np.bincount(codes, weights=(labels == 1).astype(float), minlength=k)
    ben_c = np.bincount(codes, weights=(labels == 0).astype(float), minlength=k)
    tp_c = {m: np.bincount(codes, weights=(a & (labels == 1)).astype(float), minlength=k) for m, a in alerts.items()}
    fp_c = {m: np.bincount(codes, weights=(a & (labels == 0)).astype(float), minlength=k) for m, a in alerts.items()}
    rng = np.random.default_rng(seed)
    strata = [np.flatnonzero(cper == s) for s in np.unique(cper)]
    rec = {m: np.empty(n_boot) for m in alerts}
    fpr = {m: np.empty(n_boot) for m in alerts}
    for b in range(n_boot):
        w = np.zeros(k)
        for members in strata:
            w += np.bincount(members[rng.integers(0, len(members), size=len(members))], minlength=k)
        A, B = w @ att_c, w @ ben_c
        for m in alerts:
            rec[m][b] = (w @ tp_c[m]) / A if A else np.nan
            fpr[m][b] = (w @ fp_c[m]) / B if B else np.nan

    def ci(x: np.ndarray) -> List[float]:
        return [float(np.nanpercentile(x, 2.5)), float(np.nanpercentile(x, 97.5))]

    out: Dict[str, Any] = {"clusters": int(k), "n_boot": int(n_boot), "seed": int(seed), "models": {}}
    for m in alerts:
        entry = {"recall_ci_95": ci(rec[m]), "fpr_ci_95": ci(fpr[m])}
        if m != reference and reference in alerts:
            entry["diff_recall_vs_ref_ci_95"] = ci(rec[m] - rec[reference])
            entry["diff_fpr_vs_ref_ci_95"] = ci(fpr[m] - fpr[reference])
        out["models"][m] = entry
    return out


def envelope(per_scheme: Dict[str, Dict[str, Any]], model: str, key: str) -> Optional[List[float]]:
    vals = [per_scheme[s]["models"][model].get(key) for s in per_scheme]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return [min(v[0] for v in vals), max(v[1] for v in vals)]


# ---------------------------------------------------------------- nhiễu TTL (như #158)

def swap_ttl(frame: pd.DataFrame, values: Dict[str, float]) -> pd.DataFrame:
    out = frame.copy()
    for column, value in values.items():
        if column not in TTL_COLUMNS:
            raise ValueError(f"Chỉ được thay cột TTL, nhận {column}")
        if column in out.columns:
            out[column] = value
    return out


def shift_ttl(frame: pd.DataFrame, shift: int, columns: Sequence[str] = ("sttl", "dttl")) -> pd.DataFrame:
    out = frame.copy()
    for column in columns:
        if column not in ("sttl", "dttl"):
            raise ValueError(f"Chỉ dịch sttl/dttl, nhận {column}")
        values = pd.to_numeric(out[column], errors="raise")
        out[column] = (values + int(shift)).clip(lower=TTL_MIN, upper=TTL_MAX).where(values.notna())
    return out


def perturb(frame: pd.DataFrame, name: str) -> pd.DataFrame:
    if name == "baseline":
        return frame
    if name == "benign_swap_fixed":
        return swap_ttl(frame, BENIGN_SWAP_FIXED)
    if name.startswith("hop_shift_both_"):
        return shift_ttl(frame, int(name.rsplit("_", 1)[1]))
    raise ValueError(name)


def restore_crlf_copy(bundle_dir: Path, output_dir: Path) -> Dict[str, Any]:
    """Chép bundle; artifact lệch hash chỉ được khôi phục CRLF khi hash sau đó khớp manifest (như #158)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    shutil.copy2(bundle_dir / "manifest.json", output_dir / "manifest.json")
    report: Dict[str, Any] = {}
    for name, details in manifest.get("artifacts", {}).items():
        data = (bundle_dir / name).read_bytes()
        expected = details.get("sha256")
        if hashlib.sha256(data).hexdigest() == expected:
            report[name] = "match"
        else:
            restored = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            if hashlib.sha256(restored).hexdigest() != expected:
                raise ValueError(f"{name}: hash không khớp manifest kể cả sau khi khôi phục CRLF; dừng")
            data = restored
            report[name] = "restored_crlf_match"
        (output_dir / name).write_bytes(data)
    return report


# ---------------------------------------------------------------- dữ liệu

def load_inputs(dataset_root: Path) -> Dict[str, Any]:
    """Train/validation đã kiểm hash theo split_manifest của repo. Không mở test."""
    from data.load_dataset import load_split

    manifest = json.loads((REPO_ROOT / SPLIT_MANIFEST).read_text(encoding="utf-8-sig"))
    hashes = {}
    for split in ("train", "validation"):
        for suffix in ("features", "ids", "ground_truth", "metadata"):
            name = f"{split}_{suffix}.csv"
            actual = sha256_file(dataset_root / name)
            if actual != manifest["artifacts"][name]["sha256"]:
                raise ValueError(f"Checksum mismatch: {name}")
            hashes[name] = "match"
    out: Dict[str, Any] = {"artifact_hash_check": hashes}
    for split in ("train", "validation"):
        X, y, ids = load_split(dataset_root, split, with_labels=True)
        truth = pd.read_csv(dataset_root / f"{split}_ground_truth.csv", usecols=["record_id", "attack_cat"],
                            dtype="string", keep_default_na=False)
        record_ids = ids["record_id"].astype("string")
        if not truth["record_id"].equals(record_ids):
            raise ValueError(f"{split}: record_id lệch giữa ids và ground truth")
        info = pd.DataFrame({"record_id": record_ids.astype(str).to_numpy(), "label": np.asarray(y, dtype=int),
                             "attack_cat": truth["attack_cat"].str.strip().to_numpy()})
        if split == "validation":
            meta = pd.read_csv(dataset_root / "validation_metadata.csv", usecols=["record_id", "stime", "srcip", "dstip"],
                               dtype="string", keep_default_na=False)
            if not meta["record_id"].equals(record_ids):
                raise ValueError("validation: record_id lệch giữa ids và metadata")
            info["half"] = validation_half(info["record_id"])
            info["period"] = period_of(meta["stime"])
            info["stime"] = pd.to_numeric(meta["stime"].str.strip(), errors="coerce").to_numpy(dtype=float)
            info["srcip"] = meta["srcip"].str.strip().to_numpy()
            info["dstip"] = meta["dstip"].str.strip().to_numpy()
        out[f"{split}_X"], out[f"{split}_info"] = X, info
    return out


def load_dec04_scores(record_ids: Sequence[str]) -> np.ndarray:
    path = REPO_ROOT / DEC04_SCORES
    if sha256_file(path) != DEC04_SCORES_SHA256:
        raise ValueError("DEC04 score file checksum mismatch")
    scores = pd.read_csv(path, dtype={"record_id": str})
    if not scores.record_id.reset_index(drop=True).equals(pd.Series(list(record_ids), dtype=object).astype(str)):
        raise ValueError("Thứ tự record_id của score DEC04 khác validation_ids")
    return scores.score.to_numpy(dtype=float)


# ---------------------------------------------------------------- phân tích

def subset_mask(info: pd.DataFrame, subset: str) -> np.ndarray:
    if subset == "validation_all":
        return np.ones(len(info), dtype=bool)
    return info["half"].to_numpy() == subset


def verdict(primary_vb: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    ref = primary_vb["DEC04"]
    checks = {}
    for name in TTL_RULES:
        m = primary_vb[name]
        ok_r = m["recall"] >= ref["recall"] - NONINFERIOR_RECALL_MARGIN
        ok_f = m["fpr"] <= ref["fpr"] + NONINFERIOR_FPR_MARGIN
        checks[name] = {"recall_ok": bool(ok_r), "fpr_ok": bool(ok_f), "noninferior": bool(ok_r and ok_f),
                        "d_recall_points": 100 * (m["recall"] - ref["recall"]),
                        "d_fpr_points": 100 * (m["fpr"] - ref["fpr"])}
    near = [n for n, c in checks.items() if c["noninferior"]]
    text = ("trên testbed này ML chưa chứng minh hơn luật TTL" if near
            else "DEC04 hơn các luật TTL đã khai báo tại điểm vận hành trên V_B")
    return {"rule": "recall >= DEC04 - 0,5 điểm và FPR <= DEC04 + 0,25 điểm trên V_B, điểm vận hành chọn trên train",
            "checks": checks, "noninferior_rules": near, "verdict": "A" if near else "B", "text": text}


def analyse(data: Dict[str, Any], dec04_scores: np.ndarray, dec04_rescore: Optional[Callable[[pd.DataFrame], np.ndarray]],
            n_boot: int = N_BOOT, log: Callable[[str], None] = print) -> Dict[str, Any]:
    trX, tri, vaX, vai = data["train_X"], data["train_info"], data["validation_X"], data["validation_info"]
    ytr, yva = tri["label"].to_numpy(dtype=int), vai["label"].to_numpy(dtype=int)
    t0 = time.time()
    rules = fit_rules(trX, ytr)
    log(f"fit rules {time.time() - t0:.1f}s")
    va_mask = subset_mask(vai, "V_A")
    scores_va: Dict[str, Optional[np.ndarray]] = {"DEC04": dec04_scores}
    for name, rule in rules.items():
        scores_va[name] = rule.score(vaX)
    for name in VA_PARITY:
        rules[name].ops["VA_recall998"] = max_recall_threshold(scores_va[name][va_mask], yva[va_mask])
    r3 = testbed_src_alert(vai["srcip"].to_numpy())
    scores_va["R3-testbed-src"] = None

    def alerts_for(op: str) -> Dict[str, np.ndarray]:
        out = {"DEC04": dec04_scores >= T_R}
        for name, rule in rules.items():
            if op in rule.ops:
                out[name] = rule.alert(vaX, op, scores_va[name])
        out["R3-testbed-src"] = r3
        return out

    ops = {"train_recall998": alerts_for("train_recall998"), "train_maxF1": alerts_for("train_maxF1"),
           "VA_recall998": alerts_for("VA_recall998")}
    results: Dict[str, Any] = {}
    for op, alerts in ops.items():
        results[op] = {}
        for subset in SUBSETS:
            mask = subset_mask(vai, subset)
            results[op][subset] = {}
            for name in MODEL_ORDER:
                if name not in alerts:
                    continue
                s = scores_va.get(name)
                results[op][subset][name] = binary_metrics(yva[mask], alerts[name][mask], None if s is None else s[mask])
    primary = ops["train_recall998"]
    cats = vai["attack_cat"].to_numpy(dtype=str)
    periods = vai["period"].to_numpy(dtype=str)
    by_cat, by_period = {}, {}
    for subset in ("V_B", "validation_all"):
        mask = subset_mask(vai, subset)
        by_cat[subset] = {n: category_recall(cats[mask], yva[mask], primary[n][mask]) for n in MODEL_ORDER}
        by_period[subset] = {n: period_metrics(periods[mask], yva[mask], primary[n][mask]) for n in MODEL_ORDER}
    vb = subset_mask(vai, "V_B")
    info_vb = vai.loc[vb].reset_index(drop=True)
    cluster: Dict[str, Any] = {}
    for op in ("train_recall998", "VA_recall998"):
        alerts_vb = {n: a[vb] for n, a in ops[op].items()}
        per_scheme = {}
        for scheme in CLUSTER_SCHEMES:
            t1 = time.time()
            per_scheme[scheme] = cluster_bootstrap(yva[vb], alerts_vb, cluster_codes(info_vb, scheme), n_boot=n_boot)
            log(f"cluster {op} {scheme} clusters={per_scheme[scheme]['clusters']} {time.time() - t1:.1f}s")
        env = {n: {k: envelope(per_scheme, n, k) for k in ("recall_ci_95", "fpr_ci_95", "diff_recall_vs_ref_ci_95",
                                                          "diff_fpr_vs_ref_ci_95")} for n in alerts_vb}
        cluster[op] = {"by_scheme": per_scheme, "envelope": env}
    robustness: Dict[str, Any] = {}
    frame_vb = vaX.loc[vb].reset_index(drop=True)
    y_vb = yva[vb]
    rescore_check = None
    for pert in PERTURBATIONS:
        pf = perturb(frame_vb, pert)
        robustness[pert] = {}
        if dec04_rescore is not None:
            s = dec04_rescore(pf)
            if pert == "baseline":
                rescore_check = float(np.max(np.abs(s - dec04_scores[vb])))
            robustness[pert]["DEC04"] = binary_metrics(y_vb, s >= T_R, s)
        for name in TTL_RULES + ("R4-logreg-nonttl",):
            rule = rules[name]
            s = rule.score(pf)
            robustness[pert][name] = binary_metrics(y_vb, rule.alert(pf, "train_recall998", s), s)
            if name == "R4-logreg-nonttl":
                base = rule.score(frame_vb)
                robustness[pert][name]["max_abs_score_change_vs_baseline"] = float(np.max(np.abs(s - base)))
        log(f"robustness {pert} done")
    rule_info = {n: {"ops": r.ops, **r.info} for n, r in rules.items()}
    return {"rules": rule_info, "results": results, "by_attack_cat": by_cat, "by_period": by_period,
            "cluster_ci": cluster, "robustness": robustness, "dec04_rescore_max_abs_diff_V_B": rescore_check,
            "verdict": verdict(results["train_recall998"]["V_B"]),
            "train_counts": {"rows": int(len(ytr)), "attacks": int(ytr.sum()), "benign": int(len(ytr) - ytr.sum())}}


# ---------------------------------------------------------------- output

def _pct(v: Optional[float], d: int = 2) -> str:
    return "n/a" if v is None else f"{100 * v:.{d}f}%"


def _ci(v: Optional[Sequence[float]], d: int = 2) -> str:
    return "n/a" if v is None else f"[{100 * v[0]:.{d}f}; {100 * v[1]:.{d}f}]"


def _pts(v: Optional[Sequence[float]], d: int = 2) -> str:
    return "n/a" if v is None else f"[{100 * v[0]:+.{d}f}; {100 * v[1]:+.{d}f}]"


def _param(p: Any) -> str:
    if isinstance(p, dict):
        return "sttl>={a}, dttl>={b}".format(a=p["a"], b=p["b"])
    return f"{p:.6g}"


def comparison_rows(report: Dict[str, Any], op: str = "train_recall998", subset: str = "V_B") -> List[Dict[str, Any]]:
    rows = []
    res = report["analysis"]["results"][op][subset]
    env = report["analysis"]["cluster_ci"].get(op, {}).get("envelope", {}) if subset == "V_B" else {}
    for name in MODEL_ORDER:
        if name not in res:
            continue
        m = res[name]
        e = env.get(name, {})
        param = "t_R=0.617296224162088" if name == "DEC04" else (
            "srcip in 175.45.176.0/24" if name.startswith("R3") else _param(report["analysis"]["rules"][name]["ops"][op]))
        rows.append({"model": name, "operating_point": op, "subset": subset, "param": param,
                     "attacks": m["attacks"], "benign": m["benign"], "tp": m["tp"], "fn": m["fn"], "fp": m["fp"],
                     "alerts": m["alerts"], "recall": m["recall"], "recall_lo": m["recall_wilson_95"][0],
                     "recall_hi": m["recall_wilson_95"][1], "fpr": m["fpr"], "fpr_lo": m["fpr_wilson_95"][0],
                     "fpr_hi": m["fpr_wilson_95"][1], "precision": m["precision"], "f1": m["f1"], "ap": m["ap"],
                     "fpr_cluster_lo": (e.get("fpr_ci_95") or [None, None])[0],
                     "fpr_cluster_hi": (e.get("fpr_ci_95") or [None, None])[1],
                     "d_fpr_cluster_lo": (e.get("diff_fpr_vs_ref_ci_95") or [None, None])[0],
                     "d_fpr_cluster_hi": (e.get("diff_fpr_vs_ref_ci_95") or [None, None])[1],
                     "d_recall_cluster_lo": (e.get("diff_recall_vs_ref_ci_95") or [None, None])[0],
                     "d_recall_cluster_hi": (e.get("diff_recall_vs_ref_ci_95") or [None, None])[1]})
    return rows


def robustness_rows(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    rob = report["analysis"]["robustness"]
    for pert in PERTURBATIONS:
        for name in MODEL_ORDER:
            if name not in rob[pert]:
                continue
            m = rob[pert][name]
            base = rob["baseline"][name]
            rows.append({"perturbation": pert, "model": name, "tp": m["tp"], "attacks": m["attacks"], "fp": m["fp"],
                         "benign": m["benign"], "alerts": m["alerts"], "recall": m["recall"],
                         "d_recall": m["recall"] - base["recall"], "fpr": m["fpr"], "ap": m["ap"]})
    return rows


def jsonable(obj: Any) -> Any:
    """Đổi số không hữu hạn (vd ngưỡng tắt nhánh = inf) thành chuỗi để JSON hợp lệ chuẩn."""
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        value = float(obj)
        return value if math.isfinite(value) else str(value)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return obj


def write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (f"{v:.10g}" if isinstance(v, float) else v) for k, v in row.items()})


def summary_markdown(report: Dict[str, Any]) -> str:
    a = report["analysis"]
    lines = ["# So DEC04 với luật đơn giản trên validation", "",
             f"Protocol `{PROTOCOL}` (sha256 `{report['protocol_sha256']}`), commit `{report['commit']}`. "
             "Luật fit chỉ trên train; đo trên validation; không mở test. DEC04: HGB baseline seed 42, "
             "t_R = 0.617296224162088, binary-review.", ""]
    v = a["verdict"]
    lines += [f"## Kết luận theo luật khai báo trước: **{v['text']}**", "", f"Luật: {v['rule']}.", "",
              "| Luật TTL | dRecall (điểm %) | dFPR (điểm %) | Gần bằng DEC04 |", "|---|---:|---:|---|"]
    for name, c in v["checks"].items():
        lines.append(f"| {name} | {c['d_recall_points']:+.2f} | {c['d_fpr_points']:+.3f} | "
                     f"{'có' if c['noninferior'] else 'không'} |")
    for op, title in (("train_recall998", "Điểm vận hành chính (luật DEC04 áp trên train: recall train >= 0,998)"),
                      ("VA_recall998", "Biến thể *-VA (ngưỡng chọn trên V_A như DEC04, đo trên V_B)"),
                      ("train_maxF1", "Độ nhạy: F1 lớn nhất trên train")):
        lines += ["", f"## {title}", ""]
        for subset in (("V_B", "V_A", "validation_all") if op == "train_recall998" else ("V_B",)):
            rows = comparison_rows(report, op, subset)
            m0 = rows[0]
            lines += [f"### {subset} ({m0['attacks']} attack, {m0['benign']} benign)", "",
                      "| Mô hình | Tham số | Recall (TP/attack) [Wilson] | FPR (FP/benign) [Wilson] | FPR CI cụm | "
                      "dFPR vs DEC04 CI cụm (điểm %) | dRecall vs DEC04 CI cụm (điểm %) | Precision | F1 | AP | Alert |",
                      "|---|---|---|---|---|---|---|---:|---:|---:|---:|"]
            for r in rows:
                cl = [r["fpr_cluster_lo"], r["fpr_cluster_hi"]] if r["fpr_cluster_lo"] is not None else None
                dfp = [r["d_fpr_cluster_lo"], r["d_fpr_cluster_hi"]] if r["d_fpr_cluster_lo"] is not None else None
                drc = [r["d_recall_cluster_lo"], r["d_recall_cluster_hi"]] if r["d_recall_cluster_lo"] is not None else None
                ap = "n/a" if r["ap"] is None else f"{r['ap']:.4f}"
                lines.append(f"| {r['model']} | {r['param']} | {_pct(r['recall'])} ({r['tp']}/{r['attacks']}) "
                             f"{_ci([r['recall_lo'], r['recall_hi']])} | {_pct(r['fpr'], 3)} ({r['fp']}/{r['benign']}) "
                             f"{_ci([r['fpr_lo'], r['fpr_hi']], 3)} | {_ci(cl, 3)} | {_pts(dfp, 3)} | {_pts(drc)} | "
                             f"{_pct(r['precision'])} | {r['f1']:.4f} | {ap} | {r['alerts']} |")
            lines.append("")
    lines += ["## Recall theo attack_cat trên V_B (điểm vận hành chính)", ""]
    cats = sorted(a["by_attack_cat"]["V_B"]["DEC04"])
    lines += ["| Mô hình | " + " | ".join(cats) + " |", "|---|" + "---|" * len(cats)]
    for name in MODEL_ORDER:
        rc = a["by_attack_cat"]["V_B"][name]
        lines.append(f"| {name} | " + " | ".join(f"{rc[c]['detected']}/{rc[c]['support']} {_pct(rc[c]['recall'], 1)}"
                                                for c in cats) + " |")
    lines += ["", "## Theo đợt trên V_B (điểm vận hành chính)", "",
              "| Mô hình | Recall P1 | Recall P2 | FPR P1 | FPR P2 |", "|---|---|---|---|---|"]
    for name in MODEL_ORDER:
        p = a["by_period"]["V_B"][name]
        lines.append(f"| {name} | {_pct(p['P1']['recall'])} ({p['P1']['tp']}/{p['P1']['attacks']}) | "
                     f"{_pct(p['P2']['recall'])} ({p['P2']['tp']}/{p['P2']['attacks']}) | "
                     f"{_pct(p['P1']['fpr'], 3)} ({p['P1']['fp']}/{p['P1']['benign']}) | "
                     f"{_pct(p['P2']['fpr'], 3)} ({p['P2']['fp']}/{p['P2']['benign']}) |")
    lines += ["", "## Độ bền với nhiễu TTL trên V_B (điểm vận hành giữ nguyên)", "",
              "| Nhiễu | Mô hình | Recall (TP/attack) | dRecall (điểm %) | FPR (FP/benign) | AP | Alert |",
              "|---|---|---|---:|---|---:|---:|"]
    for r in robustness_rows(report):
        ap = "n/a" if r["ap"] is None else f"{r['ap']:.4f}"
        lines.append(f"| {r['perturbation']} | {r['model']} | {_pct(r['recall'])} ({r['tp']}/{r['attacks']}) | "
                     f"{100 * r['d_recall']:+.2f} | {_pct(r['fpr'], 3)} ({r['fp']}/{r['benign']}) | {ap} | {r['alerts']} |")
    lines += ["", "## Luật đã fit trên train", ""]
    for name, info in a["rules"].items():
        tr = info["train_at_op"]["train_recall998"]
        lines.append(f"- {name}: tham số chính {_param(tr['param'])}; train recall {_pct(tr['recall'])} "
                     f"({tr['tp']} TP), FPR {_pct(tr['fpr'], 3)} ({tr['fp']} FP).")
    for name in ("R2-d1", "R2-d2", "R2-d3"):
        lines += ["", f"Cây {name} (train, trọng số lá = số dòng benign, attack):", "", "```",
                  a["rules"][name]["tree_text"].rstrip(), "```"]
    c = report["checks"]
    lines += ["", "## Kiểm tái lập", "",
              f"- Hash 8 artifact train/validation: {c['artifact_hash_check']}.",
              f"- Score DEC04 đã lưu: sha256 khớp; V_B tại t_R {c['dec04_V_B_counts']} (kỳ vọng {EXPECTED_V_B}).",
              f"- Bundle chấm lại V_B không nhiễu: chênh tuyệt đối lớn nhất {c['dec04_rescore_max_abs_diff_V_B']}.",
              f"- Bundle: {c['bundle_restore']}.",
              f"- Train: {a['train_counts']}.", ""]
    return "\n".join(lines)


def run(dataset_root: Path, output_dir: Path, n_boot: int = N_BOOT) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()

    def log(msg: str) -> None:
        print(f"[{time.time() - started:6.1f}s] {msg}", flush=True)

    data = load_inputs(dataset_root)
    log("loaded inputs")
    vai = data["validation_info"]
    dec04 = load_dec04_scores(vai["record_id"].tolist())
    vb = subset_mask(vai, "V_B")
    y = vai["label"].to_numpy(dtype=int)
    a = dec04 >= T_R
    counts = {"tp": int(np.sum(a & vb & (y == 1))), "fn": int(np.sum(~a & vb & (y == 1))),
              "fp": int(np.sum(a & vb & (y == 0)))}
    if counts != EXPECTED_V_B:
        raise ValueError(f"DEC04 V_B counts {counts} != {EXPECTED_V_B}")
    from ml.adapter import PredictionAdapter

    with tempfile.TemporaryDirectory() as tmp:
        restore = restore_crlf_copy(REPO_ROOT / DEC04_BUNDLE, Path(tmp) / "bundle")
        adapter = PredictionAdapter(Path(tmp) / "bundle", threshold_override=T_R)
        columns = list(adapter.event_feature_columns)

        def rescore(frame: pd.DataFrame) -> np.ndarray:
            return adapter.predict_proba_df(frame.loc[:, columns]).to_numpy(dtype=float)

        analysis = analyse(data, dec04, rescore, n_boot=n_boot, log=log)
    if analysis["dec04_rescore_max_abs_diff_V_B"] is None or analysis["dec04_rescore_max_abs_diff_V_B"] > 1e-9:
        raise ValueError(f"Bundle không tái lập score đã lưu: {analysis['dec04_rescore_max_abs_diff_V_B']}")
    import sklearn

    report = {"protocol": PROTOCOL, "protocol_sha256": sha256_file(REPO_ROOT / PROTOCOL), "commit": git_commit(),
              "settings": {"t_R": T_R, "recall_target": RECALL_TARGET, "n_boot": n_boot,
                           "cluster_schemes": list(CLUSTER_SCHEMES), "perturbations": list(PERTURBATIONS),
                           "logreg_features": list(LOGREG_FEATURES),
                           "logreg_feature_name_note": "Protocol ghi smean/dmean; dataset v2 giữ tên raw smeansz/dmeansz, cùng đại lượng."},
              "checks": {"artifact_hash_check": data["artifact_hash_check"], "dec04_scores_sha256": DEC04_SCORES_SHA256,
                         "dec04_V_B_counts": counts, "bundle_restore": restore,
                         "dec04_rescore_max_abs_diff_V_B": analysis["dec04_rescore_max_abs_diff_V_B"],
                         "test_split": "không mở"},
              "environment": {"sklearn": sklearn.__version__, "pandas": pd.__version__, "numpy": np.__version__},
              "runtime_seconds": None, "analysis": analysis}
    report["runtime_seconds"] = round(time.time() - started, 1)
    (output_dir / "simple-rule-baseline.json").write_text(
        json.dumps(jsonable(report), indent=1, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    rows = []
    for op in ("train_recall998", "VA_recall998", "train_maxF1"):
        rows += comparison_rows(report, op, "V_B")
    write_csv(output_dir / "comparison-V_B.csv", rows)
    write_csv(output_dir / "robustness-V_B.csv", robustness_rows(report))
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    log(f"verdict: {analysis['verdict']['text']}")
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--n-boot", type=int, default=N_BOOT)
    args = parser.parse_args(argv)
    run(args.dataset_root, args.output_dir, n_boot=args.n_boot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
