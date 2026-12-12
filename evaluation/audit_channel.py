"""Kênh giám sát thứ hai: lấy mẫu kiểm tra luồng không bị flag (protocol audit-sampling.v2).

Mỗi kỳ analyst kiểm một mẫu flow không bị flag, chọn với xác suất biết trước (STRAT theo score như v1).
Từ positive đã được người thứ hai xác nhận, ước lượng số attack bị bỏ sót bằng Horvitz-Thompson (HT)
và CI Korn-Graubard 95%, rồi:

- báo động khi cận trên CI của recall < 0,995;
- cảnh báo riêng ``low_stratum_positive`` khi tầng low có >= 1 positive đã xác nhận;
- bật cờ ``recommend_retrain`` (chỉ là đề xuất cho người) khi kỳ này báo động và kỳ trước cũng báo động,
  hoặc PSI lớn nhất của kênh drift >= 0,2.

Tool không train, không đổi model, ngưỡng, alert hay priority.

Hai lệnh:

    python -m evaluation.audit_channel status --period PERIOD.json [--previous-status PREV.json] \
        [--psi-max X | --monitor-report online-report.json] --output audit-status.json
    python -m evaluation.audit_channel simulate --ns3-scores SCORES.jsonl \
        --output-dir evaluation/reports/v1.0.0-A-audit-sampling-v2

File PERIOD.json (C xuất từ bảng mẫu kiểm, xem handoff):

    {"period_id": "2026-12-12", "design_version": "soc-audit-sampling-v2", "threshold": 0.6173,
     "unflagged_by_stratum": {"low": 95926, "mid": 442, "high": 90},
     "inclusion_prob": {"low": 0.0041, "mid": 0.1, "high": 0.5},
     "alerts": {"tp": 5009, "fp": 1350},
     "audits": [{"event_id": "e1", "stratum": "high",
                 "verdicts": [{"reviewer_id": "u1", "verdict": "attack"}, {"reviewer_id": "u2", "verdict": "attack"}]}]}

Thay cho ``audits`` có thể đưa số đếm: ``audited_by_stratum``, ``confirmed_positive_by_stratum`` (và tùy chọn
``pending_second_review``, ``disputed``, ``unsure``, ``not_reviewed``).
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from evaluation.audit_sampling import (
    DEFAULT_INPUTS,
    EXPECTED_INPUT_SHA256,
    REPO_ROOT,
    STRATA,
    T_R,
    allocate,
    fpr_of,
    git_commit,
    hajek_total,
    ht_total,
    ht_variance,
    kish_neff,
    korn_graubard,
    load_validation,
    population_counts,
    recall_of,
    sha256_file,
    strata_of,
)

PROTOCOL = "data/protocols/audit-sampling.v2.json"
PROTOCOL_VERSION = "soc-audit-sampling-v2"
STATUS_SCHEMA = "soc-audit-status-v1"
RECALL_TARGET = 0.995
PSI_RETRAIN = 0.2
FALSE_ALARM_MAX = 0.05
POWER_MIN = 0.90
T_085 = 0.85
RATES = (0.0005, 0.001, 0.0025, 0.005, 0.0075, 0.01, 0.02, 0.03, 0.05, 0.075, 0.1, 0.15, 0.2, 0.3, 0.5)
VOLUMES = (102817, 250000, 500000, 1000000)
BUDGETS = (50, 100, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 5000, 7500, 10000, 15000, 20000, 30000,
           50000, 100000)
S3_LEVELS = (0.981, 0.95)
REPLICATES = 2000
SEED_BASE = 20261212
DESIGNS = ("STRAT", "SRS")
ANALYSTS: Dict[str, Dict[str, float]] = {
    "perfect": {"sensitivity": 1.0, "false_attack_rate": 0.0},
    "noisy_single": {"sensitivity": 0.90, "false_attack_rate": 0.001},
    "noisy_double": {"sensitivity": 0.90 * 0.90, "false_attack_rate": 0.001 * 0.001},
}
NS3_SHA256 = "c19279346c8a29b856b6b085b6d34ae148aa127b21addf90a27e543db011dd8e"
VERDICTS = ("attack", "benign", "unsure")


# --- Ước lượng và luật báo động cho một kỳ --------------------------------------------------
def ht_kg_bounds(N: np.ndarray, n: np.ndarray, y: np.ndarray, pi: np.ndarray) -> Dict[str, np.ndarray]:
    """HT + Korn-Graubard 95% cho FN (vector hóa theo hàng). N có thể khác nhau giữa các hàng."""
    N, n, y = (np.atleast_2d(np.asarray(a, dtype=float)) for a in (N, n, y))
    pi = np.atleast_2d(np.asarray(pi, dtype=float))
    N = np.broadcast_to(N, n.shape)
    unflagged = N.sum(axis=1)
    found = y.sum(axis=1)
    fn = ht_total(y, pi)
    var = ht_variance(y, pi)
    kish = kish_neff(n, pi)
    total_n = n.sum(axis=1)
    lo = np.zeros_like(fn)
    hi = np.zeros_like(fn)
    for pop in np.unique(unflagged):
        rows = unflagged == pop
        if pop <= 0:
            continue
        lo[rows], hi[rows] = korn_graubard(fn[rows], var[rows], float(pop), total_n[rows], kish[rows])
    lo = np.clip(np.maximum(lo, found), 0.0, unflagged)
    hi = np.clip(np.maximum(hi, found), 0.0, unflagged)
    return {"fn": fn, "var": var, "lo": lo, "hi": hi, "found": found, "unflagged": unflagged, "n": total_n,
            "n_eff_kish": kish}


def alarm_of(tp: Any, fn_lo: Any) -> np.ndarray:
    """Cận trên recall = TP / (TP + FN_lo) < 0,995. TP + FN_lo = 0 thì không báo động (không đủ dữ liệu)."""
    upper = recall_of(np.asarray(tp, dtype=float), fn_lo)
    return np.where(np.isnan(upper), False, upper < RECALL_TARGET)


def classify_audit(record: Mapping[str, Any]) -> str:
    """confirmed | pending_second_review | disputed | negative | unsure | not_reviewed.

    Mỗi reviewer tính verdict cuối của họ. Positive chỉ được xác nhận khi >= 2 reviewer khác nhau nói attack
    và không ai nói benign.
    """
    last: Dict[str, str] = {}
    for i, v in enumerate(record.get("verdicts") or []):
        verdict = v.get("verdict")
        if verdict not in VERDICTS:
            raise ValueError(f"verdict must be one of {VERDICTS}")
        reviewer = str(v.get("reviewer_id") or f"__anon_{i}")
        last[reviewer] = verdict
    votes = list(last.values())
    attack, benign = votes.count("attack"), votes.count("benign")
    if not votes:
        return "not_reviewed"
    if attack >= 2 and benign == 0:
        return "confirmed"
    if attack >= 1 and benign >= 1:
        return "disputed"
    if attack == 1:
        return "pending_second_review"
    if benign >= 1:
        return "negative"
    return "unsure"


def _per_stratum(mapping: Mapping[str, Any], name: str, cast=float) -> Dict[str, Any]:
    if set(mapping) - set(STRATA):
        raise ValueError(f"{name}: unknown stratum {sorted(set(mapping) - set(STRATA))}")
    return {h: cast(mapping.get(h, 0)) for h in STRATA}


def summarize_period(period: Mapping[str, Any]) -> Dict[str, Any]:
    """Đếm theo tầng từ ``audits`` (hoặc nhận số đếm sẵn) và kiểm tính hợp lệ."""
    N = _per_stratum(period["unflagged_by_stratum"], "unflagged_by_stratum", int)
    pi = _per_stratum(period["inclusion_prob"], "inclusion_prob", float)
    extra = {k: 0 for k in ("pending_second_review", "disputed", "unsure", "not_reviewed")}
    if "audits" in period:
        n = {h: 0 for h in STRATA}
        y = {h: 0 for h in STRATA}
        seen = set()
        for record in period["audits"]:
            stratum = record.get("stratum")
            if stratum not in STRATA:
                raise ValueError(f"audit stratum must be one of {STRATA}")
            key = str(record.get("event_id"))
            if key in seen:
                raise ValueError(f"duplicate audited event_id {key}")
            seen.add(key)
            kind = classify_audit(record)
            if kind == "not_reviewed":
                extra["not_reviewed"] += 1
                continue
            n[stratum] += 1
            if kind == "confirmed":
                y[stratum] += 1
            elif kind != "negative":
                extra[kind] += 1
    else:
        n = _per_stratum(period["audited_by_stratum"], "audited_by_stratum", int)
        y = _per_stratum(period["confirmed_positive_by_stratum"], "confirmed_positive_by_stratum", int)
        for k in extra:
            extra[k] = int(period.get(k, 0))
    for h in STRATA:
        if not 0 <= y[h] <= n[h] <= N[h]:
            raise ValueError(f"need 0 <= confirmed <= audited <= unflagged in stratum {h}")
        if N[h] > 0 and not 0 < pi[h] <= 1:
            raise ValueError(f"inclusion_prob of stratum {h} must be in (0, 1]")
        if N[h] == 0 and pi[h] <= 0:
            pi[h] = 1.0  # tầng rỗng trong kỳ: không có flow nào, pi không ảnh hưởng ước lượng
    return {"N": N, "pi": pi, "n": n, "y": y, **extra}


def psi_from_monitor_report(path: Path, cohort: Optional[str] = None) -> Optional[float]:
    """PSI lớn nhất qua các cửa sổ drift (online-monitor.v1 ``cohorts.*.drift_windows[].max_psi``)."""
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    values = []
    for name, c in (report.get("cohorts") or {}).items():
        if cohort is not None and name != cohort:
            continue
        for w in c.get("drift_windows") or []:
            v = w.get("max_psi")
            if isinstance(v, (int, float)) and math.isfinite(v):
                values.append(float(v))
    return max(values) if values else None


def period_status(period: Mapping[str, Any], previous: Optional[Mapping[str, Any]] = None,
                  psi_max: Optional[float] = None, psi_source: Optional[str] = None) -> Dict[str, Any]:
    """Trạng thái một kỳ của kênh lấy mẫu kiểm tra (schema soc-audit-status-v1)."""
    s = summarize_period(period)
    tp, fp = int(period["alerts"]["tp"]), int(period["alerts"]["fp"])
    if tp < 0 or fp < 0:
        raise ValueError("alert counts must be >= 0")
    Nv = np.array([[s["N"][h] for h in STRATA]], dtype=float)
    nv = np.array([[s["n"][h] for h in STRATA]], dtype=float)
    yv = np.array([[s["y"][h] for h in STRATA]], dtype=float)
    piv = np.array([[s["pi"][h] for h in STRATA]], dtype=float)
    b = ht_kg_bounds(Nv, nv, yv, piv)
    unflagged = float(b["unflagged"][0])
    fn, lo, hi = float(b["fn"][0]), float(b["lo"][0]), float(b["hi"][0])
    recall_hat = recall_of(tp, fn)[()]
    recall_ci = [recall_of(tp, hi)[()], recall_of(tp, lo)[()]]
    insufficient = bool(np.isnan(recall_ci[1]))
    alarm = bool(alarm_of(tp, lo)) if not insufficient else False
    low_positive = s["y"]["low"] >= 1
    reasons: List[str] = []
    if insufficient:
        reasons.append("Không đủ dữ liệu: TP alert = 0 và chưa có positive nào, recall không xác định.")
    elif alarm:
        reasons.append(f"Báo động: cận trên CI 95% của recall {recall_ci[1]:.4f} < {RECALL_TARGET}.")
    else:
        reasons.append(f"Không báo động: cận trên CI 95% của recall {recall_ci[1]:.4f} >= {RECALL_TARGET}. "
                       "Đây không phải chứng nhận recall đạt mục tiêu.")
    if low_positive:
        reasons.append(f"low_stratum_positive: tầng low (score < 0,001) có {s['y']['low']} positive đã xác nhận; "
                       "tầng này kiểm thưa nên cần xem nguồn attack này dù chưa báo động.")
    for key, text in (("pending_second_review", "flow chờ người thứ hai, chưa tính là positive"),
                      ("disputed", "flow hai người bất đồng, chưa tính là positive"),
                      ("unsure", "flow unsure, chưa tính là positive"),
                      ("not_reviewed", "flow được chọn nhưng chưa kiểm, không tính vào mẫu")):
        if s[key]:
            reasons.append(f"{s[key]} {text}; ước lượng FN có thể thấp hơn thật.")
    prev_alarm = bool(previous.get("alarm")) if previous else None
    psi_high = psi_max is not None and psi_max >= PSI_RETRAIN
    recommend = bool(alarm and (prev_alarm is True or psi_high))
    if alarm:
        if prev_alarm is True:
            reasons.append("recommend_retrain: hai kỳ báo động liên tiếp.")
        if psi_high:
            reasons.append(f"recommend_retrain: báo động cùng PSI lớn nhất {psi_max:.3f} >= {PSI_RETRAIN}.")
        if prev_alarm is None:
            reasons.append("Không có trạng thái kỳ trước; chỉ xét nhánh PSI.")
        if psi_max is None:
            reasons.append("Không có PSI của kênh drift; chỉ xét nhánh hai kỳ liên tiếp.")
    if recommend:
        reasons.append("Cờ chỉ là đề xuất: người quyết định train lại (B đề xuất, C duyệt); tool không train.")
    status = "insufficient_data" if insufficient else ("alarm" if alarm else "ok")

    def _num(x: Any) -> Optional[float]:
        x = float(x)
        return None if math.isnan(x) else round(x, 8)

    return {
        "schema": STATUS_SCHEMA,
        "protocol": PROTOCOL_VERSION,
        "period_id": str(period["period_id"]),
        "design_version": period.get("design_version"),
        "threshold": period.get("threshold"),
        "recall_target": RECALL_TARGET,
        "status": status,
        "unflagged_by_stratum": s["N"],
        "inclusion_prob": s["pi"],
        "audited_by_stratum": s["n"],
        "confirmed_positive_by_stratum": s["y"],
        "pending_second_review": s["pending_second_review"],
        "disputed": s["disputed"],
        "unsure": s["unsure"],
        "not_reviewed": s["not_reviewed"],
        "alerts": {"tp": tp, "fp": fp},
        "estimate": {
            "estimator": "horvitz_thompson", "ci_method": "korn_graubard_95",
            "fn_hat": round(fn, 6), "fn_ci95": [round(lo, 6), round(hi, 6)],
            "recall_hat": _num(recall_hat), "recall_ci95": [_num(recall_ci[0]), _num(recall_ci[1])],
            "fpr_hat": _num(fpr_of(fp, unflagged, fn)[()]),
            "fpr_ci95": [_num(fpr_of(fp, unflagged, lo)[()]), _num(fpr_of(fp, unflagged, hi)[()])],
        },
        "alarm": alarm,
        "low_stratum_positive": bool(low_positive),
        "drift": {"psi_max": psi_max, "source": psi_source, "psi_threshold": PSI_RETRAIN},
        "previous_period": ({"period_id": previous.get("period_id"), "alarm": prev_alarm} if previous else None),
        "recommend_retrain": recommend,
        "decision": "Người quyết định; tool không train, không đổi model, ngưỡng, alert hay priority.",
        "reasons": reasons,
    }


# --- Mô phỏng (protocol v2) -----------------------------------------------------------------
def inject_count(tp: int, fn_base: int, target_recall: float) -> int:
    """K = round(TP (1/R - 1)) - FN_base, không âm."""
    return max(0, int(round(tp * (1.0 / target_recall - 1.0))) - int(fn_base))


def simulate_alarm_cell(N_base: np.ndarray, F_base: np.ndarray, tp: int, fp: int, pi: np.ndarray,
                        rng: np.random.Generator, replicates: int = REPLICATES, inject_k: int = 0,
                        inject_probs: Optional[np.ndarray] = None, sensitivity: float = 1.0,
                        false_attack_rate: float = 0.0) -> Dict[str, Any]:
    """Một ô: tỷ lệ báo động, cảnh báo low, bias HT/Hajek, độ phủ CI, cặp kỳ cho cờ train lại.

    N_base, F_base: số flow không flag và số attack trong đó theo tầng của tổng thể trước khi chèn.
    Chèn ``inject_k`` attack bị bỏ sót, tầng lấy theo Multinomial(inject_k, inject_probs) mỗi replicate.
    """
    N_base, F_base, pi = (np.asarray(a, dtype=float) for a in (N_base, F_base, pi))
    shape = (replicates, len(STRATA))
    if inject_k > 0:
        probs = np.asarray(inject_probs, dtype=float)
        extra = rng.multinomial(int(inject_k), probs / probs.sum(), size=replicates).astype(float)
    else:
        extra = np.zeros(shape)
    F = F_base + extra
    N = N_base + extra
    pib = np.broadcast_to(pi, shape)
    fn_sel = rng.binomial(F.astype(np.int64), pib)
    ben_sel = rng.binomial((N_base - F_base).astype(np.int64), pib)
    n = (fn_sel + ben_sel).astype(float)
    y = (rng.binomial(fn_sel, sensitivity) + rng.binomial(ben_sel, false_attack_rate)).astype(float)
    b = ht_kg_bounds(N, n, y, pi)
    true_fn = F.sum(axis=1)
    true_recall = recall_of(tp, true_fn)
    alarm = alarm_of(tp, b["lo"])
    r_lo, r_hi = recall_of(tp, b["hi"]), recall_of(tp, b["lo"])
    covered = (r_lo <= true_recall + 1e-15) & (true_recall <= r_hi + 1e-15)
    hj, _ = hajek_total(N, n, y, pi)
    empty = (n == 0) & (N > 0)
    pairs = alarm[: replicates // 2 * 2].reshape(-1, 2)
    se = lambda a: float(np.std(a, ddof=1) / np.sqrt(len(a)))  # noqa: E731
    return {
        "true": {"fn_mean": float(true_fn.mean()), "recall_mean": float(np.mean(true_recall)),
                 "fpr": float(fpr_of(fp, float(N.sum(axis=1).mean()), float(true_fn.mean()))),
                 "unflagged_mean": float(N.sum(axis=1).mean()), "tp": int(tp), "fp": int(fp),
                 "fn_base_by_stratum": {h: int(v) for h, v in zip(STRATA, F_base)},
                 "injected": int(inject_k),
                 "injected_mean_by_stratum": {h: float(v) for h, v in zip(STRATA, extra.mean(axis=0))},
                 "unflagged_base_by_stratum": {h: int(v) for h, v in zip(STRATA, N_base)},
                 "below_target": bool(np.mean(true_recall) < RECALL_TARGET)},
        "inclusion_prob": {h: float(p) for h, p in zip(STRATA, pi)},
        "audited": {"expected": float(np.sum(N.mean(axis=0) * pi)), "mean": float(n.sum(axis=1).mean()),
                    "min": int(n.sum(axis=1).min()), "max": int(n.sum(axis=1).max()),
                    "mean_by_stratum": {h: float(v) for h, v in zip(STRATA, n.mean(axis=0))}},
        "alarm_rate": float(alarm.mean()),
        "alarm_rate_mc_se": float(np.sqrt(max(alarm.mean() * (1 - alarm.mean()), 1e-12) / replicates)),
        "low_stratum_positive_rate": float(np.mean(y[:, 0] >= 1)),
        "retrain_two_consecutive_rate": float(np.mean(pairs.all(axis=1))) if len(pairs) else None,
        "ci_coverage": float(covered.mean()),
        "recall_upper_median": float(np.nanmedian(r_hi)),
        "ht": {"fn_bias": float(np.mean(b["fn"] - true_fn)), "fn_bias_mc_se": se(b["fn"] - true_fn),
               "fn_rmse": float(np.sqrt(np.mean((b["fn"] - true_fn) ** 2)))},
        "hajek_v1": {"fn_bias": float(np.mean(hj - true_fn)), "fn_bias_mc_se": se(hj - true_fn)},
        "empty_stratum_rate": float(np.mean(empty.any(axis=1))),
        "empty_stratum_rate_by_stratum": {h: float(v) for h, v in zip(STRATA, empty.mean(axis=0))},
    }


def scale_population(base: Mapping[str, Any], factor: float) -> Dict[str, Any]:
    """Nhân mọi số đếm với ``factor`` và làm tròn (S4)."""
    out = dict(base)
    for key in ("N", "F"):
        out[key] = np.rint(np.asarray(base[key], dtype=float) * factor).astype(int)
    out["F"] = np.minimum(out["F"], out["N"])
    for key in ("tp", "fp", "inject_k"):
        out[key] = int(round(base[key] * factor))
    return out


def ns3_stratum_counts(path: Path, verify: bool = True) -> Dict[str, Any]:
    """Số flow attack bị bỏ sót (score < t_R) của testbed ns-3 theo tầng tại t_R."""
    path = Path(path)
    digest = sha256_file(path)
    if verify and digest != NS3_SHA256:
        raise ValueError("ns-3 scores sha256 mismatch")
    scores = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                row = json.loads(line)
                if int(row["is_attack"]) == 1 and float(row["score"]) < T_R:
                    scores.append(float(row["score"]))
    strata = strata_of(np.asarray(scores), T_R)
    counts = {h: int(np.sum(strata == h)) for h in STRATA}
    return {"sha256": digest, "missed_attack_flows": len(scores), "by_stratum": counts,
            "shares": {h: counts[h] / len(scores) for h in STRATA} if scores else None}


def build_scenarios(frame, ns3_shares: Mapping[str, float]) -> Dict[str, Dict[str, Any]]:
    """Tổng thể của từng kịch bản cho một nửa validation."""
    healthy = population_counts(frame, T_R)
    dropped = population_counts(frame, T_085)
    fn_base = int(healthy["F"].sum())
    probs = np.array([ns3_shares[h] for h in STRATA], dtype=float)
    base = {"N": healthy["N"], "F": healthy["F"], "tp": healthy["tp"], "fp": healthy["fp"],
            "design_N": healthy["N"], "threshold": T_R, "inject_k": 0, "inject_probs": None}
    out = {"S1_healthy": dict(base),
           "S2_high_stratum_drop": {"N": dropped["N"], "F": dropped["F"], "tp": dropped["tp"], "fp": dropped["fp"],
                                    "design_N": dropped["N"], "threshold": T_085, "inject_k": 0,
                                    "inject_probs": None}}
    for level in S3_LEVELS:
        out[f"S3_low_score_miss_R{level}"] = dict(base, inject_k=inject_count(healthy["tp"], fn_base, level),
                                                  inject_probs=probs, target_recall=level)
    out["S3b_low_stratum_only"] = dict(base, inject_k=inject_count(healthy["tp"], fn_base, S3_LEVELS[0]),
                                       inject_probs=np.array([1.0, 0.0, 0.0]), target_recall=S3_LEVELS[0])
    for spec in out.values():
        spec["total_flows"] = int(frame.shape[0])
    return out


def _run_cell(spec: Mapping[str, Any], design: str, rate: float, analyst: str, seed: int,
              replicates: int) -> Dict[str, Any]:
    n_by = dict(zip(STRATA, np.asarray(spec["design_N"]).tolist()))
    pi = allocate(n_by, rate, design)
    noise = ANALYSTS[analyst]
    cell = simulate_alarm_cell(spec["N"], spec["F"], spec["tp"], spec["fp"], np.array([pi[h] for h in STRATA]),
                               np.random.default_rng(seed), replicates, spec["inject_k"], spec["inject_probs"],
                               noise["sensitivity"], noise["false_attack_rate"])
    cell.update({"design": design, "rate": rate, "analyst": analyst, "seed": seed,
                 "threshold": spec["threshold"]})
    return cell


def n90(cells: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Số flow kiểm kỳ vọng nhỏ nhất trong lưới có power >= 0,90."""
    ok = sorted((c for c in cells if c["alarm_rate"] >= POWER_MIN), key=lambda c: c["audited"]["expected"])
    if not ok:
        return None
    c = ok[0]
    return {"audited_expected": round(c["audited"]["expected"], 1), "rate": c.get("rate"),
            "budget": c.get("budget"), "power": c["alarm_rate"]}


def simulate(ns3_scores: Path, output_dir: Path, replicates: int = REPLICATES, verify: bool = True,
             paths: Optional[Mapping[str, Path]] = None) -> Dict[str, Any]:
    paths = {k: Path(v) for k, v in (paths or {k: REPO_ROOT / v for k, v in DEFAULT_INPUTS.items()}).items()}
    hashes = {k: sha256_file(p) for k, p in paths.items()}
    if verify and any(hashes[k] != EXPECTED_INPUT_SHA256[k] for k in hashes):
        raise ValueError("Input sha256 mismatch")
    ns3 = ns3_stratum_counts(ns3_scores, verify=verify)
    frame = load_validation(paths)
    halves = {"V_A": frame[frame.half == "V_A"], "V_B": frame[frame.half == "V_B"]}
    scen = {h: build_scenarios(halves[h], ns3["shares"]) for h in halves}
    index = 0

    def seed() -> int:
        nonlocal index
        index += 1
        return SEED_BASE + index - 1

    # 1. Chọn r* trên V_A (STRAT, perfect, S1 + S2).
    selection = []
    for rate in RATES:
        s1 = _run_cell(scen["V_A"]["S1_healthy"], "STRAT", rate, "perfect", seed(), replicates)
        s2 = _run_cell(scen["V_A"]["S2_high_stratum_drop"], "STRAT", rate, "perfect", seed(), replicates)
        selection.append({"rate": rate, "audited_expected_S1": s1["audited"]["expected"],
                          "false_alarm_S1": s1["alarm_rate"], "power_S2": s2["alarm_rate"],
                          "true_recall_S1": s1["true"]["recall_mean"], "true_recall_S2": s2["true"]["recall_mean"],
                          "pass": s1["alarm_rate"] <= FALSE_ALARM_MAX and s2["alarm_rate"] >= POWER_MIN})
    chosen = next((r["rate"] for r in selection if r["pass"]), None)

    # 2. Lưới V_B.
    grid: List[Dict[str, Any]] = []
    for name, spec in scen["V_B"].items():
        for design in DESIGNS:
            for analyst in ANALYSTS:
                for rate in RATES:
                    cell = _run_cell(spec, design, rate, analyst, seed(), replicates)
                    cell["scenario"] = name
                    grid.append(cell)

    def pick(scenario: str, design: str = "STRAT", analyst: str = "perfect", rate: Optional[float] = None):
        rows = [c for c in grid if c["scenario"] == scenario and c["design"] == design and c["analyst"] == analyst]
        return rows if rate is None else next((c for c in rows if c["rate"] == rate), None)

    # 3. S4: đường cong theo khối lượng.
    vb_total = int(halves["V_B"].shape[0])
    volume_cells: List[Dict[str, Any]] = []
    s4_names = ("S1_healthy", "S2_high_stratum_drop", f"S3_low_score_miss_R{S3_LEVELS[0]}", "S3b_low_stratum_only")
    for volume in VOLUMES:
        factor = 1.0 if volume == VOLUMES[0] else volume / vb_total
        for name in s4_names:
            spec = scale_population(scen["V_B"][name], factor)
            spec["design_N"] = np.rint(np.asarray(scen["V_B"][name]["design_N"], dtype=float) * factor).astype(int)
            unflagged = float(np.sum(spec["design_N"]))
            for design in DESIGNS:
                for budget in BUDGETS:
                    rate = budget / unflagged
                    if rate > 1:
                        continue
                    cell = _run_cell(spec, design, rate, "perfect", seed(), replicates)
                    cell.update({"scenario": name, "volume": volume if volume != VOLUMES[0] else vb_total,
                                 "factor": factor, "budget": budget})
                    volume_cells.append(cell)

    # 4. Kết luận theo luật.
    verdicts: Dict[str, Any] = {"chosen_rate": chosen}
    if chosen is not None:
        s1 = pick("S1_healthy", rate=chosen)
        s2 = pick("S2_high_stratum_drop", rate=chosen)
        verdicts["S1_healthy"] = {"false_alarm": s1["alarm_rate"], "audited_expected": s1["audited"]["expected"],
                                  "true_recall": s1["true"]["recall_mean"],
                                  "verdict": "đạt" if s1["alarm_rate"] <= FALSE_ALARM_MAX else "trượt"}
        verdicts["S2_high_stratum_drop"] = {"power": s2["alarm_rate"], "audited_expected": s2["audited"]["expected"],
                                            "true_recall": s2["true"]["recall_mean"],
                                            "verdict": "đạt" if s2["alarm_rate"] >= POWER_MIN else "trượt"}
        for name in [n for n in scen["V_B"] if n.startswith("S3")]:
            c = pick(name, rate=chosen)
            verdicts[name] = {"power": c["alarm_rate"], "audited_expected": c["audited"]["expected"],
                              "true_recall": c["true"]["recall_mean"], "injected": c["true"]["injected"],
                              "verdict": "đạt" if c["alarm_rate"] >= POWER_MIN else "trượt",
                              "n90_V_B_STRAT": n90(pick(name)), "n90_V_B_SRS": n90(pick(name, design="SRS"))}
        s5 = {}
        for analyst in ("noisy_single", "noisy_double"):
            a1 = pick("S1_healthy", analyst=analyst, rate=chosen)
            a2 = pick("S2_high_stratum_drop", analyst=analyst, rate=chosen)
            a3 = pick(f"S3_low_score_miss_R{S3_LEVELS[0]}", analyst=analyst, rate=chosen)
            s5[analyst] = {"false_alarm_S1": a1["alarm_rate"], "power_S2": a2["alarm_rate"],
                           "power_S3": a3["alarm_rate"], "low_stratum_positive_S1": a1["low_stratum_positive_rate"],
                           "coverage_S1": a1["ci_coverage"], "coverage_S2": a2["ci_coverage"]}
        s5["verdict_noisy_double"] = ("đạt" if s5["noisy_double"]["false_alarm_S1"] <= FALSE_ALARM_MAX
                                      and s5["noisy_double"]["power_S2"] >= POWER_MIN else "trượt")
        verdicts["S5_label_noise"] = s5
    s6_cells = [c for c in grid if c["analyst"] == "perfect"
                and c["scenario"] in ("S1_healthy", "S2_high_stratum_drop")]
    failures = [{"scenario": c["scenario"], "design": c["design"], "rate": c["rate"], **c["ht"]} for c in s6_cells
                if abs(c["ht"]["fn_bias"]) > 3 * c["ht"]["fn_bias_mc_se"] + 1e-12]
    verdicts["S6_empty_stratum"] = {"cells": len(s6_cells), "ht_within_3se": len(s6_cells) - len(failures),
                                    "failures": failures, "verdict": "đạt" if not failures else "trượt"}
    s4 = []
    for volume in sorted({c["volume"] for c in volume_cells}):
        for design in DESIGNS:
            row: Dict[str, Any] = {"volume": volume, "design": design}
            fa = {c["budget"]: c for c in volume_cells if c["volume"] == volume and c["design"] == design
                  and c["scenario"] == "S1_healthy"}
            for name in s4_names[1:]:
                cells = [c for c in volume_cells if c["volume"] == volume and c["design"] == design
                         and c["scenario"] == name]
                best = n90(cells)
                if best is not None:
                    best["false_alarm_S1_same_budget"] = fa[best["budget"]]["alarm_rate"] if best["budget"] in fa else None
                row[name] = best
            s4.append(row)
    verdicts["S4_volume_curve"] = s4

    report = {
        "protocol": PROTOCOL, "protocol_sha256": sha256_file(REPO_ROOT / PROTOCOL), "commit": git_commit(),
        "inputs": {**{k: {"path": DEFAULT_INPUTS[k], "sha256": hashes[k]} for k in DEFAULT_INPUTS},
                   "ns3_missed_scores": {"path": "attack-testbed run-20261212T0654Z fixed/scores.jsonl (ngoài repo)",
                                         **ns3}},
        "replicates": replicates, "seed_base": SEED_BASE, "cells_run": index,
        "populations": {h: {name: {"total_flows": spec["total_flows"], "unflagged_by_stratum": dict(zip(
            STRATA, np.asarray(spec["N"]).tolist())), "fn_by_stratum": dict(zip(STRATA, np.asarray(spec["F"]).tolist())),
            "tp": spec["tp"], "fp": spec["fp"], "injected": spec["inject_k"], "threshold": spec["threshold"]}
            for name, spec in scen[h].items()} for h in scen},
        "rate_selection_V_A": selection,
        "verdicts": verdicts,
        "grid_V_B": grid,
        "volume_curve": volume_cells,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    head = {k: v for k, v in report.items() if k not in ("grid_V_B", "volume_curve")}
    text = json.dumps(head, ensure_ascii=False, indent=1, default=_json_default)[:-2]
    for key in ("grid_V_B", "volume_curve"):
        text += f',\n "{key}": [\n' + ",\n".join(
            "  " + json.dumps(_compact(c), ensure_ascii=False, separators=(",", ":"), default=_json_default)
            for c in report[key]) + "\n ]"
    (output_dir / "audit-channel.json").write_text(text + "\n}\n", encoding="utf-8")
    return report


def _compact(o: Any) -> Any:
    """Làm tròn số thực trong từng ô tới 6 chữ số có nghĩa để file report gọn (không đổi kết luận)."""
    if isinstance(o, dict):
        return {k: _compact(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_compact(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return float(f"{float(o):.6g}")
    return o


def _json_default(o: Any) -> Any:
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.bool_,)):
        return bool(o)
    raise TypeError(type(o))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    st = sub.add_parser("status", help="Trạng thái một kỳ (audit-status JSON)")
    st.add_argument("--period", type=Path, required=True)
    st.add_argument("--previous-status", type=Path)
    group = st.add_mutually_exclusive_group()
    group.add_argument("--psi-max", type=float)
    group.add_argument("--monitor-report", type=Path)
    st.add_argument("--monitor-cohort")
    st.add_argument("--output", type=Path, required=True)
    sim = sub.add_parser("simulate", help="Mô phỏng theo protocol audit-sampling.v2")
    sim.add_argument("--ns3-scores", type=Path, required=True)
    sim.add_argument("--output-dir", type=Path, required=True)
    sim.add_argument("--replicates", type=int, default=REPLICATES)
    args = parser.parse_args(argv)
    if args.command == "status":
        period = json.loads(args.period.read_text(encoding="utf-8"))
        previous = json.loads(args.previous_status.read_text(encoding="utf-8")) if args.previous_status else None
        psi, source = args.psi_max, ("--psi-max" if args.psi_max is not None else None)
        if args.monitor_report:
            psi = psi_from_monitor_report(args.monitor_report, args.monitor_cohort)
            source = f"online monitor report {args.monitor_report.name}"
        status = period_status(period, previous, psi, source)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(status, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(json.dumps({k: status[k] for k in ("period_id", "status", "alarm", "low_stratum_positive",
                                                 "recommend_retrain")}, ensure_ascii=False))
        return 0
    report = simulate(args.ns3_scores, args.output_dir, args.replicates)
    print(json.dumps({k: v for k, v in report["verdicts"].items() if k != "S4_volume_curve"}, ensure_ascii=False,
                     indent=1, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
