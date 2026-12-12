"""Case và ngân sách review offline: ngưỡng cố định t_R so với bộ điều chỉnh ngưỡng online (chỉ evaluator).

Protocol: data/protocols/case-review-budget-offline.v1.json (khai báo trước). Chỉ validation, không mở test,
không train, không chấm lại model. Case = khóa host + cửa sổ 5 phút (gom bằng evaluation/alert_grouping.py).
Chu kỳ ngân sách 15 phút. Bước gom và bộ điều chỉnh chỉ nhận score và cột host/thời gian; nhãn chỉ dùng sau đó
để đo. Ngân sách chỉ quyết định thứ tự review: mọi alert (score >= t_R) vẫn lưu và xem được. Output không chứa IP.

    python -m evaluation.case_review_budget --raw-root RAW --output-dir OUT
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from evaluation.alert_grouping import group_codes, key_values
from evaluation.base_rate_precision import (DEFAULT_GROUND_TRUTH, DEFAULT_IDS, DEFAULT_SCORES, REPO_ROOT, T_R,
                                            check_inputs, git_commit, load_validation, read_raw_columns,
                                            sha256_file)

PROTOCOL = "data/protocols/case-review-budget-offline.v1.json"
T_H = 0.9496288076093665
CYCLE_SECONDS = 900
WINDOW_MINUTES = 5
WINDOW_SECONDS = 60 * WINDOW_MINUTES
CASE_DEFS: Dict[str, str] = {"src_5m": "src", "pair_5m": "pair"}
PRIMARY_CASE_DEF = "src_5m"
BUDGET_QUANTILES = (50, 75, 90)
ETA_GRID: Dict[str, Sequence[float]] = {"add": (0.002, 0.005, 0.01, 0.02, 0.05), "mul": (0.05, 0.1, 0.2, 0.5, 1.0)}
CONTROLLERS = ("add", "mul")
START_MODES = ("cold", "warm")
SPIKE_QUANTILE = 90
SEGMENTS = ("E1", "E2", "evaluation")
CURVE_THRESHOLDS: Sequence[float] = tuple([T_R] + [round(0.62 + 0.01 * i, 2) for i in range(33)] + [T_H])
EPS = 1e-12


# ---------------------------------------------------------------- chu kỳ và case (không dùng nhãn)

def assign_cycles(stime: np.ndarray, period: np.ndarray) -> Tuple[np.ndarray, pd.DataFrame]:
    """Chu kỳ = bin epoch 15 phút; mỗi đợt từ bin sớm nhất đến bin muộn nhất. Nửa đầu P1 là calibration.

    Trả về chỉ số chu kỳ cho từng flow (-1 nếu không có đợt) và bảng chu kỳ theo thứ tự thời gian."""
    stime = np.asarray(stime, dtype=float)
    period = np.asarray(period).astype(str)
    bins = np.floor(stime / CYCLE_SECONDS)
    rows = []
    for name in ("P1", "P2"):
        mask = (period == name) & ~np.isnan(bins)
        if not mask.any():
            continue
        first, last = int(bins[mask].min()), int(bins[mask].max())
        for b in range(first, last + 1):
            rows.append({"period": name, "bin": b})
    cycles = pd.DataFrame(rows, columns=["period", "bin"])
    n_p1 = int(np.sum(cycles.period == "P1"))
    calibration = n_p1 // 2
    segment = []
    p1_seen = 0
    for per in cycles.period:
        if per == "P1":
            segment.append("calibration" if p1_seen < calibration else "E1")
            p1_seen += 1
        else:
            segment.append("E2")
    cycles["segment"] = segment
    cycles["cycle"] = np.arange(len(cycles), dtype=np.int64)
    cycles["start_utc"] = pd.to_datetime(cycles.bin * CYCLE_SECONDS, unit="s", utc=True).dt.strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    lookup = {(p, b): c for p, b, c in zip(cycles.period, cycles.bin, cycles.cycle)}
    cycle_of = np.array([lookup.get((p, int(b)) if not np.isnan(b) else None, -1) for p, b in zip(period, bins)],
                        dtype=np.int64)
    return cycle_of, cycles


def case_structure(hosts: pd.DataFrame, key: str) -> Dict[str, np.ndarray]:
    """Mã case (khóa + cửa sổ 5 phút), mã khóa và chỉ số cửa sổ cho từng flow. Chỉ nhận srcip/dstip/stime."""
    codes = group_codes(hosts, key, WINDOW_MINUTES)
    key_codes, _ = pd.factorize(key_values(hosts, key).reset_index(drop=True), sort=False)
    seconds = pd.to_numeric(hosts["stime"].astype("string").str.strip(), errors="coerce").to_numpy(dtype=float)
    window = np.floor(seconds / WINDOW_SECONDS)
    return {"case": codes.astype(np.int64), "key": key_codes.astype(np.int64), "window": window}


@dataclass
class CycleCases:
    """Flow có score >= t_R trong một chu kỳ: mã case và score (đã sắp theo mã case)."""
    case: np.ndarray
    score: np.ndarray


def cycle_alert_cases(cycle_of: np.ndarray, case: np.ndarray, score: np.ndarray, n_cycles: int,
                      floor: float = T_R) -> List[CycleCases]:
    out = []
    alert = score >= floor
    for c in range(n_cycles):
        m = alert & (cycle_of == c)
        order = np.argsort(case[m], kind="mergesort")
        out.append(CycleCases(case[m][order], score[m][order]))
    return out


def cases_at(cc: CycleCases, threshold: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Case tồn tại tại ngưỡng: mã, score lớn nhất, số flow (chỉ flow score >= ngưỡng)."""
    m = cc.score >= threshold
    if not m.any():
        empty = np.zeros(0, dtype=np.int64)
        return empty, np.zeros(0), empty
    codes, scores = cc.case[m], cc.score[m]
    uniq, start, counts = np.unique(codes, return_index=True, return_counts=True)
    maxima = np.maximum.reduceat(scores, start)
    return uniq, maxima, counts


def review_order(codes: np.ndarray, maxima: np.ndarray, counts: np.ndarray) -> np.ndarray:
    """Thứ tự review: score lớn nhất giảm dần, hòa: số flow giảm dần, rồi mã case."""
    return np.lexsort((codes, -counts, -maxima))


def in_budget_cases(cc: CycleCases, threshold: float, budget: Optional[int]) -> Tuple[int, np.ndarray]:
    codes, maxima, counts = cases_at(cc, threshold)
    if budget is None:
        return len(codes), codes
    order = review_order(codes, maxima, counts)
    return len(codes), codes[order[:budget]]


# ---------------------------------------------------------------- bộ điều chỉnh (không dùng nhãn)

def logit(p: float) -> float:
    return math.log(p / (1.0 - p))


def expit(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def clip(t: float, low: float = T_R, high: float = T_H) -> float:
    return min(max(t, low), high)


def update(kind: str, t: float, n: int, budget: int, eta: float) -> float:
    if kind == "add":
        return clip(t + eta * (n - budget) / budget)
    if kind == "mul":
        return clip(expit(logit(t) + eta * math.log((n + 1.0) / (budget + 1.0))))
    raise ValueError(f"Unknown controller: {kind}")


def run_policy(cycles: Sequence[CycleCases], budget: Optional[int], kind: str, eta: float = 0.0,
               t0: float = T_R) -> Dict[str, Any]:
    """Chạy online: ngưỡng chu kỳ k chỉ phụ thuộc số case các chu kỳ trước. kind: fixed hoặc add/mul.

    Trả về ngưỡng mỗi chu kỳ, số case, mã case trong ngân sách và ngưỡng sau chu kỳ cuối."""
    t = float(t0)
    thresholds, counts, chosen = [], [], []
    for cc in cycles:
        n, picked = in_budget_cases(cc, t, budget)
        thresholds.append(t)
        counts.append(n)
        chosen.append(picked)
        if kind != "fixed":
            t = update(kind, t, n, int(budget), eta)
    return {"thresholds": np.asarray(thresholds, dtype=float), "cases": np.asarray(counts, dtype=np.int64),
            "in_budget": chosen, "t_next": t}


def tracking_error(counts: np.ndarray, budget: int) -> float:
    return float(np.mean(np.abs(counts - budget))) if len(counts) else float("nan")


def select_eta(calibration: Sequence[CycleCases], budget: int, kind: str,
               grid: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """Chọn eta chỉ trên chu kỳ calibration, từ t_R: nhỏ nhất trung bình |n_k - B|; hòa: eta nhỏ hơn."""
    rows = []
    for eta in sorted(grid or ETA_GRID[kind]):
        res = run_policy(calibration, budget, kind, eta, T_R)
        rows.append({"eta": eta, "mean_abs_dev": tracking_error(res["cases"], budget),
                     "cycles_over_budget": int(np.sum(res["cases"] > budget)), "t_end": res["t_next"]})
    best = min(rows, key=lambda r: (r["mean_abs_dev"], r["eta"]))
    return {"selected_eta": best["eta"], "warm_t0": best["t_end"], "grid": rows}


def budget_levels(calibration_counts: np.ndarray, quantiles: Sequence[int] = BUDGET_QUANTILES) -> Dict[str, Any]:
    raw = {str(q): float(np.percentile(calibration_counts, q)) for q in quantiles}
    levels = {q: max(1, int(math.ceil(v - 1e-9))) for q, v in raw.items()}
    unique = sorted(set(levels.values()))
    return {"percentiles": raw, "levels_by_quantile": levels, "budgets": unique,
            "percentile_method": "numpy linear"}


# ---------------------------------------------------------------- đo (nhãn chỉ dùng ở đây)

@dataclass
class Truth:
    cycle_of: np.ndarray
    case: np.ndarray
    key: np.ndarray
    window: np.ndarray
    stime: np.ndarray
    score: np.ndarray
    label: np.ndarray


def _budget_sets(cycle_ids: Sequence[int], policy: Dict[str, Any]) -> Tuple[Dict[int, float], set]:
    thr = {c: float(t) for c, t in zip(cycle_ids, policy["thresholds"])}
    chosen = set()
    for picked in policy["in_budget"]:
        chosen.update(int(x) for x in picked)
    return thr, chosen


def flow_status(truth: Truth, cycle_ids: Sequence[int], policy: Dict[str, Any]) -> Dict[str, np.ndarray]:
    """Trạng thái từng flow trong các chu kỳ đã chạy: trong ngân sách, trong hàng, dưới ngưỡng điều khiển."""
    _, chosen = _budget_sets(cycle_ids, policy)
    ids = np.asarray(list(cycle_ids), dtype=np.int64)
    in_run = np.isin(truth.cycle_of, ids)
    table = np.full(int(max(truth.cycle_of.max(initial=-1), ids.max(initial=-1))) + 1, np.inf)
    table[ids] = policy["thresholds"]
    t_flow = np.where(in_run, table[np.clip(truth.cycle_of, 0, None)], np.inf)
    queued = in_run & (truth.score >= t_flow)
    budgeted = queued & np.isin(truth.case, np.asarray(sorted(chosen), dtype=np.int64))
    return {"in_run": in_run, "queued": queued, "budgeted": budgeted, "t_flow": t_flow}


def episodes(truth: Truth, mask: np.ndarray) -> pd.DataFrame:
    """Đợt tấn công: chuỗi cửa sổ 5 phút liên tiếp của cùng khóa có flow nhãn attack (trong mask)."""
    att = mask & (truth.label == 1)
    frame = pd.DataFrame({"key": truth.key[att], "window": truth.window[att], "stime": truth.stime[att],
                          "case": truth.case[att], "cycle": truth.cycle_of[att]})
    if frame.empty:
        return pd.DataFrame(columns=["key", "window", "stime", "case", "cycle", "episode"])
    per_window = frame.groupby(["key", "window"], sort=True).agg(stime=("stime", "min"), case=("case", "first"),
                                                                  cycle=("cycle", "first")).reset_index()
    new = (per_window.key.diff() != 0) | (per_window.window.diff() != 1)
    per_window["episode"] = np.cumsum(new.to_numpy()) - 1
    return per_window


def detection_delays(truth: Truth, mask: np.ndarray, status: Dict[str, np.ndarray],
                     cycle_bin: Dict[int, int]) -> Dict[str, Any]:
    windows = episodes(truth, mask)
    if windows.empty:
        return {"episodes": 0, "detected": 0, "undetected": 0, "delay_minutes_median": None,
                "delay_minutes_p90": None, "delay_minutes_max": None}
    hit = mask & (truth.label == 1) & status["budgeted"]
    detected_cases = set(truth.case[hit].tolist())
    delays, undetected = [], 0
    for _, grp in windows.groupby("episode", sort=True):
        start = float(grp.stime.min())
        found = grp[grp.case.isin(detected_cases)]
        if found.empty:
            undetected += 1
            continue
        first = found.sort_values("window").iloc[0]
        end_of_cycle = (cycle_bin[int(first.cycle)] + 1) * CYCLE_SECONDS
        delays.append((end_of_cycle - start) / 60.0)
    arr = np.asarray(delays, dtype=float)
    return {"episodes": int(windows.episode.nunique()), "detected": int(len(arr)), "undetected": int(undetected),
            "delay_minutes_median": float(np.median(arr)) if len(arr) else None,
            "delay_minutes_p90": float(np.percentile(arr, 90)) if len(arr) else None,
            "delay_minutes_max": float(arr.max()) if len(arr) else None}


def segment_metrics(truth: Truth, cycle_ids: Sequence[int], policy: Dict[str, Any], budget: Optional[int],
                    subset: Sequence[int], cycle_bin: Dict[int, int]) -> Dict[str, Any]:
    """Chỉ số trên tập chu kỳ subset (con của cycle_ids đã chạy)."""
    status = flow_status(truth, cycle_ids, policy)
    pos = {c: i for i, c in enumerate(cycle_ids)}
    idx = np.asarray([pos[c] for c in subset], dtype=np.int64)
    thresholds = policy["thresholds"][idx] if len(idx) else np.zeros(0)
    counts = policy["cases"][idx] if len(idx) else np.zeros(0, dtype=np.int64)
    in_budget_n = np.asarray([len(policy["in_budget"][i]) for i in idx], dtype=np.int64)
    mask = np.isin(truth.cycle_of, np.asarray(list(subset), dtype=np.int64))
    attack = mask & (truth.label == 1)
    stored = truth.score >= T_R
    ref_cases = np.unique(truth.case[attack])
    budget_attack_cases = np.unique(truth.case[attack & status["budgeted"]])
    queue_attack_cases = np.unique(truth.case[attack & status["queued"]])
    stored_attack_cases = np.unique(truth.case[attack & stored])
    budget_case_codes = np.unique(truth.case[mask & status["budgeted"]])
    n_ref = len(ref_cases)
    out = {
        "cycles": int(len(idx)),
        "cycles_over_budget": int(np.sum(counts > budget)) if budget is not None else 0,
        "cases": int(counts.sum()), "cases_in_budget": int(in_budget_n.sum()),
        "cases_over_budget": int(counts.sum() - in_budget_n.sum()),
        "cases_in_budget_without_attack": int(len(np.setdiff1d(budget_case_codes, budget_attack_cases))),
        "threshold_mean": float(thresholds.mean()) if len(thresholds) else None,
        "threshold_max": float(thresholds.max()) if len(thresholds) else None,
        "cycles_at_t_H": int(np.sum(thresholds >= T_H - EPS)),
        "attack_cases_reference": int(n_ref),
        "attack_cases_in_budget": int(len(budget_attack_cases)),
        "attack_cases_in_queue": int(len(queue_attack_cases)),
        "attack_cases_stored": int(len(stored_attack_cases)),
        "recall_case_in_budget": len(budget_attack_cases) / n_ref if n_ref else None,
        "recall_case_in_queue": len(queue_attack_cases) / n_ref if n_ref else None,
        "recall_case_stored": len(stored_attack_cases) / n_ref if n_ref else None,
        "attack_flows": int(attack.sum()),
        "attack_flows_in_budget": int(np.sum(attack & status["budgeted"])),
        "attack_flows_stored_over_budget": int(np.sum(attack & status["queued"] & ~status["budgeted"])),
        "attack_flows_stored_below_controller": int(np.sum(attack & stored & ~status["queued"])),
        "attack_flows_not_alert": int(np.sum(attack & ~stored)),
        "fp_flows_in_budget": int(np.sum(mask & (truth.label == 0) & status["budgeted"])),
    }
    out["attack_flows_outside_budget"] = out["attack_flows"] - out["attack_flows_in_budget"]
    out.update(detection_delays(truth, mask, status, cycle_bin))
    return out


def spike_cycles(truth: Truth, eval_ids: Sequence[int], quantile: int = SPIKE_QUANTILE) -> Dict[str, Any]:
    counts = np.asarray([int(np.sum((truth.cycle_of == c) & (truth.label == 1))) for c in eval_ids])
    cut = float(np.percentile(counts, quantile)) if len(counts) else 0.0
    spike = [c for c, n in zip(eval_ids, counts) if n >= cut - EPS]
    eval_set = set(eval_ids)
    following = sorted({c + 1 for c in spike if c + 1 in eval_set})
    return {"attack_flows_cut": cut, "spike": spike, "following": following,
            "overlap": sorted(set(spike) & set(following)), "attack_flows_per_cycle": counts.tolist()}


def spike_effect(truth: Truth, eval_ids: Sequence[int], fixed: Dict[str, Any], controller: Dict[str, Any],
                 subset: Sequence[int]) -> Dict[str, Any]:
    fixed_status = flow_status(truth, eval_ids, fixed)
    ctrl_status = flow_status(truth, eval_ids, controller)
    mask = np.isin(truth.cycle_of, np.asarray(list(subset), dtype=np.int64))
    attack = mask & (truth.label == 1)
    fixed_cases = set(truth.case[attack & fixed_status["budgeted"]].tolist())
    ctrl_cases = set(truth.case[attack & ctrl_status["budgeted"]].tolist())
    pos = {c: i for i, c in enumerate(eval_ids)}
    thr = controller["thresholds"][[pos[c] for c in subset]] if subset else np.zeros(0)
    return {"cycles": len(subset), "threshold_mean": float(thr.mean()) if len(thr) else None,
            "threshold_max": float(thr.max()) if len(thr) else None,
            "attack_cases_reference": int(len(np.unique(truth.case[attack]))),
            "attack_cases_in_budget_fixed_tR": len(fixed_cases), "attack_cases_in_budget_controller": len(ctrl_cases),
            "attack_cases_lost_vs_fixed": len(fixed_cases - ctrl_cases),
            "attack_cases_gained_vs_fixed": len(ctrl_cases - fixed_cases),
            "attack_flows": int(attack.sum()),
            "attack_flows_stored_below_controller": int(np.sum(attack & (truth.score >= T_R) & ~ctrl_status["queued"]))}


def threshold_curve(truth: Truth, eval_ids: Sequence[int],
                    thresholds: Sequence[float] = CURVE_THRESHOLDS) -> Dict[str, Any]:
    """Tổng alert và tổng case trên chu kỳ đánh giá theo lưới ngưỡng; nhãn không dùng."""
    mask = np.isin(truth.cycle_of, np.asarray(list(eval_ids), dtype=np.int64))
    score, case, cyc = truth.score[mask], truth.case[mask], truth.cycle_of[mask]
    rows, per_cycle_prev = [], None
    for t in thresholds:
        m = score >= t
        per_cycle = pd.Series(case[m]).groupby(cyc[m]).nunique().reindex(list(eval_ids), fill_value=0).to_numpy()
        row = {"threshold": float(t), "alerts": int(m.sum()), "cases": int(len(np.unique(case[m]))),
               "cycles_with_cases": int(np.sum(per_cycle > 0))}
        if rows:
            prev = rows[-1]
            row["alerts_drop"] = prev["alerts"] - row["alerts"]
            row["cases_drop"] = prev["cases"] - row["cases"]
            row["cycles_case_increase"] = int(np.sum(per_cycle > per_cycle_prev))
            row["cycles_flat_while_alerts_drop"] = int(np.sum(
                (per_cycle == per_cycle_prev) & (pd.Series(cyc[(score >= rows[-1]["threshold"]) & ~m]).value_counts()
                                                 .reindex(list(eval_ids), fill_value=0).to_numpy() > 0)))
        rows.append(row)
        per_cycle_prev = per_cycle
    steps = rows[1:]
    flat = [r for r in steps if r["alerts_drop"] > 0 and r["cases_drop"] == 0]
    return {"rows": rows, "steps": len(steps), "steps_flat_cases_while_alerts_drop": len(flat),
            "steps_case_increase_any_cycle": int(sum(r["cycles_case_increase"] > 0 for r in steps)),
            "max_case_drop": max((r["cases_drop"] for r in steps), default=0),
            "max_case_drop_threshold": next((r["threshold"] for r in steps
                                             if r["cases_drop"] == max(s["cases_drop"] for s in steps)), None)
            if steps else None}


# ---------------------------------------------------------------- phân tích chính

def analyse(frame: pd.DataFrame, case_defs: Dict[str, str] = CASE_DEFS) -> Dict[str, Any]:
    """frame: score, label, period, srcip, dstip, stime (một dòng mỗi flow validation)."""
    stime = pd.to_numeric(frame.stime.astype("string").str.strip(), errors="coerce").to_numpy(dtype=float)
    cycle_of, cycles = assign_cycles(stime, frame.period.to_numpy())
    cycle_bin = dict(zip(cycles.cycle.astype(int), cycles.bin.astype(int)))
    calib_ids = cycles.cycle[cycles.segment == "calibration"].astype(int).tolist()
    e1_ids = cycles.cycle[cycles.segment == "E1"].astype(int).tolist()
    e2_ids = cycles.cycle[cycles.segment == "E2"].astype(int).tolist()
    eval_ids = e1_ids + e2_ids
    subsets = {"E1": e1_ids, "E2": e2_ids, "evaluation": eval_ids}
    score = frame.score.to_numpy(dtype=float)
    labels = frame.label.to_numpy(dtype=int)
    hosts = frame.loc[:, ["srcip", "dstip", "stime"]].reset_index(drop=True)
    cycle_table = []
    for row in cycles.itertuples(index=False):
        m = cycle_of == row.cycle
        cycle_table.append({"cycle": int(row.cycle), "period": row.period, "segment": row.segment,
                            "start_utc": row.start_utc, "flows": int(m.sum()),
                            "alerts_tR": int(np.sum(m & (score >= T_R))),
                            "attack_flows": int(np.sum(m & (labels == 1)))})
    out: Dict[str, Any] = {
        "denominators": {"validation_rows": int(len(frame)), "attacks": int(np.sum(labels == 1)),
                         "benign": int(np.sum(labels == 0)), "alerts_tR": int(np.sum(score >= T_R)),
                         "rows_without_cycle": int(np.sum(cycle_of < 0)),
                         "cycles": {s: int(np.sum(cycles.segment == s)) for s in ("calibration", "E1", "E2")}},
        "cycle_table": cycle_table, "case_definitions": {},
    }
    for name, key in case_defs.items():
        struct = case_structure(hosts, key)  # không dùng nhãn
        truth = Truth(cycle_of, struct["case"], struct["key"], struct["window"], stime, score, labels)
        all_cycles = cycle_alert_cases(cycle_of, struct["case"], score, len(cycles))
        calib = [all_cycles[c] for c in calib_ids]
        evaluation = [all_cycles[c] for c in eval_ids]
        calib_counts = run_policy(calib, None, "fixed")["cases"]
        budgets = budget_levels(calib_counts)
        per_cycle_cases = run_policy(all_cycles, None, "fixed")["cases"]
        for row, n in zip(cycle_table, per_cycle_cases):
            row[f"cases_tR_{name}"] = int(n)
        results, selections, spikes = [], {}, {}
        spike_sets = spike_cycles(truth, eval_ids)
        no_budget = run_policy(evaluation, None, "fixed", t0=T_R)
        for seg, ids in subsets.items():
            results.append({"budget": None, "method": "no_budget_tR", "start": "n/a", "eta": None,
                            "selected": True, "segment": seg,
                            **segment_metrics(truth, eval_ids, no_budget, None, ids, cycle_bin)})
        for budget in budgets["budgets"]:
            fixed = {"fixed_tR": run_policy(evaluation, budget, "fixed", t0=T_R),
                     "fixed_tH": run_policy(evaluation, budget, "fixed", t0=T_H)}
            for method, pol in fixed.items():
                for seg, ids in subsets.items():
                    results.append({"budget": budget, "method": method, "start": "n/a", "eta": None,
                                    "selected": True, "segment": seg,
                                    **segment_metrics(truth, eval_ids, pol, budget, ids, cycle_bin)})
            for kind in CONTROLLERS:
                selection = select_eta(calib, budget, kind)
                selections[f"B{budget}|{kind}"] = selection
                for row in selection["grid"]:
                    eta = row["eta"]
                    warm_t0 = row["t_end"]
                    for start, t0 in (("cold", T_R), ("warm", warm_t0)):
                        pol = run_policy(evaluation, budget, kind, eta, t0)
                        chosen = eta == selection["selected_eta"]
                        for seg, ids in subsets.items():
                            results.append({"budget": budget, "method": kind, "start": start, "eta": eta,
                                            "selected": chosen, "segment": seg, "warm_t0": t0 if start == "warm" else None,
                                            **segment_metrics(truth, eval_ids, pol, budget, ids, cycle_bin)})
                        if chosen:
                            for row_c, t in zip((r for r in cycle_table if r["cycle"] in set(eval_ids)),
                                                pol["thresholds"]):
                                row_c[f"t_{name}_B{budget}_{kind}_{start}"] = float(t)
                            for set_name in ("spike", "following"):
                                spikes[f"B{budget}|{kind}|{start}|{set_name}"] = spike_effect(
                                    truth, eval_ids, fixed["fixed_tR"], pol, spike_sets[set_name])
        out["case_definitions"][name] = {
            "key": key, "window_minutes": WINDOW_MINUTES,
            "calibration_cases_per_cycle_tR": calib_counts.tolist(), "budgets": budgets,
            "eta_selection": selections, "results": results,
            "spike": {"cycles": {k: spike_sets[k] for k in ("attack_flows_cut", "spike", "following", "overlap")},
                      "effects": spikes},
            "threshold_curve": threshold_curve(truth, eval_ids),
        }
    return out


# ---------------------------------------------------------------- report

def _pct(v: Optional[float], d: int = 1) -> str:
    return "n/a" if v is None else f"{100 * v:.{d}f}%".replace(".", ",")


def _num(v: Optional[float], d: int = 3) -> str:
    return "n/a" if v is None else f"{v:.{d}f}".replace(".", ",")


def render_markdown(report: Dict[str, Any]) -> str:
    d = report["denominators"]
    lines = ["# Case và ngân sách review offline (DEC04 seed 42, validation)", "",
             f"Protocol `{PROTOCOL}`. Bảng do tool sinh. Mẫu số: {d['validation_rows']} flow, {d['attacks']} attack, "
             f"{d['benign']} benign; {d['alerts_tR']} alert tại t_R. Chu kỳ 15 phút: calibration "
             f"{d['cycles']['calibration']}, E1 {d['cycles']['E1']}, E2 {d['cycles']['E2']}.", ""]
    for name, block in report["case_definitions"].items():
        b = block["budgets"]
        lines += [f"## Case `{name}` (khóa {block['key']}, cửa sổ {block['window_minutes']} phút)", "",
                  "Mức B từ calibration (phân vị 50/75/90 số case mỗi chu kỳ tại t_R): "
                  + ", ".join(f"p{q} = {v:.2f}".replace(".", ",") for q, v in b["percentiles"].items())
                  + f"; B dùng: {b['budgets']}.", "",
                  "Eta chọn trên calibration (nhỏ nhất trung bình |n_k - B|): "
                  + "; ".join(f"{k} eta {v['selected_eta']} (t cuối calibration {_num(v['warm_t0'])})"
                              for k, v in block["eta_selection"].items()) + ".", ""]
        for seg in SEGMENTS:
            lines += [f"### {seg} (eta đã chọn)", "",
                      "| B | Phương pháp | Khởi động | Chu kỳ > B | Case | Trong NS | Case NS không attack | "
                      "Recall case NS | Recall case hàng | Flow attack ngoài NS (quá NS / dưới ngưỡng ĐK / không alert) | "
                      "Ngưỡng TB (max) | Đợt phát hiện | Trễ trung vị / p90 (phút) |",
                      "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
            for r in block["results"]:
                if r["segment"] != seg or not r["selected"]:
                    continue
                lines.append(
                    f"| {r['budget'] if r['budget'] is not None else '-'} | {r['method']}"
                    f"{'' if r['eta'] is None else ' eta ' + str(r['eta'])} | {r['start']} | "
                    f"{r['cycles_over_budget']}/{r['cycles']} | {r['cases']} | {r['cases_in_budget']} | "
                    f"{r['cases_in_budget_without_attack']} | {r['attack_cases_in_budget']}/{r['attack_cases_reference']} "
                    f"({_pct(r['recall_case_in_budget'])}) | {_pct(r['recall_case_in_queue'])} | "
                    f"{r['attack_flows_outside_budget']}/{r['attack_flows']} ({r['attack_flows_stored_over_budget']} / "
                    f"{r['attack_flows_stored_below_controller']} / {r['attack_flows_not_alert']}) | "
                    f"{_num(r['threshold_mean'])} ({_num(r['threshold_max'])}) | {r['detected']}/{r['episodes']} | "
                    f"{_num(r['delay_minutes_median'], 1)} / {_num(r['delay_minutes_p90'], 1)} |")
            lines.append("")
        sp = block["spike"]
        lines += ["### Kịch bản tăng vọt (evaluation)", "",
                  f"Ngưỡng chọn chu kỳ tăng vọt: >= {sp['cycles']['attack_flows_cut']:.1f} flow attack/chu kỳ "
                  f"(p90). Chu kỳ tăng vọt: {len(sp['cycles']['spike'])}; chu kỳ ngay sau: "
                  f"{len(sp['cycles']['following'])} (trùng {len(sp['cycles']['overlap'])}).", "",
                  "| Cấu hình | Tập | Ngưỡng TB (max) | Case attack tham chiếu | Trong NS fixed_tR | Trong NS bộ ĐK | "
                  "Mất so với fixed | Thêm so với fixed | Flow attack dưới ngưỡng ĐK |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for k, e in sp["effects"].items():
            cfg, set_name = k.rsplit("|", 1)
            lines.append(f"| {cfg} | {set_name} | {_num(e['threshold_mean'])} ({_num(e['threshold_max'])}) | "
                         f"{e['attack_cases_reference']} | {e['attack_cases_in_budget_fixed_tR']} | "
                         f"{e['attack_cases_in_budget_controller']} | {e['attack_cases_lost_vs_fixed']} | "
                         f"{e['attack_cases_gained_vs_fixed']} | {e['attack_flows_stored_below_controller']}/"
                         f"{e['attack_flows']} |")
        c = block["threshold_curve"]
        lines += ["", "### Số case theo ngưỡng (chu kỳ đánh giá, không dùng nhãn)", "",
                  f"{c['steps']} bước; bước case không giảm trong khi alert giảm: "
                  f"{c['steps_flat_cases_while_alerts_drop']}; bước có chu kỳ tăng case: "
                  f"{c['steps_case_increase_any_cycle']}; bước giảm case lớn nhất: {c['max_case_drop']} "
                  f"(tại {_num(c['max_case_drop_threshold'], 2)}).", "",
                  "| Ngưỡng | Alert | Case | Chu kỳ có case | Alert giảm | Case giảm | Chu kỳ phẳng khi alert giảm |",
                  "|---|---|---|---|---|---|---|"]
        for r in c["rows"]:
            lines.append(f"| {_num(r['threshold'], 4)} | {r['alerts']} | {r['cases']} | {r['cycles_with_cases']} | "
                         f"{r.get('alerts_drop', '-')} | {r.get('cases_drop', '-')} | "
                         f"{r.get('cycles_flat_while_alerts_drop', '-')} |")
        lines.append("")
    return "\n".join(lines)


def run(raw_root: Path, output_dir: Path, scores: Path, ids: Path, ground_truth: Path,
        commit: str = "unknown") -> Dict[str, Any]:
    inputs = check_inputs({"scores": scores, "ids": ids, "ground_truth": ground_truth})
    raw = read_raw_columns(raw_root)
    frame = load_validation(scores, ids, ground_truth, raw)
    result = analyse(frame)
    report = {"protocol": PROTOCOL, "protocol_sha256": sha256_file(REPO_ROOT / PROTOCOL), "code_commit": commit,
              "test_split_accessed": False, "model_trained": False, "threshold_t_R": T_R, "threshold_t_H": T_H,
              "cycle_minutes": CYCLE_SECONDS // 60, "input_sha256": inputs, "ip_in_output": False, **result}
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "case-review-budget.json").write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n",
                                                        encoding="utf-8")
    (output_dir / "tables.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--scores", type=Path, default=REPO_ROOT / DEFAULT_SCORES)
    parser.add_argument("--ids", type=Path, default=REPO_ROOT / DEFAULT_IDS)
    parser.add_argument("--ground-truth", type=Path, default=REPO_ROOT / DEFAULT_GROUND_TRUTH)
    parser.add_argument("--commit", default=None)
    args = parser.parse_args()
    report = run(args.raw_root, args.output_dir, args.scores, args.ids, args.ground_truth,
                 commit=args.commit or git_commit())
    print(json.dumps(report["denominators"], indent=2))


if __name__ == "__main__":
    main()
