"""Kiểm độ trung thực bộ trích: chạy features.py trên pcap gốc UNSW-NB15 rồi so
với CSV gốc theo khóa srcip/sport/dstip/dsport/stime, đo sai lệch từng feature.

Điều kiện tiên quyết trước khi tin kết quả test OOD: nếu bộ trích của ta (Argus
+ Zeek phiên bản của ta) lệch quá ngưỡng khai báo so với giá trị trong CSV gốc
thì dừng, không chạy campaign. Ngưỡng khai báo ở protocol
data/protocols/attack-testbed-ood.v1.json.

Script này KHÔNG chọn ngưỡng model và không đọc nhãn: nó chỉ so sánh giá trị
feature đã trích với feature gốc trên cùng flow.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

from simulator.attack_testbed.features import (FEATURE_COLUMNS, NUMERIC_REQUIRED,
                                               NUMERIC_NULLABLE, normalize_port,
                                               load_from_paths)

# Cột khóa nối trong CSV gốc UNSW-NB15 (file UNSW-NB15_1..4.csv không header;
# dùng NUSW-NB15_features.csv để biết thứ tự). Người gọi cung cấp CSV đã có
# header theo tên cột feature chuẩn.
JOIN_COLUMNS = ["srcip", "sport", "dstip", "dsport", "stime"]

# Feature khó tái tạo: sai lệch được báo riêng, không chặn theo cùng ngưỡng.
HARD_FEATURES = {"ct_state_ttl", "swin", "dwin", "stcpb", "dtcpb",
                 "ct_srv_src", "ct_srv_dst", "ct_dst_ltm", "ct_src_ltm",
                 "ct_src_dport_ltm", "ct_dst_sport_ltm", "ct_dst_src_ltm"}


def _num(value):
    if value is None:
        return None
    text = str(value).strip()
    if text in ("", "-"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def load_reference_csv(path):
    """CSV gốc có header tên cột feature + khóa nối. Trả dict khóa->row."""
    index = {}
    with Path(path).open() as stream:
        for row in csv.DictReader(stream):
            key = (str(row.get("srcip", "")).strip(),
                   normalize_port(row.get("sport")),
                   str(row.get("dstip", "")).strip(),
                   normalize_port(row.get("dsport")),
                   _num(row.get("stime")))
            index[key] = row
    return index


def _rel_error(got, ref):
    if ref is None or got is None:
        return None
    if ref == 0:
        return abs(got - ref)
    return abs(got - ref) / abs(ref)


def compare(records, reference_index, *, stime_tol=1.0):
    """So từng feature số; trả thống kê sai lệch theo feature."""
    per_feature = {name: {"n": 0, "exact": 0, "abs_errors": [], "rel_errors": [],
                          "missing_mismatch": 0}
                   for name in FEATURE_COLUMNS}
    matched = 0
    unmatched = 0
    for record in records:
        jk = record["join_key"]
        key = (jk["srcip"], jk["sport"], jk["dstip"], jk["dsport"], jk["stime"])
        ref = reference_index.get(key)
        if ref is None and jk["stime"] is not None:
            # Thử khớp theo dung sai stime nếu chênh do làm tròn.
            for cand_key, cand in reference_index.items():
                if (cand_key[0], cand_key[1], cand_key[2], cand_key[3]) == key[:4] \
                        and cand_key[4] is not None \
                        and abs(cand_key[4] - jk["stime"]) <= stime_tol:
                    ref = cand
                    break
        if ref is None:
            unmatched += 1
            continue
        matched += 1
        for name in FEATURE_COLUMNS:
            got = record["features"][name]
            if name in ("proto", "state", "service"):
                ref_val = str(ref.get(name, "")).strip().lower()
                got_val = str(got).strip().lower()
                per_feature[name]["n"] += 1
                if ref_val == got_val or (ref_val in ("", "-") and got_val in ("", "-")):
                    per_feature[name]["exact"] += 1
                continue
            ref_num = _num(ref.get(name))
            got_num = got if isinstance(got, (int, float)) else None
            stat = per_feature[name]
            stat["n"] += 1
            if (ref_num is None) != (got_num is None):
                stat["missing_mismatch"] += 1
                continue
            if ref_num is None and got_num is None:
                stat["exact"] += 1
                continue
            if math.isclose(got_num, ref_num, rel_tol=1e-6, abs_tol=1e-9):
                stat["exact"] += 1
            stat["abs_errors"].append(abs(got_num - ref_num))
            rel = _rel_error(got_num, ref_num)
            if rel is not None:
                stat["rel_errors"].append(rel)
    return per_feature, matched, unmatched


def summarize(per_feature, matched, unmatched, thresholds):
    def pct(values, q):
        if not values:
            return None
        values = sorted(values)
        idx = min(len(values) - 1, int(q * (len(values) - 1)))
        return values[idx]

    feature_report = {}
    core_fail = []
    for name, stat in per_feature.items():
        n = stat["n"]
        exact_frac = stat["exact"] / n if n else None
        median_rel = pct(stat["rel_errors"], 0.5)
        p95_rel = pct(stat["rel_errors"], 0.95)
        feature_report[name] = {
            "n": n,
            "exact_fraction": exact_frac,
            "median_rel_error": median_rel,
            "p95_rel_error": p95_rel,
            "missing_mismatch": stat["missing_mismatch"],
            "hard_to_reproduce": name in HARD_FEATURES,
        }
        if name not in HARD_FEATURES and exact_frac is not None:
            if exact_frac < thresholds.get("core_exact_fraction_min", 0.90):
                core_fail.append(name)
    verdict = "pass" if not core_fail and matched >= thresholds.get("min_matched_flows", 1) else "fail"
    return {
        "matched_flows": matched,
        "unmatched_flows": unmatched,
        "thresholds": thresholds,
        "core_features_failing": core_fail,
        "verdict": verdict,
        "note": "Feature khó tái tạo báo riêng, không chặn verdict lõi; ct_state_ttl "
                "phụ thuộc bảng tra, swin/dwin/stcpb/dtcpb và ct_* phụ thuộc phiên "
                "bản Argus và luật cửa sổ.",
        "per_feature": feature_report,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Kiểm độ trung thực bộ trích feature")
    parser.add_argument("--argus", required=True)
    parser.add_argument("--conn")
    parser.add_argument("--http")
    parser.add_argument("--ftp")
    parser.add_argument("--ct-state-ttl-lookup")
    parser.add_argument("--reference-csv", required=True,
                        help="CSV gốc UNSW-NB15 (có header) của phần pcap đã dùng")
    parser.add_argument("--thresholds", help="JSON ngưỡng; mặc định lấy trong code")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)

    thresholds = {"core_exact_fraction_min": 0.90, "min_matched_flows": 20}
    if args.thresholds:
        thresholds.update(json.loads(Path(args.thresholds).read_text()))

    records, _ = load_from_paths(args.argus, conn_path=args.conn,
                                 http_path=args.http, ftp_path=args.ftp,
                                 ct_state_ttl_lookup_path=args.ct_state_ttl_lookup)
    reference = load_reference_csv(args.reference_csv)
    per_feature, matched, unmatched = compare(records, reference)
    report = summarize(per_feature, matched, unmatched, thresholds)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"verdict": report["verdict"], "matched": matched,
                      "unmatched": unmatched,
                      "core_failing": report["core_features_failing"]},
                     ensure_ascii=False))
    return 0 if report["verdict"] == "pass" else 3


if __name__ == "__main__":
    raise SystemExit(main())
