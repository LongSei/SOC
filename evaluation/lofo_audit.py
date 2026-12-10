"""Audit điểm mù leave-one-family-out và novelty IsolationForest (protocol data/protocols/lofo-novelty.v1.json).

Mỗi fold bỏ một họ tấn công (attack_cat) khỏi train, train lại HGB đúng siêu tham số baseline DEC04 của B
(clone từ bundle mẫu, random_state = 42), chọn t_R trên V_A theo luật DEC04 với attack đã biết, rồi đo recall
của họ bị bỏ trên V_B theo tầng vector (chỉ thuộc họ / trùng chéo họ). So "HGB OR IsolationForest" (novelty
thêm tối đa 0,10 điểm FPR trên Normal V_A) với HGB hạ ngưỡng khớp cùng ngân sách FPR. Chỉ đọc train/validation;
không mở test. Không sửa code trong ml/: dùng ml.preprocess.Preprocessor, ml.features.transform_for_model và hàm
chọn ngưỡng max_recall_threshold của ml/experiments/threshold_sweep_b2.py.

Các hàm period_of, validation_half, wilson theo đúng định nghĩa của evaluation/temporal_shift.py (#126); nhóm TTL
theo cấu hình no_ttl của data/protocols/ml-ablation-shortcut.v1.json. Khi #126 được merge có thể thay bằng import.

Chạy trên máy thuê:
    python -m evaluation.lofo_audit --dataset-root DS --template-bundle BUNDLE --output-dir OUT
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

PROTOCOL_PATH = Path("data/protocols/lofo-novelty.v1.json")
FAMILIES = ("Generic", "Exploits", "Fuzzers", "DoS", "Reconnaissance", "Analysis", "Backdoor", "Shellcode", "Worms")
TTL_COLUMNS = ("sttl", "dttl", "ct_state_ttl")
NEAR_DROP_COLUMNS = ("sport", "stcpb", "dtcpb")
FORBIDDEN_FEATURES = {"srcip", "dstip", "stime", "ltime", "label", "attack_cat"}
PERIOD_BOUNDARY = pd.Timestamp("2015-02-01", tz="UTC")
PERIODS = ("P1", "P2")
SEED = 42
T_R_TARGET_V_A = 0.998
T_R_CONFIRM_V_B = 0.995
FPR_BUDGET = 0.001
MIN_UNIQUE_VECTORS = 30
MIN_ELIGIBLE_FAMILIES = 3
N_BOOT = 2000
D_MIN = 0.05
FPR_TOTAL_MAX_INCREASE = 0.0015
FPR_P2_MAX_INCREASE = 0.0025
KNN_SAMPLE = 20000
FROZEN_T_R = 0.617296224162088  # chỉ để load bundle mẫu như #126; không dùng làm ngưỡng
KNN_K = 5
Z95 = 1.959963984540054
DETECTORS = ("hgb_t_R", "hgb_t_M", "hgb_or_if", "if_only", "hgb_or_knn")
TIERS = ("all", "a_unique", "b_cross", "near_train")


# ---------------------------------------------------------------------------------------------------------------
# Hàm chung (giống evaluation/temporal_shift.py của #126)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def period_of(stime: pd.Series) -> np.ndarray:
    """P1/P2 theo ngày UTC của stime (giây epoch); trống hoặc không đọc được là unknown."""
    seconds = pd.to_numeric(pd.Series(stime).astype("string").str.strip(), errors="coerce")
    moments = pd.to_datetime(seconds, unit="s", utc=True, errors="coerce")
    out = np.where(moments < PERIOD_BOUNDARY, "P1", "P2").astype(object)
    out[moments.isna().to_numpy()] = "unknown"
    return out.astype(str)


def validation_half(record_ids: Sequence[str]) -> np.ndarray:
    """V_A/V_B theo docs/decisions.yaml: sha256(record_id) mod 2, chẵn V_A."""
    halves = []
    for record_id in record_ids:
        value = int(hashlib.sha256(str(record_id).encode("utf-8")).hexdigest(), 16)
        halves.append("V_A" if value % 2 == 0 else "V_B")
    return np.asarray(halves, dtype=str)


def wilson(successes: int, total: int) -> Optional[List[float]]:
    if total <= 0:
        return None
    rate = successes / total
    denominator = 1 + Z95 * Z95 / total
    centre = (rate + Z95 * Z95 / (2 * total)) / denominator
    half = Z95 * math.sqrt(rate * (1 - rate) / total + Z95 * Z95 / (4 * total * total)) / denominator
    return [max(0.0, centre - half), min(1.0, centre + half)]


def rate(successes: int, total: int) -> Dict[str, Any]:
    return {"n": int(total), "k": int(successes), "rate": (successes / total) if total else None,
            "wilson_95": wilson(int(successes), int(total))}


def feature_columns_ok(columns: Sequence[str]) -> List[str]:
    columns = list(columns)
    leaked = sorted(set(columns) & FORBIDDEN_FEATURES)
    if leaked:
        raise ValueError("Feature list contains label/identity fields: " + ", ".join(leaked))
    return columns


def variant_features(base_features: Sequence[str]) -> Dict[str, List[str]]:
    base = feature_columns_ok(base_features)
    missing = [c for c in TTL_COLUMNS if c not in base]
    if missing:
        raise ValueError("Bundle mẫu thiếu cột TTL: " + ", ".join(missing))
    return {"full": list(base), "no_ttl": [c for c in base if c not in set(TTL_COLUMNS)]}


# ---------------------------------------------------------------------------------------------------------------
# Khóa vector và tầng


def _canonical(frame: pd.DataFrame) -> pd.DataFrame:
    out = {}
    for column in frame.columns:
        series = frame[column]
        if pd.api.types.is_numeric_dtype(series.dtype) and not pd.api.types.is_bool_dtype(series.dtype):
            out[column] = series.astype("float64")
        else:
            out[column] = series.astype("string").fillna("<NA>").astype(str)
    return pd.DataFrame(out, index=frame.index)


def vector_keys(frames: Sequence[pd.DataFrame], columns: Sequence[str]) -> List[np.ndarray]:
    """Băm các cột đã chọn của nhiều frame ghép chung (kiểu dữ liệu thống nhất); NaN bằng NaN."""
    columns = list(columns)
    joined = pd.concat([f.loc[:, columns] for f in frames], axis=0, ignore_index=True)
    hashed = pd.util.hash_pandas_object(_canonical(joined), index=False).to_numpy(dtype=np.uint64)
    out, start = [], 0
    for frame in frames:
        out.append(hashed[start:start + len(frame)])
        start += len(frame)
    return out


def compute_strata(train_info: pd.DataFrame, val_info: pd.DataFrame, keys_tr: np.ndarray, keys_va: np.ndarray,
                   near_tr: np.ndarray, near_va: np.ndarray) -> Dict[str, Any]:
    """Tầng của từng dòng attack validation (họ của dòng đó là họ bị giữ lại ở fold tương ứng).

    tier: 'a' nếu khóa không có ở attack họ khác (train hoặc validation), 'b' nếu có.
    near: khóa gần trùng (bỏ sport, stcpb, dtcpb) có ở attack họ khác trong train.
    literal: khóa trùng một dòng train bất kỳ (kỳ vọng 0 vì dataset v2 chia nhóm theo 43 feature).
    """
    tr_att = train_info["label"].to_numpy(dtype=int) == 1
    va_att = val_info["label"].to_numpy(dtype=int) == 1
    attacks = pd.DataFrame({
        "key": np.concatenate([keys_tr[tr_att], keys_va[va_att]]),
        "cat": np.concatenate([train_info["attack_cat"].to_numpy(dtype=str)[tr_att],
                               val_info["attack_cat"].to_numpy(dtype=str)[va_att]]),
    })
    families_per_key = attacks.groupby("key")["cat"].nunique()
    n_fam = pd.Series(keys_va).map(families_per_key).fillna(0).to_numpy(dtype=int)
    tier = np.full(len(val_info), "", dtype=object)
    tier[va_att] = np.where(n_fam[va_att] >= 2, "b", "a")

    near_train = pd.DataFrame({"key": near_tr[tr_att],
                               "cat": train_info["attack_cat"].to_numpy(dtype=str)[tr_att]})
    near_sets = near_train.groupby("key")["cat"].agg(lambda s: frozenset(s))
    near_lookup = near_sets.to_dict()
    cats_va = val_info["attack_cat"].to_numpy(dtype=str)
    near = np.zeros(len(val_info), dtype=bool)
    for i in np.flatnonzero(va_att):
        fams = near_lookup.get(near_va[i])
        near[i] = bool(fams) and bool(fams - {cats_va[i]})

    train_keys = set(keys_tr.tolist())
    literal = np.zeros(len(val_info), dtype=bool)
    literal[va_att] = [k in train_keys for k in keys_va[va_att]]
    return {"tier": tier.astype(str), "near": near, "literal_train_match": literal}


def eligibility(val_info: pd.DataFrame, strata: Dict[str, Any], keys_va: np.ndarray, families: Sequence[str],
                min_unique: int = MIN_UNIQUE_VECTORS) -> Dict[str, Dict[str, Any]]:
    """Đếm tầng trên V_B theo họ; đủ điều kiện gộp nếu tầng (a) có >= min_unique vector duy nhất. Không dùng score."""
    vb = (val_info["half"] == "V_B").to_numpy()
    cats = val_info["attack_cat"].to_numpy(dtype=str)
    out = {}
    for family in families:
        fam = vb & (cats == family) & (val_info["label"].to_numpy(dtype=int) == 1)
        a = fam & (strata["tier"] == "a")
        b = fam & (strata["tier"] == "b")
        out[family] = {
            "V_B_rows": int(fam.sum()), "V_B_unique_vectors": int(len(np.unique(keys_va[fam]))),
            "tier_a_rows": int(a.sum()), "tier_a_unique_vectors": int(len(np.unique(keys_va[a]))),
            "tier_b_rows": int(b.sum()), "tier_b_unique_vectors": int(len(np.unique(keys_va[b]))),
            "near_train_rows": int((fam & strata["near"]).sum()),
            "literal_train_match_rows": int((fam & strata["literal_train_match"]).sum()),
            "eligible": bool(len(np.unique(keys_va[a])) >= min_unique),
        }
    return out


# ---------------------------------------------------------------------------------------------------------------
# Ngưỡng


def t_r_known(scores: np.ndarray, labels: np.ndarray, target: float = T_R_TARGET_V_A) -> float:
    """Luật DEC04 của B: ngưỡng lớn nhất giữ recall >= target (gọi lại hàm của B, không chép)."""
    from ml.experiments.threshold_sweep_b2 import max_recall_threshold

    return float(max_recall_threshold(np.asarray(scores, dtype=float), np.asarray(labels, dtype=int), target))


def cap_threshold(benign_scores: np.ndarray, cap: int) -> float:
    """Ngưỡng nhỏ nhất giữ số benign có score >= ngưỡng <= cap (cùng luật biên nextafter như min_fpr_threshold)."""
    ordered = np.sort(np.asarray(benign_scores, dtype=float))[::-1]
    if cap >= len(ordered):
        return -math.inf
    return float(np.nextafter(ordered[int(cap)], math.inf))


def budget_count(n_benign: int, budget: float = FPR_BUDGET) -> int:
    return int(math.floor(budget * n_benign))


# ---------------------------------------------------------------------------------------------------------------
# Model và novelty


def fit_preprocessor(X: pd.DataFrame, features: List[str], forbidden: Sequence[str]):
    from ml.preprocess import Preprocessor

    forbidden = list(forbidden)
    if not FORBIDDEN_FEATURES.issubset(forbidden):
        raise ValueError("Preprocessor phải loại srcip, dstip, stime, ltime, label, attack_cat")
    feature_columns_ok(features)
    preprocessor = Preprocessor(forbidden_columns=forbidden)
    preprocessor.fit(X.loc[:, features])
    if set(preprocessor.feature_columns) != set(features):
        raise ValueError("Preprocessor không giữ đúng feature list của biến thể")
    return preprocessor


def to_matrix(preprocessor, X: pd.DataFrame, features: List[str]) -> pd.DataFrame:
    from ml.features import transform_for_model

    return transform_for_model(preprocessor, X.loc[:, features], features)


def fit_hgb(template_model, matrix: pd.DataFrame, labels: np.ndarray, seed: int = SEED):
    from sklearn.base import clone

    model = clone(template_model)
    model.set_params(random_state=int(seed))
    model.fit(matrix, np.asarray(labels, dtype=int))
    return model


def proba(model, matrix: pd.DataFrame) -> np.ndarray:
    classes = list(model.classes_)
    return np.asarray(model.predict_proba(matrix)[:, classes.index(1)], dtype=float)


def numeric_codes(matrix: pd.DataFrame) -> np.ndarray:
    """Cột categorical đổi sang mã nguyên theo vocabulary đã fit; cột số giữ nguyên."""
    out = np.empty((len(matrix), matrix.shape[1]), dtype=np.float64)
    for j, column in enumerate(matrix.columns):
        series = matrix[column]
        if isinstance(series.dtype, pd.CategoricalDtype):
            out[:, j] = series.cat.codes.to_numpy(dtype=np.float64)
        else:
            out[:, j] = pd.to_numeric(series, errors="raise").to_numpy(dtype=np.float64)
    if not np.isfinite(out).all():
        raise ValueError("Ma trận novelty còn giá trị không hữu hạn")
    return out


def knn_representation(matrix: pd.DataFrame, stats: Optional[Dict[str, Any]] = None):
    """Cột số: sign(x)*log1p(|x|) rồi chuẩn hóa theo stats; cột categorical: one-hot theo vocabulary."""
    numeric_cols = [c for c in matrix.columns if not isinstance(matrix[c].dtype, pd.CategoricalDtype)]
    cat_cols = [c for c in matrix.columns if isinstance(matrix[c].dtype, pd.CategoricalDtype)]
    num = matrix.loc[:, numeric_cols].apply(pd.to_numeric).to_numpy(dtype=np.float64)
    num = np.sign(num) * np.log1p(np.abs(num))
    if stats is None:
        mean = num.mean(axis=0)
        std = num.std(axis=0)
        std[std == 0] = 1.0
        stats = {"mean": mean, "std": std}
    num = (num - stats["mean"]) / stats["std"]
    parts = [num]
    for column in cat_cols:
        codes = matrix[column].cat.codes.to_numpy()
        width = len(matrix[column].cat.categories)
        onehot = np.zeros((len(matrix), width), dtype=np.float64)
        valid = codes >= 0
        onehot[np.flatnonzero(valid), codes[valid]] = 1.0
        parts.append(onehot)
    return np.hstack(parts), stats


def novelty_scores(train_X: pd.DataFrame, train_info: pd.DataFrame, val_X: pd.DataFrame, features: List[str],
                   forbidden: Sequence[str], with_knn: bool = True, knn_sample: int = KNN_SAMPLE,
                   n_jobs: int = -1) -> Dict[str, Any]:
    """IsolationForest (và kNN offline) fit trên Normal của train; preprocessor fit chỉ trên Normal train."""
    from sklearn.ensemble import IsolationForest

    started = time.time()
    normal = (train_info["label"].to_numpy(dtype=int) == 0)
    prep = fit_preprocessor(train_X.loc[normal], features, forbidden)
    normal_matrix = to_matrix(prep, train_X.loc[normal], features)
    val_matrix = to_matrix(prep, val_X, features)
    forest = IsolationForest(n_estimators=100, max_samples="auto", contamination="auto", max_features=1.0,
                             bootstrap=False, random_state=SEED, n_jobs=n_jobs)
    forest.fit(numeric_codes(normal_matrix))
    out: Dict[str, Any] = {"if": -forest.score_samples(numeric_codes(val_matrix)),
                           "info": {"normal_train_rows": int(normal.sum()), "if_max_samples": int(forest.max_samples_),
                                    "if_seconds": round(time.time() - started, 1)}}
    if with_knn:
        from sklearn.neighbors import NearestNeighbors

        t0 = time.time()
        rng = np.random.default_rng(SEED)
        take = rng.choice(len(normal_matrix), size=min(knn_sample, len(normal_matrix)), replace=False)
        take.sort()
        sample = normal_matrix.iloc[take]
        ref, stats = knn_representation(sample)
        query, _ = knn_representation(val_matrix, stats)
        k = min(KNN_K, len(ref))
        nn = NearestNeighbors(n_neighbors=k, algorithm="brute", n_jobs=n_jobs).fit(ref)
        dists = np.empty(len(query))
        for start in range(0, len(query), 20000):
            d, _ = nn.kneighbors(query[start:start + 20000])
            dists[start:start + 20000] = d.mean(axis=1)
        out["knn"] = dists
        out["info"].update({"knn_sample_rows": int(len(ref)), "knn_k": int(k), "knn_dims": int(ref.shape[1]),
                            "knn_seconds": round(time.time() - t0, 1)})
    return out


# ---------------------------------------------------------------------------------------------------------------
# Một fold


def fold_thresholds(scores: np.ndarray, labels: np.ndarray, cats: np.ndarray, half: np.ndarray,
                    held_out: Optional[str], novelty: Dict[str, np.ndarray],
                    budget: float = FPR_BUDGET) -> Dict[str, Any]:
    va = half == "V_A"
    known = (labels == 0) | (cats != held_out) if held_out is not None else np.ones(len(labels), dtype=bool)
    select = va & known
    t_R = t_r_known(scores[select], labels[select])
    benign_va = va & (labels == 0)
    n_benign = int(benign_va.sum())
    b_a = budget_count(n_benign, budget)
    fp0 = int(np.sum(scores[benign_va] >= t_R))
    t_M = min(cap_threshold(scores[benign_va], fp0 + b_a), t_R)
    remaining = benign_va & (scores < t_R)
    u = {name: cap_threshold(values[remaining], b_a) for name, values in novelty.items()}
    return {"t_R": t_R, "t_M": t_M, "u": u, "budget_fp_V_A": b_a, "fp_V_A_at_t_R": fp0,
            "benign_V_A": n_benign, "selection_rows_V_A": int(select.sum()),
            "selection_attacks_V_A": int(labels[select].sum()),
            "t_R_in_range": bool(0.5 <= t_R <= 0.9999), "t_M_in_range": bool(0.5 <= t_M <= 0.9999)}


def detector_flags(scores: np.ndarray, novelty: Dict[str, np.ndarray], th: Dict[str, Any]) -> Dict[str, np.ndarray]:
    flags = {"hgb_t_R": scores >= th["t_R"], "hgb_t_M": scores >= th["t_M"]}
    if "if" in novelty:
        nov = novelty["if"] >= th["u"]["if"]
        flags["hgb_or_if"] = flags["hgb_t_R"] | nov
        flags["if_only"] = nov
    if "knn" in novelty:
        flags["hgb_or_knn"] = flags["hgb_t_R"] | (novelty["knn"] >= th["u"]["knn"])
    return flags


def evaluate_fold(flags: Dict[str, np.ndarray], labels: np.ndarray, cats: np.ndarray, half: np.ndarray,
                  period: np.ndarray, strata: Dict[str, Any], held_out: Optional[str],
                  families: Sequence[str]) -> Dict[str, Any]:
    va, vb = half == "V_A", half == "V_B"
    benign = labels == 0
    out: Dict[str, Any] = {}
    for name, flag in flags.items():
        entry: Dict[str, Any] = {
            "V_A_fp": int(np.sum(flag & va & benign)),
            "V_A_fpr": rate(int(np.sum(flag & va & benign)), int(np.sum(va & benign))),
            "V_B_fpr": rate(int(np.sum(flag & vb & benign)), int(np.sum(vb & benign))),
        }
        for p in PERIODS:
            m = vb & benign & (period == p)
            entry[f"V_B_{p}_fpr"] = rate(int(np.sum(flag & m)), int(m.sum()))
        if held_out is not None:
            known = vb & (labels == 1) & (cats != held_out)
            entry["V_B_known_recall"] = rate(int(np.sum(flag & known)), int(known.sum()))
            fam = vb & (labels == 1) & (cats == held_out)
            entry["held_out"] = tier_recall(flag, fam, strata)
        else:
            entry["V_B_recall"] = rate(int(np.sum(flag & vb & (labels == 1))), int(np.sum(vb & (labels == 1))))
            entry["by_family"] = {f: tier_recall(flag, vb & (labels == 1) & (cats == f), strata) for f in families}
        out[name] = entry
    return out


def tier_recall(flag: np.ndarray, fam: np.ndarray, strata: Dict[str, Any]) -> Dict[str, Any]:
    masks = {"all": fam, "a_unique": fam & (strata["tier"] == "a"), "b_cross": fam & (strata["tier"] == "b"),
             "near_train": fam & strata["near"]}
    return {t: rate(int(np.sum(flag & m)), int(m.sum())) for t, m in masks.items()}


# ---------------------------------------------------------------------------------------------------------------
# Gộp và luật


def cluster_table(keys: np.ndarray, flags: Dict[str, np.ndarray]) -> Dict[str, np.ndarray]:
    """Gộp các dòng theo cụm khóa vector: số dòng và số dòng bị flag của từng detector trong mỗi cụm."""
    codes, _ = pd.factorize(pd.Series(keys))
    n_clusters = int(codes.max()) + 1 if len(codes) else 0
    out = {"rows": np.bincount(codes, minlength=n_clusters).astype(np.int64)}
    for name, flag in flags.items():
        out[name] = np.bincount(codes, weights=flag.astype(np.float64), minlength=n_clusters)
    return out


def macro_and_bootstrap(tables: Dict[str, Dict[str, np.ndarray]], detectors: Sequence[str],
                        primary: Sequence[str] = ("hgb_or_if", "hgb_t_M"), n_boot: int = N_BOOT,
                        seed: int = SEED) -> Dict[str, Any]:
    """Macro recall theo dòng (trung bình không trọng số qua họ) và bootstrap cụm ghép cặp trong từng họ."""
    families = list(tables)
    if not families:
        return {"families": [], "macro": {}, "difference": None}
    point = {d: float(np.mean([tables[f][d].sum() / tables[f]["rows"].sum() for f in families])) for d in detectors}
    rng = np.random.default_rng(seed)
    boot = {d: np.zeros((n_boot, len(families))) for d in detectors}
    for j, family in enumerate(families):
        table = tables[family]
        nc = len(table["rows"])
        done = 0
        while done < n_boot:
            step = min(200, n_boot - done)
            idx = rng.integers(0, nc, size=(step, nc))
            rows = table["rows"][idx].sum(axis=1)
            for d in detectors:
                boot[d][done:done + step, j] = table[d][idx].sum(axis=1) / rows
            done += step
    macro_boot = {d: boot[d].mean(axis=1) for d in detectors}
    a, b = primary
    diff_boot = macro_boot[a] - macro_boot[b]
    return {
        "families": families,
        "per_family": {f: {d: float(tables[f][d].sum() / tables[f]["rows"].sum()) for d in detectors}
                       for f in families},
        "macro": {d: {"point": point[d], "ci_95": [float(np.percentile(macro_boot[d], 2.5)),
                                                    float(np.percentile(macro_boot[d], 97.5))]}
                  for d in detectors},
        "difference": {"name": f"{a} - {b}", "point": point[a] - point[b],
                       "ci_95": [float(np.percentile(diff_boot, 2.5)), float(np.percentile(diff_boot, 97.5))],
                       "n_boot": int(n_boot)},
    }


def mean_increase(folds: Dict[str, Any], detector: str, key: str, base: str = "hgb_t_R") -> Dict[str, Any]:
    values = []
    for fold in folds.values():
        a = fold["metrics"][detector][key]["rate"]
        b = fold["metrics"][base][key]["rate"]
        if a is not None and b is not None:
            values.append(a - b)
    if not values:
        return {"mean": None, "min": None, "max": None, "n_folds": 0}
    return {"mean": float(np.mean(values)), "min": float(min(values)), "max": float(max(values)),
            "n_folds": len(values)}


def decide(aggregate: Dict[str, Any], fpr_total: Dict[str, Any], fpr_p2: Dict[str, Any]) -> Dict[str, Any]:
    if len(aggregate.get("families", [])) < MIN_ELIGIBLE_FAMILIES:
        return {"verdict": "not_evaluable",
                "reasons": [f"Chỉ {len(aggregate.get('families', []))} họ đủ điều kiện (< {MIN_ELIGIBLE_FAMILIES})"]}
    diff = aggregate["difference"]
    checks = {
        "macro_gain_ge_0.05": bool(diff["point"] >= D_MIN),
        "macro_gain_ci_low_gt_0": bool(diff["ci_95"][0] > 0),
        "fpr_V_B_increase_le_0.0015": bool(fpr_total["mean"] is not None and fpr_total["mean"] <= FPR_TOTAL_MAX_INCREASE),
        "fpr_V_B_P2_increase_le_0.0025": bool(fpr_p2["mean"] is not None and fpr_p2["mean"] <= FPR_P2_MAX_INCREASE),
    }
    failed = [k for k, ok in checks.items() if not ok]
    return {"verdict": "recommend_novelty" if not failed else "negative", "checks": checks, "failed": failed}


# ---------------------------------------------------------------------------------------------------------------
# Lõi chạy (test được với dữ liệu giả)


def run_core(data: Dict[str, Any], template_model, base_features: Sequence[str], forbidden: Sequence[str],
             families: Sequence[str] = FAMILIES, variants: Sequence[str] = ("full", "no_ttl"),
             with_knn: bool = True, knn_sample: int = KNN_SAMPLE, min_unique: int = MIN_UNIQUE_VECTORS,
             n_boot: int = N_BOOT, n_jobs: int = -1, log=print) -> Dict[str, Any]:
    tr_X, tr_i = data["train_X"], data["train_info"]
    va_X, va_i = data["validation_X"], data["validation_info"]
    found = sorted(set(tr_i.loc[tr_i["label"] == 1, "attack_cat"]) | set(va_i.loc[va_i["label"] == 1, "attack_cat"]))
    if sorted(families) != found:
        raise ValueError(f"Họ trong dữ liệu {found} khác danh sách khai báo {sorted(families)}")
    feats = variant_features(base_features)
    base = feats["full"]
    keys_tr, keys_va = vector_keys([tr_X, va_X], base)
    near_cols = [c for c in base if c not in set(NEAR_DROP_COLUMNS)]
    near_tr, near_va = vector_keys([tr_X, va_X], near_cols)
    strata = compute_strata(tr_i, va_i, keys_tr, keys_va, near_tr, near_va)
    if int(strata["literal_train_match"].sum()) != 0:
        raise ValueError("Có dòng validation trùng vector với train: trái giả định chia nhóm của dataset v2")
    elig = eligibility(va_i, strata, keys_va, families, min_unique)
    log("strata " + json.dumps({f: (e["tier_a_rows"], e["tier_a_unique_vectors"], e["tier_b_rows"], e["eligible"])
                                 for f, e in elig.items()}))

    labels = va_i["label"].to_numpy(dtype=int)
    cats = va_i["attack_cat"].to_numpy(dtype=str)
    half = va_i["half"].to_numpy(dtype=str)
    period = va_i["period"].to_numpy(dtype=str)
    tr_labels = tr_i["label"].to_numpy(dtype=int)
    tr_cats = tr_i["attack_cat"].to_numpy(dtype=str)

    report: Dict[str, Any] = {"strata": elig, "variants": {}}
    raw_scores: Dict[str, np.ndarray] = {}
    for variant in variants:
        features = feats[variant]
        log(f"[{variant}] novelty start")
        nov = novelty_scores(tr_X, tr_i, va_X, features, forbidden, with_knn=with_knn, knn_sample=knn_sample,
                             n_jobs=n_jobs)
        novelty = {k: nov[k] for k in ("if", "knn") if k in nov}
        for k, v in novelty.items():
            raw_scores[f"{variant}__novelty_{k}"] = v
        detectors = [d for d in DETECTORS if d != "hgb_or_knn" or "knn" in novelty]
        vreport: Dict[str, Any] = {"features": features, "n_features": len(features), "novelty_info": nov["info"],
                                   "folds": {}, "reference": None}
        tables: Dict[str, Dict[str, np.ndarray]] = {}
        for held_out in [None] + list(families):
            t0 = time.time()
            keep = np.ones(len(tr_i), dtype=bool) if held_out is None else ~((tr_labels == 1) & (tr_cats == held_out))
            prep = fit_preprocessor(tr_X.loc[keep], features, forbidden)
            model = fit_hgb(template_model, to_matrix(prep, tr_X.loc[keep], features), tr_labels[keep])
            scores = proba(model, to_matrix(prep, va_X, features))
            raw_scores[f"{variant}__hgb__{held_out or 'reference'}"] = scores
            th = fold_thresholds(scores, labels, cats, half, held_out, novelty)
            flags = detector_flags(scores, novelty, th)
            entry = {
                "held_out": held_out, "train_rows": int(keep.sum()), "train_attacks": int(tr_labels[keep].sum()),
                "n_iter": int(getattr(model, "n_iter_", -1)), "seconds": round(time.time() - t0, 1),
                "thresholds": th, "metrics": evaluate_fold(flags, labels, cats, half, period, strata, held_out,
                                                           families),
            }
            if held_out is None:
                vreport["reference"] = entry
            else:
                vb_known = entry["metrics"]["hgb_t_R"]["V_B_known_recall"]["rate"]
                entry["t_R_confirmed_on_V_B_known"] = bool(vb_known is not None and vb_known >= T_R_CONFIRM_V_B)
                vreport["folds"][held_out] = entry
                if elig[held_out]["eligible"]:
                    a = (half == "V_B") & (labels == 1) & (cats == held_out) & (strata["tier"] == "a")
                    tables[held_out] = cluster_table(keys_va[a], {d: flags[d][a] for d in detectors})
            log(f"[{variant}] fold {held_out or 'reference'} t_R={th['t_R']:.6f} n_iter={entry['n_iter']} "
                f"{entry['seconds']}s")
        aggregate = macro_and_bootstrap(tables, detectors, n_boot=n_boot)
        fpr_total = mean_increase(vreport["folds"], "hgb_or_if", "V_B_fpr")
        fpr_p2 = mean_increase(vreport["folds"], "hgb_or_if", "V_B_P2_fpr")
        vreport["aggregate"] = aggregate
        vreport["fpr_increase_vs_hgb_t_R"] = {
            d: {"V_B": mean_increase(vreport["folds"], d, "V_B_fpr"),
                "V_B_P1": mean_increase(vreport["folds"], d, "V_B_P1_fpr"),
                "V_B_P2": mean_increase(vreport["folds"], d, "V_B_P2_fpr")}
            for d in detectors if d != "hgb_t_R"}
        vreport["decision"] = decide(aggregate, fpr_total, fpr_p2)
        report["variants"][variant] = vreport
    report["_raw_scores"] = raw_scores
    return report


# ---------------------------------------------------------------------------------------------------------------
# Đọc dữ liệu thật


def load_inputs(dataset_root: Path) -> Dict[str, pd.DataFrame]:
    """Đọc train/validation (features, ids, ground truth, stime); kiểm hash theo split_manifest. Không mở test."""
    from data.load_dataset import load_split

    manifest = json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))
    out = {}
    for split in ("train", "validation"):
        X, y, ids = load_split(dataset_root, split, with_labels=True)
        for name in (f"{split}_metadata.csv", f"{split}_ground_truth.csv"):
            if sha256_file(dataset_root / name) != manifest["artifacts"][name]["sha256"]:
                raise ValueError(f"Checksum mismatch: {name}")
        meta = pd.read_csv(dataset_root / f"{split}_metadata.csv", usecols=["record_id", "stime"],
                           dtype="string", keep_default_na=False)
        truth = pd.read_csv(dataset_root / f"{split}_ground_truth.csv", usecols=["record_id", "attack_cat"],
                            dtype="string", keep_default_na=False)
        record_ids = ids["record_id"].astype("string")
        if not meta["record_id"].equals(record_ids) or not truth["record_id"].equals(record_ids):
            raise ValueError(f"{split}: record_id không thẳng hàng giữa ids/metadata/ground_truth")
        info = pd.DataFrame({
            "record_id": record_ids.astype(str).to_numpy(),
            "label": np.asarray(y, dtype=int),
            "attack_cat": truth["attack_cat"].str.strip().to_numpy(),
            "period": period_of(meta["stime"]),
        })
        if split == "validation":
            info["half"] = validation_half(info["record_id"])
        out[f"{split}_X"] = X
        out[f"{split}_info"] = info
    return out


def counts(data: Dict[str, Any], families: Sequence[str]) -> List[Dict[str, Any]]:
    rows = []
    for split in ("train", "validation"):
        info = data[f"{split}_info"]
        keys = ["half"] if "half" in info.columns else []
        groups = info.groupby(keys) if keys else [((split,), info)]
        for key, group in groups:
            key = key if isinstance(key, tuple) else (key,)
            row = {"split": split, "subset": key[0] if keys else "all", "rows": int(len(group)),
                   "normal": int((group["label"] == 0).sum()),
                   "unknown_period": int((group["period"] == "unknown").sum())}
            for p in PERIODS:
                row[f"normal_{p}"] = int(((group["label"] == 0) & (group["period"] == p)).sum())
            for f in families:
                row[f] = int(((group["label"] == 1) & (group["attack_cat"] == f)).sum())
            rows.append(row)
    return rows


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def run(dataset_root: Path, template_bundle: Path, output_dir: Path, commit: str = "unknown",
        with_knn: bool = True) -> Dict[str, Any]:
    from ml.adapter import PredictionAdapter

    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    template = PredictionAdapter(template_bundle, threshold_override=FROZEN_T_R)
    base = feature_columns_ok(template.event_feature_columns)
    if list(template.model_feature_columns) != base:
        raise ValueError("Bundle mẫu phải có model features trùng event features (43F)")
    forbidden = list(template.preprocessor.forbidden_columns)
    data = load_inputs(dataset_root)
    core = run_core(data, template.model, base, forbidden, with_knn=with_knn)
    raw = core.pop("_raw_scores")
    np.savez_compressed(output_dir / "scores-validation.npz",
                        record_id=data["validation_info"]["record_id"].to_numpy(dtype=str), **raw)
    import sklearn

    report = {
        "protocol": str(PROTOCOL_PATH),
        "protocol_sha256": sha256_file(PROTOCOL_PATH) if PROTOCOL_PATH.is_file() else None,
        "code_commit": commit,
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset_manifest_sha256": sha256_file(dataset_root / "split_manifest.json"),
        "test_split_accessed": False,
        "template_bundle": {"model_version": template.model_version,
                            "preprocessing_version": template.preprocessing_version,
                            "preprocessor_forbidden_columns": forbidden,
                            "params": {k: (v if isinstance(v, (int, float, str, bool, type(None))) else str(v))
                                       for k, v in template.model.get_params().items()}},
        "settings": {"seed": SEED, "t_R_target_V_A": T_R_TARGET_V_A, "fpr_budget": FPR_BUDGET,
                     "min_unique_vectors": MIN_UNIQUE_VECTORS, "n_boot": N_BOOT, "d_min": D_MIN,
                     "fpr_total_max_increase": FPR_TOTAL_MAX_INCREASE, "fpr_p2_max_increase": FPR_P2_MAX_INCREASE,
                     "ttl_columns": list(TTL_COLUMNS), "near_drop_columns": list(NEAR_DROP_COLUMNS),
                     "knn": {"sample": KNN_SAMPLE, "k": KNN_K} if with_knn else None},
        "counts": counts(data, FAMILIES),
        **core,
        "environment": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
                        "scikit_learn": sklearn.__version__, "seconds": round(time.time() - started, 1)},
    }
    (output_dir / "lofo.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    return report


# ---------------------------------------------------------------------------------------------------------------
# Tóm tắt


def _pct(value: Optional[float], digits: int = 1) -> str:
    return "n/a" if value is None else f"{100 * value:.{digits}f}%"


def _ci(ci: Optional[Sequence[float]], digits: int = 1) -> str:
    return "n/a" if not ci else f"[{100 * ci[0]:.{digits}f}; {100 * ci[1]:.{digits}f}]"


def _cell(r: Dict[str, Any]) -> str:
    if not r["n"]:
        return "0/0"
    return f"{r['k']}/{r['n']} ({_pct(r['rate'])})"


def summary_markdown(report: Dict[str, Any]) -> str:
    lines = ["# LOFO và novelty IsolationForest: tóm tắt sinh tự động", "",
             f"Protocol `{report['protocol']}` (sha256 `{str(report['protocol_sha256'])[:12]}`), commit "
             f"`{str(report['code_commit'])[:12]}`. Test split không mở. Số theo dòng trên V_B; ngoặc vuông là Wilson 95% "
             "hoặc CI bootstrap cụm 95%.", "", "## Tầng trên V_B theo họ", "",
             "| Họ | Dòng V_B | Tầng (a) dòng / vector | Tầng (b) dòng / vector | Gần trùng train | Đủ điều kiện macro |",
             "|---|---:|---:|---:|---:|---|"]
    for f, e in report["strata"].items():
        lines.append(f"| {f} | {e['V_B_rows']} | {e['tier_a_rows']} / {e['tier_a_unique_vectors']} | "
                     f"{e['tier_b_rows']} / {e['tier_b_unique_vectors']} | {e['near_train_rows']} | "
                     f"{'có' if e['eligible'] else 'không'} |")
    for variant, v in report["variants"].items():
        lines += ["", f"## Biến thể `{variant}` ({v['n_features']} feature)", "",
                  "| Họ bị bỏ | t_R | Recall tham chiếu (không bỏ họ) | HGB@t_R gộp | HGB@t_R (a) | HGB@t_R (b) | "
                  "HGB@t_M (a) | HGB OR IF (a) | IF riêng (a) | HGB OR kNN (a) |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        ref = v["reference"]["metrics"]["hgb_t_R"]["by_family"]
        for f, fold in v["folds"].items():
            m = fold["metrics"]
            knn = _cell(m["hgb_or_knn"]["held_out"]["a_unique"]) if "hgb_or_knn" in m else "n/a"
            lines.append(
                f"| {f} | {fold['thresholds']['t_R']:.4f} | {_cell(ref[f]['all'])} | {_cell(m['hgb_t_R']['held_out']['all'])} | "
                f"{_cell(m['hgb_t_R']['held_out']['a_unique'])} | {_cell(m['hgb_t_R']['held_out']['b_cross'])} | "
                f"{_cell(m['hgb_t_M']['held_out']['a_unique'])} | {_cell(m['hgb_or_if']['held_out']['a_unique'])} | "
                f"{_cell(m['if_only']['held_out']['a_unique'])} | {knn} |")
        lines += ["", "| Họ bị bỏ | FPR V_B HGB@t_R | HGB@t_M | HGB OR IF | FPR P2 HGB@t_R | P2 HGB OR IF | Recall đã biết @t_R |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for f, fold in v["folds"].items():
            m = fold["metrics"]
            lines.append(f"| {f} | {_pct(m['hgb_t_R']['V_B_fpr']['rate'], 3)} | {_pct(m['hgb_t_M']['V_B_fpr']['rate'], 3)} | "
                         f"{_pct(m['hgb_or_if']['V_B_fpr']['rate'], 3)} | {_pct(m['hgb_t_R']['V_B_P2_fpr']['rate'], 3)} | "
                         f"{_pct(m['hgb_or_if']['V_B_P2_fpr']['rate'], 3)} | "
                         f"{_pct(m['hgb_t_R']['V_B_known_recall']['rate'], 2)} |")
        agg = v["aggregate"]
        lines += ["", f"Họ gộp macro: {', '.join(agg.get('families', [])) or 'không có'}.", ""]
        for d, val in agg.get("macro", {}).items():
            lines.append(f"- Macro recall tầng (a), {d}: {_pct(val['point'])} {_ci(val['ci_95'])}")
        if agg.get("difference"):
            diff = agg["difference"]
            lines.append(f"- D = {diff['name']}: {100 * diff['point']:+.1f} điểm {_ci(diff['ci_95'])}")
        inc = v["fpr_increase_vs_hgb_t_R"].get("hgb_or_if", {})
        if inc:
            lines.append(f"- Tăng FPR so với HGB@t_R (HGB OR IF), trung bình fold: V_B {100 * inc['V_B']['mean']:+.3f} điểm, "
                         f"P2 {100 * inc['V_B_P2']['mean']:+.3f} điểm")
        lines.append(f"- Quyết định theo luật: **{v['decision']['verdict']}** "
                     f"({', '.join(v['decision'].get('failed', [])) or 'mọi điều kiện đạt'})")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--template-bundle", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--commit", default=None)
    parser.add_argument("--no-knn", action="store_true")
    args = parser.parse_args(argv)
    report = run(args.dataset_root, args.template_bundle, args.output_dir, commit=args.commit or git_commit(),
                 with_knn=not args.no_knn)
    print(json.dumps({v: r["decision"] for v, r in report["variants"].items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
