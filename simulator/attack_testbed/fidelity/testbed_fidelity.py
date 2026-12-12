"""Đo độ trung thực đặc trưng testbed so với train UNSW-NB15 (không đọc điểm model).

Protocol: data/protocols/attack-testbed-fidelity.v1.json. Đọc Event (replay.jsonl),
ground truth kịch bản (chỉ để tách flow nền/tấn công và lấy thời gian nguồn), và
tùy chọn argus.csv + conn.log của cùng run cho các kiểm S3/S5. Tính:

- PSI từng đặc trưng so với train-reference đóng băng (bins của online monitor),
  cho flow nền và cho mọi flow; tỷ lệ rơi vào bin ngoài cùng so với kỳ vọng;
- kiểm riêng các nghi phạm S1..S5.

Không dùng điểm model, không chọn ngưỡng.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from evaluation.online_monitor import (ALARM, CATEGORICAL, FrozenReference,
                                       feature_frame, level)
from simulator.attack_testbed.features import (FEATURE_COLUMNS, _read_zeek_log,
                                               normalize_proto)

ATTACK_START_SECONDS = 10.0  # lịch chế độ B: tấn công đầu tiên bắt đầu ở 10 s


def _jsonl(path):
    with Path(path).open() as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def outer_bins(ref, frame, col):
    spec = ref.bins[col]
    if spec["kind"] != "num" or not spec["edges"]:
        return None
    dist = ref.distribution(frame[col], col)
    exp = ref.expected[col]
    # bin 0: <= edge đầu; bin len(edges): > edge cuối; phần tử cuối là thiếu.
    return {"below_first_edge": float(dist[0]), "below_expected": float(exp[0]),
            "above_last_edge": float(dist[len(spec["edges"])]),
            "above_expected": float(exp[len(spec["edges"])])}


def per_feature(ref, frame_bg, frame_all):
    psi_bg = ref.psi(frame_bg)
    psi_all = ref.psi(frame_all)
    rows = {}
    for col in FEATURE_COLUMNS:
        bg = psi_bg["psi"].get(col)
        rows[col] = {
            "psi_background": bg,
            "level_background": level(bg) if bg is not None else "skipped",
            "psi_all": psi_all["psi"].get(col),
            "level_all": level(psi_all["psi"][col]) if col in psi_all["psi"] else "skipped",
            "pass": (bg is not None and bg < ALARM),
            "outer_bins_background": outer_bins(ref, frame_bg, col),
            "outer_bins_all": outer_bins(ref, frame_all, col),
        }
    evaluated = [c for c in FEATURE_COLUMNS if rows[c]["psi_background"] is not None]
    return rows, {"features": len(FEATURE_COLUMNS), "evaluated": len(evaluated),
                  "pass": sum(1 for c in evaluated if rows[c]["pass"]),
                  "skipped_low_observed_background": psi_bg["skipped_low_observed"]}


def suspects(events, truth, argus_rows=None, conn_rows=None):
    tcp = [e for e in events if e["features"]["proto"] == "tcp"]
    out = {}
    swin_bad = sum(1 for e in tcp if e["features"]["swin"] > 255 or e["features"]["dwin"] > 255)
    out["S1_swin_dwin"] = {
        "tcp_flows": len(tcp), "tcp_with_window_gt_255": swin_bad,
        "share": swin_bad / len(tcp) if tcp else None,
        "swin_values_top": Counter(e["features"]["swin"] for e in tcp).most_common(4),
    }
    hs = [e for e in tcp if (e["features"]["synack"] or 0) > 0]
    low = sum(1 for e in hs if e["features"]["stcpb"] <= 1)
    out["S2_stcpb_dtcpb"] = {
        "tcp_flows_with_handshake": len(hs), "stcpb_le_1": low,
        "share": low / len(hs) if hs else None,
        "tcp_all_stcpb_le_1_share": (sum(1 for e in tcp if e["features"]["stcpb"] <= 1) / len(tcp))
        if tcp else None,
        "stcpb_median_handshake": _median([e["features"]["stcpb"] for e in hs]),
    }
    groups = {"background": [], "attack": []}
    for e in events:
        gt = truth[e["event_id"]]
        groups["attack" if gt["is_attack"] else "background"].append((e, gt))
    timing = {}
    for name, rows in groups.items():
        tcp_rows = [(e, gt) for e, gt in rows if e["features"]["proto"] == "tcp"]
        pre = [e["features"]["synack"] for e, gt in tcp_rows
               if (gt.get("source_stime") or 0) < ATTACK_START_SECONDS and e["features"]["synack"] > 0]
        during = [e["features"]["synack"] for e, gt in tcp_rows
                  if (gt.get("source_stime") or 0) >= ATTACK_START_SECONDS and e["features"]["synack"] > 0]
        timing[name] = {
            "flows": len(rows), "tcp_flows": len(tcp_rows),
            "synack_median_pre_attack": _median(pre), "synack_median_during_attack": _median(during),
            "synack_n_pre": len(pre), "synack_n_during": len(during),
            "dur_median": _median([e["features"]["dur"] for e, _ in rows]),
            "sintpkt_median": _median([e["features"]["sintpkt"] for e, _ in rows]),
            "spkts_median": _median([e["features"]["spkts"] for e, _ in rows]),
            "state_top": Counter(e["features"]["state"] for e, _ in rows).most_common(4),
            "service_top": Counter(e["features"]["service"] for e, _ in rows).most_common(4),
            "ct_dst_ltm_median": _median([e["features"]["ct_dst_ltm"] for e, _ in rows]),
            "ct_src_ltm_median": _median([e["features"]["ct_src_ltm"] for e, _ in rows]),
            "ct_srv_src_median": _median([e["features"]["ct_srv_src"] for e, _ in rows]),
            "ct_state_ttl_nonzero": sum(1 for e, _ in rows if e["features"]["ct_state_ttl"]),
        }
    bg = timing["background"]
    pre, during = bg["synack_median_pre_attack"], bg["synack_median_during_attack"]
    timing["pass_rule"] = "median nền trong tấn công <= 5 x trước tấn công và <= 0,01 s"
    timing["pass"] = (pre is not None and during is not None and during <= 5 * pre and during <= 0.01)
    out["S4_timing_ct"] = timing

    if argus_rows is not None and conn_rows is not None:
        def key(src, sport, dst, dport, proto):
            return (str(src), str(sport), str(dst), str(dport), str(proto))
        a5 = Counter(key(r["saddr"], r["sport"], r["daddr"], r["dport"], normalize_proto(r["proto"]))
                     for r in argus_rows if normalize_proto(r["proto"]) in ("tcp", "udp"))
        z = defaultdict(list)
        for c in conn_rows:
            z[key(c.get("id.orig_h"), c.get("id.orig_p"), c.get("id.resp_h"), c.get("id.resp_p"),
                  str(c.get("proto") or "").lower())].append(c)
        syn_reuse = sum(1 for v in z.values()
                        if sum(1 for c in v if str(c.get("history") or "").startswith("S")) > 1)
        gaps = []
        for v in z.values():
            if len(v) > 1:
                ts = sorted(float(c["ts"]) for c in v)
                gaps.append(ts[-1] - ts[0])
        out["S3_flow_merge"] = {
            "argus_tcp_udp_flows": sum(a5.values()), "argus_tuples_with_gt1_flow": sum(1 for v in a5.values() if v > 1),
            "zeek_conns": len(conn_rows), "zeek_tuples": len(z),
            "zeek_tuples_split_into_fragments": len(gaps),
            "zeek_fragment_gap_median_s": _median(gaps),
            "zeek_tuples_with_gt1_syn_conn": syn_reuse,
        }
        zeek_service = {k: next((c.get("service") for c in v if c.get("service") not in (None, "", "-")), None)
                        for k, v in z.items()}
        missing = checked = 0
        for e in events:
            if e["features"]["proto"] != "tcp":
                continue
            gt = truth[e["event_id"]]
            k = key(gt["srcip"], gt["sport"], gt["dstip"], gt["dsport"], "tcp")
            svc = zeek_service.get(k)
            if svc:
                checked += 1
                if e["features"]["service"] == "-":
                    missing += 1
        out["S5_service_join"] = {"tcp_flows_with_zeek_service": checked,
                                  "service_lost": missing,
                                  "share": missing / checked if checked else None}
    return out


def evaluate(replay, ground_truth, reference, argus=None, conn=None):
    events = _jsonl(replay)
    truth = {row["event_id"]: row for row in _jsonl(ground_truth)}
    ref = FrozenReference(json.loads(Path(reference).read_text()))
    bg_events = [e for e in events if not truth[e["event_id"]]["is_attack"]]
    frame_all = feature_frame(events, ref.columns)
    frame_bg = feature_frame(bg_events, ref.columns)
    rows, summary = per_feature(ref, frame_bg, frame_all)
    argus_rows = list(csv.DictReader(open(argus))) if argus else None
    conn_rows = _read_zeek_log(conn) if conn else None
    return {
        "protocol": "soc-attack-testbed-fidelity-v1",
        "flows": len(events), "background_flows": len(bg_events),
        "attack_flows": len(events) - len(bg_events),
        "summary": summary, "per_feature": rows,
        "suspects": suspects(events, truth, argus_rows, conn_rows),
        "categorical_note": f"Cột phân loại {list(CATEGORICAL)} tính PSI trên top-15 + other.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Đo độ trung thực đặc trưng testbed")
    parser.add_argument("--replay", required=True)
    parser.add_argument("--ground-truth", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--argus")
    parser.add_argument("--conn")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    report = evaluate(args.replay, args.ground_truth, args.reference, args.argus, args.conn)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2, default=float) + "\n")
    print(json.dumps({"summary": report["summary"],
                      "S1": report["suspects"]["S1_swin_dwin"]["share"],
                      "S2": report["suspects"]["S2_stcpb_dtcpb"]["share"],
                      "S4_pass": report["suspects"]["S4_timing_ct"]["pass"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
