"""Khoảng tin cậy theo cụm cho cổng thay model (protocol data/protocols/promotion-gate-cluster-ci.v1.json).

Chỉ báo cáo: kết quả nằm trong details.cluster_ci của R3/R5, không đổi luật pass. Bootstrap theo cụm (cặp host x
khối 15 phút, hoặc khối 15 phút theo stime), phân tầng theo đợt nếu có cột period, so với bootstrap i.i.d. theo dòng.
Cách dựng cụm và lấy lại phân tầng chỉnh từ evaluation/dec04_cluster_ci.py (#159), rút gọn cho ngưỡng cố định.
label, stime, srcip, dstip, period chỉ đọc trong evaluator.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np

PROTOCOL_PATH = Path("data/protocols/promotion-gate-cluster-ci.v1.json")
N_BOOT = 2000
SEED = 193
GATE_CODES = {"R3": 3, "R5": 5}
BLOCK_SECONDS = 900
MIN_CLUSTERS = 5
FEW_CLUSTERS = 30
R3_RECALL_TARGET = 0.995
R5_RECALL_NONINFERIORITY = 0.005
R5_ALERT_VOLUME_MAX_RATIO = 1.10


class InputUnavailable(ValueError):
    """Input per-event thiếu hoặc không dùng được; gate ghi not_available, không fail."""


def not_available(reason: str) -> Dict[str, Any]:
    return {"status": "not_available", "reason": reason, "protocol": str(PROTOCOL_PATH), "affects_pass": False}


# ---------------------------------------------------------------------------------------------------------------
# Đọc input


def read_events(path: Path) -> List[Dict[str, Any]]:
    """CSV (có header) hoặc JSONL; trả list dict. Ô rỗng giữ là None."""
    path = Path(path)
    if not path.is_file():
        raise InputUnavailable(f"Không có file per-event {path.name}")
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() in (".jsonl", ".ndjson"):
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    elif path.suffix.lower() == ".csv":
        rows = [{k: (v if v not in ("",) else None) for k, v in r.items()} for r in csv.DictReader(text.splitlines())]
    else:
        raise InputUnavailable(f"Định dạng {path.suffix!r} không hỗ trợ (dùng .csv hoặc .jsonl)")
    if not rows:
        raise InputUnavailable(f"File per-event {path.name} rỗng")
    return rows


def _binary(value: Any, column: str, index: int, allow_none: bool) -> Optional[int]:
    if value is None or (isinstance(value, str) and value.strip().lower() in ("", "null", "none")):
        if allow_none:
            return None
        raise InputUnavailable(f"Dòng {index}: thiếu {column}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise InputUnavailable(f"Dòng {index}: {column} không phải số ({value!r})") from exc
    if number not in (0.0, 1.0):
        raise InputUnavailable(f"Dòng {index}: {column} phải là 0 hoặc 1 ({value!r})")
    return int(number)


def _float_or_nan(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return number if math.isfinite(number) else float("nan")


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


# ---------------------------------------------------------------------------------------------------------------
# Cụm


def cluster_codes(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Mã cụm từng dòng, tầng của từng cụm, khóa đã dùng và số dòng thiếu khóa (cụm riêng)."""
    columns = set().union(*(r.keys() for r in rows))
    if {"srcip", "dstip"} <= columns:
        scheme = "session"
    elif "stime" in columns:
        scheme = "time15"
    else:
        raise InputUnavailable("Không có cột khóa cụm (stime, hoặc srcip và dstip)")
    has_period = "period" in columns
    keys: List[str] = []
    strata: List[str] = []
    missing = unknown = 0
    for i, row in enumerate(rows):
        stime = _float_or_nan(row.get("stime"))
        period = (_text(row.get("period")) or "unknown") if has_period else "all"
        key = None
        if math.isfinite(stime):
            key = str(int(math.floor(stime / BLOCK_SECONDS)))
            if scheme == "session":
                src, dst = _text(row.get("srcip")), _text(row.get("dstip"))
                key = None if not src or not dst else key + "|" + "|".join(sorted((src, dst)))
        if period == "unknown" or key is None:
            missing += int(key is None)
            unknown += int(key is not None)
            key = f"row{i}"
        keys.append(period + "#" + key)
        strata.append(period)
    uniques: Dict[str, int] = {}
    codes = np.fromiter((uniques.setdefault(k, len(uniques)) for k in keys), dtype=np.int64, count=len(keys))
    cluster_stratum = np.empty(len(uniques), dtype=object)
    for code, stratum in zip(codes, strata):
        cluster_stratum[code] = stratum
    return {"scheme": scheme, "codes": codes, "cluster_stratum": cluster_stratum.astype(str),
            "stratified_by": "period" if has_period else None, "rows_singleton_missing_key": missing,
            "rows_singleton_unknown_period": unknown}


def iid_codes(strata: np.ndarray) -> Dict[str, Any]:
    return {"codes": np.arange(len(strata), dtype=np.int64), "cluster_stratum": np.asarray(strata, dtype=str)}


def draw_counts(cluster_stratum: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Số lần mỗi cụm được chọn trong một mẫu: trong mỗi tầng lấy lại có hoàn lại đúng số cụm của tầng."""
    counts = np.zeros(len(cluster_stratum), dtype=np.float64)
    for stratum in np.unique(cluster_stratum):
        members = np.flatnonzero(cluster_stratum == stratum)
        picks = members[rng.integers(0, len(members), size=len(members))]
        counts += np.bincount(picks, minlength=len(cluster_stratum))
    return counts


def aggregate(stats: np.ndarray, codes: np.ndarray, n_clusters: int) -> np.ndarray:
    out = np.zeros((n_clusters, stats.shape[1]), dtype=np.float64)
    np.add.at(out, codes, stats)
    return out


def bootstrap_totals(stats: np.ndarray, cc: Dict[str, Any], n_boot: int, seed_material: Sequence[int]) -> np.ndarray:
    """(n_boot, k): tổng có trọng số của các cột thống kê trong từng mẫu."""
    agg = aggregate(stats, cc["codes"], len(cc["cluster_stratum"]))
    rng = np.random.default_rng(list(seed_material))
    out = np.empty((n_boot, stats.shape[1]), dtype=np.float64)
    for b in range(n_boot):
        out[b] = draw_counts(cc["cluster_stratum"], rng) @ agg
    return out


# ---------------------------------------------------------------------------------------------------------------
# Tóm tắt


def _ratio(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    num, den = np.asarray(num, dtype=float), np.asarray(den, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(den > 0, num / np.where(den > 0, den, 1.0), np.nan)


def _ci(values: np.ndarray) -> Optional[Dict[str, Any]]:
    finite = values[np.isfinite(values)]
    if not len(finite):
        return None
    return {"ci_95": [float(np.percentile(finite, 2.5)), float(np.percentile(finite, 97.5))],
            "sd": float(np.std(finite, ddof=1)) if len(finite) > 1 else None, "n_valid_replicates": int(len(finite))}


def summarize(point: float, cluster_values: np.ndarray, iid_values: np.ndarray, support_clusters: int) -> Dict[str, Any]:
    """Một chỉ số: điểm, CI cụm, CI iid, tỷ số độ rộng và design effect; ít cụm thì không ghi CI."""
    out: Dict[str, Any] = {"point": None if not math.isfinite(point) else float(point),
                           "clusters_in_denominator": int(support_clusters)}
    if not math.isfinite(point):
        return {**out, "status": "undefined", "reason": "Mẫu số bằng 0"}
    if support_clusters < MIN_CLUSTERS:
        return {**out, "status": "insufficient_clusters",
                "reason": f"{support_clusters} cụm trong mẫu số, cần >= {MIN_CLUSTERS}"}
    cluster, iid = _ci(cluster_values), _ci(iid_values)
    if cluster is None or iid is None:
        return {**out, "status": "undefined", "reason": "Không có mẫu bootstrap hữu hạn"}
    width_c = cluster["ci_95"][1] - cluster["ci_95"][0]
    width_i = iid["ci_95"][1] - iid["ci_95"][0]
    var_i = (iid["sd"] or 0.0) ** 2
    return {**out, "status": "ok", "few_clusters": support_clusters < FEW_CLUSTERS,
            "cluster": cluster, "iid": iid,
            "width_ratio_cluster_over_iid": (width_c / width_i) if width_i > 0 else None,
            "design_effect": ((cluster["sd"] or 0.0) ** 2 / var_i) if var_i > 0 else None}


def _support(columns: np.ndarray, codes: np.ndarray) -> int:
    """Số cụm có ít nhất một dòng với cột (mẫu số) > 0."""
    return int(len(np.unique(codes[np.asarray(columns) > 0])))


def _run(stats: np.ndarray, names: Sequence[str], metrics: Dict[str, Callable[[Dict[str, np.ndarray]], np.ndarray]],
         denominators: Dict[str, str], cc: Dict[str, Any], gate: str, n_boot: int) -> Dict[str, Any]:
    iid = iid_codes(cc["cluster_stratum"][cc["codes"]])
    seed = GATE_CODES[gate]
    boot_c = bootstrap_totals(stats, cc, n_boot, (SEED, seed, 0))
    boot_i = bootstrap_totals(stats, iid, n_boot, (SEED, seed, 1))
    total = stats.sum(axis=0)
    as_cols = lambda m: {n: m[..., j] for j, n in enumerate(names)}  # noqa: E731
    out = {}
    for metric, fn in metrics.items():
        point = float(fn(as_cols(total[None, :]))[0])
        support = _support(stats[:, names.index(denominators[metric])], cc["codes"])
        out[metric] = summarize(point, fn(as_cols(boot_c)), fn(as_cols(boot_i)), support)
    return out


def _cluster_block(cc: Dict[str, Any], n_rows: int) -> Dict[str, Any]:
    strata = cc["cluster_stratum"]
    return {"key": cc["scheme"], "stratified_by": cc["stratified_by"], "rows": int(n_rows),
            "clusters_total": int(len(strata)),
            "clusters_by_stratum": {s: int(np.sum(strata == s)) for s in sorted(set(strata.tolist()))},
            "rows_singleton_missing_key": int(cc["rows_singleton_missing_key"]),
            "rows_singleton_unknown_period": int(cc["rows_singleton_unknown_period"])}


def _largest_share(column: np.ndarray, codes: np.ndarray) -> Optional[float]:
    sizes = np.bincount(codes, weights=np.asarray(column, dtype=float))
    return float(sizes.max() / sizes.sum()) if sizes.sum() > 0 else None


def _header(gate: str, n_boot: int) -> Dict[str, Any]:
    return {"status": "computed", "protocol": str(PROTOCOL_PATH), "affects_pass": False, "gate": gate,
            "bootstrap": {"replicates": n_boot, "seed": SEED, "rng": [SEED, GATE_CODES[gate]],
                          "interval": "percentile 2.5-97.5"}}


def _lower(metric: Dict[str, Any]) -> Optional[float]:
    return metric["cluster"]["ci_95"][0] if metric.get("status") == "ok" else None


def _upper(metric: Dict[str, Any]) -> Optional[float]:
    return metric["cluster"]["ci_95"][1] if metric.get("status") == "ok" else None


def _check(value: Optional[float], ok: Callable[[float], bool]) -> Optional[bool]:
    return None if value is None else bool(ok(value))


# ---------------------------------------------------------------------------------------------------------------
# R3: một model, ngưỡng registry cố định


def offline_cluster_ci(rows: Sequence[Dict[str, Any]], threshold: float, n_boot: int = N_BOOT,
                       evidence_recall: Optional[float] = None) -> Dict[str, Any]:
    if not rows:
        raise InputUnavailable("Input per-event rỗng")
    labels, preds, missing = [], [], 0
    for i, row in enumerate(rows):
        labels.append(_binary(row.get("label"), "label", i, allow_none=False))
        if "score" in row:
            score = _float_or_nan(row.get("score"))
            pred = None if not math.isfinite(score) else int(score >= float(threshold))
        elif "pred" in row:
            pred = _binary(row.get("pred"), "pred", i, allow_none=True)
        else:
            raise InputUnavailable(f"Dòng {i}: cần cột score hoặc pred")
        missing += int(pred is None)
        preds.append(0 if pred is None else pred)
    y, p = np.asarray(labels), np.asarray(preds)
    names = ["pos", "tp", "neg", "fp", "alerts"]
    stats = np.column_stack([y == 1, (y == 1) & (p == 1), y == 0, (y == 0) & (p == 1), p == 1]).astype(float)
    cc = cluster_codes(rows)
    metrics = {"recall": lambda c: _ratio(c["tp"], c["pos"]), "fpr": lambda c: _ratio(c["fp"], c["neg"]),
               "precision": lambda c: _ratio(c["tp"], c["alerts"])}
    result = _run(stats, names, metrics, {"recall": "pos", "fpr": "neg", "precision": "alerts"}, cc, "R3", n_boot)
    out = _header("R3", n_boot)
    out.update({"threshold": float(threshold), "clusters": _cluster_block(cc, len(rows)),
                "counts": {"attacks": int(y.sum()), "benign": int((y == 0).sum()), "tp": int(stats[:, 1].sum()),
                           "fp": int(stats[:, 3].sum()), "no_prediction_counted_as_negative": missing},
                "largest_cluster_share": {"attacks": _largest_share(stats[:, 0], cc["codes"]),
                                          "benign": _largest_share(stats[:, 2], cc["codes"])},
                "metrics": result,
                "informational_checks": {
                    "affects_pass": False,
                    "recall_ci_lower_ge_target": _check(_lower(result["recall"]), lambda v: v >= R3_RECALL_TARGET),
                    "recall_target": R3_RECALL_TARGET}})
    if evidence_recall is not None and result["recall"]["point"] is not None:
        diff = abs(float(evidence_recall) - result["recall"]["point"])
        out["consistency"] = {"evidence_recall": float(evidence_recall), "abs_diff": diff, "matches": diff <= 1e-4}
    return out


# ---------------------------------------------------------------------------------------------------------------
# R5: production và candidate ghép cặp


def shadow_cluster_ci(rows: Sequence[Dict[str, Any]], n_boot: int = N_BOOT,
                      report_counts: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    if not rows:
        raise InputUnavailable("Input per-event rỗng")
    labels, prod, cand = [], [], []
    missing = {"production": 0, "candidate": 0}
    for i, row in enumerate(rows):
        labels.append(_binary(row.get("label"), "label", i, allow_none=False))
        for role, column, sink in (("production", "production_pred", prod), ("candidate", "candidate_pred", cand)):
            if column not in row:
                raise InputUnavailable(f"Dòng {i}: thiếu cột {column}")
            value = _binary(row.get(column), column, i, allow_none=True)
            missing[role] += int(value is None)
            sink.append(0 if value is None else value)
    y, pp, pc = np.asarray(labels), np.asarray(prod), np.asarray(cand)
    names = ["pos", "neg", "tp_p", "fp_p", "tp_c", "fp_c", "alerts_p", "alerts_c"]
    stats = np.column_stack([y == 1, y == 0, (y == 1) & (pp == 1), (y == 0) & (pp == 1), (y == 1) & (pc == 1),
                             (y == 0) & (pc == 1), pp == 1, pc == 1]).astype(float)
    cc = cluster_codes(rows)
    metrics = {
        "production_recall": lambda c: _ratio(c["tp_p"], c["pos"]),
        "candidate_recall": lambda c: _ratio(c["tp_c"], c["pos"]),
        "recall_diff": lambda c: _ratio(c["tp_c"], c["pos"]) - _ratio(c["tp_p"], c["pos"]),
        "production_fpr": lambda c: _ratio(c["fp_p"], c["neg"]),
        "candidate_fpr": lambda c: _ratio(c["fp_c"], c["neg"]),
        "fpr_diff": lambda c: _ratio(c["fp_c"], c["neg"]) - _ratio(c["fp_p"], c["neg"]),
        "production_precision": lambda c: _ratio(c["tp_p"], c["alerts_p"]),
        "candidate_precision": lambda c: _ratio(c["tp_c"], c["alerts_c"]),
        "alert_ratio": lambda c: _ratio(c["alerts_c"], c["alerts_p"]),
    }
    denominators = {"production_recall": "pos", "candidate_recall": "pos", "recall_diff": "pos",
                    "production_fpr": "neg", "candidate_fpr": "neg", "fpr_diff": "neg",
                    "production_precision": "alerts_p", "candidate_precision": "alerts_c", "alert_ratio": "alerts_p"}
    result = _run(stats, names, metrics, denominators, cc, "R5", n_boot)
    counts = {role: {"tp": int(stats[:, names.index(f"tp_{r}")].sum()), "fp": int(stats[:, names.index(f"fp_{r}")].sum()),
                     "no_prediction_counted_as_negative": missing[role]}
              for role, r in (("production", "p"), ("candidate", "c"))}
    out = _header("R5", n_boot)
    out.update({"clusters": _cluster_block(cc, len(rows)),
                "counts": {"events": int(len(y)), "attacks": int(y.sum()), "benign": int((y == 0).sum()), **counts},
                "largest_cluster_share": {"attacks": _largest_share(stats[:, 0], cc["codes"]),
                                          "benign": _largest_share(stats[:, 1], cc["codes"])},
                "metrics": result,
                "informational_checks": {
                    "affects_pass": False,
                    "recall_diff_ci_lower_ge_minus_noninferiority": _check(
                        _lower(result["recall_diff"]), lambda v: v >= -R5_RECALL_NONINFERIORITY),
                    "alert_ratio_ci_upper_le_max": _check(
                        _upper(result["alert_ratio"]), lambda v: v <= R5_ALERT_VOLUME_MAX_RATIO),
                    "recall_noninferiority": R5_RECALL_NONINFERIORITY,
                    "alert_volume_max_ratio": R5_ALERT_VOLUME_MAX_RATIO}})
    if report_counts:
        mismatches = []
        for role, key in (("production", "production_served"), ("candidate", "candidate_shadow")):
            reported = report_counts.get(key) or {}
            for field in ("tp", "fp"):
                if reported.get(field) != counts[role][field]:
                    mismatches.append(f"{role}.{field}: per-event {counts[role][field]}, report {reported.get(field)}")
        out["consistency"] = {"matches_online_report": not mismatches, "mismatches": mismatches}
    return out


# ---------------------------------------------------------------------------------------------------------------
# Gọi từ gate: không bao giờ ném lỗi ra ngoài


def safe_offline(path: Optional[Path], threshold: Any, evidence_recall: Any = None, n_boot: int = N_BOOT) -> Dict[str, Any]:
    if path is None:
        return not_available("Không có input per-event cho tập xác nhận (--validation-events); "
                             "score từng dòng V_B chưa có trong repo")
    try:
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise InputUnavailable(f"Ngưỡng registry không hợp lệ: {threshold!r}")
        recall = evidence_recall if isinstance(evidence_recall, (int, float)) and not isinstance(evidence_recall, bool) else None
        return offline_cluster_ci(read_events(path), float(threshold), n_boot, recall)
    except InputUnavailable as exc:
        return not_available(str(exc))
    except Exception as exc:  # noqa: BLE001 - chỉ báo cáo, không làm gate fail
        return {"status": "error", "reason": f"{type(exc).__name__}: {str(exc)[:200]}", "affects_pass": False,
                "protocol": str(PROTOCOL_PATH)}


def safe_shadow(path: Optional[Path], report_counts: Optional[Dict[str, Any]] = None,
                n_boot: int = N_BOOT) -> Dict[str, Any]:
    if path is None:
        return not_available("Không có input per-event của nhánh shadow (--shadow-events); "
                             "online_pipeline chưa xuất dự đoán từng event")
    try:
        return shadow_cluster_ci(read_events(path), n_boot, report_counts)
    except InputUnavailable as exc:
        return not_available(str(exc))
    except Exception as exc:  # noqa: BLE001 - chỉ báo cáo, không làm gate fail
        return {"status": "error", "reason": f"{type(exc).__name__}: {str(exc)[:200]}", "affects_pass": False,
                "protocol": str(PROTOCOL_PATH)}
