"""Thử họ luật ct_* khai báo trước trên dòng raw UNSW-NB15 (không đọc nhãn).

Protocol: data/protocols/attack-testbed-fidelity.v1.json, mục S4_timing_ct.
Mỗi cấu hình (cửa sổ W bản ghi, thứ tự stime/ltime, tính hay không tính kết nối
hiện tại) tính lại 7 cột ct_* từ srcip/sport/dstip/dsport/service rồi so khớp
đúng với giá trị trong file raw. Chọn trên file chọn, kiểm trên file kiểm.

Raw UNSW-NB15_1..4.csv không có header; thứ tự cột theo NUSW-NB15_features.csv.
Script chỉ đọc các cột khóa, thời gian và ct_*; không đọc attack_cat/Label.
"""
from __future__ import annotations

import argparse
import csv
import itertools
import json
from collections import Counter, deque
from pathlib import Path

# Chỉ số cột (0-based) trong raw UNSW-NB15_1..4.csv.
COL = {"srcip": 0, "sport": 1, "dstip": 2, "dsport": 3, "service": 13,
       "stime": 28, "ltime": 29}
CT_COLUMNS = ["ct_srv_src", "ct_srv_dst", "ct_dst_ltm", "ct_src_ltm",
              "ct_src_dport_ltm", "ct_dst_sport_ltm", "ct_dst_src_ltm"]
CT_INDEX = dict(zip(CT_COLUMNS, [40, 41, 42, 43, 44, 45, 46]))

WINDOWS = [5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 80, 90, 100]
ORDERS = ["stime", "ltime"]
INCLUDE_CURRENT = [True, False]


def _keys(src, dst, sport, dport, service):
    """Khóa đếm cho từng cột ct_* (cùng nghĩa với ConnectionCounters)."""
    return {
        "ct_srv_src": (service, src),
        "ct_srv_dst": (service, dst),
        "ct_dst_ltm": dst,
        "ct_src_ltm": src,
        "ct_src_dport_ltm": (src, dport),
        "ct_dst_sport_ltm": (dst, sport),
        "ct_dst_src_ltm": (src, dst),
    }


def sliding_counts(records, window, include_current):
    """Đếm ct_* trên W bản ghi liền trước (O(1) mỗi bản ghi).

    records: dãy (src, dst, sport, dport, service) đã theo thứ tự thời gian.
    Trả về list dict 7 cột.
    """
    counters = {name: Counter() for name in CT_COLUMNS}
    recent = deque()
    out = []
    for rec in records:
        keys = _keys(*rec)
        row = {name: counters[name][keys[name]] + (1 if include_current else 0)
               for name in CT_COLUMNS}
        out.append(row)
        recent.append(keys)
        for name in CT_COLUMNS:
            counters[name][keys[name]] += 1
        if len(recent) > window:
            old = recent.popleft()
            for name in CT_COLUMNS:
                counters[name][old[name]] -= 1
    return out


def read_raw(path, limit):
    rows = []
    with open(path, newline="", encoding="latin-1") as stream:
        for raw in itertools.islice(csv.reader(stream), limit):
            rows.append({
                "rec": (raw[COL["srcip"]], raw[COL["dstip"]], raw[COL["sport"]],
                        raw[COL["dsport"]], raw[COL["service"]]),
                "stime": float(raw[COL["stime"]]),
                "ltime": float(raw[COL["ltime"]]),
                "ct": {name: int(float(raw[CT_INDEX[name]])) for name in CT_COLUMNS},
            })
    return rows


def evaluate(rows, window, order, include_current):
    ordered = sorted(rows, key=lambda r: r[order])
    counts = sliding_counts([r["rec"] for r in ordered], window, include_current)
    exact = {name: 0 for name in CT_COLUMNS}
    for row, got in zip(ordered, counts):
        for name in CT_COLUMNS:
            if got[name] == row["ct"][name]:
                exact[name] += 1
    n = len(ordered)
    per = {name: exact[name] / n for name in CT_COLUMNS}
    return {"window": window, "order": order, "include_current": include_current,
            "rows": n, "exact_by_column": per,
            "exact_mean": sum(per.values()) / len(per)}


def search(select_rows, check_rows):
    results = [evaluate(select_rows, w, o, c)
               for w in WINDOWS for o in ORDERS for c in INCLUDE_CURRENT]
    results.sort(key=lambda r: -r["exact_mean"])
    best = results[0]
    current = evaluate(select_rows, 100, "stime", True)
    best_check = evaluate(check_rows, best["window"], best["order"],
                          best["include_current"])
    current_check = evaluate(check_rows, 100, "stime", True)
    return {"select_all": results, "best_on_select": best,
            "current_rule_on_select": current, "best_on_check": best_check,
            "current_rule_on_check": current_check}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Thử họ luật ct_* trên raw UNSW")
    parser.add_argument("--select-csv", required=True)
    parser.add_argument("--check-csv", required=True)
    parser.add_argument("--rows", type=int, default=50000)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    result = search(read_raw(args.select_csv, args.rows),
                    read_raw(args.check_csv, args.rows))
    result["select_file"] = Path(args.select_csv).name
    result["check_file"] = Path(args.check_csv).name
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n")
    b, bc = result["best_on_select"], result["best_on_check"]
    print(json.dumps({"best": {k: b[k] for k in ("window", "order", "include_current", "exact_mean")},
                      "best_check_mean": bc["exact_mean"],
                      "current_select_mean": result["current_rule_on_select"]["exact_mean"],
                      "current_check_mean": result["current_rule_on_check"]["exact_mean"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
