"""Gom alert DEC04 offline theo host và cửa sổ thời gian (lớp 1, chỉ evaluator).

Protocol: data/protocols/alert-grouping-offline.v1.json. Chỉ validation, không mở test. srcip/dstip/stime đọc từ
raw qua source_file/source_row, chỉ dùng trong evaluator; không vào feature hay suy luận. Bước gom chỉ nhận
cột host/thời gian; nhãn chỉ dùng sau đó để đo độ thuần, FP theo host và TP mất. Output không chứa IP.

    python -m evaluation.alert_grouping --raw-root RAW --output-dir OUT
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from evaluation.base_rate_precision import (DEFAULT_GROUND_TRUTH, DEFAULT_IDS, DEFAULT_SCORES, REPO_ROOT, T_R,
                                            check_inputs, git_commit, load_validation, read_raw_columns,
                                            sha256_file, write_csv)

PROTOCOL = "data/protocols/alert-grouping-offline.v1.json"
KEYS = ("src", "dst", "pair")
WINDOWS: Sequence[Optional[int]] = (1, 5, 15, None)
CURVE_K: Sequence[Any] = (1, 2, 3, 5, 10, 20, "all")
COVERAGE_TARGETS = (0.5, 0.8, 0.9, 0.95, 0.99)
ATTACK_PREFIX = "175.45.176"
HOST_COLUMNS = ("srcip", "dstip", "stime")


def anonymize_hosts(ips: Sequence[str], attack_prefix: str = ATTACK_PREFIX) -> Dict[str, str]:
    """IP -> nhãn /24 (S-1, S-2, ...; dải tấn công công bố là S-atk) + .hN theo thứ tự chuỗi trong /24."""
    unique = sorted(set(str(ip) for ip in ips))
    prefixes = sorted({ip.rsplit(".", 1)[0] if ip.count(".") == 3 else ip for ip in unique})
    labels, index = {}, 0
    for prefix in prefixes:
        if prefix == attack_prefix:
            labels[prefix] = "S-atk"
        else:
            index += 1
            labels[prefix] = f"S-{index}"
    mapping, counters = {}, {}
    for ip in unique:
        prefix = ip.rsplit(".", 1)[0] if ip.count(".") == 3 else ip
        counters[prefix] = counters.get(prefix, 0) + 1
        mapping[ip] = f"{labels[prefix]}.h{counters[prefix]}"
    return mapping


def key_values(hosts: pd.DataFrame, key: str) -> pd.Series:
    if key == "src":
        return hosts["srcip"].astype(str)
    if key == "dst":
        return hosts["dstip"].astype(str)
    if key == "pair":
        return hosts["srcip"].astype(str) + ">" + hosts["dstip"].astype(str)
    raise ValueError(f"Unknown key: {key}")


def group_codes(hosts: pd.DataFrame, key: str, window_minutes: Optional[int]) -> np.ndarray:
    """Mã nhóm chỉ từ srcip/dstip/stime. Cửa sổ cố định floor(stime / (60*w)); stime trống là nhóm riêng."""
    unexpected = set(hosts.columns) - set(HOST_COLUMNS)
    if unexpected:
        raise ValueError(f"Grouping accepts only host/time columns, got {sorted(unexpected)}")
    keys = key_values(hosts, key).reset_index(drop=True)
    if window_minutes is not None:
        seconds = pd.to_numeric(hosts["stime"].astype("string").str.strip(), errors="coerce").reset_index(drop=True)
        block = np.floor(seconds.to_numpy(dtype=float) / (60.0 * window_minutes))
        bucket = pd.Series(block).map(lambda v: "" if np.isnan(v) else str(int(v)))
        missing = seconds.isna().to_numpy()
        bucket[missing] = ["nan-" + str(i) for i in np.flatnonzero(missing)]
        keys = keys + "#" + bucket
    codes, _ = pd.factorize(keys, sort=False)
    return codes.astype(np.int64)


def grouping_stats(codes: np.ndarray, labels: np.ndarray) -> Dict[str, Any]:
    """Độ thuần sau khi gom; nhãn chỉ dùng ở đây."""
    if len(codes) == 0:
        return {"alerts": 0, "groups": 0}
    sizes = np.bincount(codes)
    tp_per = np.bincount(codes, weights=(labels == 1).astype(float)).astype(np.int64)
    present = sizes > 0
    sizes, tp_per = sizes[present], tp_per[present]
    fp_per = sizes - tp_per
    all_tp, all_fp = (fp_per == 0), (tp_per == 0)
    mixed = ~(all_tp | all_fp)
    return {
        "alerts": int(sizes.sum()), "tp": int(tp_per.sum()), "fp": int(fp_per.sum()), "groups": int(len(sizes)),
        "alerts_per_group_mean": float(sizes.mean()), "alerts_per_group_median": float(np.median(sizes)),
        "alerts_per_group_p90": float(np.percentile(sizes, 90)), "alerts_per_group_max": int(sizes.max()),
        "singleton_groups": int(np.sum(sizes == 1)),
        "groups_all_tp": int(all_tp.sum()), "groups_all_fp": int(all_fp.sum()), "groups_mixed": int(mixed.sum()),
        "alerts_in_all_tp": int(sizes[all_tp].sum()), "alerts_in_all_fp": int(sizes[all_fp].sum()),
        "alerts_in_mixed": int(sizes[mixed].sum()),
        "tp_in_mixed": int(tp_per[mixed].sum()), "fp_in_mixed": int(fp_per[mixed].sum()),
        "reduction_alerts_per_group": float(sizes.sum() / len(sizes)),
    }


def rank_fp_keys(keys: pd.Series, labels: np.ndarray) -> pd.DataFrame:
    """Khóa xếp theo FP giảm dần (hòa: TP tăng dần, rồi token)."""
    frame = pd.DataFrame({"key": keys.to_numpy(), "fp": (labels == 0).astype(int), "tp": (labels == 1).astype(int)})
    table = frame.groupby("key", sort=False).sum().reset_index()
    table = table[table.fp > 0].sort_values(["fp", "tp", "key"], ascending=[False, True, True], kind="mergesort")
    return table.reset_index(drop=True)


def exclusion_effect(excluded: set, keys: pd.Series, labels: np.ndarray, attacks_total: int) -> Dict[str, Any]:
    hit = keys.isin(excluded).to_numpy()
    fp_total, tp_total = int(np.sum(labels == 0)), int(np.sum(labels == 1))
    fp_removed, tp_lost = int(np.sum(hit & (labels == 0))), int(np.sum(hit & (labels == 1)))
    return {"fp_removed": fp_removed, "fp_total": fp_total,
            "fp_removed_share": fp_removed / fp_total if fp_total else None,
            "tp_lost": tp_lost, "tp_total": tp_total, "attacks_total": attacks_total,
            "recall_after": (tp_total - tp_lost) / attacks_total if attacks_total else None,
            "recall_before": tp_total / attacks_total if attacks_total else None}


def fp_host_curve(keys: pd.Series, labels: np.ndarray, attacks_total: int,
                  curve_k: Sequence[Any] = CURVE_K) -> Dict[str, Any]:
    ranking = rank_fp_keys(keys, labels)
    fp_total = int(np.sum(labels == 0))
    cumulative = ranking.fp.cumsum().to_numpy()
    rows = []
    for k in curve_k:
        n = len(ranking) if k == "all" else min(int(k), len(ranking))
        effect = exclusion_effect(set(ranking.key.iloc[:n]), keys, labels, attacks_total)
        rows.append({"k": str(k), "keys_used": n, **effect})
    k_for = {}
    for target in COVERAGE_TARGETS:
        reach = np.flatnonzero(cumulative >= target * fp_total - 1e-9) if fp_total else []
        k_for[str(target)] = int(reach[0] + 1) if len(reach) else None
    all_keys = pd.DataFrame({"key": keys.to_numpy(), "tp": (labels == 1).astype(int), "fp": (labels == 0).astype(int)})
    per_key = all_keys.groupby("key").sum()
    return {"keys_with_alerts": int(len(per_key)), "keys_with_fp": int(np.sum(per_key.fp > 0)),
            "keys_with_fp_and_tp": int(np.sum((per_key.fp > 0) & (per_key.tp > 0))),
            "keys_with_tp": int(np.sum(per_key.tp > 0)), "fp_total": fp_total,
            "k_to_cover_fp_share": k_for, "curve": rows, "ranking": ranking}


def holdout_effect(select_keys: pd.Series, select_labels: np.ndarray, eval_keys: pd.Series,
                   eval_labels: np.ndarray, eval_attacks: int, curve_k: Sequence[Any] = CURVE_K) -> List[Dict[str, Any]]:
    ranking = rank_fp_keys(select_keys, select_labels)
    rows = []
    for k in curve_k:
        n = len(ranking) if k == "all" else min(int(k), len(ranking))
        rows.append({"k": str(k), "keys_used": n,
                     **exclusion_effect(set(ranking.key.iloc[:n]), eval_keys, eval_labels, eval_attacks)})
    return rows


def anonymized_top(ranking: pd.DataFrame, key: str, mapping: Dict[str, str], top: int = 10) -> List[Dict[str, Any]]:
    out = []
    for row in ranking.head(top).itertuples(index=False):
        token = ">".join(mapping[p] for p in row.key.split(">")) if key == "pair" else mapping[row.key]
        out.append({"key": token, "fp": int(row.fp), "tp": int(row.tp)})
    return out


def srcip_prefix_breakdown(frame: pd.DataFrame, threshold: float = T_R) -> Dict[str, Any]:
    """Mô tả thêm sau khi xem kết quả (không khai báo trước): flow theo srcip trong/ngoài dải tấn công,
    nhãn và đợt; số flow và số bị gắn alert. Chỉ evaluator."""
    in_attack = frame.srcip.astype(str).str.startswith(ATTACK_PREFIX + ".").to_numpy()
    alert = frame.score.to_numpy(dtype=float) >= threshold
    labels, period = frame.label.to_numpy(dtype=int), frame.period.to_numpy(dtype=str)
    rows = []
    for side, side_mask in (("S-atk", in_attack), ("other", ~in_attack)):
        for label in (0, 1):
            for per in ("all", "P1", "P2"):
                mask = side_mask & (labels == label) & ((period == per) if per != "all" else True)
                n, flagged = int(mask.sum()), int((mask & alert).sum())
                rows.append({"src_side": side, "label": label, "period": per, "flows": n, "alerts": flagged,
                             "alert_rate": flagged / n if n else None})
    return {"post_hoc": True, "note": "Thêm sau khi thấy FP gần như toàn bộ từ S-atk; không thuộc protocol v1.",
            "rows": rows}


def analyse(frame: pd.DataFrame, threshold: float = T_R) -> Dict[str, Any]:
    """frame: score, label, half, period, srcip, dstip, stime (một dòng mỗi flow validation)."""
    alerts = frame[frame.score.to_numpy(dtype=float) >= threshold].reset_index(drop=True)
    labels = alerts.label.to_numpy(dtype=int)
    hosts = alerts.loc[:, list(HOST_COLUMNS)]
    attacks_total = int(np.sum(frame.label.to_numpy() == 1))
    mapping = anonymize_hosts(pd.concat([frame.srcip, frame.dstip]).astype(str).tolist())
    groupings = []
    for key in KEYS:
        for window in WINDOWS:
            stats = grouping_stats(group_codes(hosts, key, window), labels)
            groupings.append({"key": key, "window_minutes": "none" if window is None else window, **stats})
    fp_hosts: Dict[str, Any] = {}
    for key in KEYS:
        keys = key_values(hosts, key).reset_index(drop=True)
        curve = fp_host_curve(keys, labels, attacks_total)
        ranking = curve.pop("ranking")
        curve["top10"] = anonymized_top(ranking, key, mapping)
        holdouts = {}
        for name, sel, ev in (("V_A_to_V_B", alerts.half == "V_A", alerts.half == "V_B"),
                              ("P1_to_P2", alerts.period == "P1", alerts.period == "P2")):
            sel, ev = sel.to_numpy(), ev.to_numpy()
            target = "V_B" if name == "V_A_to_V_B" else "P2"
            column = "half" if name == "V_A_to_V_B" else "period"
            ev_attacks = int(np.sum((frame[column] == target).to_numpy() & (frame.label.to_numpy() == 1)))
            holdouts[name] = holdout_effect(keys[sel].reset_index(drop=True), labels[sel],
                                            keys[ev].reset_index(drop=True), labels[ev], ev_attacks)
        curve["holdout"] = holdouts
        fp_hosts[key] = curve
    tp_src = alerts.srcip[labels == 1].astype(str)
    attack_side = {
        "tp_alerts": int(np.sum(labels == 1)),
        "tp_unique_srcip": int(tp_src.nunique()),
        "tp_share_from_attack_prefix": float(np.mean(tp_src.str.startswith(ATTACK_PREFIX + "."))) if len(tp_src) else None,
        "tp_by_src_label": {mapping[k]: int(v) for k, v in tp_src.value_counts().items()},
        "fp_unique_srcip": int(alerts.srcip[labels == 0].nunique()),
        "fp_share_from_attack_prefix": (float(np.mean(alerts.srcip[labels == 0].astype(str).str.startswith(
            ATTACK_PREFIX + "."))) if np.any(labels == 0) else None),
        "fp_from_attack_prefix": int(np.sum(alerts.srcip[labels == 0].astype(str).str.startswith(ATTACK_PREFIX + "."))),
    }
    return {"post_hoc_srcip_prefix_breakdown": srcip_prefix_breakdown(frame, threshold),
            "denominators": {"validation_rows": int(len(frame)), "attacks": attacks_total,
                             "benign": int(np.sum(frame.label.to_numpy() == 0)), "alerts": int(len(alerts)),
                             "tp": int(np.sum(labels == 1)), "fp": int(np.sum(labels == 0)),
                             "unique_srcip": int(frame.srcip.nunique()), "unique_dstip": int(frame.dstip.nunique()),
                             "stime_unreadable_alerts": int(pd.to_numeric(alerts.stime, errors="coerce").isna().sum())},
            "groupings": groupings, "fp_by_host": fp_hosts, "attack_side": attack_side}


def _pct(v: Optional[float], d: int = 1) -> str:
    return "n/a" if v is None else f"{100 * v:.{d}f}%".replace(".", ",")


def render_markdown(report: Dict[str, Any]) -> str:
    d = report["denominators"]
    lines = ["# Gom alert offline theo host (DEC04 seed 42, t_R, validation)", "",
             f"Protocol `{PROTOCOL}`. Mẫu số: {d['validation_rows']} flow validation, {d['attacks']} attack, "
             f"{d['benign']} benign; {d['alerts']} alert = {d['tp']} TP + {d['fp']} FP.", "",
             "## Kiểu gom", "",
             "| Khóa | Cửa sổ (phút) | Nhóm | Alert/nhóm TB | Median | p90 | Max | Nhóm 1 alert | Toàn attack (alert) | Toàn FP (alert) | Lẫn (alert; TP/FP) |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in report["groupings"]:
        lines.append(f"| {g['key']} | {g['window_minutes']} | {g['groups']} | {g['alerts_per_group_mean']:.1f} | "
                     f"{g['alerts_per_group_median']:.0f} | {g['alerts_per_group_p90']:.0f} | {g['alerts_per_group_max']} | "
                     f"{g['singleton_groups']} | {g['groups_all_tp']} ({g['alerts_in_all_tp']}) | "
                     f"{g['groups_all_fp']} ({g['alerts_in_all_fp']}) | {g['groups_mixed']} ({g['alerts_in_mixed']}; "
                     f"{g['tp_in_mixed']}/{g['fp_in_mixed']}) |")
    for key, c in report["fp_by_host"].items():
        lines += ["", f"## FP theo khóa `{key}` (không cửa sổ)", "",
                  f"Khóa có alert {c['keys_with_alerts']}, có FP {c['keys_with_fp']}, có cả FP và TP "
                  f"{c['keys_with_fp_and_tp']}. k nhỏ nhất phủ 50/80/90/95/99% FP: "
                  + ", ".join(f"{v}" for v in c["k_to_cover_fp_share"].values()) + ".", "",
                  "| Top-k | FP bỏ được | Phần FP | TP mất | Recall sau loại trừ |", "|---|---|---|---|---|"]
        for r in c["curve"]:
            lines.append(f"| {r['k']} ({r['keys_used']}) | {r['fp_removed']}/{r['fp_total']} | {_pct(r['fp_removed_share'])} | "
                         f"{r['tp_lost']}/{r['tp_total']} | {_pct(r['recall_after'], 2)} |")
        for name, rows in c["holdout"].items():
            lines += ["", f"Holdout {name}:", "", "| Top-k | FP bỏ được | Phần FP | TP mất | Recall sau |", "|---|---|---|---|---|"]
            for r in rows:
                lines.append(f"| {r['k']} ({r['keys_used']}) | {r['fp_removed']}/{r['fp_total']} | {_pct(r['fp_removed_share'])} | "
                             f"{r['tp_lost']}/{r['tp_total']} | {_pct(r['recall_after'], 2)} |")
        lines += ["", "Top 10 (ẩn danh): " + "; ".join(f"{t['key']} FP {t['fp']} TP {t['tp']}" for t in c["top10"])]
    a = report["attack_side"]
    lines += ["", "## Phía attack", "",
              f"{a['tp_alerts']} TP đến từ {a['tp_unique_srcip']} srcip; phần từ S-atk (175.45.176.0/24): "
              f"{_pct(a['tp_share_from_attack_prefix'])}. FP đến từ {a['fp_unique_srcip']} srcip; phần từ S-atk: "
              f"{_pct(a['fp_share_from_attack_prefix'])}."]
    post = report.get("post_hoc_srcip_prefix_breakdown")
    if post:
        lines += ["", "## Mô tả thêm sau khi xem kết quả (không khai báo trước)", "",
                  "| srcip | Nhãn | Đợt | Flow | Alert | Tỷ lệ alert |", "|---|---|---|---|---|---|"]
        for r in post["rows"]:
            lines.append(f"| {r['src_side']} | {r['label']} | {r['period']} | {r['flows']} | {r['alerts']} | "
                         f"{_pct(r['alert_rate'], 3)} |")
    return "\n".join(lines) + "\n"


def run(raw_root: Path, output_dir: Path, scores: Path, ids: Path, ground_truth: Path,
        commit: str = "unknown") -> Dict[str, Any]:
    inputs = check_inputs({"scores": scores, "ids": ids, "ground_truth": ground_truth})
    raw = read_raw_columns(raw_root)
    frame = load_validation(scores, ids, ground_truth, raw)
    result = analyse(frame)
    report = {"protocol": PROTOCOL, "protocol_sha256": sha256_file(REPO_ROOT / PROTOCOL), "code_commit": commit,
              "test_split_accessed": False, "threshold_t_R": T_R, "input_sha256": inputs,
              "ip_in_output": False, **result}
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "alert-grouping.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                    encoding="utf-8")
    write_csv(output_dir / "alert-grouping.csv", report["groupings"])
    curve_rows = [{"key": key, "selection": "in_sample", **r} for key, c in report["fp_by_host"].items() for r in c["curve"]]
    curve_rows += [{"key": key, "selection": name, **r} for key, c in report["fp_by_host"].items()
                   for name, rows in c["holdout"].items() for r in rows]
    write_csv(output_dir / "fp-host-curve.csv", curve_rows)
    (output_dir / "alert-grouping.md").write_text(render_markdown(report), encoding="utf-8")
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
