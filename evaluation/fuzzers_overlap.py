"""K1: vùng chồng lấn Fuzzers-benign, chỉ dùng train + V_A (protocol data/protocols/fuzzers-overlap.v1.json).

(a) Va chạm chéo nhãn TRONG train: vector feature trùng hệt (exact43) hoặc gần trùng (khóa strict bỏ sport, stcpb,
    dtcpb; strict_noTTL bỏ thêm sttl, dttl, ct_state_ttl; như khóa nhóm của B trong v0.4.0-B-grouping.prereg.json)
    giữa benign và từng họ, theo đợt P1/P2 và tầng TTL; thêm khoảng cách Euclid tới láng giềng gần nhất (mô tả).
(b) FP của V_A tại t_R: tỷ lệ nằm trong vùng va chạm chéo nhãn với Fuzzers/attack của train.
(c) Tách mức giảm FPR V_A khi bỏ Fuzzers khỏi train (LOFO, #155) thành phần do chọn lại t_R và phần do dịch biên ở
    ngưỡng cố định (giữ t_R của model đầy đủ), hai thứ tự và trung bình (Shapley hai thành phần).
(d) Recall từng họ trên V_A.

Không đọc dòng V_B (dữ liệu validation bị cắt còn V_A ngay sau khi đọc). Không mở test. Không đổi model production.

Chạy trên máy thuê (score model đầy đủ có thể lấy lại từ output của evaluation.dec04_cluster_ci):
    python -m evaluation.fuzzers_overlap --dataset-root DS --template-bundle BUNDLE --output-dir OUT \
        [--full-scores OUT_K5/scores-validation.npz]
"""
from __future__ import annotations

import argparse
import json
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from evaluation import hgb_retrain_common as hc

PROTOCOL_PATH = Path("data/protocols/fuzzers-overlap.v1.json")
KEY_DROPS = {"exact43": (), "strict": ("sport", "stcpb", "dtcpb"),
             "strict_noTTL": ("sport", "stcpb", "dtcpb", "sttl", "dttl", "ct_state_ttl")}
FOCUS = "Fuzzers"
PRIMARY_SEED = 42
EPSILONS = (0.1, 0.25, 0.5, 1.0)
EPS_PRIMARY = 0.25
KNN_SAMPLE = 20000
CONTROL_SAMPLE = 5000
RULE_FPR_POINTS = 0.005
RULE_TRACEABLE_SHARE = 0.30
LOFO_REFERENCE = {"t_R_full_seed42": 0.683783, "t_R_without_Fuzzers_seed42": 0.658194}


# ---------------------------------------------------------------------------------------------------------------
# Khóa và va chạm


def key_sets(train_X: pd.DataFrame, va_X: pd.DataFrame, base_features: Sequence[str]) -> Dict[str, Dict[str, np.ndarray]]:
    out = {}
    for name, drop in KEY_DROPS.items():
        cols = [c for c in base_features if c not in set(drop)]
        k_tr, k_va = hc.vector_keys([train_X, va_X], cols)
        out[name] = {"train": k_tr, "V_A": k_va, "columns": len(cols)}
    return out


def _strata_counts(mask: np.ndarray, denom_mask: np.ndarray, info: pd.DataFrame) -> Dict[str, Any]:
    out = {}
    for col, values in (("period", hc.PERIODS + ("unknown",)), ("ttl_stratum", hc.TTL_STRATA)):
        arr = np.asarray(info[col], dtype=str)
        out[col] = {v: hc.rate(int(np.sum(mask & (arr == v))), int(np.sum(denom_mask & (arr == v)))) for v in values}
    return out


def within_train_collisions(keys: Dict[str, Dict[str, np.ndarray]], info: pd.DataFrame,
                            families: Sequence[str] = hc.FAMILIES) -> Dict[str, Any]:
    """Va chạm benign với từng họ trong train theo từng khóa; theo đợt và tầng TTL của dòng."""
    lab = np.asarray(info["label"], dtype=int)
    cats = np.asarray(info["attack_cat"], dtype=str)
    benign = lab == 0
    out: Dict[str, Any] = {}
    for name, kk in keys.items():
        k = kk["train"]
        kb = np.unique(k[benign])
        entry: Dict[str, Any] = {"columns": kk["columns"], "benign_rows": int(benign.sum()), "families": {}}
        groups = {f: (lab == 1) & (cats == f) for f in families}
        groups["any_attack"] = lab == 1
        for fam, fm in groups.items():
            kf = np.unique(k[fm])
            b_in = benign & np.isin(k, kf)
            f_in = fm & np.isin(k, kb)
            fam_entry = {
                "family_rows": int(fm.sum()),
                "benign_rows_sharing_key_with_family": hc.rate(int(b_in.sum()), int(benign.sum())),
                "family_rows_sharing_key_with_benign": hc.rate(int(f_in.sum()), int(fm.sum())),
                "shared_keys": int(len(np.intersect1d(kb, kf, assume_unique=True))),
            }
            if fam in (FOCUS, "any_attack"):
                fam_entry["benign_by_stratum"] = _strata_counts(b_in, benign, info)
                fam_entry["family_by_stratum"] = _strata_counts(f_in, fm, info)
            entry["families"][fam] = fam_entry
        out[name] = entry
    return out


def train_va_overlap(keys: Dict[str, Dict[str, np.ndarray]], tr_info: pd.DataFrame, va_info: pd.DataFrame
                     ) -> Dict[str, Any]:
    """Dòng V_A có khóa trùng train: benign V_A với Fuzzers/attack train, Fuzzers V_A với benign train."""
    tl = np.asarray(tr_info["label"], dtype=int)
    tc = np.asarray(tr_info["attack_cat"], dtype=str)
    vl = np.asarray(va_info["label"], dtype=int)
    vc = np.asarray(va_info["attack_cat"], dtype=str)
    out = {}
    for name, kk in keys.items():
        kt, kv = kk["train"], kk["V_A"]
        fz, att, ben = np.unique(kt[(tl == 1) & (tc == FOCUS)]), np.unique(kt[tl == 1]), np.unique(kt[tl == 0])
        out[name] = {
            "V_A_benign_in_train_Fuzzers_keys": hc.rate(int(np.sum((vl == 0) & np.isin(kv, fz))), int(np.sum(vl == 0))),
            "V_A_benign_in_train_attack_keys": hc.rate(int(np.sum((vl == 0) & np.isin(kv, att))), int(np.sum(vl == 0))),
            "V_A_Fuzzers_in_train_benign_keys": hc.rate(int(np.sum((vl == 1) & (vc == FOCUS) & np.isin(kv, ben))),
                                                        int(np.sum((vl == 1) & (vc == FOCUS)))),
        }
    return out


def fp_membership(keys: Dict[str, Dict[str, np.ndarray]], tr_info: pd.DataFrame, va_info: pd.DataFrame,
                  fp: np.ndarray) -> Dict[str, np.ndarray]:
    """Cờ cho từng dòng V_A: khóa có trong Fuzzers train, attack train, Fuzzers của train ∪ V_A (theo từng khóa)."""
    tl = np.asarray(tr_info["label"], dtype=int)
    tc = np.asarray(tr_info["attack_cat"], dtype=str)
    vl = np.asarray(va_info["label"], dtype=int)
    vc = np.asarray(va_info["attack_cat"], dtype=str)
    out = {}
    for name, kk in keys.items():
        kt, kv = kk["train"], kk["V_A"]
        fz_tr = np.unique(kt[(tl == 1) & (tc == FOCUS)])
        fz_all = np.union1d(fz_tr, kv[(vl == 1) & (vc == FOCUS)])
        out[f"{name}:train_Fuzzers"] = np.isin(kv, fz_tr)
        out[f"{name}:train_attack"] = np.isin(kv, np.unique(kt[tl == 1]))
        out[f"{name}:train_or_V_A_Fuzzers"] = np.isin(kv, fz_all)
    return out


def fp_table(flags: Dict[str, np.ndarray], fp: np.ndarray, benign: np.ndarray, info: pd.DataFrame) -> Dict[str, Any]:
    n_benign = int(benign.sum())
    n_fp = int(fp.sum())
    control = benign & ~fp
    out: Dict[str, Any] = {"V_A_benign": n_benign, "fp": n_fp, "fpr": n_fp / n_benign if n_benign else None,
                           "fp_by_stratum": _strata_counts(fp, benign, info), "membership": {}}
    for name, flag in flags.items():
        k = int(np.sum(fp & flag))
        out["membership"][name] = {
            "fp_share": hc.rate(k, n_fp), "fpr_points": k / n_benign if n_benign else None,
            "control_non_fp_benign_share": hc.rate(int(np.sum(control & flag)), int(control.sum())),
            "fp_by_stratum": _strata_counts(fp & flag, fp, info),
        }
    return out


# ---------------------------------------------------------------------------------------------------------------
# Khoảng cách (mô tả; biểu diễn như kNN offline của lofo_audit.py, #155)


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
    return np.hstack(parts).astype(np.float32), stats


def nearest_distance(reference: np.ndarray, query: np.ndarray, n_jobs: int = -1) -> np.ndarray:
    from sklearn.neighbors import NearestNeighbors

    if len(reference) == 0 or len(query) == 0:
        return np.full(len(query), np.nan)
    nn = NearestNeighbors(n_neighbors=1, algorithm="brute", n_jobs=n_jobs).fit(reference)
    out = np.empty(len(query))
    for start in range(0, len(query), 5000):
        d, _ = nn.kneighbors(query[start:start + 5000])
        out[start:start + 5000] = d[:, 0]
    return out


def distance_summary(d_n: np.ndarray, d_f: np.ndarray, d_o: Optional[np.ndarray] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"n": int(len(d_f))}
    if not len(d_f):
        return out
    out["closer_to_train_Fuzzers_than_train_benign"] = hc.rate(int(np.sum(d_f < d_n)), len(d_f))
    out["within_eps_of_train_Fuzzers"] = {str(e): hc.rate(int(np.sum(d_f <= e)), len(d_f)) for e in EPSILONS}
    out["quantiles_d_Fuzzers"] = {q: float(np.quantile(d_f, float(q))) for q in ("0.1", "0.5", "0.9")}
    out["quantiles_d_benign"] = {q: float(np.quantile(d_n, float(q))) for q in ("0.1", "0.5", "0.9")}
    if d_o is not None:
        out["closer_to_train_other_attack_than_train_benign"] = hc.rate(int(np.sum(d_o < d_n)), len(d_o))
    return out


def distance_analysis(train_X: pd.DataFrame, tr_info: pd.DataFrame, va_X: pd.DataFrame, va_info: pd.DataFrame,
                      fp: np.ndarray, features: List[str], forbidden: Sequence[str], n_jobs: int = -1,
                      knn_sample: int = KNN_SAMPLE, control_sample: int = CONTROL_SAMPLE) -> Dict[str, Any]:
    t0 = time.time()
    tl = np.asarray(tr_info["label"], dtype=int)
    tc = np.asarray(tr_info["attack_cat"], dtype=str)
    vl = np.asarray(va_info["label"], dtype=int)
    vc = np.asarray(va_info["attack_cat"], dtype=str)
    prep = hc.fit_preprocessor(train_X, features, forbidden)
    tr_m = hc.to_matrix(prep, train_X, features)
    va_m = hc.to_matrix(prep, va_X, features)
    rng = np.random.default_rng(hc.SEEDS[0])
    normal_idx = np.flatnonzero(tl == 0)
    take = np.sort(rng.choice(normal_idx, size=min(knn_sample, len(normal_idx)), replace=False))
    _, stats = knn_representation(tr_m.iloc[take])
    tr_r, _ = knn_representation(tr_m, stats)
    va_r, _ = knn_representation(va_m, stats)
    ref_n, ref_f = tr_r[tl == 0], tr_r[(tl == 1) & (tc == FOCUS)]
    ref_o = tr_r[(tl == 1) & (tc != FOCUS)]
    control_pool = np.flatnonzero((vl == 0) & ~fp)
    control = np.sort(rng.choice(control_pool, size=min(control_sample, len(control_pool)), replace=False))
    sets = {"V_A_fp_seed42": np.flatnonzero(fp), "V_A_benign_non_fp_sample": control,
            "V_A_Fuzzers": np.flatnonzero((vl == 1) & (vc == FOCUS))}
    out: Dict[str, Any] = {"representation_dims": int(tr_r.shape[1]), "eps_primary": EPS_PRIMARY}
    for name, idx in sets.items():
        q = va_r[idx]
        out[name] = distance_summary(nearest_distance(ref_n, q, n_jobs), nearest_distance(ref_f, q, n_jobs),
                                     nearest_distance(ref_o, q, n_jobs))
    # Trong train: dòng Fuzzers so với benign train (khoảng cách tới benign gần nhất).
    d_fn = nearest_distance(ref_n, ref_f, n_jobs)
    out["train_Fuzzers_to_train_benign"] = {
        "n": int(len(ref_f)),
        "within_eps": {str(e): hc.rate(int(np.sum(d_fn <= e)), len(ref_f)) for e in EPSILONS},
        "quantiles": {q: float(np.quantile(d_fn, float(q))) for q in ("0.1", "0.5", "0.9")} if len(d_fn) else None,
    }
    out["seconds"] = round(time.time() - t0, 1)
    return out


# ---------------------------------------------------------------------------------------------------------------
# Phân rã LOFO và recall họ


def fpr_at(scores: np.ndarray, benign: np.ndarray, t: float, extra: Optional[np.ndarray] = None) -> Optional[float]:
    m = benign if extra is None else benign & extra
    return float(np.mean(scores[m] >= t)) if m.any() else None


def decompose(full: np.ndarray, nof: np.ndarray, va_info: pd.DataFrame) -> Dict[str, Any]:
    """Bốn điểm: A=(full, t_full), A'=(full, t_full chọn không có Fuzzers), B=(noF, t_full), C=(noF, t_noF)."""
    lab = np.asarray(va_info["label"], dtype=int)
    cats = np.asarray(va_info["attack_cat"], dtype=str)
    benign = lab == 0
    known = (lab == 0) | (cats != FOCUS)
    t_full = hc.max_recall_threshold_w(full, lab)
    t_full_nf = hc.max_recall_threshold_w(full[known], lab[known])
    t_nof = hc.max_recall_threshold_w(nof[known], lab[known])
    t_nof_all = hc.max_recall_threshold_w(nof, lab)
    points = {"A_full_t_full": (full, t_full), "A2_full_t_full_selected_without_Fuzzers": (full, t_full_nf),
              "B_noF_t_full": (nof, t_full), "C_noF_t_noF": (nof, t_nof)}
    strata: Dict[str, Optional[np.ndarray]] = {"all": None}
    for p in hc.PERIODS:
        strata[p] = np.asarray(va_info["period"]) == p
    for s in hc.TTL_STRATA:
        strata[f"ttl:{s}"] = np.asarray(va_info["ttl_stratum"]) == s
    table = {name: {st: fpr_at(sc, benign, t, m) for st, m in strata.items()} for name, (sc, t) in points.items()}
    recall = {}
    for name, (sc, t) in points.items():
        recall[name] = {"known_families_excl_Fuzzers": hc.rate(int(np.sum((lab == 1) & (cats != FOCUS) & (sc >= t))),
                                                               int(np.sum((lab == 1) & (cats != FOCUS)))),
                        "Fuzzers": hc.rate(int(np.sum((lab == 1) & (cats == FOCUS) & (sc >= t))),
                                           int(np.sum((lab == 1) & (cats == FOCUS))))}
    parts = {}
    for st in strata:
        a, a2, b, c = (table[k][st] for k in points)
        if None in (a, a2, b, c):
            parts[st] = None
            continue
        p1 = {"boundary_shift_fixed_threshold": a - b, "threshold_reselection": b - c}
        p2 = {"threshold_reselection": a - a2, "boundary_shift_fixed_threshold": a2 - c}
        parts[st] = {"total_drop": a - c, "order_boundary_first": p1, "order_threshold_first": p2,
                     "shapley": {k: (p1[k] + p2[k]) / 2 for k in p1}}
    return {"thresholds": {"t_full": t_full, "t_full_selected_without_Fuzzers": t_full_nf, "t_noF": t_nof,
                           "t_noF_selected_with_all_attacks": t_nof_all},
            "fpr_V_A": table, "recall_V_A": recall, "decomposition": parts}


def family_recall(scores: np.ndarray, t: float, va_info: pd.DataFrame) -> Dict[str, Any]:
    lab = np.asarray(va_info["label"], dtype=int)
    cats = np.asarray(va_info["attack_cat"], dtype=str)
    return {f: hc.rate(int(np.sum((lab == 1) & (cats == f) & (scores >= t))), int(np.sum((lab == 1) & (cats == f))))
            for f in hc.FAMILIES}


def decide(fp_primary: Dict[str, Any]) -> Dict[str, Any]:
    """Luật khai báo (seed 42, t_R của seed đó, chỉ V_A):
    (i) FP V_A NGOÀI va chạm vector trùng hệt với Fuzzers (train ∪ V_A) chiếm >= 0,5 điểm FPR, hoặc
    (ii) >= 30% FP truy được về va chạm chéo nhãn có thể kiểm (khóa exact43 hoặc strict trùng một dòng attack train).
    Nếu (i) hoặc (ii): đề xuất can thiệp train K2 (sau v1.0.0); không thì không đề xuất."""
    n_benign = fp_primary["V_A_benign"]
    n_fp = fp_primary["fp"]
    mem = fp_primary["membership"]
    exact_f = mem["exact43:train_or_V_A_Fuzzers"]["fp_share"]["k"]
    outside_points = (n_fp - exact_f) / n_benign if n_benign else None
    traceable = fp_primary["traceable_exact_or_strict_train_attack"]
    share = traceable / n_fp if n_fp else None
    checks = {"i_fp_outside_exact_Fuzzers_collision_ge_0.5_points": bool(outside_points is not None
                                                                         and outside_points >= RULE_FPR_POINTS),
              "ii_traceable_cross_label_share_ge_0.30": bool(share is not None and share >= RULE_TRACEABLE_SHARE)}
    return {"verdict": "propose_K2_after_v1.0.0" if any(checks.values()) else "do_not_propose_K2",
            "checks": checks, "fp_outside_exact_Fuzzers_collision_fpr_points": outside_points,
            "fp_in_exact_Fuzzers_collision": exact_f, "traceable_fp": traceable, "traceable_share": share,
            "fp": n_fp, "V_A_benign": n_benign}


# ---------------------------------------------------------------------------------------------------------------
# Lõi (test được với dữ liệu giả)


def restrict_to_va(validation_X: pd.DataFrame, validation_info: pd.DataFrame):
    va = np.asarray(validation_info["half"], dtype=str) == "V_A"
    return (validation_X.loc[va].reset_index(drop=True), validation_info.loc[va].reset_index(drop=True), va)


def run_core(data: Dict[str, Any], full_scores_va: Dict[int, np.ndarray], nof_scores_va: Dict[int, np.ndarray],
             base_features: Sequence[str], forbidden: Sequence[str], with_distance: bool = True, n_jobs: int = -1,
             knn_sample: int = KNN_SAMPLE, control_sample: int = CONTROL_SAMPLE, log=print) -> Dict[str, Any]:
    """data chứa train_X, train_info, va_X, va_info (đã cắt còn V_A); score là score trên V_A theo seed."""
    tr_X, tr_i, va_X, va_i = data["train_X"], data["train_info"], data["va_X"], data["va_info"]
    if "half" in va_i.columns and set(np.asarray(va_i["half"], dtype=str)) - {"V_A"}:
        raise ValueError("K1 chỉ nhận dòng V_A")
    t0 = time.time()
    keys = key_sets(tr_X, va_X, base_features)
    within = within_train_collisions(keys, tr_i)
    overlap = train_va_overlap(keys, tr_i, va_i)
    log(f"keys+collisions {time.time() - t0:.0f}s")
    lab = np.asarray(va_i["label"], dtype=int)
    benign = lab == 0
    fp_by_seed, decomp, fam = {}, {}, {}
    fp_primary_mask = None
    for seed in sorted(full_scores_va):
        sc = np.asarray(full_scores_va[seed], dtype=float)
        t = hc.max_recall_threshold_w(sc, lab)
        fp = benign & (sc >= t)
        flags = fp_membership(keys, tr_i, va_i, fp)
        table = fp_table(flags, fp, benign, va_i)
        table["t_R"] = t
        traceable = fp & (flags["exact43:train_attack"] | flags["strict:train_attack"])
        traceable_f = fp & (flags["exact43:train_Fuzzers"] | flags["strict:train_Fuzzers"])
        table["traceable_exact_or_strict_train_attack"] = int(traceable.sum())
        table["traceable_exact_or_strict_train_Fuzzers"] = int(traceable_f.sum())
        fp_by_seed[str(seed)] = table
        if seed == PRIMARY_SEED:
            fp_primary_mask = fp
        if seed in nof_scores_va:
            decomp[str(seed)] = decompose(sc, np.asarray(nof_scores_va[seed], dtype=float), va_i)
            th = decomp[str(seed)]["thresholds"]
            fam[str(seed)] = {"full_at_t_full": family_recall(sc, th["t_full"], va_i),
                              "noF_at_t_noF": family_recall(nof_scores_va[seed], th["t_noF"], va_i),
                              "noF_at_t_full": family_recall(nof_scores_va[seed], th["t_full"], va_i)}
    primary = str(PRIMARY_SEED) if str(PRIMARY_SEED) in fp_by_seed else sorted(fp_by_seed)[0]
    distance = None
    if with_distance and fp_primary_mask is not None:
        distance = distance_analysis(tr_X, tr_i, va_X, va_i, fp_primary_mask, list(base_features), forbidden,
                                     n_jobs=n_jobs, knn_sample=knn_sample, control_sample=control_sample)
        log(f"distance {distance['seconds']}s")
    shapley_mean = {}
    if decomp:
        for comp in ("boundary_shift_fixed_threshold", "threshold_reselection"):
            vals = [d["decomposition"]["all"]["shapley"][comp] for d in decomp.values()]
            shapley_mean[comp] = {"mean": float(np.mean(vals)), "min": float(min(vals)), "max": float(max(vals))}
        tot = [d["decomposition"]["all"]["total_drop"] for d in decomp.values()]
        shapley_mean["total_drop"] = {"mean": float(np.mean(tot)), "min": float(min(tot)), "max": float(max(tot))}
    return {"key_definitions": {k: list(v) for k, v in KEY_DROPS.items()},
            "a_within_train": within, "train_V_A_overlap": overlap,
            "b_fp_V_A": fp_by_seed, "distance": distance,
            "c_lofo_decomposition": decomp, "c_mean_over_seeds": shapley_mean,
            "d_family_recall_V_A": fam, "decision": decide(fp_by_seed[primary]), "primary_seed": int(primary)}


# ---------------------------------------------------------------------------------------------------------------
# Chạy thật


def load_full_scores(path: Path, record_ids: np.ndarray, arm: str = "full") -> Dict[int, np.ndarray]:
    z = np.load(path, allow_pickle=False)
    if not np.array_equal(z["record_id"].astype(str), np.asarray(record_ids, dtype=str)):
        raise ValueError("record_id của score không thẳng hàng với validation")
    out = {}
    for name in z.files:
        if name.startswith(f"{arm}_seed"):
            out[int(name.split("seed")[1])] = z[name].astype(float)
    return out


def run(dataset_root: Path, template_bundle: Path, output_dir: Path, full_scores: Optional[Path] = None,
        commit: str = "unknown", seeds: Sequence[int] = hc.SEEDS) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    template, base, forbidden = hc.load_template(template_bundle)
    raw = hc.load_inputs(dataset_root, with_hosts=False)
    tr_X, tr_i = raw["train_X"], raw["train_info"]
    record_ids_all = raw["validation_info"]["record_id"].to_numpy(dtype=str)
    va_X, va_i, va_mask = restrict_to_va(raw["validation_X"], raw["validation_info"])
    del raw  # không giữ dòng V_B
    labels = tr_i["label"].to_numpy(dtype=int)
    models: Dict[str, Any] = {}
    if full_scores is not None:
        full_all = load_full_scores(full_scores, record_ids_all)
        full_va = {s: v[va_mask] for s, v in full_all.items() if s in set(seeds)}
        models["full"] = {"source": "scores-validation.npz của evaluation.dec04_cluster_ci (cùng commit)"}
    else:
        res = hc.train_and_score(template.model, forbidden, tr_X, labels, va_X, list(base), seeds)
        full_va, models["full"] = res["scores"], res["models"]
    keep = ~((tr_i["label"].to_numpy(dtype=int) == 1) & (tr_i["attack_cat"].to_numpy(dtype=str) == FOCUS))
    print(f"[noF] train {int(keep.sum())} dòng (bỏ {int((~keep).sum())} dòng {FOCUS})", flush=True)
    res = hc.train_and_score(template.model, forbidden, tr_X.loc[keep].reset_index(drop=True), labels[keep], va_X,
                             list(base), seeds)
    nof_va, models["without_Fuzzers"] = res["scores"], res["models"]
    np.savez_compressed(output_dir / "scores-V_A.npz", record_id=va_i["record_id"].to_numpy(dtype=str),
                        **{f"full_seed{s}": v for s, v in full_va.items()},
                        **{f"noF_seed{s}": v for s, v in nof_va.items()})
    core = run_core({"train_X": tr_X, "train_info": tr_i, "va_X": va_X, "va_info": va_i}, full_va, nof_va,
                    base, forbidden)
    d42 = core["c_lofo_decomposition"].get(str(PRIMARY_SEED), {}).get("thresholds", {})
    repro = {"lofo_pr155": LOFO_REFERENCE, "this_run": {"t_R_full_seed42": d42.get("t_full"),
                                                         "t_R_without_Fuzzers_seed42": d42.get("t_noF")}}
    import sklearn

    report = {
        "protocol": str(PROTOCOL_PATH),
        "protocol_sha256": hc.sha256_file(PROTOCOL_PATH) if PROTOCOL_PATH.is_file() else None,
        "code_commit": commit,
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset_manifest_sha256": hc.sha256_file(dataset_root / "split_manifest.json"),
        "test_split_accessed": False, "V_B_rows_used": 0,
        "template_bundle": hc.template_info(template),
        "settings": {"seeds": list(seeds), "primary_seed": PRIMARY_SEED, "t_R_target_V_A": hc.T_R_TARGET_V_A,
                     "epsilons": list(EPSILONS), "eps_primary": EPS_PRIMARY, "knn_sample": KNN_SAMPLE,
                     "control_sample": CONTROL_SAMPLE, "rule_fpr_points": RULE_FPR_POINTS,
                     "rule_traceable_share": RULE_TRACEABLE_SHARE},
        "counts": {"train_rows": int(len(tr_i)), "V_A_rows": int(len(va_i)),
                   "train_by_cat": tr_i.groupby("attack_cat").size().to_dict(),
                   "V_A_by_cat": va_i.groupby("attack_cat").size().to_dict(),
                   "train_by_period_label": tr_i.groupby(["period", "label"]).size().rename("n").reset_index()
                   .to_dict(orient="records")},
        "models": models, "reproduction": repro,
        **core,
        "environment": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
                        "scikit_learn": sklearn.__version__, "seconds": round(time.time() - started, 1)},
    }
    (output_dir / "fuzzers-overlap.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                     encoding="utf-8")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    return report


# ---------------------------------------------------------------------------------------------------------------
# Tóm tắt


def summary_markdown(report: Dict[str, Any]) -> str:
    p, c = hc.pct, hc.ci_text
    lines = ["# K1: vùng chồng lấn Fuzzers-benign (chỉ train + V_A)", ""]
    d = report["decision"]
    lines += [f"**Kết luận theo luật:** `{d['verdict']}`. FP V_A (seed {report['primary_seed']}) = {d['fp']} / "
              f"{d['V_A_benign']} benign; ngoài va chạm trùng hệt với Fuzzers: "
              f"{p(d['fp_outside_exact_Fuzzers_collision_fpr_points'], 3)} FPR (ngưỡng 0,500 điểm); truy được về va chạm "
              f"chéo nhãn có thể kiểm: {d['traceable_fp']} ({p(d['traceable_share'], 1)}, ngưỡng 30%).", ""]
    lines += ["## (a) Va chạm benign-họ trong train", "",
              "| Khóa | Họ | Benign train trùng khóa họ | Dòng họ trùng khóa benign | Số khóa chung |", "|---|---|---|---|---|"]
    for key, entry in report["a_within_train"].items():
        for fam in (FOCUS, "any_attack", "Exploits", "Generic", "Reconnaissance", "DoS"):
            e = entry["families"].get(fam)
            if not e:
                continue
            b, f = e["benign_rows_sharing_key_with_family"], e["family_rows_sharing_key_with_benign"]
            lines.append(f"| {key} | {fam} | {b['k']} ({p(b['rate'], 3)}) | {f['k']}/{f['n']} ({p(f['rate'], 2)}) | "
                         f"{e['shared_keys']} |")
    lines += ["", "## (b) FP V_A tại t_R theo khóa (seed chính)", "",
              "| Cờ | FP | Tỷ lệ FP | Điểm FPR | Benign không FP (đối chứng) |", "|---|---|---|---|---|"]
    fpt = report["b_fp_V_A"][str(report["primary_seed"])]
    for name, m in fpt["membership"].items():
        lines.append(f"| {name} | {m['fp_share']['k']} | {p(m['fp_share']['rate'], 1)} | {p(m['fpr_points'], 3)} | "
                     f"{p(m['control_non_fp_benign_share']['rate'], 3)} |")
    lines += ["", "FP theo tầng TTL: " + ", ".join(f"{k} {v['k']}" for k, v in fpt["fp_by_stratum"]["ttl_stratum"].items()),
              "FP theo đợt: " + ", ".join(f"{k} {v['k']}/{v['n']}" for k, v in fpt["fp_by_stratum"]["period"].items()), ""]
    if report.get("distance"):
        dist = report["distance"]
        lines += ["## Khoảng cách (mô tả)", "", "| Tập | n | Gần Fuzzers train hơn benign train | d_F <= 0,25 |", "|---|---|---|---|"]
        for name in ("V_A_fp_seed42", "V_A_benign_non_fp_sample", "V_A_Fuzzers"):
            e = dist.get(name, {})
            if "closer_to_train_Fuzzers_than_train_benign" in e:
                lines.append(f"| {name} | {e['n']} | {p(e['closer_to_train_Fuzzers_than_train_benign']['rate'], 1)} | "
                             f"{p(e['within_eps_of_train_Fuzzers']['0.25']['rate'], 1)} |")
        lines.append("")
    lines += ["## (c) Phân rã mức giảm FPR V_A khi bỏ Fuzzers khỏi train", "",
              "| Seed | t_full | t_noF | FPR A (full, t_full) | FPR B (noF, t_full) | FPR C (noF, t_noF) | Dịch biên (Shapley) | Chọn lại ngưỡng (Shapley) |",
              "|---|---|---|---|---|---|---|---|"]
    for seed, dd in report["c_lofo_decomposition"].items():
        th, f, dc = dd["thresholds"], dd["fpr_V_A"], dd["decomposition"]["all"]
        lines.append(f"| {seed} | {th['t_full']:.6f} | {th['t_noF']:.6f} | {p(f['A_full_t_full']['all'], 3)} | "
                     f"{p(f['B_noF_t_full']['all'], 3)} | {p(f['C_noF_t_noF']['all'], 3)} | "
                     f"{100 * dc['shapley']['boundary_shift_fixed_threshold']:.3f} điểm | "
                     f"{100 * dc['shapley']['threshold_reselection']:.3f} điểm |")
    lines += ["", "## (d) Recall từng họ trên V_A (seed chính)", "", "| Họ | full@t_full | noF@t_noF | noF@t_full |", "|---|---|---|---|"]
    fr = report["d_family_recall_V_A"].get(str(report["primary_seed"]), {})
    for fam in hc.FAMILIES:
        if fr:
            a, b, cc = fr["full_at_t_full"][fam], fr["noF_at_t_noF"][fam], fr["noF_at_t_full"][fam]
            lines.append(f"| {fam} | {a['k']}/{a['n']} ({p(a['rate'], 1)}) | {b['k']}/{b['n']} ({p(b['rate'], 1)}) | "
                         f"{cc['k']}/{cc['n']} ({p(cc['rate'], 1)}) |")
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--template-bundle", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--full-scores", type=Path, default=None)
    parser.add_argument("--commit", default=None)
    args = parser.parse_args(argv)
    report = run(args.dataset_root, args.template_bundle, args.output_dir, full_scores=args.full_scores,
                 commit=args.commit or hc.git_commit())
    print(json.dumps(report["decision"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
