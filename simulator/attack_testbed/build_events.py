"""Dựng Event JSONL đúng contract từ records flow + file ground truth riêng.

Event chỉ chứa run_id, event_id, schema_version, replay_timestamp, features (đủ
43 cột). Nhãn kịch bản (benign/scan/synflood/slowloris/http_fuzz), host tấn công
và cửa sổ thời gian để ở file ground truth riêng, nối theo event_id. Nhãn, IP,
thời gian nguồn KHÔNG vào Event.

Nhãn kịch bản được gán theo bảng khai báo trước (scenario timeline), không nhìn
feature: mỗi flow thuộc kịch bản nào tùy srcip (host tấn công/nền) và khoảng
thời gian, do protocol khai báo. build_events chỉ áp bảng đó.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from simulator.attack_testbed.features import FEATURE_COLUMNS, load_from_paths

SCHEMA_VERSION = "1.0.0"


def validate_features(features):
    if set(features) != set(FEATURE_COLUMNS):
        raise ValueError("Event features phải đúng 43 cột")
    forbidden = {"label", "attack_cat", "srcip", "dstip", "stime", "ltime",
                 "record_id", "ground_truth", "target"}
    if forbidden.intersection(features):
        raise ValueError("Nhãn/metadata không được vào features")


def label_for(join_key, scenario_rules, default="benign"):
    """Gán nhãn kịch bản theo (srcip, khoảng stime) đã khai báo trước.

    scenario_rules: danh sách {"src": ip hoặc null, "stime_from": float|null,
    "stime_to": float|null, "scenario": str, "attacker": bool}. Luật đầu tiên
    khớp được dùng; không khớp thì default (benign).
    """
    src = join_key.get("srcip")
    stime = join_key.get("stime")
    for rule in scenario_rules:
        if "scenario" not in rule:
            # Mục chú thích (ví dụ "_comment") không phải luật; trước đây nó khớp mọi flow.
            continue
        if rule.get("src") not in (None, "", src):
            continue
        lo, hi = rule.get("stime_from"), rule.get("stime_to")
        if stime is not None:
            if lo is not None and stime < lo:
                continue
            if hi is not None and stime > hi:
                continue
        return rule.get("scenario", default), bool(rule.get("attacker", False))
    return default, False


def build(records, run_id, start_time, scenario_rules, *, step_seconds=1):
    """Trả về (events, ground_truth). Clock replay ảo cố định, cách step_seconds
    giây, không phải thời gian traffic gốc."""
    base = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    events, ground_truth = [], []
    for index, record in enumerate(records):
        features = record["features"]
        validate_features(features)
        event_id = f"evt-{index + 1:06d}"
        timestamp = (base + timedelta(seconds=index * step_seconds))
        events.append({
            "run_id": run_id,
            "event_id": event_id,
            "schema_version": SCHEMA_VERSION,
            "replay_timestamp": timestamp.isoformat().replace("+00:00", "Z"),
            "features": features,
        })
        scenario, attacker = label_for(record["join_key"], scenario_rules)
        ground_truth.append({
            "run_id": run_id,
            "event_id": event_id,
            "scenario": scenario,
            "is_attack": 1 if attacker else 0,
            # Khóa nối + stime nguồn chỉ ở ground truth, để đối chiếu, không vào Event.
            "srcip": record["join_key"].get("srcip"),
            "dstip": record["join_key"].get("dstip"),
            "sport": record["join_key"].get("sport"),
            "dsport": record["join_key"].get("dsport"),
            "source_stime": record["join_key"].get("stime"),
        })
    return events, ground_truth


def write_outputs(output_dir, run_id, events, ground_truth, meta):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    runtime = output_dir / "runtime"
    runtime.mkdir(exist_ok=True)
    replay_path = runtime / "replay.jsonl"
    with replay_path.open("w") as stream:
        for event in events:
            stream.write(json.dumps(event, ensure_ascii=False,
                                    sort_keys=True, separators=(",", ":")) + "\n")
    gt_path = output_dir / "ground_truth.jsonl"
    with gt_path.open("w") as stream:
        for row in ground_truth:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    (output_dir / "build_meta.json").write_text(
        json.dumps(dict(meta, run_id=run_id, event_count=len(events)),
                   ensure_ascii=False, indent=2) + "\n")
    return {"replay": str(replay_path), "ground_truth": str(gt_path)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Dựng Event + ground truth từ Argus/Zeek")
    parser.add_argument("--argus", required=True)
    parser.add_argument("--conn")
    parser.add_argument("--http")
    parser.add_argument("--ftp")
    parser.add_argument("--ct-state-ttl-lookup")
    parser.add_argument("--scenario-rules", required=True,
                        help="JSON: danh sách luật gán nhãn kịch bản")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--start-time", default="2026-12-12T00:00:00Z")
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args(argv)

    records, stats = load_from_paths(
        args.argus, conn_path=args.conn, http_path=args.http, ftp_path=args.ftp,
        ct_state_ttl_lookup_path=args.ct_state_ttl_lookup)
    scenario_rules = json.loads(Path(args.scenario_rules).read_text())
    events, ground_truth = build(records, args.run_id, args.start_time,
                                 scenario_rules)
    paths = write_outputs(args.output_dir, args.run_id, events, ground_truth,
                          meta={"extractor_stats": stats,
                                "note": "testbed OOD; chỉ test, không train/chọn ngưỡng"})
    print(json.dumps({"stats": stats, "outputs": paths,
                      "event_count": len(events)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
