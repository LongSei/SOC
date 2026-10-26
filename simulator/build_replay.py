"""Lấy mẫu train v2 theo seed; runtime payload và kho evaluator/context tách riêng."""
import argparse
import csv
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import random

from simulator.events import canonical_bytes, file_sha256, validate_event


def selected_rows(path, positions):
    wanted = set(positions)
    result = {}
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        for index, row in enumerate(reader):
            if index in wanted:
                result[index] = row
                if len(result) == len(wanted):
                    break
    if len(result) != len(wanted):
        raise ValueError("Selected rows missing from source")
    return result


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)


def build(dataset_root, output_root, count=50, seed=42, run_id="dev-unsw-v2-50",
          start_time="2026-10-26T00:00:00Z"):
    dataset_root, output_root = Path(dataset_root), Path(output_root)
    if output_root.exists():
        raise FileExistsError("Choose a new replay output directory")
    m = json.loads((dataset_root / "split_manifest.json").read_text())
    if m.get("dataset_version") != "2.0.0" or not m.get("input_contract_ready"):
        raise ValueError("Replay requires canonical A dataset v2")
    if not 1 <= count <= 100 or count > m["splits"]["train"]["rows"]:
        raise ValueError("Development replay count must be 1..100")
    base = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
    if base.utcoffset() is None:
        raise ValueError("Start time needs timezone")
    positions = random.Random(seed).sample(range(m["splits"]["train"]["rows"]), count)
    chosen = {}
    for suffix in ["features", "ids", "metadata", "ground_truth"]:
        name = f"train_{suffix}.csv"
        if file_sha256(dataset_root / name) != m["artifacts"][name]["sha256"]:
            raise ValueError(f"Source checksum mismatch: {name}")
        chosen[suffix] = selected_rows(dataset_root / name, positions)
    properties = {}
    for name in m["feature_columns"]:
        kind = "string" if name in {"proto", "state", "service"} else "number"
        nullable = name in m["splits"]["train"]["missing_by_feature"]
        properties[name] = {"type": [kind, "null"] if nullable else kind}
        if name in {"sport", "dsport"}:
            properties[name] = {"type": "integer", "minimum": -1, "maximum": 65535}
    schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "A Event development fixture for UNSW dataset v2",
              "type": "object", "additionalProperties": False,
              "required": ["run_id", "event_id", "schema_version", "replay_timestamp", "features"],
              "properties": {"run_id": {"type": "string", "minLength": 1, "maxLength": 120},
                             "event_id": {"type": "string", "minLength": 1, "maxLength": 120},
                             "schema_version": {"const": "1.0.0"},
                             "replay_timestamp": {"type": "string", "format": "date-time"},
                             "features": {"type": "object", "additionalProperties": False,
                                          "required": m["feature_columns"], "properties": properties}}}
    events, truth, metadata = [], [], []
    for ordinal, position in enumerate(positions):
        identity = chosen["ids"][position]
        target, context = chosen["ground_truth"][position], chosen["metadata"][position]
        if identity["record_id"] != target["record_id"] or identity["record_id"] != context["record_id"]:
            raise ValueError("Selected source IDs/metadata/ground truth do not align")
        features = {}
        if set(chosen["features"][position]) != set(m["feature_columns"]):
            raise ValueError("Wrong source feature columns")
        for name, token in chosen["features"][position].items():
            if name in {"proto", "state", "service"}:
                features[name] = token
            elif token == "":
                features[name] = None
            else:
                try:
                    number = int(token)
                except ValueError:
                    number = float(token)
                if not math.isfinite(number):
                    raise ValueError("Non-finite source numeric token")
                features[name] = number
        event_id = f"evt-{ordinal + 1:04d}"
        event = {"run_id": run_id, "event_id": event_id, "schema_version": "1.0.0",
                 "replay_timestamp": (base + timedelta(seconds=ordinal)).isoformat().replace("+00:00", "Z"),
                 "features": features}
        validate_event(event, schema)
        events.append(event)
        truth.append({"run_id": run_id, "event_id": event_id, "record_id": identity["record_id"],
                      "label": target["label"], "attack_cat": target["attack_cat"]})
        metadata.append({"run_id": run_id, "event_id": event_id, **identity,
                         **{k: v for k, v in context.items() if k != "record_id"}})
    for folder in ["runtime", "evaluator", "context"]:
        (output_root / folder).mkdir(parents=True, exist_ok=False)
    runtime = output_root / "runtime"
    (runtime / "replay.jsonl").write_bytes(b"\n".join(canonical_bytes(e) for e in events) + b"\n")
    (runtime / "event.schema.json").write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n")
    write_csv(output_root / "evaluator/ground_truth.csv", truth)
    write_csv(output_root / "context/metadata.csv", metadata)
    manifest = {"purpose": "development_integration_only_not_final_benchmark", "dataset_version": "2.0.0",
                "source_split": "train", "source_dataset_manifest_sha256": file_sha256(dataset_root / "split_manifest.json"),
                "source_train_features_sha256": m["artifacts"]["train_features.csv"]["sha256"],
                "sample_method": "uniform_row_sample_without_replacement", "sample_seed": seed, "event_count": count,
                "run_id": run_id, "schema_file": "event.schema.json", "schema_status": "A_development_fixture_not_shared_contract_freeze",
                "schema_sha256": file_sha256(runtime / "event.schema.json"),
                "replay_sha256": file_sha256(runtime / "replay.jsonl"),
                "clock_note": "Fixed virtual replay clock; actual HTTP send/receive times are recorded separately; not original traffic time"}
    (runtime / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset-root", type=Path, required=True)
    p.add_argument("--output-root", type=Path, required=True)
    p.add_argument("--count", type=int, default=50)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--run-id", default="dev-unsw-v2-50")
    p.add_argument("--start-time", default="2026-10-26T00:00:00Z")
    args = p.parse_args()
    print(json.dumps(build(args.dataset_root, args.output_root, args.count, args.seed, args.run_id, args.start_time), indent=2))
