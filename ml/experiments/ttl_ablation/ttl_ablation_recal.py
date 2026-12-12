"""Ablation TTL và hiệu chỉnh ngưỡng theo cửa sổ (protocol ml/experiments/v1.0.0-B-ttl-ablation-recal.prereg.json).

Issue #194. Train lại recipe DEC04 (HGB baseline, Preprocessor fit train-only) với các biến thể feature TTL:
V0 43 feature (kiểm tái lập), V1 bỏ sttl/dttl, V2 thay sttl/dttl bằng số hop suy ra, V3 bỏ sttl/dttl/ct_state_ttl,
V4 (phụ) V3 cộng số hop. So ngưỡng cố định với ngưỡng tính lại trên cửa sổ V_A gần đây có nhãn. Chỉ đọc train và
validation; không mở test. Không sửa bundle production, registry hay code train của B (chỉ import).

Chạy trên máy thuê (xem run_remote.sh):
    python ml/experiments/ttl_ablation/ttl_ablation_recal.py --dataset-root DS --bundle BUNDLE --output-dir OUT \
        [--restore-crlf]
Kiểm nhanh trên dữ liệu tổng hợp nhỏ (CI, không phải kết quả thí nghiệm):
    python ml/experiments/ttl_ablation/ttl_ablation_recal.py --smoke --output-dir OUT
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.simple_rule_baseline import cluster_bootstrap, cluster_codes  # noqa: E402
from ml.experiments import ttl_perturbation as tp  # noqa: E402
from ml.experiments.threshold_sweep_b2 import max_recall_threshold  # noqa: E402
from ml.features import transform_for_model  # noqa: E402
from ml.metrics import attack_recall_slices, binary_metrics  # noqa: E402
from ml.preprocess import Preprocessor  # noqa: E402
from ml.train_compare import estimator_pair  # noqa: E402

PROTOCOL_PATH = Path("ml/experiments/v1.0.0-B-ttl-ablation-recal.prereg.json")
T_R_DEC04 = 0.617296224162088
DEC04_V_B_EXPECTED = {"TP": 5009, "FN": 8, "FP": 1350}
STTL_RULE_EXPECTED = 62.0
INITIAL_TTLS = (32, 64, 128, 255)
TTL_RAW = ("sttl", "dttl")
TTL_ALL = ("sttl", "dttl", "ct_state_ttl")
HOP_COLUMNS = ("s_hops", "d_hops")
VARIANTS = ("V0", "V1", "V2", "V3", "V4")
CANDIDATES = ("V1", "V2", "V3", "V4")
BENIGN_SWAP = {"sttl": 31, "dttl": 29, "ct_state_ttl": 0}
EVAL_SETS = ("V_B", "V_B_P1", "V_B_P2", "V_A")

DEFAULT_CONFIG: Dict[str, Any] = {
    "seeds": (42, 43, 44, 45, 46),
    "threshold_seeds": (42, 43, 44),
    "eval_seed": 42,
    "t_r_target": 0.998,
    "recall_target": 0.995,
    "fpr_margin": 0.0025,
    "hop_drop_max": 0.02,
    "block": 10000,
    "window": 20000,
    "min_attacks": 50,
    "descriptive_windows": (5000, 50000),
    "descriptive_target": 0.995,
    "recal_fpr_gain": 0.0025,
    "recal_recall_gain": 0.005,
    "n_boot": 2000,
    "smoke": False,
}
SMOKE_OVERRIDES: Dict[str, Any] = {
    "seeds": (42, 43), "threshold_seeds": (42, 43), "block": 300, "window": 400, "min_attacks": 5,
    "descriptive_windows": (200, 800), "n_boot": 50, "smoke": True,
}

# Tên 43 feature của dataset v2 (split_manifest.feature_columns); chỉ dùng cho dữ liệu tổng hợp của --smoke.
FEATURES_V2 = (
    "sport", "dsport", "proto", "state", "dur", "sbytes", "dbytes", "sttl", "dttl", "sloss", "dloss", "service",
    "sload", "dload", "spkts", "dpkts", "swin", "dwin", "stcpb", "dtcpb", "smeansz", "dmeansz", "trans_depth",
    "res_bdy_len", "sjit", "djit", "sintpkt", "dintpkt", "tcprtt", "synack", "ackdat", "is_sm_ips_ports",
    "ct_state_ttl", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd", "ct_srv_src", "ct_srv_dst", "ct_dst_ltm",
    "ct_src_ltm", "ct_src_dport_ltm", "ct_dst_sport_ltm", "ct_dst_src_ltm",
)


# ---------------------------------------------------------------- feature biến thể (không đọc nhãn)

def ttl_to_hops(values: pd.Series) -> pd.Series:
    """Số hop suy ra: khoảng cách tới TTL khởi đầu chuẩn gần nhất >= t trong (32, 64, 128, 255).

    t <= 0 cho -1; ô trống giữ trống; giá trị không nguyên làm tròn xuống; t > 255 kẹp về 255.
    """
    numeric = pd.to_numeric(pd.Series(values), errors="raise").astype(float)
    floor = np.floor(numeric.to_numpy())
    floor = np.minimum(floor, 255.0)
    out = np.full(len(floor), np.nan)
    known = ~np.isnan(floor)
    out[known & (floor <= 0)] = -1.0
    positive = known & (floor > 0)
    hops = np.full(len(floor), np.nan)
    for initial in sorted(INITIAL_TTLS, reverse=True):
        candidate = initial - floor
        hops = np.where(positive & (candidate >= 0), candidate, hops)
    out[positive] = hops[positive]
    return pd.Series(out, index=numeric.index, name=getattr(values, "name", None))


def variant_specs(base: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    base = list(base)
    leaked = sorted(set(base) & set(tp.FORBIDDEN_FEATURES))
    if leaked:
        raise ValueError("Feature list chứa cột nhãn/định danh: " + ", ".join(leaked))
    missing = [c for c in TTL_ALL if c not in base]
    if missing:
        raise ValueError("Thiếu cột TTL: " + ", ".join(missing))
    replace = {"sttl": "s_hops", "dttl": "d_hops"}
    no_ttl = [c for c in base if c not in TTL_ALL]
    return {
        "V0": {"features": base, "hops": False, "desc": "DEC04 train lại, 43 feature"},
        "V1": {"features": [c for c in base if c not in TTL_RAW], "hops": False, "desc": "bỏ sttl, dttl"},
        "V2": {"features": [replace.get(c, c) for c in base], "hops": True,
               "desc": "sttl, dttl thay bằng s_hops, d_hops; giữ ct_state_ttl"},
        "V3": {"features": no_ttl, "hops": False, "desc": "bỏ sttl, dttl, ct_state_ttl"},
        "V4": {"features": no_ttl + list(HOP_COLUMNS), "hops": True, "desc": "V3 cộng s_hops, d_hops (phụ)"},
    }


def variant_frame(raw: pd.DataFrame, spec: Dict[str, Any]) -> pd.DataFrame:
    """Frame đúng feature list của biến thể; hop tính từ sttl/dttl thô (sau nhiễu nếu có)."""
    if spec["hops"]:
        out = raw.copy()
        out["s_hops"] = ttl_to_hops(raw["sttl"]).to_numpy()
        out["d_hops"] = ttl_to_hops(raw["dttl"]).to_numpy()
        return out.loc[:, spec["features"]]
    return raw.loc[:, spec["features"]]


# ---------------------------------------------------------------- train (recipe B, chỉ import)

def fit_variant(train_X: pd.DataFrame, train_y: np.ndarray, spec: Dict[str, Any], seeds: Sequence[int],
                log: Callable[[str], None] = lambda _m: None) -> Dict[str, Any]:
    frame = variant_frame(train_X, spec)
    preprocessor = Preprocessor(forbidden_columns=Preprocessor.EVENT_43_FORBIDDEN_COLUMNS)
    preprocessor.fit(frame)
    if list(preprocessor.feature_columns) != list(spec["features"]):
        raise ValueError("Preprocessor không giữ đúng feature list của biến thể")
    matrix = transform_for_model(preprocessor, frame, spec["features"])
    models, info = {}, {}
    for seed in seeds:
        t0 = time.time()
        model = estimator_pair(int(seed), 200)["baseline"]
        model.fit(matrix, np.asarray(train_y, dtype=int))
        models[int(seed)] = model
        info[str(seed)] = {"n_iter": int(getattr(model, "n_iter_", -1)), "fit_seconds": round(time.time() - t0, 2)}
        log(f"fit seed={seed} {info[str(seed)]}")
    return {"preprocessor": preprocessor, "models": models, "fit": info, "spec": spec}


def score_variant(fitted: Dict[str, Any], raw: pd.DataFrame, seed: int) -> np.ndarray:
    spec = fitted["spec"]
    matrix = transform_for_model(fitted["preprocessor"], variant_frame(raw, spec), spec["features"])
    model = fitted["models"][int(seed)]
    return np.asarray(model.predict_proba(matrix)[:, list(model.classes_).index(1)], dtype=float)


# ---------------------------------------------------------------- đo

def metrics(labels: np.ndarray, scores: np.ndarray, threshold: float) -> Optional[Dict[str, Any]]:
    labels = np.asarray(labels, dtype=int)
    if not len(labels):
        return None
    out = binary_metrics(labels, scores, threshold)
    cm = out["confusion_matrix"]
    out["alerts"] = cm["TP"] + cm["FP"]
    out["recall_wilson_95"] = tp.wilson(cm["TP"], cm["TP"] + cm["FN"])
    out["fpr_wilson_95"] = tp.wilson(cm["FP"], cm["FP"] + cm["TN"])
    return out


def counts(labels: np.ndarray, alerts: np.ndarray) -> Dict[str, Any]:
    labels, alerts = np.asarray(labels, dtype=int), np.asarray(alerts, dtype=bool)
    tp_, fn = int(np.sum((labels == 1) & alerts)), int(np.sum((labels == 1) & ~alerts))
    fp, tn = int(np.sum((labels == 0) & alerts)), int(np.sum((labels == 0) & ~alerts))
    return {"rows": int(len(labels)), "attacks": tp_ + fn, "benign": fp + tn, "TP": tp_, "FN": fn, "FP": fp, "TN": tn,
            "alerts": tp_ + fp, "recall": tp_ / (tp_ + fn) if tp_ + fn else None,
            "fpr": fp / (fp + tn) if fp + tn else None, "precision": tp_ / (tp_ + fp) if tp_ + fp else None}


def safe_threshold(scores: np.ndarray, labels: np.ndarray, target: float) -> Optional[float]:
    labels = np.asarray(labels, dtype=int)
    if not np.any(labels == 1):
        return None
    return float(max_recall_threshold(np.asarray(scores, dtype=float), labels, target))


def eval_masks(info: pd.DataFrame) -> Dict[str, np.ndarray]:
    half, period = info["half"].to_numpy(dtype=str), info["period"].to_numpy(dtype=str)
    return {"V_B": half == "V_B", "V_B_P1": (half == "V_B") & (period == "P1"),
            "V_B_P2": (half == "V_B") & (period == "P2"), "V_A": half == "V_A"}


def ttl_dependence(raw_vb: pd.DataFrame, labels: np.ndarray, base_scores: np.ndarray, threshold: float,
                   score_fn: Callable[[pd.DataFrame], np.ndarray], sttl_cut: float) -> Dict[str, Any]:
    base_alerts = base_scores >= threshold
    sttl = pd.to_numeric(raw_vb["sttl"], errors="coerce").fillna(-1).to_numpy(dtype=float)
    rule = sttl >= sttl_cut
    n_alerts = int(base_alerts.sum())
    out: Dict[str, Any] = {
        "sttl_rule_cut": sttl_cut,
        "alerts": n_alerts,
        "alerts_also_flagged_by_sttl_rule": int((base_alerts & rule).sum()),
        "ttl_rule_overlap": float((base_alerts & rule).sum() / n_alerts) if n_alerts else None,
        "alerts_with_sttl_below_cut": int((base_alerts & ~rule).sum()),
        "perturbations": {},
    }
    base_counts = counts(labels, base_alerts)
    perturbed = {"benign_swap_fixed": tp.swap_ttl(raw_vb, BENIGN_SWAP),
                 "hop_shift_both_-1": tp.shift_ttl(raw_vb, -1), "hop_shift_both_+1": tp.shift_ttl(raw_vb, 1)}
    for name, frame in perturbed.items():
        scores = score_fn(frame)
        alerts = scores >= threshold
        entry = counts(labels, alerts)
        entry["recall_drop"] = (base_counts["recall"] - entry["recall"]
                                if base_counts["recall"] is not None and entry["recall"] is not None else None)
        entry["alerts_vanished"] = int((base_alerts & ~alerts).sum())
        entry["alerts_vanished_share"] = float((base_alerts & ~alerts).sum() / n_alerts) if n_alerts else None
        entry["max_abs_score_change"] = float(np.max(np.abs(scores - base_scores))) if len(scores) else None
        out["perturbations"][name] = entry
    return out


# ---------------------------------------------------------------- hiệu chỉnh ngưỡng theo cửa sổ

def stream_order(info: pd.DataFrame, keep: np.ndarray) -> np.ndarray:
    """Chỉ số dòng (trong info) theo thứ tự luồng (stime, record_id); chỉ các dòng keep."""
    frame = pd.DataFrame({"idx": np.arange(len(info)), "stime": np.asarray(info["stime"], dtype=float),
                          "rid": info["record_id"].astype(str).to_numpy()})
    frame = frame.loc[np.asarray(keep, dtype=bool)]
    return frame.sort_values(["stime", "rid"], kind="mergesort")["idx"].to_numpy(dtype=np.int64)


def window_thresholds(order: np.ndarray, is_va: np.ndarray, labels: np.ndarray, scores: np.ndarray,
                      t_fixed: float, block: int, window: int, min_attacks: int, target: float,
                      delay_blocks: int = 0) -> Dict[str, Any]:
    """Ngưỡng theo khối: khối 0 dùng t_fixed; khối j >= 1 dùng max_recall_threshold trên `window` dòng V_A cuối
    cùng trước (đầu khối j - delay_blocks * block); thiếu attack (< min_attacks) thì giữ ngưỡng khối trước."""
    n = len(order)
    s_va = np.asarray(is_va, dtype=bool)[order]
    va_pos = np.flatnonzero(s_va)
    va_scores = np.asarray(scores, dtype=float)[order][va_pos]
    va_labels = np.asarray(labels, dtype=int)[order][va_pos]
    row_thr = np.empty(n, dtype=float)
    threshold = float(t_fixed)
    blocks = []
    for j in range(int(math.ceil(n / block)) if n else 0):
        start, end = j * block, min(n, (j + 1) * block)
        status, w_rows, w_att = "fixed_block0", 0, 0
        if j >= 1:
            cut = start - delay_blocks * block
            hi = int(np.searchsorted(va_pos, cut, side="left"))
            lo = max(0, hi - window)
            w_rows, w_att = hi - lo, int(va_labels[lo:hi].sum())
            if w_att >= min_attacks:
                threshold = float(max_recall_threshold(va_scores[lo:hi], va_labels[lo:hi], target))
                status = "recalibrated"
            else:
                status = "carried"
        row_thr[start:end] = threshold
        blocks.append({"block": j, "start": start, "end": end, "threshold": threshold, "status": status,
                       "window_rows": w_rows, "window_attacks": w_att})
    per_row = np.full(len(scores), np.nan)
    per_row[order] = row_thr
    block_of = np.full(len(scores), -1, dtype=np.int64)
    block_of[order] = np.arange(n) // block if n else np.arange(0)
    return {"per_row": per_row, "block_of": block_of, "blocks": blocks,
            "carried_blocks": sum(b["status"] == "carried" for b in blocks)}


def recal_compare(info: pd.DataFrame, labels: np.ndarray, scores: np.ndarray, keep: np.ndarray, t_fixed: float,
                  cfg: Dict[str, Any], with_descriptive: bool = True) -> Dict[str, Any]:
    """So ngưỡng cố định với cửa sổ trên V_B thuộc khối >= 1 của luồng `keep`."""
    order = stream_order(info, keep)
    is_va = info["half"].to_numpy(dtype=str) == "V_A"
    is_vb = info["half"].to_numpy(dtype=str) == "V_B"
    period = info["period"].to_numpy(dtype=str)
    primary = window_thresholds(order, is_va, labels, scores, t_fixed, cfg["block"], cfg["window"],
                                cfg["min_attacks"], cfg["t_r_target"])
    mask = is_vb & (primary["block_of"] >= 1)
    fixed_alerts = scores >= t_fixed
    window_alerts = scores >= np.nan_to_num(primary["per_row"], nan=np.inf)

    def pooled(alerts: np.ndarray) -> Dict[str, Any]:
        out = {"all": counts(labels[mask], alerts[mask])}
        for p in ("P1", "P2"):
            m = mask & (period == p)
            out[p] = counts(labels[m], alerts[m])
        return out

    policies: Dict[str, Any] = {"fixed": pooled(fixed_alerts), "window_primary": pooled(window_alerts)}
    if with_descriptive:
        variants = [(f"window_{w}", w, 0, cfg["t_r_target"]) for w in cfg["descriptive_windows"]]
        variants += [("window_delay1", cfg["window"], 1, cfg["t_r_target"]),
                     (f"window_target_{cfg['descriptive_target']}", cfg["window"], 0, cfg["descriptive_target"])]
        for name, w, delay, target in variants:
            res = window_thresholds(order, is_va, labels, scores, t_fixed, cfg["block"], w, cfg["min_attacks"],
                                    target, delay)
            policies[name] = pooled(scores >= np.nan_to_num(res["per_row"], nan=np.inf))
            policies[name]["carried_blocks"] = res["carried_blocks"]
        oracle = np.zeros(len(scores), dtype=bool)
        oracle_thr = {}
        for p in ("P1", "P2"):
            sel = is_va & (period == p) & np.asarray(keep, dtype=bool)
            thr = safe_threshold(scores[sel], labels[sel], cfg["t_r_target"])
            oracle_thr[p] = thr
            if thr is not None:
                oracle |= (period == p) & (scores >= thr)
        policies["period_oracle"] = pooled(oracle)
        policies["period_oracle"]["thresholds"] = oracle_thr
    policies["window_primary"]["carried_blocks"] = primary["carried_blocks"]

    block_rows = []
    for b in primary["blocks"]:
        in_block = (primary["block_of"] == b["block"])
        m = in_block & is_vb
        periods = sorted(set(period[in_block]))
        fx, wn = counts(labels[m], fixed_alerts[m]), counts(labels[m], window_alerts[m])
        block_rows.append({**b, "periods": "+".join(periods), "vb_attacks": fx["attacks"], "vb_benign": fx["benign"],
                           "tp_fixed": fx["TP"], "fp_fixed": fx["FP"], "tp_window": wn["TP"], "fp_window": wn["FP"]})
    fx, wn = policies["fixed"]["all"], policies["window_primary"]["all"]
    return {"t_fixed": float(t_fixed), "stream_rows": int(len(order)), "blocks": block_rows,
            "policies": policies, "eval_mask": mask, "fixed_alerts": fixed_alerts, "window_alerts": window_alerts,
            "window_minus_fixed": {
                "recall": (wn["recall"] - fx["recall"]) if wn["recall"] is not None and fx["recall"] is not None
                else None,
                "fpr": (wn["fpr"] - fx["fpr"]) if wn["fpr"] is not None and fx["fpr"] is not None else None}}


def recal_decision(v0: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    fx, wn = v0["policies"]["fixed"]["all"], v0["policies"]["window_primary"]["all"]
    if wn["recall"] is None or fx["recall"] is None or wn["fpr"] is None or fx["fpr"] is None:
        return {"recommend": False, "verdict": "không đủ dữ liệu để áp luật", "reason": "mẫu số bằng 0"}
    cond_recall = wn["recall"] >= cfg["recall_target"]
    cond_fpr = (fx["fpr"] - wn["fpr"]) >= cfg["recal_fpr_gain"]
    cond_rec_gain = (wn["recall"] - fx["recall"]) >= cfg["recal_recall_gain"] and \
        wn["fpr"] <= fx["fpr"] + cfg["recal_fpr_gain"]
    recommend = bool(cond_recall and (cond_fpr or cond_rec_gain))
    return {"recommend": recommend,
            "conditions": {"window_recall_ge_target": bool(cond_recall), "fpr_gain_ge_margin": bool(cond_fpr),
                           "recall_gain_with_fpr_ok": bool(cond_rec_gain)},
            "verdict": ("đề xuất thử hiệu chỉnh ngưỡng theo cửa sổ ở shadow" if recommend
                        else "không đề xuất hiệu chỉnh theo cửa sổ")}


# ---------------------------------------------------------------- luật chọn biến thể

def select_variant(results: Dict[str, Dict[str, Any]], cfg: Dict[str, Any]) -> Dict[str, Any]:
    seed = str(cfg["eval_seed"])
    v0_fpr = results["V0"]["seed_metrics"][seed]["V_B"]["fpr"]
    rows = []
    for name in CANDIDATES:
        if name not in results:
            continue
        r = results[name]
        vb = r["seed_metrics"][seed]["V_B"]
        seed_recalls = [r["seed_metrics"][s]["V_B"]["recall"] for s in r["seed_metrics"]]
        hop = r["ttl_dependence"]["perturbations"]["hop_shift_both_-1"]
        swap = r["ttl_dependence"]["perturbations"]["benign_swap_fixed"]
        checks = {
            "E1_recall": bool(vb["recall"] >= cfg["recall_target"]),
            "E2_fpr_vs_V0": bool(vb["fpr"] <= v0_fpr + cfg["fpr_margin"]),
            "E3_min_seed_recall": bool(min(seed_recalls) >= cfg["recall_target"]),
            "E4_hop_minus1_drop": bool(hop["recall_drop"] is not None and hop["recall_drop"] < cfg["hop_drop_max"]),
        }
        rows.append({"variant": name, "features": len(r["features"]), "recall_V_B": vb["recall"],
                     "fpr_V_B": vb["fpr"], "min_seed_recall": min(seed_recalls),
                     "hop_minus1_drop": hop["recall_drop"], "benign_swap_recall": swap["recall"],
                     "checks": checks, "eligible": all(checks.values())})
    eligible = [r for r in rows if r["eligible"]]
    eligible.sort(key=lambda r: (-(r["benign_swap_recall"] or 0.0), r["fpr_V_B"], r["features"]))
    chosen = eligible[0]["variant"] if eligible else None
    verdict = (f"đề xuất B cân nhắc {chosen} cho shadow (cổng R1-R6 của data/protocols/model-promotion.v1.json)"
               if chosen else "không biến thể nào đủ điều kiện; giữ DEC04")
    return {"V0_fpr_V_B": v0_fpr, "rows": rows, "eligible_ranked": [r["variant"] for r in eligible],
            "chosen": chosen, "verdict": verdict,
            "note": "V_B dùng cho luật chọn nên số V_B của biến thể được chọn lạc quan; bước kiểm tiếp theo là "
                    "shadow và cổng R1-R6."}


# ---------------------------------------------------------------- chạy lõi (dữ liệu trong bộ nhớ)

def run_core(data: Dict[str, Any], cfg: Dict[str, Any], output_dir: Path,
             dec04_scorer: Optional[Callable[[pd.DataFrame], np.ndarray]] = None,
             meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    progress = output_dir / "progress.log"

    def log(message: str) -> None:
        with progress.open("a", encoding="utf-8") as stream:
            stream.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n")

    tr_X, tr_i = data["train_X"], data["train_info"]
    va_X, va_i = data["validation_X"], data["validation_info"].reset_index(drop=True)
    base = list(tr_X.columns)
    specs = variant_specs(base)
    tr_y = tr_i["label"].to_numpy(dtype=int)
    labels = va_i["label"].to_numpy(dtype=int)
    cats = va_i["attack_cat"].to_numpy(dtype=str)
    masks = eval_masks(va_i)
    vb = masks["V_B"]
    known = va_i["period"].to_numpy(dtype=str) != "unknown"
    vb_raw = va_X.loc[vb].reset_index(drop=True)

    train_sttl = pd.to_numeric(tr_X["sttl"], errors="coerce").fillna(-1).to_numpy(dtype=float)
    sttl_cut = float(max_recall_threshold(train_sttl, tr_y, cfg["t_r_target"]))
    log(f"sttl_rule_cut={sttl_cut}")

    results: Dict[str, Dict[str, Any]] = {}
    eval_scores: Dict[str, np.ndarray] = {}
    recal: Dict[str, Dict[str, Any]] = {}
    for name in VARIANTS:
        spec = specs[name]
        log(f"variant_start {name} features={len(spec['features'])}")
        fitted = fit_variant(tr_X, tr_y, spec, cfg["seeds"], log)
        seed_scores = {int(s): score_variant(fitted, va_X, s) for s in cfg["seeds"]}
        per_seed_tr = {str(s): safe_threshold(seed_scores[int(s)][masks["V_A"]], labels[masks["V_A"]],
                                              cfg["t_r_target"]) for s in cfg["threshold_seeds"]}
        t_r = min(v for v in per_seed_tr.values() if v is not None)
        seed_metrics = {str(s): {k: metrics(labels[m], seed_scores[s][m], t_r) for k, m in masks.items()}
                        for s in seed_scores}
        s42 = seed_scores[int(cfg["eval_seed"])]
        flags = (s42 >= t_r).astype(int)
        recalls = [seed_metrics[s]["V_B"]["recall"] for s in seed_metrics]
        fprs = [seed_metrics[s]["V_B"]["fpr"] for s in seed_metrics]
        aps = [seed_metrics[s]["V_B"]["average_precision"] for s in seed_metrics]
        results[name] = {
            "desc": spec["desc"], "features": spec["features"], "t_R": t_r, "t_R_per_seed_on_V_A": per_seed_tr,
            "fit": fitted["fit"], "seed_metrics": seed_metrics,
            "seed_summary_V_B": {
                "recall": {"mean": float(np.mean(recalls)), "min": float(min(recalls)), "max": float(max(recalls))},
                "fpr": {"mean": float(np.mean(fprs)), "min": float(min(fprs)), "max": float(max(fprs))},
                "average_precision": {"mean": float(np.mean(aps)), "min": float(min(aps)), "max": float(max(aps))}},
            "by_attack_cat_V_B": attack_recall_slices(labels[vb], flags[vb], cats[vb]),
            "ttl_dependence": ttl_dependence(
                vb_raw, labels[vb], s42[vb], t_r,
                lambda frame, f=fitted: score_variant(f, frame, cfg["eval_seed"]), sttl_cut),
        }
        eval_scores[name] = s42
        recal[name] = recal_compare(va_i, labels, s42, known, t_r, cfg)
        log(f"variant_done {name} t_R={t_r}")

    # Bundle DEC04 (đối chiếu, kiểm tái lập V0)
    reproduction: Dict[str, Any] = {"V0_t_R": results["V0"]["t_R"], "DEC04_t_R": T_R_DEC04,
                                    "V0_t_R_abs_diff": abs(results["V0"]["t_R"] - T_R_DEC04)}
    v0_at_dec04 = counts(labels[vb], eval_scores["V0"][vb] >= T_R_DEC04)
    reproduction["V0_seed42_V_B_at_DEC04_t_R"] = {k: v0_at_dec04[k] for k in ("TP", "FN", "FP")}
    reproduction["expected_DEC04_V_B"] = DEC04_V_B_EXPECTED
    reproduction["V0_matches_expected_counts"] = all(v0_at_dec04[k] == v for k, v in DEC04_V_B_EXPECTED.items())
    reproduction["sttl_rule_cut"] = sttl_cut
    reproduction["sttl_rule_cut_expected"] = STTL_RULE_EXPECTED
    bundle_block = None
    if dec04_scorer is not None:
        log("bundle_score")
        b_scores = np.asarray(dec04_scorer(va_X), dtype=float)
        reproduction["V0_seed42_vs_bundle_max_abs_score_diff"] = float(np.max(np.abs(b_scores - eval_scores["V0"])))
        b_counts = counts(labels[vb], b_scores[vb] >= T_R_DEC04)
        reproduction["bundle_V_B_at_DEC04_t_R"] = {k: b_counts[k] for k in ("TP", "FN", "FP")}
        reproduction["bundle_matches_expected_counts"] = all(b_counts[k] == v for k, v in DEC04_V_B_EXPECTED.items())
        bundle_block = {"metrics": {k: metrics(labels[m], b_scores[m], T_R_DEC04) for k, m in masks.items()},
                        "recal": recal_compare(va_i, labels, b_scores, known, T_R_DEC04, cfg, with_descriptive=False)}
        eval_scores["DEC04_bundle"] = b_scores

    # CI cụm time15 trên V_B (seed 42, t_R của từng biến thể)
    log("cluster_ci")
    vb_info = pd.DataFrame({"period": va_i.loc[vb, "period"].to_numpy(dtype=str),
                            "stime": np.asarray(va_i.loc[vb, "stime"], dtype=float)})
    cc = cluster_codes(vb_info, "time15")
    alerts = {name: eval_scores[name][vb] >= results[name]["t_R"] for name in VARIANTS}
    cluster_variants = cluster_bootstrap(labels[vb], alerts, cc, reference="V0", n_boot=cfg["n_boot"], seed=42)
    cluster_recal = {}
    for name in VARIANTS:
        r = recal[name]
        m = r["eval_mask"]
        info_m = pd.DataFrame({"period": va_i.loc[m, "period"].to_numpy(dtype=str),
                               "stime": np.asarray(va_i.loc[m, "stime"], dtype=float)})
        cluster_recal[name] = cluster_bootstrap(
            labels[m], {"fixed": r["fixed_alerts"][m], "window": r["window_alerts"][m]},
            cluster_codes(info_m, "time15"), reference="fixed", n_boot=cfg["n_boot"], seed=42)

    # Nhánh S1: train P1 -> chạy P2 (mô tả, như #126)
    log("shift_arm_start")
    shift: Dict[str, Any] = {}
    p1_train = (tr_i["period"].to_numpy(dtype=str) == "P1")
    period = va_i["period"].to_numpy(dtype=str)
    is_va = va_i["half"].to_numpy(dtype=str) == "V_A"
    p2_rows = period == "P2"
    for name in VARIANTS:
        spec = specs[name]
        if p1_train.sum() == 0 or tr_y[p1_train].sum() == 0:
            shift[name] = {"status": "bỏ qua: train ∩ P1 không có attack"}
            continue
        fitted = fit_variant(tr_X.loc[p1_train].reset_index(drop=True), tr_y[p1_train], spec,
                             (cfg["eval_seed"],), log)
        sc = score_variant(fitted, va_X, cfg["eval_seed"])
        sel = is_va & (period == "P1")
        t_p1 = safe_threshold(sc[sel], labels[sel], cfg["t_r_target"])
        if t_p1 is None:
            shift[name] = {"status": "bỏ qua: V_A ∩ P1 không có attack"}
            continue
        comp = recal_compare(va_i, labels, sc, p2_rows, t_p1, cfg, with_descriptive=False)
        vbp2 = vb & p2_rows
        shift[name] = {
            "t_fixed_from_V_A_P1": t_p1,
            "threshold_needed_V_B_P2_recall_0.995": safe_threshold(sc[vbp2], labels[vbp2], 0.995),
            "fixed_all_V_B_P2": counts(labels[vbp2], sc[vbp2] >= t_p1),
            "fixed_blocks_ge1": comp["policies"]["fixed"]["all"],
            "window_blocks_ge1": comp["policies"]["window_primary"]["all"],
            "window_carried_blocks": comp["policies"]["window_primary"]["carried_blocks"],
            "window_minus_fixed": comp["window_minus_fixed"],
            "blocks": comp["blocks"],
        }
        log(f"shift_done {name}")

    selection = select_variant(results, cfg)
    recal_out = {name: {k: v for k, v in r.items() if k not in ("eval_mask", "fixed_alerts", "window_alerts")}
                 for name, r in recal.items()}
    report = {
        **(meta or {}),
        "protocol": str(PROTOCOL_PATH),
        "protocol_sha256": tp.sha256_file(ROOT / PROTOCOL_PATH) if (ROOT / PROTOCOL_PATH).is_file() else None,
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "smoke": bool(cfg["smoke"]),
        "status": "đề xuất, chờ B duyệt" if not cfg["smoke"] else "smoke: dữ liệu tổng hợp, không phải kết quả",
        "test_split_accessed": False,
        "config": {k: (list(v) if isinstance(v, tuple) else v) for k, v in cfg.items()},
        "counts": {
            "train_rows": int(len(tr_i)), "train_attacks": int(tr_y.sum()),
            "train_P1_rows": int(p1_train.sum()), "train_P1_attacks": int(tr_y[p1_train].sum()),
            "validation_rows": int(len(va_i)),
            "unknown_period_rows_validation": int((~known).sum()),
            "by_set": {k: {"rows": int(m.sum()), "attacks": int(labels[m].sum())} for k, m in masks.items()},
        },
        "variants": results,
        "variant_selection": selection,
        "reproduction_checks": reproduction,
        "dec04_bundle": ({"metrics": bundle_block["metrics"],
                          "recal": {k: v for k, v in bundle_block["recal"].items()
                                    if k not in ("eval_mask", "fixed_alerts", "window_alerts")}}
                         if bundle_block else None),
        "cluster_ci_time15_V_B": cluster_variants,
        "threshold_recalibration": recal_out,
        "threshold_recalibration_cluster_ci_time15": cluster_recal,
        "threshold_recalibration_decision_V0": recal_decision(recal["V0"], cfg),
        "shift_arm_S1": shift,
        "ood_testbed": "chưa có (#190); không thuộc lần chạy này",
        "environment": tp.environment(),
    }
    (output_dir / "ttl-ablation-recal.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    write_blocks_csv(output_dir / "recal-blocks.csv", recal_out, report.get("dec04_bundle"))
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    log("done")
    return report


def write_blocks_csv(path: Path, recal: Dict[str, Any], bundle: Optional[Dict[str, Any]]) -> None:
    fields = ["model", "block", "start", "end", "periods", "threshold", "status", "window_rows", "window_attacks",
              "vb_attacks", "vb_benign", "tp_fixed", "fp_fixed", "tp_window", "fp_window"]
    sources = list(recal.items()) + ([("DEC04_bundle", bundle["recal"])] if bundle else [])
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for name, r in sources:
            for row in r["blocks"]:
                writer.writerow({"model": name, **{k: row[k] for k in fields if k != "model"}})


# ---------------------------------------------------------------- báo cáo

def _pct(value: Optional[float], digits: int = 2) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def _ci(interval: Optional[Sequence[float]], digits: int = 2) -> str:
    return "-" if not interval else f"[{100 * interval[0]:.{digits}f}; {100 * interval[1]:.{digits}f}]"


def _num(value: Optional[float], digits: int = 4) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def _pts(value: Optional[float], digits: int = 2) -> str:
    return "-" if value is None else f"{100 * value:+.{digits}f}"


def summary_markdown(report: Dict[str, Any]) -> str:
    res, sel = report["variants"], report["variant_selection"]
    seed = str(report["config"]["eval_seed"])
    lines = [
        "# Ablation TTL và hiệu chỉnh ngưỡng theo cửa sổ (đề xuất, chờ B duyệt)",
        "",
        f"Protocol `{report['protocol']}` (sha256 `{report['protocol_sha256']}`), commit `{report.get('code_commit')}`. "
        "Chỉ train và validation; không mở test. Trạng thái: " + report["status"] + ".",
        "",
        f"## Q1. Luật chọn biến thể: **{sel['verdict']}**",
        "",
        "| Biến thể | Feature | t_R | Recall V_B (seed 42) | FPR V_B | E1 | E2 | E3 | E4 | Đủ điều kiện |",
        "|---|---:|---:|---|---|---|---|---|---|---|",
    ]
    for row in sel["rows"]:
        c = row["checks"]
        lines.append(f"| {row['variant']} | {row['features']} | {_num(res[row['variant']]['t_R'], 6)} | "
                     f"{_pct(row['recall_V_B'])} | {_pct(row['fpr_V_B'], 3)} | "
                     + " | ".join("đạt" if c[k] else "không" for k in sorted(c)) +
                     f" | {'có' if row['eligible'] else 'không'} |")
    lines += ["", "E1 recall >= 0,995; E2 FPR <= FPR V0 + 0,25 điểm; E3 min recall qua seed >= 0,995; "
              "E4 drop recall dưới hop -1 < 2 điểm. " + sel["note"], "",
              "## Chất lượng trên validation (seed 42, tại t_R của biến thể)", "",
              "| Biến thể | Recall V_B (TP/attack) [Wilson] | FPR V_B (FP/benign) [Wilson] | AP | PR-AUC | Recall P1 | "
              "Recall P2 | FPR P1 | FPR P2 | Alert | Recall 5 seed (min-max) | AP 5 seed (min-max) |",
              "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|"]
    for name, r in res.items():
        m = r["seed_metrics"][seed]
        v, p1, p2 = m["V_B"], m["V_B_P1"], m["V_B_P2"]
        cm = v["confusion_matrix"]
        ss = r["seed_summary_V_B"]
        lines.append(
            f"| {name} | {_pct(v['recall'])} ({cm['TP']}/{cm['TP'] + cm['FN']}) {_ci(v['recall_wilson_95'])} | "
            f"{_pct(v['fpr'], 3)} ({cm['FP']}/{cm['FP'] + cm['TN']}) {_ci(v['fpr_wilson_95'], 3)} | "
            f"{_num(v['average_precision'])} | {_num(v['pr_auc_trapezoid'])} | "
            f"{_pct(p1['recall'] if p1 else None)} | {_pct(p2['recall'] if p2 else None)} | "
            f"{_pct(p1['fpr'] if p1 else None, 3)} | {_pct(p2['fpr'] if p2 else None, 3)} | {v['alerts']} | "
            f"{_pct(ss['recall']['min'])}-{_pct(ss['recall']['max'])} | "
            f"{_num(ss['average_precision']['min'])}-{_num(ss['average_precision']['max'])} |")
    if report.get("dec04_bundle"):
        bm = report["dec04_bundle"]["metrics"]
        v, p1, p2 = bm["V_B"], bm["V_B_P1"], bm["V_B_P2"]
        cm = v["confusion_matrix"]
        lines.append(f"| bundle DEC04 (t_R {T_R_DEC04}) | {_pct(v['recall'])} ({cm['TP']}/{cm['TP'] + cm['FN']}) | "
                     f"{_pct(v['fpr'], 3)} ({cm['FP']}/{cm['FP'] + cm['TN']}) | {_num(v['average_precision'])} | "
                     f"{_num(v['pr_auc_trapezoid'])} | {_pct(p1['recall'])} | {_pct(p2['recall'])} | "
                     f"{_pct(p1['fpr'], 3)} | {_pct(p2['fpr'], 3)} | {v['alerts']} | - | - |")
    cci = report["cluster_ci_time15_V_B"]["models"]
    lines += ["", "CI cụm time15 (V_B, seed 42; hiệu so với V0, điểm %):", "",
              "| Biến thể | Recall CI | FPR CI | dRecall vs V0 | dFPR vs V0 |", "|---|---|---|---|---|"]
    for name, e in cci.items():
        lines.append(f"| {name} | {_ci(e['recall_ci_95'])} | {_ci(e['fpr_ci_95'], 3)} | "
                     f"{_ci(e.get('diff_recall_vs_ref_ci_95'))} | {_ci(e.get('diff_fpr_vs_ref_ci_95'), 3)} |")
    lines += ["", "## Phụ thuộc TTL (V_B, seed 42, tại t_R)", "",
              f"Luật R_sttl: sttl >= {report['reproduction_checks']['sttl_rule_cut']} (chọn trên train).", "",
              "| Biến thể | Alert cũng bị R_sttl bắt | Alert có sttl dưới ngưỡng | Recall khi TTL benign 31/29/0 | "
              "Alert biến mất khi TTL benign | Drop recall hop -1 | Drop recall hop +1 |",
              "|---|---|---:|---:|---:|---:|---:|"]
    for name, r in res.items():
        d = r["ttl_dependence"]
        pt = d["perturbations"]
        lines.append(f"| {name} | {_pct(d['ttl_rule_overlap'])} ({d['alerts_also_flagged_by_sttl_rule']}/{d['alerts']}) | "
                     f"{d['alerts_with_sttl_below_cut']} | {_pct(pt['benign_swap_fixed']['recall'])} | "
                     f"{_pct(pt['benign_swap_fixed']['alerts_vanished_share'])} | "
                     f"{_pts(pt['hop_shift_both_-1']['recall_drop'])} | {_pts(pt['hop_shift_both_+1']['recall_drop'])} |")
    cats = [row["attack_cat"] for row in res["V0"]["by_attack_cat_V_B"]]
    lines += ["", "## Recall theo attack_cat trên V_B (seed 42, TP/support)", "",
              "| Biến thể | " + " | ".join(cats) + " |", "|---|" + "---|" * len(cats)]
    for name, r in res.items():
        rows = {row["attack_cat"]: row for row in r["by_attack_cat_V_B"]}
        lines.append(f"| {name} | " + " | ".join(
            f"{rows[c]['TP']}/{rows[c]['samples']} {_ci(rows[c]['recall_wilson_95'], 1)}" if c in rows else "-"
            for c in cats) + " |")
    dec = report["threshold_recalibration_decision_V0"]
    lines += ["", f"## Q2. Hiệu chỉnh ngưỡng theo cửa sổ: **{dec['verdict']}** (luật áp trên V0)", "",
              "V_B thuộc khối >= 1 của luồng validation theo thời gian. Cửa sổ chính: "
              f"{report['config']['window']} dòng V_A gần nhất, khối {report['config']['block']} dòng, "
              f"tối thiểu {report['config']['min_attacks']} attack, mục tiêu recall {report['config']['t_r_target']}.", "",
              "| Model | Chính sách | Recall | FPR | Alert | Recall P1 | Recall P2 | FPR P1 | FPR P2 | Khối giữ ngưỡng |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    recal_sources = list(report["threshold_recalibration"].items())
    if report.get("dec04_bundle"):
        recal_sources.append(("bundle DEC04", report["dec04_bundle"]["recal"]))
    for name, r in recal_sources:
        for pol, e in r["policies"].items():
            a, p1, p2 = e["all"], e["P1"], e["P2"]
            lines.append(f"| {name} | {pol} | {_pct(a['recall'])} | {_pct(a['fpr'], 3)} | {a['alerts']} | "
                         f"{_pct(p1['recall'])} | {_pct(p2['recall'])} | {_pct(p1['fpr'], 3)} | {_pct(p2['fpr'], 3)} | "
                         f"{e.get('carried_blocks', '-')} |")
    lines += ["", "CI cụm time15 của hiệu window - fixed (điểm %):", "",
              "| Model | dRecall | dFPR |", "|---|---|---|"]
    for name, c in report["threshold_recalibration_cluster_ci_time15"].items():
        e = c["models"]["window"]
        lines.append(f"| {name} | {_ci(e.get('diff_recall_vs_ref_ci_95'))} | {_ci(e.get('diff_fpr_vs_ref_ci_95'), 3)} |")
    lines += ["", "## Nhánh S1 (mô tả): train P1, chạy P2", "",
              "| Biến thể | Ngưỡng từ V_A P1 | Ngưỡng cần (recall 0,995 trên V_B P2) | Recall P2 cố định (toàn bộ) | "
              "FPR P2 cố định (toàn bộ) | Recall cố định khối>=1 | FPR cố định khối>=1 | Recall cửa sổ | FPR cửa sổ |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, s in report["shift_arm_S1"].items():
        if "status" in s:
            lines.append(f"| {name} | {s['status']} | | | | | | | |")
            continue
        lines.append(f"| {name} | {_num(s['t_fixed_from_V_A_P1'], 4)} | "
                     f"{_num(s['threshold_needed_V_B_P2_recall_0.995'], 4)} | {_pct(s['fixed_all_V_B_P2']['recall'])} | "
                     f"{_pct(s['fixed_all_V_B_P2']['fpr'], 3)} | {_pct(s['fixed_blocks_ge1']['recall'])} | "
                     f"{_pct(s['fixed_blocks_ge1']['fpr'], 3)} | {_pct(s['window_blocks_ge1']['recall'])} | "
                     f"{_pct(s['window_blocks_ge1']['fpr'], 3)} |")
    rc = report["reproduction_checks"]
    lines += ["", "## Kiểm tái lập", "",
              f"- t_R V0 tính lại: {rc['V0_t_R']} (DEC04 {rc['DEC04_t_R']}, chênh {rc['V0_t_R_abs_diff']:.3g}).",
              f"- V0 seed 42 tại t_R DEC04 trên V_B: {rc['V0_seed42_V_B_at_DEC04_t_R']} (kỳ vọng "
              f"{rc['expected_DEC04_V_B']}, khớp: {rc['V0_matches_expected_counts']}).",
              f"- Ngưỡng luật sttl chọn trên train: {rc['sttl_rule_cut']} (simple-rule-baseline: {rc['sttl_rule_cut_expected']}).",
              ]
    if "V0_seed42_vs_bundle_max_abs_score_diff" in rc:
        lines += [f"- V0 seed 42 so với bundle DEC04: chênh score lớn nhất {rc['V0_seed42_vs_bundle_max_abs_score_diff']:.3g}; "
                  f"bundle trên V_B {rc['bundle_V_B_at_DEC04_t_R']} (khớp: {rc['bundle_matches_expected_counts']})."]
    lines += ["", "Đếm: " + json.dumps(report["counts"], ensure_ascii=False), ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- dữ liệu

def load_real(dataset_root: Path) -> Dict[str, Any]:
    """Train/validation qua loader của #158 (kiểm hash), thêm stime số cho luồng và cụm. Không mở test."""
    data = tp.load_inputs(dataset_root)
    meta = pd.read_csv(dataset_root / "validation_metadata.csv", usecols=["record_id", "stime"], dtype="string",
                       keep_default_na=False)
    info = data["validation_info"]
    if not meta["record_id"].astype(str).reset_index(drop=True).equals(info["record_id"].astype(str)):
        raise ValueError("validation_metadata không thẳng hàng với validation_info")
    info["stime"] = pd.to_numeric(meta["stime"].str.strip(), errors="coerce").to_numpy(dtype=float)
    return data


def make_synthetic(n_train: int = 3000, n_val: int = 2400, seed: int = 0) -> Dict[str, Any]:
    """Dữ liệu tổng hợp nhỏ đúng 43 cột của dataset v2, chỉ để smoke test. Không phải UNSW-NB15."""
    rng = np.random.default_rng(seed)
    cats = np.array(["Exploits", "Fuzzers", "DoS", "Reconnaissance", "Generic"])
    p1_start, p2_start = 1421884800.0, 1424131200.0  # 2015-01-22 và 2015-02-17 UTC

    def block(n: int, offset: int) -> Dict[str, Any]:
        label = (rng.random(n) < 0.12).astype(int)
        frame = pd.DataFrame({c: rng.random(n) for c in FEATURES_V2})
        frame["proto"] = rng.choice(["tcp", "udp", "icmp"], size=n)
        frame["state"] = rng.choice(["FIN", "CON", "INT"], size=n)
        frame["service"] = rng.choice(["-", "http", "dns"], size=n)
        frame["sport"] = rng.integers(1024, 65535, size=n)
        frame["dsport"] = rng.choice([80, 53, 21, 443], size=n)
        frame["sttl"] = np.where(label == 1, rng.choice([62, 254], size=n), rng.choice([31, 31, 31, 254], size=n))
        frame["dttl"] = np.where(label == 1, 252, rng.choice([29, 0], size=n))
        frame["ct_state_ttl"] = np.where(label == 1, rng.choice([1, 2], size=n), 0)
        frame["sbytes"] = rng.normal(500, 100, size=n) + 400 * label
        frame["dur"] = rng.exponential(1.0, size=n) + 0.5 * label
        period = rng.random(n) < 0.5
        stime = np.where(period, p1_start, p2_start) + rng.uniform(0, 86400, size=n)
        rids = np.array([f"syn-{offset + i}" for i in range(n)])
        info = pd.DataFrame({"record_id": rids, "label": label,
                             "attack_cat": np.where(label == 1, rng.choice(cats, size=n), "Normal"),
                             "period": tp.period_of(pd.Series(stime.astype(int).astype(str)))})
        return {"X": frame.loc[:, list(FEATURES_V2)], "info": info, "stime": stime}

    tr, va = block(n_train, 0), block(n_val, n_train)
    va["info"]["half"] = tp.validation_half(va["info"]["record_id"])
    va["info"]["stime"] = va["stime"]
    return {"train_X": tr["X"], "train_info": tr["info"], "validation_X": va["X"], "validation_info": va["info"]}


def config(smoke: bool) -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if smoke:
        cfg.update(SMOKE_OVERRIDES)
    return cfg


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-root", type=Path)
    parser.add_argument("--bundle", type=Path, help="Bundle DEC04 seed 42 (đối chiếu, kiểm tái lập V0)")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--commit", default=None)
    parser.add_argument("--restore-crlf", action="store_true",
                        help="Khôi phục CRLF trên bản sao bundle, chỉ khi hash sau khôi phục khớp manifest")
    parser.add_argument("--smoke", "--dry-run", dest="smoke", action="store_true",
                        help="Chạy trên dữ liệu tổng hợp nhỏ để kiểm code; không phải kết quả thí nghiệm")
    args = parser.parse_args(argv)
    cfg = config(args.smoke)
    meta = {"code_commit": args.commit or tp.git_commit()}
    if args.smoke:
        report = run_core(make_synthetic(), cfg, args.output_dir, meta=meta)
    else:
        if args.dataset_root is None or args.bundle is None:
            parser.error("--dataset-root và --bundle bắt buộc khi không dùng --smoke")
        from ml.adapter import PredictionAdapter

        bundle_dir, bundle_restore = args.bundle, None
        if args.restore_crlf:
            bundle_dir = args.output_dir / "bundle-restored"
            bundle_restore = tp.restore_crlf_if_matches(args.bundle, bundle_dir)
        adapter = PredictionAdapter(bundle_dir, threshold_override=T_R_DEC04)
        base = list(adapter.event_feature_columns)
        if len(base) != 43 or list(adapter.model_feature_columns) != base:
            raise ValueError("Bundle DEC04 phải có 43 feature, model features trùng event features")
        meta.update({"dataset_manifest_sha256": tp.sha256_file(args.dataset_root / "split_manifest.json"),
                     "bundle_restore": bundle_restore,
                     "bundle_manifest_sha256": tp.sha256_file(bundle_dir / "manifest.json")})
        data = load_real(args.dataset_root)
        if list(data["train_X"].columns) != base:
            raise ValueError("Thứ tự feature của dataset khác bundle DEC04")
        report = run_core(data, cfg, args.output_dir,
                          dec04_scorer=lambda frame: adapter.predict_proba_df(frame.loc[:, base]).to_numpy(dtype=float),
                          meta=meta)
    print(json.dumps({"smoke": report["smoke"], "variant_selection": report["variant_selection"]["verdict"],
                      "recal_V0": report["threshold_recalibration_decision_V0"]["verdict"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
