"""Cohort cho monitor online v2 (protocol data/protocols/online-monitor.v2.json).

Từ validation của dataset v2 (không dùng test), sắp theo (stime, record_id), tách hai đợt ghi:
P1 (stime trước 2015-02-01) và P2. Lấy block liên tiếp ở giữa mỗi đợt, không dùng nhãn để chọn:

- P1: 2000 event bắt đầu tại len(P1)//2 - 1000.
- P2: 1000 event bắt đầu tại len(P2)//2 - 500.

Đầu ra hai replay không nhãn (cùng schema development mà backend dùng):
- ``control/``: run ``monitor-control``, 2000 event P1.
- ``shift/``: run ``monitor-shift``, 1000 event đầu block P1 rồi 1000 event P2 (điểm chuyển ở event 1001).
Nhãn chỉ ghi vào ``evaluator/ground_truth.csv`` của từng replay; monitor không đọc.
"""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

from simulator.build_demo_cohort import CATEGORICAL, DEFAULT_SCHEMA, read_rows, to_number
from simulator.build_replay import write_csv
from simulator.events import canonical_bytes, file_sha256, validate_event

PERIOD_BOUNDARY = int(datetime(2015, 2, 1, tzinfo=timezone.utc).timestamp())
P1_BLOCK = 2000
P2_BLOCK = 1000
SHIFT_P1 = 1000


def middle_block(order: List[int], size: int) -> List[int]:
    if len(order) < size:
        raise ValueError(f"Đợt chỉ có {len(order)} event, cần {size}")
    start = max(0, len(order) // 2 - size // 2)
    return order[start:start + size]


def load_validation(dataset_root: Path):
    manifest = json.loads((dataset_root / "split_manifest.json").read_text())
    if manifest.get("dataset_version") != "2.0.0" or not manifest.get("input_contract_ready"):
        raise ValueError("Cần dataset v2 chuẩn của A")
    frames = {}
    for suffix in ("features", "ids", "metadata", "ground_truth"):
        name = f"validation_{suffix}.csv"
        if file_sha256(dataset_root / name) != manifest["artifacts"][name]["sha256"]:
            raise ValueError(f"Source checksum mismatch: {name}")
        frames[suffix] = read_rows(dataset_root / name)
    n = len(frames["ids"])
    if any(len(rows) != n for rows in frames.values()):
        raise ValueError("Split files differ in length")
    for i in range(n):
        rid = frames["ids"][i]["record_id"]
        if frames["metadata"][i]["record_id"] != rid or frames["ground_truth"][i]["record_id"] != rid:
            raise ValueError("IDs/metadata/ground truth do not align")
    if set(frames["features"][0]) != set(manifest["feature_columns"]):
        raise ValueError("Wrong source feature columns")
    return frames, file_sha256(dataset_root / "split_manifest.json")


def write_replay(output: Path, frames, manifest_sha: str, positions: List[int], run_id: str,
                 period_of: Dict[int, str], schema_path: Path, start_time: datetime,
                 note: Dict[str, Any]) -> Dict[str, Any]:
    schema = json.loads(Path(schema_path).read_text())
    events, truth = [], []
    for ordinal, position in enumerate(positions):
        features = {k: (v if k in CATEGORICAL else to_number(v)) for k, v in frames["features"][position].items()}
        event_id = f"evt-{ordinal + 1:05d}"
        event = {"run_id": run_id, "event_id": event_id, "schema_version": "1.0.0",
                 "replay_timestamp": (start_time + timedelta(seconds=ordinal)).isoformat().replace("+00:00", "Z"),
                 "features": features}
        validate_event(event, schema)
        events.append(event)
        target = frames["ground_truth"][position]
        truth.append({"run_id": run_id, "event_id": event_id, "record_id": frames["ids"][position]["record_id"],
                      "stime": frames["metadata"][position]["stime"], "period": period_of[position],
                      "label": target["label"], "attack_cat": target["attack_cat"]})
    runtime = output / "runtime"
    runtime.mkdir(parents=True)
    (output / "evaluator").mkdir()
    (runtime / "replay.jsonl").write_bytes(b"\n".join(canonical_bytes(e) for e in events) + b"\n")
    shutil.copyfile(schema_path, runtime / "event.schema.json")
    write_csv(output / "evaluator/ground_truth.csv", truth)
    periods = [t["period"] for t in truth]
    manifest = {
        "purpose": "online_monitor_v2_fixture_not_benchmark", "protocol": "data/protocols/online-monitor.v2.json",
        "dataset_version": "2.0.0", "source_split": "validation",
        "source_dataset_manifest_sha256": manifest_sha,
        "event_count": len(events), "run_id": run_id, "schema_file": "event.schema.json",
        "schema_status": "A_development_fixture_not_shared_contract_freeze",
        "schema_sha256": file_sha256(runtime / "event.schema.json"),
        "replay_sha256": file_sha256(runtime / "replay.jsonl"),
        "ground_truth_sha256": file_sha256(output / "evaluator/ground_truth.csv"),
        "period_counts": {p: periods.count(p) for p in sorted(set(periods))},
        "switch_event_index": next((i for i, p in enumerate(periods) if p != periods[0]), None),
        "attacks": sum(t["label"] == "1" for t in truth),
        "clock_note": "Virtual replay clock (1 event/second) keeps original stime order; not original traffic time",
        **note,
    }
    (runtime / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


def build(dataset_root: Path, output_root: Path, *, schema_path: Path = DEFAULT_SCHEMA,
          start_time: str = "2026-12-09T00:00:00Z", p1_block: int = P1_BLOCK, p2_block: int = P2_BLOCK,
          shift_p1: int = SHIFT_P1) -> Dict[str, Any]:
    dataset_root, output_root = Path(dataset_root), Path(output_root)
    if output_root.exists():
        raise FileExistsError("Chọn thư mục đầu ra mới")
    if not 0 < shift_p1 <= p1_block:
        raise ValueError("shift_p1 phải trong (0, p1_block]")
    frames, manifest_sha = load_validation(dataset_root)
    n = len(frames["ids"])
    order = sorted(range(n), key=lambda i: (int(frames["metadata"][i]["stime"]), frames["ids"][i]["record_id"]))
    period_of = {i: ("P1" if int(frames["metadata"][i]["stime"]) < PERIOD_BOUNDARY else "P2") for i in range(n)}
    p1 = [i for i in order if period_of[i] == "P1"]
    p2 = [i for i in order if period_of[i] == "P2"]
    block1, block2 = middle_block(p1, p1_block), middle_block(p2, p2_block)
    base = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
    selection = {"rule": "middle_contiguous_block_per_period_no_labels", "validation_rows": n,
                 "p1_rows": len(p1), "p2_rows": len(p2),
                 "p1_block_start": p1.index(block1[0]), "p2_block_start": p2.index(block2[0]),
                 "p1_stime_range": [frames["metadata"][block1[0]]["stime"], frames["metadata"][block1[-1]]["stime"]],
                 "p2_stime_range": [frames["metadata"][block2[0]]["stime"], frames["metadata"][block2[-1]]["stime"]]}
    control = write_replay(output_root / "control", frames, manifest_sha, block1, "monitor-control", period_of, schema_path, base,
                           {"cohort": "control", "selection": selection})
    shift = write_replay(output_root / "shift", frames, manifest_sha, block1[:shift_p1] + block2, "monitor-shift", period_of,
                         schema_path, base, {"cohort": "shift", "selection": selection})
    summary = {"selection": selection, "control": {k: control[k] for k in ("event_count", "period_counts", "attacks")},
               "shift": {k: shift[k] for k in ("event_count", "period_counts", "attacks", "switch_event_index")}}
    (output_root / "selection.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(build(args.dataset_root, args.output_root), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
