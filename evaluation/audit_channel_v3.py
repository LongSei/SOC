"""Kênh lấy mẫu kiểm tra v3 (protocol data/protocols/audit-sampling.v3.json): tầng bất đồng V0/V3, tầng novelty,
quần thể trộn flow testbed ns-3, phân bổ Neyman trễ một kỳ có sàn.

Nghiên cứu khám phá về hiệu quả lấy mẫu, không phải xác nhận độc lập (V_B đã ảnh hưởng thiết kế).

Phân hoạch rời nhau cho flow không bị flag (score V0 < ngưỡng), theo thứ tự ưu tiên:

1. ``D`` (bất đồng): |s_V0 - s_V3| >= d_cut;
2. ``N`` (novelty): score IsolationForest >= u_cut (không thuộc D);
3. tầng score như v2 theo s_V0: ``low`` < 0,001; ``mid`` [0,001; 0,1); ``high`` [0,1; ngưỡng).

d_cut, u_cut là quantile khai báo trước trên flow không flag của V_A, đóng băng. Mọi tầng có xác suất chọn > 0.
Ba cách phân bổ một ngân sách B (số flow kiểm kỳ vọng theo số đếm dự báo = số đếm kỳ trước, không nhãn):

- ``v2``: chỉ ba tầng score, luật STRAT của v2 với r = B / tổng flow không flag (đối chứng);
- ``v3_fixed``: D và N mỗi tầng 25% ngân sách (kẹp tại 1), phần còn lại cho ba tầng score theo luật v2;
- ``v3_neyman`` (chính): pi_h = max(sàn_h, min(1, c S_h)), S_h = sqrt(p_h (1 - p_h)), p_h = (y_h + 0,5) / (n_h + 1)
  từ mẫu kiểm kỳ trước; sàn = pi của v3_fixed cho D, N, high và một nửa pi của v3_fixed cho low, mid; c chọn để
  tổng N_h pi_h = B. Kỳ đầu (chưa có lịch sử) dùng v3_fixed. Phân bổ chốt trước kỳ, chọn Bernoulli trong tầng.

Ước lượng như v2: Horvitz-Thompson cho tổng bỏ sót M, CI Korn-Graubard 95% (chính); cận recall
A / (A + M_hi), A / (A + M_lo) với A là số alert đã xác nhận attack; báo động khi cận trên recall < 0,995.
Khoảng thay thế (Korn-Graubard không kẹp cỡ mẫu hiệu dụng tại n) chỉ để khám phá.

Hai lệnh:

    python -m evaluation.audit_channel_v3 plan --period PERIOD.json --budget 1000 --output plan.json
    python -m evaluation.audit_channel_v3 simulate --scores-dir DIR --ns3-ground-truth GT.jsonl \
        --output-dir evaluation/reports/v1.0.0-A-audit-sampling-v3
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from scipy.stats import beta as beta_dist

from evaluation.audit_sampling import (
    ALPHA,
    DEFAULT_INPUTS,
    EXPECTED_INPUT_SHA256,
    REPO_ROOT,
    T_R,
    git_commit,
    recall_of,
    sha256_file,
    strata_of,
    validation_half,
)

PROTOCOL = "data/protocols/audit-sampling.v3.json"
PROTOCOL_VERSION = "soc-audit-sampling-v3"
RECALL_TARGET = 0.995
SCORE_STRATA = ("low", "mid", "high")
TIERS = ("D", "N", "-")
FINE = tuple((t, s) for t in TIERS for s in SCORE_STRATA)  # 9 ô mịn; chỉ số 9 = flagged
FLAGGED = len(FINE)
DESIGN_STRATA = {"v2": SCORE_STRATA, "v3_fixed": ("D", "N") + SCORE_STRATA, "v3_neyman": ("D", "N") + SCORE_STRATA}
DESIGNS = ("v2", "v3_fixed", "v3_neyman")
TIER_SHARE = 0.25
SCORE_FLOOR_FACTOR = 0.5
JEFFREYS = 0.5
HIGH_FACTOR, MID_FACTOR, LOW_FLOOR_DIVISOR = 100.0, 20.0, 10.0
ANALYSTS: Dict[str, Dict[str, float]] = {
    "perfect": {"sensitivity": 1.0, "false_attack_rate": 0.0},
    "noisy_double": {"sensitivity": 0.90 * 0.90, "false_attack_rate": 0.001 * 0.001},
}
SOURCES = ("orig", "ns3_benign", "ns3_attack")


# --- Phân tầng (không nhận nhãn) -------------------------------------------------------------------
def tier_cuts(s_v0: np.ndarray, s_v3: Optional[np.ndarray], nov: np.ndarray, threshold: float,
              quantile: float) -> Dict[str, Optional[float]]:
    """d_cut và u_cut: quantile (method='higher') trên flow không flag (s_V0 < ngưỡng) của tập chọn (V_A)."""
    s_v0 = np.asarray(s_v0, dtype=float)
    unflagged = s_v0 < threshold
    if not unflagged.any():
        raise ValueError("no unflagged flow to choose cuts")
    d_cut = None
    if s_v3 is not None:
        d_cut = float(np.quantile(np.abs(s_v0 - np.asarray(s_v3, dtype=float))[unflagged], quantile, method="higher"))
    u_cut = float(np.quantile(np.asarray(nov, dtype=float)[unflagged], quantile, method="higher"))
    return {"d_cut": d_cut, "u_cut": u_cut}


def assign_cells(s_v0: np.ndarray, s_v3: Optional[np.ndarray], nov: np.ndarray, threshold: float,
                 d_cut: Optional[float], u_cut: float) -> np.ndarray:
    """Chỉ số ô mịn (tầng ưu tiên x tầng score) cho từng flow; FLAGGED (9) nếu s_V0 >= ngưỡng."""
    s_v0 = np.asarray(s_v0, dtype=float)
    score = strata_of(s_v0, threshold)
    tier = np.full(s_v0.shape, 2, dtype=int)  # "-"
    nov_hit = np.asarray(nov, dtype=float) >= u_cut
    tier[nov_hit] = 1
    if d_cut is not None and s_v3 is not None:
        d_hit = np.abs(s_v0 - np.asarray(s_v3, dtype=float)) >= d_cut
        tier[d_hit] = 0
    out = np.full(s_v0.shape, FLAGGED, dtype=int)
    for j, name in enumerate(SCORE_STRATA):
        m = score == name
        out[m] = tier[m] * len(SCORE_STRATA) + j
    return out


def design_map(design: str) -> np.ndarray:
    """Ô mịn -> chỉ số tầng của thiết kế (v2 bỏ qua tầng D/N, chỉ dùng tầng score)."""
    strata = DESIGN_STRATA[design]
    out = np.empty(len(FINE), dtype=int)
    for i, (tier, score) in enumerate(FINE):
        if design != "v2" and tier in ("D", "N"):
            out[i] = strata.index(tier)
        else:
            out[i] = strata.index(score)
    return out


# --- Phân bổ (vector hóa theo replicate) -----------------------------------------------------------
def _rows(a: Any) -> np.ndarray:
    return np.atleast_2d(np.asarray(a, dtype=float))


def alloc_v2(N: Any, budget: Any) -> np.ndarray:
    """Luật STRAT của v2 (low, mid, high) với r = budget / tổng N (budget có thể khác nhau từng hàng).

    pi_high = min(1, 100 r), pi_mid = min(1, 20 r), pi_low = phần còn lại / N_low kẹp trong [r/10, 1];
    r >= 1 thì kiểm hết.
    """
    N = _rows(N)
    b = np.broadcast_to(np.asarray(budget, dtype=float).reshape(-1, 1), (N.shape[0], 1))
    total = N.sum(axis=1, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(total > 0, b / np.where(total > 0, total, 1.0), 1.0)
    r = np.minimum(r, 1.0)
    high = np.minimum(1.0, HIGH_FACTOR * r)
    mid = np.minimum(1.0, MID_FACTOR * r)
    floor = r / LOW_FLOOR_DIVISOR
    remaining = r * total - high * N[:, 2:3] - mid * N[:, 1:2]
    n_low = N[:, 0:1]
    with np.errstate(divide="ignore", invalid="ignore"):
        low = np.where(n_low > 0, np.minimum(1.0, np.maximum(floor, remaining / np.where(n_low > 0, n_low, 1.0))),
                       floor)
    return np.where(r >= 1.0, 1.0, np.hstack([low, mid, high]))


def alloc_v3_fixed(N: Any, budget: float, share: float = TIER_SHARE) -> np.ndarray:
    """D, N mỗi tầng ``share`` ngân sách (kẹp tại 1, tầng rỗng pi = 1); phần còn lại cho tầng score theo v2."""
    N = _rows(N)
    tiers_N = N[:, :2]
    with np.errstate(divide="ignore", invalid="ignore"):
        tiers = np.where(tiers_N > 0, np.minimum(1.0, share * budget / np.where(tiers_N > 0, tiers_N, 1.0)), 1.0)
    left = np.maximum(budget - np.sum(tiers_N * tiers, axis=1), 1e-9)
    return np.hstack([tiers, alloc_v2(N[:, 2:], left)])


def neyman_floor(N: Any, budget: float) -> np.ndarray:
    """Sàn của v3_neyman: pi v3_fixed cho D, N, high; một nửa pi v3_fixed cho low, mid."""
    fixed = alloc_v3_fixed(N, budget)
    factor = np.array([1.0, 1.0, SCORE_FLOOR_FACTOR, SCORE_FLOOR_FACTOR, 1.0])
    return fixed * factor


def alloc_neyman(N: Any, budget: float, floor: Any, prev_n: Any, prev_y: Any, iters: int = 80) -> np.ndarray:
    """pi_h = max(sàn_h, min(1, c S_h)) với tổng N_h pi_h = budget (chia đôi theo c, vector hóa theo hàng).

    S_h = sqrt(p (1 - p)), p = (y_h + 0,5) / (n_h + 1) từ mẫu kiểm kỳ trước. Sàn đã vượt ngân sách thì giữ sàn;
    tổng N <= budget thì kiểm hết.
    """
    N, f = _rows(N), _rows(floor)
    f = np.broadcast_to(f, N.shape)
    p = (_rows(prev_y) + JEFFREYS) / (_rows(prev_n) + 2 * JEFFREYS)
    S = np.sqrt(p * (1.0 - p))
    S = np.broadcast_to(S, N.shape)

    def spend(c: np.ndarray) -> np.ndarray:
        return np.sum(N * np.maximum(f, np.minimum(1.0, c[:, None] * S)), axis=1)

    lo = np.zeros(N.shape[0])
    hi = np.full(N.shape[0], 1.0 / max(float(S.min()), 1e-12))
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        over = spend(mid) > budget
        hi = np.where(over, mid, hi)
        lo = np.where(over, lo, mid)
    pi = np.maximum(f, np.minimum(1.0, lo[:, None] * S))
    floor_spend = np.sum(N * f, axis=1)
    pi = np.where((floor_spend >= budget)[:, None], f, pi)
    pi = np.where((N.sum(axis=1) <= budget)[:, None], 1.0, pi)
    return np.where(N > 0, pi, np.maximum(pi, f))


def allocate(design: str, N: Any, budget: float, prev_n: Any = None, prev_y: Any = None) -> np.ndarray:
    if design == "v2":
        return alloc_v2(N, budget)
    if design == "v3_fixed":
        return alloc_v3_fixed(N, budget)
    if design == "v3_neyman":
        if prev_n is None:
            return alloc_v3_fixed(N, budget)
        return alloc_neyman(N, budget, neyman_floor(N, budget), prev_n, prev_y)
    raise ValueError(f"unknown design {design}")


# --- Ước lượng -------------------------------------------------------------------------------------
def kg_bounds(total: np.ndarray, variance: np.ndarray, population: np.ndarray, n: np.ndarray, kish: np.ndarray,
              cap: bool = True, alpha: float = ALPHA) -> Tuple[np.ndarray, np.ndarray]:
    """Korn-Graubard (Clopper-Pearson với cỡ mẫu hiệu dụng). cap=True như v2 (n_eff <= n), cap=False chỉ khám phá."""
    total, variance, population, n, kish = (np.asarray(a, dtype=float) for a in (total, variance, population, n, kish))
    population = np.broadcast_to(population, total.shape)
    safe_pop = np.where(population > 0, population, 1.0)
    p = np.clip(total / safe_pop, 0.0, 1.0)
    vp = variance / (safe_pop * safe_pop)
    with np.errstate(divide="ignore", invalid="ignore"):
        neff = np.where((p > 0) & (vp > 0), p * (1 - p) / np.where(vp > 0, vp, 1.0), kish)
    neff = np.where(neff > 0, neff, n)
    if cap:
        neff = np.minimum(neff, n)
    lo = np.zeros_like(p)
    hi = np.ones_like(p)
    ok = neff > 0
    x = p * neff
    has_x = ok & (x > 0)
    lo[has_x] = beta_dist.ppf(alpha / 2, x[has_x], neff[has_x] - x[has_x] + 1)
    below = ok & (x < neff)
    hi[below] = beta_dist.ppf(1 - alpha / 2, x[below] + 1, neff[below] - x[below])
    return lo * population, hi * population


def estimate_missed(N: Any, n: Any, y: Any, pi: Any, cap: bool = True) -> Dict[str, np.ndarray]:
    """HT cho tổng bỏ sót M theo tầng (vector hóa theo hàng) và CI Korn-Graubard, kẹp trong [số tìm thấy, N]."""
    N, n, y, pi = _rows(N), _rows(n), _rows(y), _rows(pi)
    if np.any(y > n) or np.any(n > N) or np.any((pi <= 0) & (N > 0)) or np.any(pi > 1):
        raise ValueError("need 0 <= y <= n <= N and 0 < pi <= 1 where N > 0")
    pi = np.where(pi > 0, pi, 1.0)
    unflagged = N.sum(axis=1)
    found = y.sum(axis=1)
    m = np.sum(y / pi, axis=1)
    var = np.sum((1.0 - pi) * y / (pi * pi), axis=1)
    sw, sw2 = np.sum(n / pi, axis=1), np.sum(n / (pi * pi), axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        kish = np.where(sw2 > 0, sw * sw / np.where(sw2 > 0, sw2, 1.0), 0.0)
    total_n = n.sum(axis=1)
    lo, hi = kg_bounds(m, var, unflagged, total_n, kish, cap=cap)
    lo = np.clip(np.maximum(lo, found), 0.0, unflagged)
    hi = np.clip(np.maximum(hi, found), 0.0, unflagged)
    return {"m": m, "var": var, "lo": lo, "hi": hi, "found": found, "unflagged": unflagged, "n": total_n}


def recall_bounds(alerts_confirmed: Any, m_lo: Any, m_hi: Any) -> Tuple[np.ndarray, np.ndarray]:
    """Cận recall qua A / (A + M): [A / (A + M_hi), A / (A + M_lo)] (đơn điệu giảm theo M)."""
    a = np.asarray(alerts_confirmed, dtype=float)
    return recall_of(a, m_hi), recall_of(a, m_lo)


def alarm_of(recall_upper: np.ndarray) -> np.ndarray:
    upper = np.asarray(recall_upper, dtype=float)
    return np.where(np.isnan(upper), False, upper < RECALL_TARGET)


def clopper_pearson(k: float, n: int, alpha: float = ALPHA) -> List[float]:
    k = int(round(k))
    lo = 0.0 if k <= 0 else float(beta_dist.ppf(alpha / 2, k, n - k + 1))
    hi = 1.0 if k >= n else float(beta_dist.ppf(1 - alpha / 2, k + 1, n - k))
    return [lo, hi]


def newcombe_diff(k1: float, n1: int, k2: float, n2: int, z: float = 1.959963984540054) -> List[float]:
    """CI 95% của p1 - p2 theo Newcombe (hybrid Wilson)."""
    def wilson(k: float, n: int) -> Tuple[float, float]:
        p = k / n
        d = 1 + z * z / n
        c = (p + z * z / (2 * n)) / d
        h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
        return c - h, c + h
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    d = p1 - p2
    return [d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)]


# --- Quần thể ----------------------------------------------------------------------------------------
def cell_counts(cells: np.ndarray, labels: np.ndarray) -> Dict[str, np.ndarray]:
    """Số flow attack / benign theo ô mịn (0-8) và flagged (9)."""
    cells, labels = np.asarray(cells, dtype=int), np.asarray(labels, dtype=int)
    att = np.bincount(cells[labels == 1], minlength=FLAGGED + 1)
    ben = np.bincount(cells[labels == 0], minlength=FLAGGED + 1)
    return {"attack": att.astype(np.int64), "benign": ben.astype(np.int64)}


def cell_probs(cells: np.ndarray) -> np.ndarray:
    counts = np.bincount(np.asarray(cells, dtype=int), minlength=FLAGGED + 1).astype(float)
    return counts / counts.sum() if counts.sum() > 0 else counts


class PeriodSpec(dict):
    """Một kỳ: orig (số đếm cố định theo ô), xác suất ô của ns-3 attack/benign, số chèn K_A, K_B."""


def make_period(orig: Mapping[str, np.ndarray], pa: np.ndarray, pb: np.ndarray, k_attack: int, k_benign: int,
                scale: float = 1.0) -> PeriodSpec:
    att = np.rint(np.asarray(orig["attack"], dtype=float) * scale).astype(np.int64)
    ben = np.rint(np.asarray(orig["benign"], dtype=float) * scale).astype(np.int64)
    return PeriodSpec(attack=att, benign=ben, pa=np.asarray(pa, dtype=float), pb=np.asarray(pb, dtype=float),
                      k_attack=int(round(k_attack * scale)), k_benign=int(round(k_benign * scale)))


def expected_design_counts(spec: Mapping[str, Any], dmap: np.ndarray, n_strata: int) -> np.ndarray:
    """Số flow không flag kỳ vọng theo tầng thiết kế (không nhãn; dùng cho kỳ đầu)."""
    fine = (spec["attack"][:FLAGGED] + spec["benign"][:FLAGGED]).astype(float) \
        + spec["k_attack"] * spec["pa"][:FLAGGED] + spec["k_benign"] * spec["pb"][:FLAGGED]
    return np.bincount(dmap, weights=fine, minlength=n_strata)


def draw_period(spec: Mapping[str, Any], rng: np.random.Generator, replicates: int) -> Dict[str, np.ndarray]:
    """Số flow theo ô mịn và nguồn cho mỗi replicate; flow chèn bị flag vào alert (TP hoặc FP)."""
    R = replicates
    ea = rng.multinomial(spec["k_attack"], spec["pa"], size=R) if spec["k_attack"] > 0 \
        else np.zeros((R, FLAGGED + 1), dtype=np.int64)
    eb = rng.multinomial(spec["k_benign"], spec["pb"], size=R) if spec["k_benign"] > 0 \
        else np.zeros((R, FLAGGED + 1), dtype=np.int64)
    return {
        "orig_attack": np.broadcast_to(spec["attack"][:FLAGGED], (R, FLAGGED)),
        "orig_benign": np.broadcast_to(spec["benign"][:FLAGGED], (R, FLAGGED)),
        "ns3_attack": ea[:, :FLAGGED], "ns3_benign": eb[:, :FLAGGED],
        "tp": spec["attack"][FLAGGED] + ea[:, FLAGGED], "fp": spec["benign"][FLAGGED] + eb[:, FLAGGED],
    }


def _agg(fine: np.ndarray, dmap: np.ndarray, n_strata: int) -> np.ndarray:
    out = np.zeros((fine.shape[0], n_strata))
    for i, h in enumerate(dmap):
        out[:, h] += fine[:, i]
    return out


# --- Chuỗi kỳ ------------------------------------------------------------------------------------------
def run_chain(periods: Sequence[Mapping[str, Any]], design: str, budget: float, rng: np.random.Generator,
              replicates: int, analyst: str = "perfect",
              first_forecast: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """Mô phỏng một chuỗi kỳ cho ``replicates`` chuỗi độc lập. Phân bổ kỳ k chốt từ số đếm và mẫu kiểm kỳ k-1."""
    strata = DESIGN_STRATA[design]
    H = len(strata)
    dmap = design_map(design)
    noise = ANALYSTS[analyst]
    R = replicates
    base = first_forecast or periods[0]
    N_hat = np.broadcast_to(expected_design_counts(base, dmap, H), (R, H))
    prev_n = prev_y = None
    prev_alarm = np.zeros(R, dtype=bool)
    out = []
    for k, spec in enumerate(periods):
        pi = allocate(design, N_hat, budget, prev_n, prev_y)
        pi = np.broadcast_to(pi, (R, H)).copy()
        pop = draw_period(spec, rng, R)
        pi_f = pi[:, dmap]
        sel = {key: rng.binomial(np.asarray(pop[key], dtype=np.int64), pi_f) for key in
               ("orig_attack", "orig_benign", "ns3_attack", "ns3_benign")}
        att_sel = sel["orig_attack"] + sel["ns3_attack"]
        ben_sel = sel["orig_benign"] + sel["ns3_benign"]
        y_f = rng.binomial(att_sel, noise["sensitivity"]) + rng.binomial(ben_sel, noise["false_attack_rate"])
        n_f = att_sel + ben_sel
        N_f = pop["orig_attack"] + pop["orig_benign"] + pop["ns3_attack"] + pop["ns3_benign"]
        N_h, n_h, y_h = _agg(N_f, dmap, H), _agg(n_f, dmap, H), _agg(y_f, dmap, H)
        pi_eff = np.where(N_h > 0, pi, 1.0)
        tp = np.asarray(pop["tp"], dtype=float)
        est = estimate_missed(N_h, n_h, y_h, pi_eff, cap=True)
        alt = estimate_missed(N_h, n_h, y_h, pi_eff, cap=False)
        r_lo, r_hi = recall_bounds(tp, est["lo"], est["hi"])
        a_lo, a_hi = recall_bounds(tp, alt["lo"], alt["hi"])
        true_m = (pop["orig_attack"].sum(axis=1) + pop["ns3_attack"].sum(axis=1)).astype(float)
        true_recall = recall_of(tp, true_m)
        alarm = alarm_of(r_hi)
        alarm_alt = alarm_of(a_hi)
        eps = 1e-12
        cover = (r_lo <= true_recall + eps) & (true_recall <= r_hi + eps)
        cover_alt = (a_lo <= true_recall + eps) & (true_recall <= a_hi + eps)
        audited = n_h.sum(axis=1)
        found = y_h.sum(axis=1)
        out.append({
            "period": k + 1,
            "k_attack": int(spec["k_attack"]), "k_benign": int(spec["k_benign"]),
            "true_recall_mean": float(np.mean(true_recall)),
            "true_missed_mean": float(true_m.mean()),
            "unflagged_mean": float(est["unflagged"].mean()),
            "design_N_hat_mean": dict(zip(strata, N_hat.mean(axis=0).round(2).tolist())),
            "pi_mean": dict(zip(strata, pi.mean(axis=0).tolist())),
            "N_mean": dict(zip(strata, N_h.mean(axis=0).tolist())),
            "audited_expected_design": float(np.mean(np.sum(N_hat * pi, axis=1))),
            "audited_mean": float(audited.mean()),
            "audited_by_stratum_mean": dict(zip(strata, n_h.mean(axis=0).tolist())),
            "positives_by_stratum_mean": dict(zip(strata, y_h.mean(axis=0).tolist())),
            "audited_by_source_mean": {"orig": float((sel["orig_attack"] + sel["orig_benign"]).sum(axis=1).mean()),
                                       "ns3_benign": float(sel["ns3_benign"].sum(axis=1).mean()),
                                       "ns3_attack": float(sel["ns3_attack"].sum(axis=1).mean())},
            "attacks_audited_by_source_mean": {"orig": float(sel["orig_attack"].sum(axis=1).mean()),
                                               "ns3_attack": float(sel["ns3_attack"].sum(axis=1).mean())},
            "attack_richness": float(att_sel.sum() / max(n_f.sum(), 1)),
            "found_mean": float(found.mean()),
            "alarm": alarm, "alarm_alt": alarm_alt, "cover": cover, "cover_alt": cover_alt,
            "found_zero": found == 0,
            "retrain": alarm & prev_alarm,
        })
        prev_alarm = alarm
        prev_n, prev_y = n_h, y_h
        N_hat = N_h
    return out


def summarize_period(p: Mapping[str, Any], replicates: int) -> Dict[str, Any]:
    """Tỷ lệ Monte Carlo + CI Clopper-Pearson theo số chuỗi."""
    def rate(mask: np.ndarray) -> Dict[str, Any]:
        k = int(np.sum(mask))
        return {"rate": k / len(mask), "k": k, "n": int(len(mask)), "cp95": clopper_pearson(k, len(mask))}
    z = p["found_zero"]
    out = {k: v for k, v in p.items() if not isinstance(v, np.ndarray)}
    out.update({"alarm": rate(p["alarm"]), "alarm_alt_ci": rate(p["alarm_alt"]), "coverage": rate(p["cover"]),
                "coverage_alt_ci": rate(p["cover_alt"]), "retrain_two_consecutive": rate(p["retrain"]),
                "coverage_given_zero_found": rate(p["cover"][z]) if z.any() else None,
                "coverage_alt_given_zero_found": rate(p["cover_alt"][z]) if z.any() else None,
                "zero_found_share": float(np.mean(z))})
    return out


def pooled(periods: Sequence[Mapping[str, Any]], key: str, replicates: int) -> Dict[str, Any]:
    """Tỷ lệ gộp qua các kỳ; CI tính bảo thủ với n = số chuỗi (không coi các kỳ là độc lập)."""
    rates = [float(np.mean(p[key])) for p in periods]
    pooled_rate = float(np.mean(rates)) if rates else float("nan")
    return {"rate": pooled_rate, "periods": len(rates), "max_period_rate": max(rates) if rates else None,
            "cp95_n_chains": clopper_pearson(pooled_rate * replicates, replicates)}


# --- Dữ liệu cho mô phỏng --------------------------------------------------------------------------------
def load_inputs(scores_dir: Path, ns3_ground_truth: Path, verify: bool = True) -> Dict[str, Any]:
    """Score từ máy thuê + nhãn (validation đã commit, ns-3 ground_truth). Nhãn chỉ dùng trong mô phỏng."""
    import pandas as pd

    scores_dir = Path(scores_dir)
    report = json.loads((scores_dir / "scoring-report.json").read_text(encoding="utf-8"))
    val_path, ns3_path = scores_dir / "validation-scores.csv.gz", scores_dir / "ns3-scores.csv"
    if verify:
        if sha256_file(val_path) != report["outputs"]["validation_scores_sha256"]:
            raise ValueError("validation-scores sha256 khác scoring-report")
        if sha256_file(ns3_path) != report["outputs"]["ns3_scores_sha256"]:
            raise ValueError("ns3-scores sha256 khác scoring-report")
        for key, path in DEFAULT_INPUTS.items():
            if key in ("ids", "ground_truth") and sha256_file(REPO_ROOT / path) != EXPECTED_INPUT_SHA256[key]:
                raise ValueError(f"{key} sha256 mismatch")
    with gzip.open(val_path, "rt", encoding="utf-8") as stream:
        val = pd.read_csv(stream, dtype={"record_id": str})
    truth = pd.read_csv(REPO_ROOT / DEFAULT_INPUTS["ground_truth"], dtype={"record_id": str})
    if not val.record_id.equals(truth.record_id):
        raise ValueError("record_id của score và ground truth lệch thứ tự")
    val["label"] = truth.label.to_numpy(dtype=int)
    val["half"] = validation_half(val.record_id)
    ns3 = pd.read_csv(ns3_path, dtype={"event_id": str})
    gt = {}
    with Path(ns3_ground_truth).open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                row = json.loads(line)
                gt[str(row["event_id"])] = (int(row["is_attack"]), str(row["scenario"]))
    if set(gt) != set(ns3.event_id):
        raise ValueError("event_id ns-3 lệch ground truth")
    ns3["label"] = [gt[e][0] for e in ns3.event_id]
    ns3["scenario"] = [gt[e][1] for e in ns3.event_id]
    return {"validation": val, "ns3": ns3, "scoring_report": report,
            "hashes": {"validation_scores": sha256_file(val_path), "ns3_scores": sha256_file(ns3_path),
                       "ns3_ground_truth": sha256_file(Path(ns3_ground_truth))}}


def source_table(frame, threshold: float, cuts: Mapping[str, Optional[float]], with_d: bool) -> Dict[str, Any]:
    """Tỷ lệ novelty, bất đồng và tỷ lệ vào từng tầng v3 của một nguồn (mô tả, không mô phỏng)."""
    s3 = frame.s_v3.to_numpy() if with_d else None
    cells = assign_cells(frame.s_v0.to_numpy(), s3, frame.nov.to_numpy(), threshold, cuts["d_cut"], cuts["u_cut"])
    flagged = cells == FLAGGED
    unf = ~flagged
    nov_hit = frame.nov.to_numpy() >= cuts["u_cut"]
    d_hit = (np.abs(frame.s_v0.to_numpy() - frame.s_v3.to_numpy()) >= cuts["d_cut"]) if with_d else np.zeros(len(frame), bool)
    dmap = design_map("v3_neyman")
    stratum = np.where(unf, dmap[np.minimum(cells, FLAGGED - 1)], -1)
    tiers = {name: int(np.sum(stratum == h)) for h, name in enumerate(DESIGN_STRATA["v3_neyman"])}
    n = len(frame)
    return {"flows": n, "flagged": int(flagged.sum()), "unflagged": int(unf.sum()),
            "novelty_rate_all": float(nov_hit.mean()) if n else None,
            "novelty_rate_unflagged": float(nov_hit[unf].mean()) if unf.any() else None,
            "disagreement_rate_unflagged": float(d_hit[unf].mean()) if unf.any() else None,
            "both_D_and_N_unflagged": int(np.sum(unf & nov_hit & d_hit)),
            "tier_counts": tiers,
            "tier_shares_unflagged": {k: (v / unf.sum() if unf.any() else None) for k, v in tiers.items()}}


def _json_default(o: Any) -> Any:
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, np.bool_):
        return bool(o)
    raise TypeError(type(o))


def _compact(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: _compact(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_compact(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return float(f"{float(o):.6g}")
    return o


# --- CLI plan ------------------------------------------------------------------------------------------
def plan_next(period: Mapping[str, Any], budget: float) -> Dict[str, Any]:
    """Phân bổ kỳ sau (v3_neyman) từ số đếm và mẫu kiểm kỳ này; ghi kèm pi để gắn trọng số."""
    strata = DESIGN_STRATA["v3_neyman"]
    N = np.array([[float(period["unflagged_by_stratum"].get(h, 0)) for h in strata]])
    has_history = "audited_by_stratum" in period and "confirmed_positive_by_stratum" in period
    if has_history:
        n = np.array([[float(period["audited_by_stratum"].get(h, 0)) for h in strata]])
        y = np.array([[float(period["confirmed_positive_by_stratum"].get(h, 0)) for h in strata]])
        if np.any(y > n) or np.any(n > N):
            raise ValueError("need confirmed <= audited <= unflagged")
        pi = allocate("v3_neyman", N, budget, n, y)[0]
    else:
        pi = allocate("v3_neyman", N, budget)[0]
    return {"protocol": PROTOCOL_VERSION, "design": "v3_neyman", "budget": budget,
            "based_on_period": period.get("period_id"), "history_used": has_history,
            "inclusion_prob": {h: float(p) for h, p in zip(strata, pi)},
            "expected_audited": float(np.sum(N[0] * pi)),
            "note": "Chốt trước kỳ; chọn Bernoulli trong tầng (HMAC như v2), ghi pi của từng flow; alert có pi = 1."}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    pl = sub.add_parser("plan", help="Phân bổ kỳ sau (Neyman trễ một kỳ có sàn)")
    pl.add_argument("--period", type=Path, required=True)
    pl.add_argument("--budget", type=float, required=True)
    pl.add_argument("--output", type=Path, required=True)
    sim = sub.add_parser("simulate", help="Mô phỏng theo protocol audit-sampling.v3")
    sim.add_argument("--scores-dir", type=Path, required=True)
    sim.add_argument("--ns3-ground-truth", type=Path, required=True)
    sim.add_argument("--output-dir", type=Path, required=True)
    sim.add_argument("--replicates", type=int, default=None)
    args = parser.parse_args(argv)
    if args.command == "plan":
        out = plan_next(json.loads(args.period.read_text(encoding="utf-8")), args.budget)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(out["inclusion_prob"]))
        return 0
    from evaluation.audit_v3_study import simulate

    report = simulate(args.scores_dir, args.ns3_ground_truth, args.output_dir, replicates=args.replicates)
    print(json.dumps(report["verdicts"], ensure_ascii=False, indent=1, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
