"""Bộ replay demo có nhãn tách riêng: một cửa sổ liên tiếp theo thời gian của validation v2.

Khác `build_replay.py` (50 event lấy ngẫu nhiên từ train): bộ này giữ thứ tự thời gian thật của
một cửa sổ liên tiếp trong validation để dashboard, e2e và đánh giá online có đủ alert và đủ loại tấn
công. Luật chọn cửa sổ khai báo trước, dùng nhãn chỉ để CHỌN fixture (không chọn model/ngưỡng):

1. Sắp validation theo (stime, record_id), chia cửa sổ liên tiếp `window` event (bỏ phần dư cuối).
2. Chọn cửa sổ có nhiều loại tấn công khác nhau nhất; hòa thì nhiều attack hơn; hòa nữa thì sớm nhất.

Đầu ra:
- `runtime/replay.jsonl`, `runtime/manifest.json`, `runtime/event.schema.json`: Event không nhãn,
  schema là bản sao byte-for-byte của schema development mà backend dùng mặc định.
- `evaluator/ground_truth.csv`: nhãn theo event_id, chỉ cho evaluator.
- `selection.json`: luật chọn, thống kê mọi cửa sổ ứng viên và cửa sổ được chọn.

Không phải benchmark: validation đã dùng để chọn ngưỡng t_R/t_H (V_A) và chọn model.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

from simulator.build_replay import write_csv
from simulator.events import canonical_bytes, file_sha256, validate_event

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCHEMA = ROOT / "data/fixtures/unsw-v2-development/runtime/event.schema.json"
SELECTION_RULE = "max_distinct_attack_categories_then_max_attacks_then_earliest"
CATEGORICAL = {"proto", "state", "service"}


def read_rows(path: Path) -> List[Dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def to_number(token: str) -> Any:
    if token == "":
        return None
    try:
        return int(token)
    except ValueError:
        number = float(token)
    if not math.isfinite(number):
        raise ValueError("Non-finite source numeric token")
    return number


def window_stats(truth: List[Dict[str, str]], order: List[int], window: int) -> List[Dict[str, Any]]:
    stats = []
    for index in range(len(order) // window):
        rows = [truth[i] for i in order[index * window:(index + 1) * window]]
        attacks = [r for r in rows if str(r["label"]) == "1"]
        categories = sorted({r["attack_cat"] for r in attacks})
        stats.append({"window": index, "start": index * window, "attacks": len(attacks),
                      "distinct_attack_categories": len(categories), "categories": categories})
    return stats


def choose(stats: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not stats:
        raise ValueError("Split shorter than one window")
    return max(stats, key=lambda s: (s["distinct_attack_categories"], s["attacks"], -s["window"]))


def build(dataset_root: Path, output_root: Path, *, split: str = "validation", window: int = 1000,
          run_id: str = "demo-unsw-v2-val", start_time: str = "2026-12-01T00:00:00Z",
          schema_path: Path = DEFAULT_SCHEMA) -> Dict[str, Any]:
    dataset_root, output_root = Path(dataset_root), Path(output_root)
    if output_root.exists():
        raise FileExistsError("Choose a new demo cohort output directory")
    if split not in ("train", "validation"):
        raise ValueError("Demo cohort must not come from test")
    if not 10 <= window <= 5000:
        raise ValueError("Window must be 10..5000 events")
    m = json.loads((dataset_root / "split_manifest.json").read_text())
    if m.get("dataset_version") != "2.0.0" or not m.get("input_contract_ready"):
        raise ValueError("Demo cohort requires canonical A dataset v2")
    base = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
    if base.utcoffset() is None:
        raise ValueError("Start time needs timezone")
    frames = {}
    for suffix in ("features", "ids", "metadata", "ground_truth"):
        name = f"{split}_{suffix}.csv"
        if file_sha256(dataset_root / name) != m["artifacts"][name]["sha256"]:
            raise ValueError(f"Source checksum mismatch: {name}")
        frames[suffix] = read_rows(dataset_root / name)
    n = len(frames["ids"])
    if any(len(rows) != n for rows in frames.values()):
        raise ValueError("Split files differ in length")
    for i in range(n):
        rid = frames["ids"][i]["record_id"]
        if frames["metadata"][i]["record_id"] != rid or frames["ground_truth"][i]["record_id"] != rid:
            raise ValueError("IDs/metadata/ground truth do not align")
    if set(frames["features"][0]) != set(m["feature_columns"]):
        raise ValueError("Wrong source feature columns")
    order = sorted(range(n), key=lambda i: (int(frames["metadata"][i]["stime"]), frames["ids"][i]["record_id"]))
    stats = window_stats(frames["ground_truth"], order, window)
    chosen = choose(stats)
    picked = order[chosen["start"]:chosen["start"] + window]

    schema = json.loads(Path(schema_path).read_text())
    events, truth = [], []
    for ordinal, position in enumerate(picked):
        features = {k: (v if k in CATEGORICAL else to_number(v)) for k, v in frames["features"][position].items()}
        event_id = f"evt-{ordinal + 1:05d}"
        event = {"run_id": run_id, "event_id": event_id, "schema_version": "1.0.0",
                 "replay_timestamp": (base + timedelta(seconds=ordinal)).isoformat().replace("+00:00", "Z"),
                 "features": features}
        validate_event(event, schema)
        events.append(event)
        target = frames["ground_truth"][position]
        truth.append({"run_id": run_id, "event_id": event_id, "record_id": frames["ids"][position]["record_id"],
                      "stime": frames["metadata"][position]["stime"], "label": target["label"],
                      "attack_cat": target["attack_cat"]})

    runtime = output_root / "runtime"
    runtime.mkdir(parents=True)
    (output_root / "evaluator").mkdir()
    (runtime / "replay.jsonl").write_bytes(b"\n".join(canonical_bytes(e) for e in events) + b"\n")
    shutil.copyfile(schema_path, runtime / "event.schema.json")
    write_csv(output_root / "evaluator/ground_truth.csv", truth)
    attacks = sum(r["label"] == "1" for r in truth)
    by_category: Dict[str, int] = {}
    for row in truth:
        if row["label"] == "1":
            by_category[row["attack_cat"]] = by_category.get(row["attack_cat"], 0) + 1
    selection = {"rule": SELECTION_RULE, "split": split, "window": window, "candidate_windows": len(stats),
                 "chosen": chosen, "attacks": attacks, "prevalence": attacks / window,
                 "attacks_by_category": dict(sorted(by_category.items())),
                 "stime_min": truth[0]["stime"], "stime_max": truth[-1]["stime"], "all_windows": stats}
    (output_root / "selection.json").write_text(json.dumps(selection, ensure_ascii=False, indent=2) + "\n")
    manifest = {"purpose": "demo_and_online_evaluation_fixture_not_benchmark", "dataset_version": "2.0.0",
                "source_split": split, "source_dataset_manifest_sha256": file_sha256(dataset_root / "split_manifest.json"),
                f"source_{split}_features_sha256": m["artifacts"][f"{split}_features.csv"]["sha256"],
                "sample_method": f"contiguous_stime_window:{SELECTION_RULE}", "window": window,
                "event_count": window, "run_id": run_id, "schema_file": "event.schema.json",
                "schema_status": "A_development_fixture_not_shared_contract_freeze",
                "schema_sha256": file_sha256(runtime / "event.schema.json"),
                "replay_sha256": file_sha256(runtime / "replay.jsonl"),
                "ground_truth_sha256": file_sha256(output_root / "evaluator/ground_truth.csv"),
                "validation_reuse_note": "Validation đã dùng chọn model và ngưỡng (V_A); số đo trên bộ này chỉ mô tả, không phải benchmark.",
                "clock_note": "Virtual replay clock (1 event/second) keeps original stime order; not original traffic time"}
    (runtime / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return {k: manifest[k] for k in ("source_split", "event_count", "run_id", "replay_sha256")} | {
        "attacks": attacks, "attacks_by_category": selection["attacks_by_category"], "chosen_window": chosen["window"]}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dataset-root", type=Path, required=True)
    p.add_argument("--output-root", type=Path, required=True)
    p.add_argument("--split", default="validation", choices=["train", "validation"])
    p.add_argument("--window", type=int, default=1000)
    p.add_argument("--run-id", default="demo-unsw-v2-val")
    p.add_argument("--start-time", default="2026-12-01T00:00:00Z")
    p.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    a = p.parse_args()
    print(json.dumps(build(a.dataset_root, a.output_root, split=a.split, window=a.window, run_id=a.run_id,
                           start_time=a.start_time, schema_path=a.schema), ensure_ascii=False, indent=2))
