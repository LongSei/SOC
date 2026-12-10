"""K5: DEC04 recipe với 5 seed và CI bootstrap theo cụm (protocol data/protocols/dec04-cluster-ci.v1.json).

Train lại HGB baseline 43 feature của B (siêu tham số clone từ bundle mẫu, random_state = seed) cho seed 42-46,
chọn t_R và t_H trên V_A trong từng seed theo luật DEC04, xác nhận trên V_B. CI 95% bằng bootstrap hai giai đoạn
(lấy lại cụm, chọn lại ngưỡng trên V_A đã lấy lại, đo trên V_B đã lấy lại), cụm theo khối thời gian stime hoặc phiên
theo cặp host, phân tầng theo đợt P1/P2; so với bootstrap i.i.d. theo dòng. Thêm cấu hình no_ttl (ablation chính
của #156) chỉ để mô tả. srcip/dstip/stime chỉ dùng trong evaluator để dựng cụm, không vào feature. Không mở test.

Chạy trên máy thuê:
    python -m evaluation.dec04_cluster_ci --dataset-root DS --template-bundle BUNDLE --output-dir OUT
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from evaluation import hgb_retrain_common as hc

PROTOCOL_PATH = Path("data/protocols/dec04-cluster-ci.v1.json")
N_BOOT = 2000
SCHEMES_PRIMARY = ("iid", "time15", "session")
SCHEMES_SENSITIVITY = ("time5", "time60", "hostpair")
DECISION_SCHEMES = ("time15", "session")
RECALL_LB_MIN = 0.990
T_H_CAP = 0.0025
RARE = ("Fuzzers", "Worms", "Shellcode", "Backdoor", "Analysis")
METRICS = ("t_R", "t_H", "recall_tR", "fpr_tR", "fpr_tR_P1", "fpr_tR_P2", "recall_tH", "fpr_tH", "fpr_tH_P1",
           "fpr_tH_P2")
DIFF_METRICS = ("recall_tR", "fpr_tR", "fpr_tR_P2", "fpr_tH")


# ---------------------------------------------------------------------------------------------------------------
# Cụm


def _host_pair(info: pd.DataFrame) -> pd.Series:
    src = pd.Series(info["srcip"], dtype="string").fillna("").str.strip()
    dst = pd.Series(info["dstip"], dtype="string").fillna("").str.strip()
    lo = np.where(src <= dst, src, dst)
    hi = np.where(src <= dst, dst, src)
    pair = pd.Series(lo, dtype="string") + "|" + pd.Series(hi, dtype="string")
    missing = (src == "") | (dst == "")
    pair[missing.to_numpy()] = "row" + pd.Series(np.arange(len(info))[missing.to_numpy()]).astype(str).to_numpy()
    return pair.reset_index(drop=True)


def cluster_codes(info: pd.DataFrame, scheme: str) -> Dict[str, np.ndarray]:
    """Mã cụm cho từng dòng validation và tầng (đợt) của từng cụm.

    iid: mỗi dòng một cụm. timeM: khối M phút liên tiếp theo stime. session: cặp host không thứ tự x khối 15 phút.
    hostpair: cặp host không thứ tự (mọi thời điểm). Mọi khóa kèm đợt nên mỗi cụm nằm trọn trong một tầng.
    Dòng stime trống là cụm riêng (tầng unknown).
    """
    n = len(info)
    period = pd.Series(np.asarray(info["period"], dtype=str))
    row = pd.Series(np.arange(n)).astype(str)
    stime = pd.Series(np.asarray(info["stime"], dtype=float))
    if scheme == "iid":
        key = period + "#" + row
    elif scheme.startswith("time") or scheme == "session":
        minutes = 15 if scheme == "session" else int(scheme[4:])
        block = np.floor(stime / (60.0 * minutes))
        block_s = pd.Series(np.where(np.isfinite(block), block, -1).astype(np.int64)).astype(str)
        block_s[~np.isfinite(block)] = "row" + row[~np.isfinite(block)]
        key = period + "#" + block_s
        if scheme == "session":
            key = key + "#" + _host_pair(info)
    elif scheme == "hostpair":
        key = period + "#" + _host_pair(info)
    else:
        raise ValueError(f"Unknown scheme {scheme}")
    unknown = (period == "unknown").to_numpy()
    key[unknown] = "unknown#" + row[unknown]
    codes, uniques = pd.factorize(key)
    cluster_period = pd.Series(uniques).str.split("#", n=1).str[0].to_numpy(dtype=str)
    return {"codes": codes.astype(np.int64), "cluster_period": cluster_period}


def draw_weights(codes: np.ndarray, cluster_period: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Một mẫu bootstrap cụm phân tầng theo đợt: trong mỗi tầng lấy lại có hoàn lại đúng số cụm của tầng."""
    counts = np.zeros(len(cluster_period), dtype=np.float64)
    for stratum in np.unique(cluster_period):
        members = np.flatnonzero(cluster_period == stratum)
        picks = members[rng.integers(0, len(members), size=len(members))]
        counts += np.bincount(picks, minlength=len(cluster_period))
    return counts[codes]


def scheme_description(info: pd.DataFrame, cc: Dict[str, np.ndarray]) -> Dict[str, Any]:
    codes = cc["codes"]
    out: Dict[str, Any] = {"clusters_total": int(len(cc["cluster_period"]))}
    for stratum in sorted(set(cc["cluster_period"])):
        out[f"clusters_{stratum}"] = int(np.sum(cc["cluster_period"] == stratum))
    vb = np.asarray(info["half"]) == "V_B"
    va = ~vb
    lab = np.asarray(info["label"], dtype=int)
    for name, m in (("V_A_attack", va & (lab == 1)), ("V_B_attack", vb & (lab == 1)), ("V_B_benign", vb & (lab == 0))):
        sizes = np.bincount(codes[m])
        sizes = sizes[sizes > 0]
        out[f"clusters_with_{name}"] = int(len(sizes))
        out[f"largest_cluster_share_{name}"] = float(sizes.max() / sizes.sum()) if len(sizes) else None
    return out


# ---------------------------------------------------------------------------------------------------------------
# Một seed: ngưỡng trên V_A có trọng số, chỉ số trên V_B có trọng số


class SeedArrays:
    """Mảng sắp sẵn cho một seed để chọn ngưỡng có trọng số nhanh (kết quả bằng hc.*_threshold_w)."""

    def __init__(self, scores: np.ndarray, labels: np.ndarray, half: np.ndarray, period: np.ndarray):
        va, vb = half == "V_A", half == "V_B"
        self.va_idx = np.flatnonzero(va)
        pos = self.va_idx[labels[va] == 1]
        neg = self.va_idx[labels[va] == 0]
        self.pos_idx = pos[np.argsort(-scores[pos], kind="mergesort")]
        self.neg_idx = neg[np.argsort(-scores[neg], kind="mergesort")]
        self.pos_sorted = scores[self.pos_idx]
        self.neg_sorted = scores[self.neg_idx]
        self.vb = {}
        for name, mask in (("pos", vb & (labels == 1)), ("neg", vb & (labels == 0)),
                           ("neg_P1", vb & (labels == 0) & (period == "P1")),
                           ("neg_P2", vb & (labels == 0) & (period == "P2"))):
            idx = np.flatnonzero(mask)
            self.vb[name] = (idx, scores[idx])

    def t_R(self, w: np.ndarray, target: float = hc.T_R_TARGET_V_A) -> float:
        wp = w[self.pos_idx]
        cum = np.cumsum(wp)
        required = int(math.ceil(target * float(np.round(cum[-1]))))
        j = int(np.searchsorted(cum, required - 1e-9, side="left"))
        return float(self.pos_sorted[min(j, len(cum) - 1)])

    def t_H(self, w: np.ndarray, alpha: float = hc.FPR_ALPHA) -> float:
        wn = w[self.neg_idx]
        cum = np.cumsum(wn)
        total = float(np.round(cum[-1]))
        cap = int(math.floor(alpha * total))
        if cap >= total:
            return 0.5
        j = int(np.searchsorted(cum, cap + 1 - 1e-9, side="left"))
        return float(np.nextafter(self.neg_sorted[j], math.inf))

    def _rate(self, name: str, w: np.ndarray, t: float) -> float:
        idx, s = self.vb[name]
        ww = w[idx]
        den = ww.sum()
        return float(ww[s >= t].sum() / den) if den > 0 else float("nan")

    def metrics(self, w: np.ndarray, t_R: float, t_H: float) -> Dict[str, float]:
        return {"t_R": t_R, "t_H": t_H,
                "recall_tR": self._rate("pos", w, t_R), "fpr_tR": self._rate("neg", w, t_R),
                "fpr_tR_P1": self._rate("neg_P1", w, t_R), "fpr_tR_P2": self._rate("neg_P2", w, t_R),
                "recall_tH": self._rate("pos", w, t_H), "fpr_tH": self._rate("neg", w, t_H),
                "fpr_tH_P1": self._rate("neg_P1", w, t_H), "fpr_tH_P2": self._rate("neg_P2", w, t_H)}


def evaluate_modes(arrays: Dict[int, SeedArrays], w: np.ndarray, modes: Sequence[str],
                   fixed: Dict[int, Dict[str, float]]) -> Dict[str, Dict[int, Dict[str, float]]]:
    """Các chế độ: two_stage (ngưỡng từng seed chọn lại trên V_A có trọng số), two_stage_common (ngưỡng chung như
    DEC04: min t_R và max t_H qua seed, chọn lại), fixed_VB (ngưỡng điểm của từng seed, chỉ V_B biến thiên),
    frozen_dec04 (t_R, t_H của DEC04)."""
    out: Dict[str, Dict[int, Dict[str, float]]] = {}
    seeds = list(arrays)
    selected = {}
    if "two_stage" in modes or "two_stage_common" in modes:
        selected = {s: (arrays[s].t_R(w), arrays[s].t_H(w)) for s in seeds}
    if "two_stage" in modes:
        out["two_stage"] = {s: arrays[s].metrics(w, *selected[s]) for s in seeds}
    if "two_stage_common" in modes:
        t_r = min(v[0] for v in selected.values())
        t_h = max(v[1] for v in selected.values())
        out["two_stage_common"] = {s: arrays[s].metrics(w, t_r, t_h) for s in seeds}
    if "fixed_VB" in modes:
        out["fixed_VB"] = {s: arrays[s].metrics(w, fixed[s]["t_R"], fixed[s]["t_H"]) for s in seeds}
    if "frozen_dec04" in modes:
        out["frozen_dec04"] = {s: arrays[s].metrics(w, hc.FROZEN_T_R, hc.FROZEN_T_H) for s in seeds}
    return out


# ---------------------------------------------------------------------------------------------------------------
# Bootstrap và tóm tắt


def run_bootstrap(arms: Dict[str, Dict[int, SeedArrays]], cc: Dict[str, np.ndarray], plan: Dict[str, Sequence[str]],
                  fixed: Dict[str, Dict[int, Dict[str, float]]], n_boot: int, seed_material: Sequence[int]
                  ) -> Dict[str, Dict[str, Dict[str, np.ndarray]]]:
    """Trả mảng (n_boot, n_seed) cho từng arm/chế độ/chỉ số; cùng một mẫu cụm dùng chung cho mọi arm và seed."""
    rng = np.random.default_rng(list(seed_material))
    store: Dict[str, Dict[str, Dict[str, np.ndarray]]] = {}
    for arm, modes in plan.items():
        n_seed = len(arms[arm])
        store[arm] = {m: {k: np.full((n_boot, n_seed), np.nan) for k in METRICS} for m in modes}
    for b in range(n_boot):
        w = draw_weights(cc["codes"], cc["cluster_period"], rng)
        for arm, modes in plan.items():
            res = evaluate_modes(arms[arm], w, modes, fixed[arm])
            for mode, by_seed in res.items():
                for j, s in enumerate(arms[arm]):
                    for k in METRICS:
                        store[arm][mode][k][b, j] = by_seed[s][k]
    return store


def summarize_metric(boot: np.ndarray, points: Sequence[float], seeds: Sequence[int]) -> Dict[str, Any]:
    """boot: (n_boot, n_seed). Báo từng seed, trung bình seed (CI của trung bình) và gộp (b, seed)."""
    points = np.asarray(points, dtype=float)
    per_seed = {}
    for j, s in enumerate(seeds):
        col = boot[:, j]
        col = col[np.isfinite(col)]
        per_seed[str(s)] = {"point": float(points[j]), "sd": float(np.std(col, ddof=1)) if len(col) > 1 else None,
                            "ci_95": [float(np.percentile(col, 2.5)), float(np.percentile(col, 97.5))]
                            if len(col) else None}
    mean_b = np.nanmean(boot, axis=1)
    flat = boot[np.isfinite(boot)]
    return {
        "per_seed": per_seed,
        "seed_mean": {"point": float(points.mean()), "sd": float(np.std(mean_b, ddof=1)),
                      "ci_95": [float(np.percentile(mean_b, 2.5)), float(np.percentile(mean_b, 97.5))]},
        "pooled": {"ci_95": [float(np.percentile(flat, 2.5)), float(np.percentile(flat, 97.5))],
                   "n": int(flat.size)},
        "seed_point_range": [float(points.min()), float(points.max())],
    }


def point_metrics(arms: Dict[str, Dict[int, SeedArrays]], n_rows: int) -> Dict[str, Dict[str, Dict[int, Dict[str, float]]]]:
    ones = np.ones(n_rows)
    out = {}
    for arm, arrays in arms.items():
        fixed = {s: {"t_R": a.t_R(ones), "t_H": a.t_H(ones)} for s, a in arrays.items()}
        out[arm] = {"fixed": fixed,
                    "modes": evaluate_modes(arrays, ones, ("two_stage", "two_stage_common", "fixed_VB",
                                                           "frozen_dec04"), fixed)}
    return out


def compare_to_iid(summaries: Dict[str, Any], arm: str, mode: str) -> Dict[str, Any]:
    """Tỷ số độ rộng CI và design effect (phương sai bootstrap của trung bình seed) so với iid."""
    out: Dict[str, Any] = {}
    base = summaries.get("iid", {}).get(arm, {}).get(mode)
    if not base:
        return out
    for scheme, by_arm in summaries.items():
        if scheme == "iid" or mode not in by_arm.get(arm, {}):
            continue
        row = {}
        for k in METRICS:
            a, b = by_arm[arm][mode][k], base[k]
            wa = a["pooled"]["ci_95"][1] - a["pooled"]["ci_95"][0]
            wb = b["pooled"]["ci_95"][1] - b["pooled"]["ci_95"][0]
            sa, sb = a["seed_mean"]["sd"], b["seed_mean"]["sd"]
            row[k] = {"pooled_width_ratio": (wa / wb) if wb > 0 else None,
                      "design_effect_seed_mean": (sa * sa) / (sb * sb) if sb and sb > 0 else None}
        out[scheme] = row
    return out


def paired_differences(store: Dict[str, Any], seeds: Sequence[int], points: Dict[str, Any]) -> Dict[str, Any]:
    """no_ttl - full trên cùng mẫu bootstrap và cùng seed (chế độ two_stage)."""
    if "no_ttl" not in store or "full" not in store:
        return {}
    out = {}
    for k in DIFF_METRICS:
        d = store["no_ttl"]["two_stage"][k] - store["full"]["two_stage"][k]
        p = [points["no_ttl"]["modes"]["two_stage"][s][k] - points["full"]["modes"]["two_stage"][s][k] for s in seeds]
        out[k] = summarize_metric(d, p, seeds)
    return out


def decide(summaries: Dict[str, Any]) -> Dict[str, Any]:
    """Luật khai báo: giữ DEC04 binary-review nếu cận dưới CI cụm (gộp seed) của recall V_B@t_R >= 99,0% và t_H vẫn
    vượt trần 0,25% (cận trên CI cụm gộp seed của FPR V_B@t_H > 0,25%); lấy sơ đồ cụm bảo thủ hơn trong time15/session."""
    lbs = {s: summaries[s]["full"]["two_stage"]["recall_tR"]["pooled"]["ci_95"][0] for s in DECISION_SCHEMES}
    ubs = {s: summaries[s]["full"]["two_stage"]["fpr_tH"]["pooled"]["ci_95"][1] for s in DECISION_SCHEMES}
    recall_lb = min(lbs.values())
    th_ub = max(ubs.values())
    th_point = summaries[DECISION_SCHEMES[0]]["full"]["two_stage"]["fpr_tH"]["seed_mean"]["point"]
    checks = {"recall_V_B_tR_cluster_lb_ge_0.990": bool(recall_lb >= RECALL_LB_MIN),
              "t_H_exceeds_cap_cluster_ub_gt_0.0025": bool(th_ub > T_H_CAP)}
    keep = all(checks.values())
    return {"verdict": "keep_dec04_binary_review" if keep else "needs_B_review",
            "checks": checks, "recall_tR_lower_bound_by_scheme": lbs, "recall_tR_lower_bound_used": recall_lb,
            "fpr_tH_upper_bound_by_scheme": ubs, "fpr_tH_upper_bound_used": th_ub,
            "fpr_tH_seed_mean_point": th_point, "t_H_point_exceeds_cap": bool(th_point > T_H_CAP)}


def va_selection_table(arms: Dict[str, Dict[int, SeedArrays]], scores: Dict[str, Dict[int, np.ndarray]],
                       info: pd.DataFrame, points: Dict[str, Any]) -> Dict[str, Any]:
    """Ngưỡng từng seed, recall/FPR trên V_A, khả thi t_H theo B-2 (recall V_A >= 90%, họ hiếm có TP), recall họ V_B."""
    lab = np.asarray(info["label"], dtype=int)
    cats = np.asarray(info["attack_cat"], dtype=str)
    half = np.asarray(info["half"], dtype=str)
    out: Dict[str, Any] = {}
    for arm in arms:
        rows = {}
        for s in arms[arm]:
            sc = scores[arm][s]
            t_r = points[arm]["fixed"][s]["t_R"]
            t_h = points[arm]["fixed"][s]["t_H"]
            va, vb = half == "V_A", half == "V_B"
            rare_tp = {c: int(np.sum(va & (lab == 1) & (cats == c) & (sc >= t_h))) for c in RARE}
            rec_va_th = float(np.mean(sc[va & (lab == 1)] >= t_h))
            rows[str(s)] = {
                "t_R": t_r, "t_H": t_h, "t_R_in_range": bool(0.5 <= t_r <= 0.9999),
                "t_H_in_range": bool(0.5 <= t_h <= 0.9999),
                "V_A_recall_at_t_R": hc.rate(int(np.sum(va & (lab == 1) & (sc >= t_r))), int(np.sum(va & (lab == 1)))),
                "V_A_fpr_at_t_R": hc.rate(int(np.sum(va & (lab == 0) & (sc >= t_r))), int(np.sum(va & (lab == 0)))),
                "V_A_fpr_at_t_H": hc.rate(int(np.sum(va & (lab == 0) & (sc >= t_h))), int(np.sum(va & (lab == 0)))),
                "V_A_recall_at_t_H": rec_va_th, "V_A_rare_tp_at_t_H": rare_tp,
                "t_H_feasible_B2": bool(rec_va_th >= 0.90 and all(v > 0 for v in rare_tp.values())),
                "V_B_wilson": {
                    "recall_tR": hc.rate(int(np.sum(vb & (lab == 1) & (sc >= t_r))), int(np.sum(vb & (lab == 1)))),
                    "fpr_tR": hc.rate(int(np.sum(vb & (lab == 0) & (sc >= t_r))), int(np.sum(vb & (lab == 0)))),
                    "fpr_tH": hc.rate(int(np.sum(vb & (lab == 0) & (sc >= t_h))), int(np.sum(vb & (lab == 0)))),
                },
                "V_B_family_recall_at_t_R": {c: hc.rate(int(np.sum(vb & (lab == 1) & (cats == c) & (sc >= t_r))),
                                                        int(np.sum(vb & (lab == 1) & (cats == c)))) for c in hc.FAMILIES},
            }
        out[arm] = rows
    return out


# ---------------------------------------------------------------------------------------------------------------
# Lõi (test được với dữ liệu giả)


def run_core(info: pd.DataFrame, scores: Dict[str, Dict[int, np.ndarray]], n_boot: int = N_BOOT,
             schemes_primary: Sequence[str] = SCHEMES_PRIMARY,
             schemes_sensitivity: Sequence[str] = SCHEMES_SENSITIVITY, log=print) -> Dict[str, Any]:
    lab = np.asarray(info["label"], dtype=int)
    half = np.asarray(info["half"], dtype=str)
    period = np.asarray(info["period"], dtype=str)
    arms = {arm: {int(s): SeedArrays(np.asarray(v, dtype=float), lab, half, period) for s, v in by_seed.items()}
            for arm, by_seed in scores.items()}
    seeds = {arm: list(arms[arm]) for arm in arms}
    points = point_metrics(arms, len(info))
    fixed = {arm: points[arm]["fixed"] for arm in arms}
    summaries: Dict[str, Any] = {}
    descriptions: Dict[str, Any] = {}
    stores: Dict[str, Any] = {}
    all_schemes = list(schemes_primary) + list(schemes_sensitivity)
    for i, scheme in enumerate(all_schemes):
        t0 = time.time()
        cc = cluster_codes(info, scheme)
        descriptions[scheme] = scheme_description(info, cc)
        if scheme in schemes_primary:
            plan = {"full": ("two_stage", "two_stage_common", "fixed_VB", "frozen_dec04")}
            if "no_ttl" in arms:
                plan["no_ttl"] = ("two_stage",)
        else:
            plan = {"full": ("two_stage",)}
        store = run_bootstrap(arms, cc, plan, fixed, n_boot, (42, i))
        stores[scheme] = store
        summaries[scheme] = {
            arm: {mode: {k: summarize_metric(store[arm][mode][k],
                                             [points[arm]["modes"][mode][s][k] for s in seeds[arm]], seeds[arm])
                         for k in METRICS} for mode in modes} for arm, modes in plan.items()}
        log(f"[{scheme}] clusters={descriptions[scheme]['clusters_total']} {time.time() - t0:.0f}s")
    comparisons = {arm: {mode: compare_to_iid(summaries, arm, mode)
                         for mode in ("two_stage", "fixed_VB", "frozen_dec04", "two_stage_common")}
                   for arm in arms}
    diffs = {scheme: paired_differences(stores[scheme], seeds["full"], points)
             for scheme in schemes_primary if "no_ttl" in stores[scheme]}
    return {"seeds": seeds["full"], "n_boot": int(n_boot), "schemes": descriptions,
            "va_selection": va_selection_table(arms, scores, info, points), "summaries": summaries,
            "comparison_to_iid": comparisons, "paired_no_ttl_minus_full": diffs, "decision": decide(summaries)}


# ---------------------------------------------------------------------------------------------------------------
# Chạy thật


def run(dataset_root: Path, template_bundle: Path, output_dir: Path, commit: str = "unknown",
        n_boot: int = N_BOOT, seeds: Sequence[int] = hc.SEEDS, with_no_ttl: bool = True) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    template, base, forbidden = hc.load_template(template_bundle)
    data = hc.load_inputs(dataset_root, with_hosts=True)
    tr_X, tr_i, va_X, va_i = data["train_X"], data["train_info"], data["validation_X"], data["validation_info"]
    labels = tr_i["label"].to_numpy(dtype=int)
    variants = {"full": list(base)}
    if with_no_ttl:
        variants["no_ttl"] = [c for c in base if c not in set(hc.TTL_COLUMNS)]
    scores, models = {}, {}
    for arm, feats in variants.items():
        print(f"[{arm}] train {len(feats)} features", flush=True)
        res = hc.train_and_score(template.model, forbidden, tr_X, labels, va_X, feats, seeds)
        scores[arm] = res["scores"]
        models[arm] = res["models"]
    np.savez_compressed(output_dir / "scores-validation.npz", record_id=va_i["record_id"].to_numpy(dtype=str),
                        **{f"{arm}_seed{s}": v for arm, by in scores.items() for s, v in by.items()})
    bundle_scores = template.predict_proba_df(va_X.loc[:, template.event_feature_columns]).to_numpy(dtype=float)
    repro = {"bundle_seed42_vs_retrained_full_seed42_max_abs_diff":
             float(np.max(np.abs(bundle_scores - scores["full"][42]))) if 42 in scores["full"] else None}
    core = run_core(va_i, scores, n_boot=n_boot)
    import sklearn

    report = {
        "protocol": str(PROTOCOL_PATH),
        "protocol_sha256": hc.sha256_file(PROTOCOL_PATH) if PROTOCOL_PATH.is_file() else None,
        "code_commit": commit,
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset_manifest_sha256": data["manifest_sha256"],
        "test_split_accessed": False,
        "template_bundle": hc.template_info(template),
        "settings": {"seeds": list(seeds), "t_R_target_V_A": hc.T_R_TARGET_V_A, "fpr_alpha": hc.FPR_ALPHA,
                     "n_boot": n_boot, "recall_lb_min": RECALL_LB_MIN, "t_H_cap": T_H_CAP,
                     "frozen_dec04": {"t_R": hc.FROZEN_T_R, "t_H": hc.FROZEN_T_H},
                     "variants": {k: len(v) for k, v in variants.items()}},
        "counts": {"validation_rows": int(len(va_i)),
                   "by_half_period_label": va_i.groupby(["half", "period", "label"]).size().rename("n").reset_index()
                   .to_dict(orient="records")},
        "models": models,
        "reproduction": repro,
        **core,
        "environment": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
                        "scikit_learn": sklearn.__version__, "seconds": round(time.time() - started, 1)},
    }
    (output_dir / "dec04-cluster-ci.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                      encoding="utf-8")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    return report


# ---------------------------------------------------------------------------------------------------------------
# Tóm tắt


def summary_markdown(report: Dict[str, Any]) -> str:
    p, c = hc.pct, hc.ci_text
    s = report["summaries"]
    lines = ["# K5: DEC04 nhiều seed và CI bootstrap theo cụm (V_A chọn, V_B xác nhận)", ""]
    d = report["decision"]
    lines += [f"**Kết luận theo luật:** `{d['verdict']}`. Cận dưới CI cụm (gộp seed) của recall V_B@t_R = "
              f"{p(d['recall_tR_lower_bound_used'])} (ngưỡng 99,00%); cận trên CI cụm của FPR V_B@t_H = "
              f"{p(d['fpr_tH_upper_bound_used'], 3)} (trần 0,250%), điểm trung bình seed {p(d['fpr_tH_seed_mean_point'], 3)}.",
              ""]
    lines += ["## Ngưỡng từng seed trên V_A (cấu hình full)", "",
              "| Seed | t_R | t_H | t_H khả thi B-2 | Recall V_B@t_R | FPR V_B@t_R | FPR V_B@t_H |", "|---|---|---|---|---|---|---|"]
    for seed, r in report["va_selection"]["full"].items():
        w = r["V_B_wilson"]
        lines.append(f"| {seed} | {r['t_R']:.6f} | {r['t_H']:.6f} | {r['t_H_feasible_B2']} | {p(w['recall_tR']['rate'])} | "
                     f"{p(w['fpr_tR']['rate'], 3)} | {p(w['fpr_tH']['rate'], 3)} |")
    lines += ["", "## CI 95% (two_stage, full): trung bình seed và gộp (seed x bootstrap)", "",
              "| Sơ đồ | Chỉ số | Điểm (TB seed) | CI TB seed | CI gộp | Tỷ số độ rộng so với iid | Design effect |",
              "|---|---|---|---|---|---|---|"]
    comp = report["comparison_to_iid"]["full"]["two_stage"]
    for scheme in s:
        for k in ("recall_tR", "fpr_tR", "fpr_tR_P1", "fpr_tR_P2", "fpr_tH", "recall_tH"):
            m = s[scheme]["full"]["two_stage"][k]
            digits = 2 if k.startswith("recall") else 3
            ratio = comp.get(scheme, {}).get(k, {})
            r1 = ratio.get("pooled_width_ratio")
            r2 = ratio.get("design_effect_seed_mean")
            lines.append(f"| {scheme} | {k} | {p(m['seed_mean']['point'], digits)} | {c(m['seed_mean']['ci_95'], digits)} | "
                         f"{c(m['pooled']['ci_95'], digits)} | {'n/a' if r1 is None else f'{r1:.2f}'} | "
                         f"{'n/a' if r2 is None else f'{r2:.2f}'} |")
    lines += ["", "## Cụm", "", "| Sơ đồ | Số cụm | P1 | P2 | Cụm có attack V_B | Cụm lớn nhất / attack V_B |", "|---|---|---|---|---|---|"]
    for scheme, dsc in report["schemes"].items():
        share = dsc.get("largest_cluster_share_V_B_attack")
        lines.append(f"| {scheme} | {dsc['clusters_total']} | {dsc.get('clusters_P1', 0)} | {dsc.get('clusters_P2', 0)} | "
                     f"{dsc['clusters_with_V_B_attack']} | {'n/a' if share is None else f'{100 * share:.1f}%'} |")
    if report.get("paired_no_ttl_minus_full"):
        lines += ["", "## no_ttl - full (ghép cặp, two_stage, gộp seed)", "", "| Sơ đồ | Chỉ số | Điểm | CI gộp |", "|---|---|---|---|"]
        for scheme, diffs in report["paired_no_ttl_minus_full"].items():
            for k, m in diffs.items():
                lines.append(f"| {scheme} | {k} | {100 * m['seed_mean']['point']:+.3f} điểm | {c(m['pooled']['ci_95'], 3)} |")
    lines += ["", f"Tái lập: chênh lệch tuyệt đối lớn nhất giữa bundle seed 42 và model train lại seed 42 = "
              f"{report.get('reproduction', {}).get('bundle_seed42_vs_retrained_full_seed42_max_abs_diff')}.", ""]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--template-bundle", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--commit", default=None)
    parser.add_argument("--n-boot", type=int, default=N_BOOT)
    args = parser.parse_args(argv)
    report = run(args.dataset_root, args.template_bundle, args.output_dir, commit=args.commit or hc.git_commit(),
                 n_boot=args.n_boot)
    print(json.dumps(report["decision"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
