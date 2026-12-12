"""Lấy mẫu kiểm tra luồng không bị flag và ước lượng recall/FPR không lệch (protocol audit-sampling.v1).

Vấn đề: nhãn analyst chỉ có trên alert đã flag, nên attack bị bỏ sót không bao giờ có nhãn và recall
tính từ nhãn alert luôn bằng 1. Cách sửa: mỗi kỳ chọn ngẫu nhiên một phần nhỏ flow KHÔNG bị flag với
xác suất chọn biết trước (có thể phân tầng theo score), analyst kiểm, rồi ước lượng số attack bị bỏ sót
bằng trọng số nghịch đảo xác suất chọn (Horvitz-Thompson, Hajek) kèm CI.

Ba phần:

1. Thiết kế mẫu: ``strata_of``, ``allocate``, ``audit_draw`` (HMAC, dùng được trong sản phẩm). Chỉ nhận
   score và trạng thái flag, không nhận nhãn.
2. Ước lượng: ``estimate`` (một mẫu) và các hàm vector hóa theo tầng (nhiều replicate).
3. Mô phỏng trên validation (``run``): nhãn ground truth chỉ đóng vai câu trả lời của analyst cho flow
   được chọn và làm giá trị thật để đo sai số. Không train, không chấm lại model, không đọc test.

CLI:
    python -m evaluation.audit_sampling simulate --output-dir evaluation/reports/v1.0.0-A-audit-sampling
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import json
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy.stats import beta as beta_dist

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "data/protocols/audit-sampling.v1.json"
VALIDATION_DIR = "ml/reports/v0.4.0-B-error-analysis-fixed/validation"
DEFAULT_INPUTS = {
    "scores": f"{VALIDATION_DIR}/scores/baseline/seed-42.csv",
    "ids": f"{VALIDATION_DIR}/validation_ids.csv",
    "ground_truth": f"{VALIDATION_DIR}/validation_ground_truth.csv",
}
EXPECTED_INPUT_SHA256 = {
    "scores": "f324ebccfdce8c62a2c76fc9bd8db34d8a6a1b842b8f5057da4258da5246f5f2",
    "ids": "ddb23566cac37005d2cdf3cf1203e251cbc01aacf9a19c86419867ae2f6f212c",
    "ground_truth": "f9cf99359b377722cd1c795ac2e82451d7b838737f457ce077c974528b563eee",
}

T_R = 0.617296224162088
THRESHOLDS = (("t_R", T_R), ("t_0.85", 0.85), ("t_0.95", 0.95))
POPULATIONS = ("V_B", "validation_all")
STRATA = ("low", "mid", "high")
LOW_CUT, MID_CUT = 0.001, 0.1
HIGH_FACTOR, MID_FACTOR, LOW_FLOOR_DIVISOR = 100.0, 20.0, 10.0
RATES = (0.0005, 0.001, 0.0025, 0.005, 0.01, 0.02, 0.05, 0.1)
DESIGNS = ("SRS", "STRAT")
REPLICATES = 2000
SEED = 192
ALPHA = 0.05
Z95 = 1.959963984540054
RECALL_TARGET = 0.995
ANALYSTS: Dict[str, Dict[str, float]] = {
    "perfect": {"sensitivity": 1.0, "false_attack_rate": 0.0},
    "noisy": {"sensitivity": 0.90, "false_attack_rate": 0.001},
    "noisy_double_review": {"sensitivity": 0.90 * 0.90, "false_attack_rate": 0.001 * 0.001},
}
CRITERIA = {"C1_coverage_min": 0.93, "C2_rmse_max": 0.0025, "C3_median_width_max": 0.005}
ESTIMATORS = ("HT", "Hajek", "naive_alert_only", "naive_unweighted_found", "naive_unweighted_rate")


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


def validation_half(record_ids: Iterable[str]) -> np.ndarray:
    """V_A/V_B theo docs/decisions.yaml: sha256(record_id) mod 2, chẵn V_A."""
    return np.asarray(["V_A" if int(hashlib.sha256(str(r).encode("utf-8")).hexdigest(), 16) % 2 == 0 else "V_B"
                       for r in record_ids], dtype=object).astype(str)


# --- 1. Thiết kế mẫu (không nhận nhãn) ----------------------------------------------------
def strata_of(scores: np.ndarray, threshold: float) -> np.ndarray:
    """Tầng của flow không flag theo score; flow đã flag trả 'flagged'."""
    s = np.asarray(scores, dtype=float)
    out = np.full(s.shape, "flagged", dtype=object)
    unflagged = s < threshold
    out[unflagged & (s < LOW_CUT)] = "low"
    out[unflagged & (s >= LOW_CUT) & (s < MID_CUT)] = "mid"
    out[unflagged & (s >= MID_CUT)] = "high"
    return out.astype(str)


def allocate(n_by_stratum: Mapping[str, int], rate: float, design: str) -> Dict[str, float]:
    """Xác suất chọn mỗi tầng. Kỳ vọng tổng số flow kiểm = rate x tổng N (trừ khi phải kẹp sàn)."""
    if not 0 < rate <= 1:
        raise ValueError("rate must be in (0, 1]")
    if design == "SRS":
        return {h: float(rate) for h in STRATA}
    if design != "STRAT":
        raise ValueError(f"unknown design {design}")
    n = {h: int(n_by_stratum.get(h, 0)) for h in STRATA}
    total = sum(n.values())
    pi = {"high": min(1.0, HIGH_FACTOR * rate), "mid": min(1.0, MID_FACTOR * rate)}
    floor = rate / LOW_FLOOR_DIVISOR
    remaining = rate * total - pi["high"] * n["high"] - pi["mid"] * n["mid"]
    pi["low"] = floor if n["low"] == 0 else min(1.0, max(floor, remaining / n["low"]))
    return {h: float(pi[h]) for h in STRATA}


def audit_u(salt: bytes, run_id: str, event_id: str) -> float:
    """Số ngẫu nhiên tái lập được trong [0, 1) cho một event: HMAC-SHA256(salt, run_id:event_id) / 2^256."""
    if not salt:
        raise ValueError("salt must be non-empty and kept secret")
    mac = hmac.new(salt, f"{run_id}:{event_id}".encode("utf-8"), hashlib.sha256).digest()
    return int.from_bytes(mac, "big") / float(1 << 256)


def audit_draw(salt: bytes, run_id: str, event_ids: Sequence[str], scores: Sequence[float], threshold: float,
               pi_by_stratum: Mapping[str, float]) -> List[Dict[str, Any]]:
    """Chọn flow không flag để analyst kiểm; trả cả xác suất chọn để ước lượng sau này.

    Mỗi flow quyết định độc lập (Bernoulli) nên làm được ngay khi flow đến. Flow đã flag không thuộc mẫu
    (đã có nhãn qua hàng đợi alert).
    """
    strata = strata_of(np.asarray(scores, dtype=float), threshold)
    rows = []
    for event_id, stratum in zip(event_ids, strata):
        if stratum == "flagged":
            continue
        pi = float(pi_by_stratum[stratum])
        if not 0 < pi <= 1:
            raise ValueError("inclusion probability must be in (0, 1]")
        rows.append({"run_id": run_id, "event_id": str(event_id), "stratum": stratum, "inclusion_prob": pi,
                     "selected": audit_u(salt, run_id, str(event_id)) < pi})
    return rows


# --- 2. Ước lượng (theo tầng, vector hóa theo replicate) -----------------------------------
def _arr(x: Any) -> np.ndarray:
    return np.atleast_2d(np.asarray(x, dtype=float))


def ht_total(y: Any, pi: Any) -> np.ndarray:
    """Horvitz-Thompson: tổng_h y_h / pi_h (y_h = số attack thấy trong tầng)."""
    return np.sum(_arr(y) / _arr(pi), axis=1)


def ht_variance(y: Any, pi: Any) -> np.ndarray:
    """Phương sai Poisson ước lượng: tổng trên mẫu (1 - pi_i) y_i / pi_i^2, y nhị phân."""
    pi = _arr(pi)
    return np.sum((1.0 - pi) * _arr(y) / (pi * pi), axis=1)


def hajek_total(N: Any, n: Any, y: Any, pi: Any) -> Tuple[np.ndarray, np.ndarray]:
    """Hajek phân tầng: tổng_h N_h y_h / n_h; tầng n_h = 0 dùng HT (bằng 0). Trả (tổng, số tầng rỗng)."""
    N, n, y, pi = _arr(N), _arr(n), _arr(y), _arr(pi)
    N = np.broadcast_to(N, n.shape)
    pi = np.broadcast_to(pi, n.shape)
    with np.errstate(divide="ignore", invalid="ignore"):
        per = np.where(n > 0, N * y / np.where(n > 0, n, 1.0), y / pi)
    empty = np.sum((n == 0) & (N > 0), axis=1)
    return np.sum(per, axis=1), empty


def hajek_variance(N: Any, n: Any, y: Any) -> np.ndarray:
    """tổng_h N_h^2 (1 - n_h/N_h) s_h^2 / n_h với s_h^2 = n_h p_h (1 - p_h) / (n_h - 1)."""
    N, n, y = _arr(N), _arr(n), _arr(y)
    N = np.broadcast_to(N, n.shape)
    safe_n = np.where(n > 0, n, 1.0)
    p = np.where(n > 0, y / safe_n, 0.0)
    s2 = np.where(n > 1, n * p * (1 - p) / np.where(n > 1, n - 1, 1.0), p * (1 - p))
    fpc = np.where(N > 0, 1.0 - n / np.where(N > 0, N, 1.0), 0.0)
    return np.sum(np.where(n > 0, N * N * fpc * s2 / safe_n, 0.0), axis=1)


def kish_neff(n: Any, pi: Any) -> np.ndarray:
    """(tổng w)^2 / tổng w^2 trên mẫu, w = 1/pi."""
    n, pi = _arr(n), _arr(pi)
    pi = np.broadcast_to(pi, n.shape)
    sw = np.sum(n / pi, axis=1)
    sw2 = np.sum(n / (pi * pi), axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(sw2 > 0, sw * sw / np.where(sw2 > 0, sw2, 1.0), 0.0)


def korn_graubard(total: np.ndarray, variance: np.ndarray, population: float, n: np.ndarray,
                  kish: np.ndarray, alpha: float = ALPHA) -> Tuple[np.ndarray, np.ndarray]:
    """Clopper-Pearson với cỡ mẫu hiệu dụng, trả bound của tổng (cùng thang với ``total``)."""
    total, variance, n, kish = (np.asarray(a, dtype=float) for a in (total, variance, n, kish))
    p = np.clip(total / population, 0.0, 1.0)
    vp = variance / (population * population)
    with np.errstate(divide="ignore", invalid="ignore"):
        neff = np.where((p > 0) & (vp > 0), p * (1 - p) / np.where(vp > 0, vp, 1.0), kish)
    neff = np.minimum(np.where(neff > 0, neff, n), n)
    lo = np.zeros_like(p)
    hi = np.ones_like(p)
    ok = neff > 0
    x = p * neff
    has_x = ok & (x > 0)
    lo[has_x] = beta_dist.ppf(alpha / 2, x[has_x], neff[has_x] - x[has_x] + 1)
    below = ok & (x < neff)
    hi[below] = beta_dist.ppf(1 - alpha / 2, x[below] + 1, neff[below] - x[below])
    return lo * population, hi * population


def wald(total: np.ndarray, variance: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    half = Z95 * np.sqrt(np.maximum(np.asarray(variance, dtype=float), 0.0))
    return total - half, total + half


def recall_of(tp: float, fn: Any) -> np.ndarray:
    fn = np.asarray(fn, dtype=float)
    return np.where(tp + fn > 0, tp / np.maximum(tp + fn, 1e-300), np.nan)


def fpr_of(fp: float, unflagged: float, fn: Any) -> np.ndarray:
    tn = unflagged - np.asarray(fn, dtype=float)
    return np.where(fp + tn > 0, fp / np.maximum(fp + tn, 1e-300), np.nan)


def estimate(N: Mapping[str, int], n: Mapping[str, int], y: Mapping[str, int], pi: Mapping[str, float],
             tp: int, fp: int) -> Dict[str, Any]:
    """Ước lượng cho một kỳ kiểm (dùng trong sản phẩm hoặc report). Trả FN, recall, FPR và CI 95%."""
    Nv = np.array([[N.get(h, 0) for h in STRATA]], dtype=float)
    nv = np.array([[n.get(h, 0) for h in STRATA]], dtype=float)
    yv = np.array([[y.get(h, 0) for h in STRATA]], dtype=float)
    piv = np.array([[pi.get(h, 1.0) for h in STRATA]], dtype=float)
    if np.any(yv > nv) or np.any(nv > Nv):
        raise ValueError("need y_h <= n_h <= N_h")
    unflagged = float(Nv.sum())
    found = float(yv.sum())
    out: Dict[str, Any] = {"unflagged": int(unflagged), "audited": int(nv.sum()), "attacks_found": int(found),
                           "tp_alerts": int(tp), "fp_alerts": int(fp)}
    fn_ht, v_ht = ht_total(yv, piv), ht_variance(yv, piv)
    fn_hj, empty = hajek_total(Nv, nv, yv, piv)
    v_hj = hajek_variance(Nv, nv, yv)
    kg_lo, kg_hi = korn_graubard(fn_hj, v_hj, unflagged, nv.sum(axis=1), kish_neff(nv, piv))
    kg_lo, kg_hi = np.maximum(kg_lo, found), np.maximum(kg_hi, found)
    for name, fn, lo, hi in (("HT", fn_ht, *wald(fn_ht, v_ht)), ("Hajek", fn_hj, kg_lo, kg_hi)):
        lo, hi = np.clip(lo, found, unflagged), np.clip(hi, found, unflagged)
        out[name] = {"fn": float(fn[0]), "recall": float(recall_of(tp, fn)[0]), "fpr": float(fpr_of(fp, unflagged, fn)[0]),
                     "recall_ci95": [float(recall_of(tp, hi)[0]), float(recall_of(tp, lo)[0])],
                     "fpr_ci95": [float(fpr_of(fp, unflagged, lo)[0]), float(fpr_of(fp, unflagged, hi)[0])],
                     "ci_method": "wald" if name == "HT" else "korn_graubard"}
    out["Hajek"]["empty_strata"] = int(empty[0])
    out["naive_alert_only_recall"] = 1.0 if tp > 0 else None
    return out


# --- 3. Mô phỏng ---------------------------------------------------------------------------
def simulate_cell(N: np.ndarray, F: np.ndarray, pi: np.ndarray, tp: int, fp: int, rng: np.random.Generator,
                  replicates: int = REPLICATES, sensitivity: float = 1.0,
                  false_attack_rate: float = 0.0) -> Dict[str, Any]:
    """Một ô mô phỏng. N, F, pi theo tầng: số flow không flag, số attack trong đó, xác suất chọn.

    Bernoulli trên từng flow tương đương lấy số attack và số benign được chọn theo Binomial độc lập.
    Analyst thấy attack với xác suất ``sensitivity`` và nói nhầm attack cho benign với ``false_attack_rate``.
    """
    N, F, pi = (np.asarray(a, dtype=float) for a in (N, F, pi))
    shape = (replicates, len(N))
    fn_sel = rng.binomial(F.astype(np.int64), np.broadcast_to(pi, shape))
    ben_sel = rng.binomial((N - F).astype(np.int64), np.broadcast_to(pi, shape))
    n = (fn_sel + ben_sel).astype(float)
    y = (rng.binomial(fn_sel, sensitivity) + rng.binomial(ben_sel, false_attack_rate)).astype(float)
    unflagged, true_fn = float(N.sum()), float(F.sum())
    true_recall = float(recall_of(tp, true_fn))
    true_fpr = float(fpr_of(fp, unflagged, true_fn))
    found = y.sum(axis=1)

    fn_ht, v_ht = ht_total(y, pi), ht_variance(y, pi)
    fn_hj, empty = hajek_total(N, n, y, pi)
    v_hj = hajek_variance(N, n, y)
    kish = kish_neff(n, pi)
    total_n = n.sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        rate_unw = np.where(total_n > 0, found / np.where(total_n > 0, total_n, 1.0), 0.0)
    point = {
        "HT": fn_ht,
        "Hajek": fn_hj,
        "naive_alert_only": np.zeros(replicates),
        "naive_unweighted_found": found,
        "naive_unweighted_rate": rate_unw * unflagged,
    }
    intervals = {
        "HT_wald": wald(fn_ht, v_ht),
        "Hajek_wald": wald(fn_hj, v_hj),
        "Hajek_korn_graubard": korn_graubard(fn_hj, v_hj, unflagged, total_n, kish),
        "HT_korn_graubard": korn_graubard(fn_ht, v_ht, unflagged, total_n, kish),
    }
    result: Dict[str, Any] = {
        "true": {"fn": int(true_fn), "recall": true_recall, "fpr": true_fpr, "unflagged": int(unflagged),
                 "tp": int(tp), "fp": int(fp), "fn_by_stratum": {h: int(f) for h, f in zip(STRATA, F)},
                 "unflagged_by_stratum": {h: int(v) for h, v in zip(STRATA, N)}},
        "inclusion_prob": {h: float(p) for h, p in zip(STRATA, pi)},
        "audited": {"expected": float(np.sum(N * pi)), "mean": float(total_n.mean()),
                    "min": int(total_n.min()), "max": int(total_n.max())},
        "share_replicates_true_attack_sampled": float(np.mean(fn_sel.sum(axis=1) > 0)),
        "share_replicates_attack_reported": float(np.mean(found > 0)),
        "hajek_empty_strata_replicates": int(np.sum(empty > 0)),
        "estimators": {},
        "intervals": {},
    }
    for name, fn in point.items():
        rec = recall_of(tp, fn)
        result["estimators"][name] = {
            "fn_mean": float(np.mean(fn)), "fn_bias": float(np.mean(fn) - true_fn),
            "fn_bias_mc_se": float(np.std(fn, ddof=1) / np.sqrt(replicates)),
            "fn_rmse": float(np.sqrt(np.mean((fn - true_fn) ** 2))),
            "recall_mean": float(np.mean(rec)), "recall_bias": float(np.mean(rec) - true_recall),
            "recall_rmse": float(np.sqrt(np.mean((rec - true_recall) ** 2))),
            "recall_p05": float(np.quantile(rec, 0.05)), "recall_p95": float(np.quantile(rec, 0.95)),
            "fpr_mean": float(np.mean(fpr_of(fp, unflagged, fn))),
            "fpr_rmse": float(np.sqrt(np.mean((fpr_of(fp, unflagged, fn) - true_fpr) ** 2))),
        }
    for name, (lo, hi) in intervals.items():
        lo = np.clip(np.maximum(lo, found), 0.0, unflagged)
        hi = np.clip(np.maximum(hi, found), 0.0, unflagged)
        r_lo, r_hi = recall_of(tp, hi), recall_of(tp, lo)
        f_lo, f_hi = fpr_of(fp, unflagged, lo), fpr_of(fp, unflagged, hi)
        width = r_hi - r_lo
        result["intervals"][name] = {
            "recall_coverage": float(np.mean((r_lo <= true_recall + 1e-15) & (true_recall <= r_hi + 1e-15))),
            "fpr_coverage": float(np.mean((f_lo <= true_fpr + 1e-15) & (true_fpr <= f_hi + 1e-15))),
            "recall_width_median": float(np.median(width)), "recall_width_p90": float(np.quantile(width, 0.9)),
            "share_upper_below_target": float(np.mean(r_hi < RECALL_TARGET)),
        }
    return result


def load_validation(paths: Mapping[str, Path]) -> pd.DataFrame:
    scores = pd.read_csv(paths["scores"], dtype={"record_id": str})
    ids = pd.read_csv(paths["ids"], dtype={"record_id": str})
    truth = pd.read_csv(paths["ground_truth"], dtype={"record_id": str, "attack_cat": str})
    if not (len(scores) == len(ids) == len(truth)):
        raise ValueError("Scores, IDs and ground truth differ in length")
    if not (scores.record_id.equals(ids.record_id) and ids.record_id.equals(truth.record_id)):
        raise ValueError("Record order differs between scores, IDs and ground truth")
    return pd.DataFrame({"record_id": ids.record_id, "score": scores.score.to_numpy(dtype=float),
                         "label": truth.label.to_numpy(dtype=int), "half": validation_half(ids.record_id)})


def population_counts(frame: pd.DataFrame, threshold: float) -> Dict[str, Any]:
    """Đếm theo tầng. Phần thiết kế (N_h) chỉ dùng score; F_h, TP, FP dùng nhãn (chỉ cho mô phỏng)."""
    strata = strata_of(frame.score.to_numpy(), threshold)
    labels = frame.label.to_numpy()
    flagged = strata == "flagged"
    return {
        "N": np.array([int(np.sum(strata == h)) for h in STRATA]),
        "F": np.array([int(np.sum((strata == h) & (labels == 1))) for h in STRATA]),
        "tp": int(np.sum(flagged & (labels == 1))),
        "fp": int(np.sum(flagged & (labels == 0))),
        "attacks": int(np.sum(labels == 1)),
        "benign": int(np.sum(labels == 0)),
    }


def minimum_rate(cells: List[Dict[str, Any]], design: str) -> Dict[str, Any]:
    rows = []
    for cell in cells:
        if (cell["population"], cell["operating_point"], cell["analyst"], cell["design"]) != (
                "V_B", "t_R", "perfect", design):
            continue
        ci = cell["intervals"]["Hajek_korn_graubard"]
        est = cell["estimators"]["Hajek"]
        checks = {"C1_coverage": ci["recall_coverage"] >= CRITERIA["C1_coverage_min"],
                  "C2_rmse": est["recall_rmse"] <= CRITERIA["C2_rmse_max"],
                  "C3_width": ci["recall_width_median"] <= CRITERIA["C3_median_width_max"]}
        rows.append({"rate": cell["rate"], "audited_expected": cell["audited"]["expected"],
                     "coverage": ci["recall_coverage"], "rmse": est["recall_rmse"],
                     "median_width": ci["recall_width_median"], "checks": checks, "all_pass": all(checks.values())})
    rows.sort(key=lambda r: r["rate"])
    passing = [r for r in rows if r["all_pass"]]
    return {"design": design, "minimum_rate": passing[0]["rate"] if passing else None,
            "verdict": "đạt" if passing else "không đạt ở mọi tỷ lệ khai báo", "rows": rows}


def run(output_dir: Path, paths: Optional[Mapping[str, Path]] = None, replicates: int = REPLICATES,
        verify: bool = True) -> Dict[str, Any]:
    paths = {k: Path(v) for k, v in (paths or {k: REPO_ROOT / v for k, v in DEFAULT_INPUTS.items()}).items()}
    hashes = {k: sha256_file(p) for k, p in paths.items()}
    if verify:
        bad = {k: h for k, h in hashes.items() if h != EXPECTED_INPUT_SHA256[k]}
        if bad:
            raise ValueError(f"Input sha256 mismatch: {sorted(bad)}")
    frame = load_validation(paths)
    pops = {"V_B": frame[frame.half == "V_B"], "validation_all": frame}
    cells: List[Dict[str, Any]] = []
    index = 0
    for pop in POPULATIONS:
        for op_name, threshold in THRESHOLDS:
            counts = population_counts(pops[pop], threshold)
            n_by = dict(zip(STRATA, counts["N"].tolist()))
            for analyst, noise in ANALYSTS.items():
                for design in DESIGNS:
                    for rate in RATES:
                        pi = allocate(n_by, rate, design)
                        rng = np.random.default_rng(SEED + index)
                        cell = simulate_cell(counts["N"], counts["F"], np.array([pi[h] for h in STRATA]),
                                             counts["tp"], counts["fp"], rng, replicates,
                                             noise["sensitivity"], noise["false_attack_rate"])
                        cell.update({"population": pop, "operating_point": op_name, "threshold": threshold,
                                     "analyst": analyst, "design": design, "rate": rate, "seed": SEED + index,
                                     "population_attacks": counts["attacks"], "population_benign": counts["benign"]})
                        cells.append(cell)
                        index += 1
    report = {
        "protocol": PROTOCOL,
        "protocol_sha256": sha256_file(REPO_ROOT / PROTOCOL),
        "commit": git_commit(),
        "inputs": {k: {"path": DEFAULT_INPUTS[k], "sha256": hashes[k]} for k in DEFAULT_INPUTS},
        "replicates": replicates,
        "seed_base": SEED,
        "criteria": CRITERIA,
        "minimum_rate": {d: minimum_rate(cells, d) for d in DESIGNS},
        "unbiasedness_check": unbiasedness_check(cells),
        "cells": cells,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    head = {k: v for k, v in report.items() if k != "cells"}
    text = json.dumps(head, ensure_ascii=False, indent=1)[:-2] + ',\n "cells": [\n'
    text += ",\n".join("  " + json.dumps(c, ensure_ascii=False, separators=(",", ":")) for c in cells) + "\n ]\n}\n"
    (output_dir / "audit-sampling.json").write_text(text, encoding="utf-8")
    write_csv(output_dir / "audit-sampling.csv", cells)
    return report


def unbiasedness_check(cells: List[Dict[str, Any]]) -> Dict[str, Any]:
    """|bias FN_HT| <= 3 sai số chuẩn Monte Carlo, chỉ với analyst perfect (nhiễu analyst tạo chệch thật)."""
    rows = []
    for cell in cells:
        if cell["analyst"] != "perfect":
            continue
        est = cell["estimators"]["HT"]
        se = est["fn_bias_mc_se"]
        rows.append({"key": f'{cell["population"]}|{cell["operating_point"]}|{cell["design"]}|{cell["rate"]}',
                     "bias": est["fn_bias"], "mc_se": se, "within_3se": abs(est["fn_bias"]) <= 3 * se + 1e-12})
    return {"cells": len(rows), "within_3se": sum(r["within_3se"] for r in rows),
            "failures": [r for r in rows if not r["within_3se"]]}


CSV_FIELDS = ["population", "operating_point", "analyst", "design", "rate", "audited_expected", "audited_mean",
              "true_fn", "true_recall", "true_fpr", "share_attack_reported",
              "HT_recall_mean", "HT_recall_rmse", "Hajek_recall_mean", "Hajek_recall_rmse", "Hajek_recall_p05",
              "naive_alert_only_recall", "naive_unweighted_found_recall", "naive_unweighted_rate_recall",
              "KG_coverage", "KG_width_median", "KG_share_upper_below_target", "HT_wald_coverage",
              "Hajek_wald_coverage", "Hajek_fpr_mean", "KG_fpr_coverage"]


def write_csv(path: Path, cells: List[Dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        for c in cells:
            e, i = c["estimators"], c["intervals"]
            writer.writerow({
                "population": c["population"], "operating_point": c["operating_point"], "analyst": c["analyst"],
                "design": c["design"], "rate": c["rate"], "audited_expected": round(c["audited"]["expected"], 1),
                "audited_mean": round(c["audited"]["mean"], 1), "true_fn": c["true"]["fn"],
                "true_recall": f'{c["true"]["recall"]:.6f}', "true_fpr": f'{c["true"]["fpr"]:.6f}',
                "share_attack_reported": f'{c["share_replicates_attack_reported"]:.4f}',
                "HT_recall_mean": f'{e["HT"]["recall_mean"]:.6f}', "HT_recall_rmse": f'{e["HT"]["recall_rmse"]:.6f}',
                "Hajek_recall_mean": f'{e["Hajek"]["recall_mean"]:.6f}',
                "Hajek_recall_rmse": f'{e["Hajek"]["recall_rmse"]:.6f}',
                "Hajek_recall_p05": f'{e["Hajek"]["recall_p05"]:.6f}',
                "naive_alert_only_recall": f'{e["naive_alert_only"]["recall_mean"]:.6f}',
                "naive_unweighted_found_recall": f'{e["naive_unweighted_found"]["recall_mean"]:.6f}',
                "naive_unweighted_rate_recall": f'{e["naive_unweighted_rate"]["recall_mean"]:.6f}',
                "KG_coverage": f'{i["Hajek_korn_graubard"]["recall_coverage"]:.4f}',
                "KG_width_median": f'{i["Hajek_korn_graubard"]["recall_width_median"]:.6f}',
                "KG_share_upper_below_target": f'{i["Hajek_korn_graubard"]["share_upper_below_target"]:.4f}',
                "HT_wald_coverage": f'{i["HT_wald"]["recall_coverage"]:.4f}',
                "Hajek_wald_coverage": f'{i["Hajek_wald"]["recall_coverage"]:.4f}',
                "Hajek_fpr_mean": f'{e["Hajek"]["fpr_mean"]:.6f}',
                "KG_fpr_coverage": f'{i["Hajek_korn_graubard"]["fpr_coverage"]:.4f}',
            })


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sim = sub.add_parser("simulate", help="Mô phỏng trên validation (protocol audit-sampling.v1)")
    sim.add_argument("--output-dir", type=Path, required=True)
    sim.add_argument("--replicates", type=int, default=REPLICATES)
    args = parser.parse_args(argv)
    report = run(args.output_dir, replicates=args.replicates)
    print(json.dumps({"minimum_rate": {d: {"minimum_rate": v["minimum_rate"], "verdict": v["verdict"]}
                                       for d, v in report["minimum_rate"].items()},
                      "unbiasedness": {k: v for k, v in report["unbiasedness_check"].items() if k != "failures"}},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
