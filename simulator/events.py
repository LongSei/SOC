"""Kiểm tra Event development theo feature schema của A, chưa thay shared contract."""
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path


def file_sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def canonical_bytes(event):
    return json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def validate_event(event, schema):
    if not isinstance(event, dict) or set(event) != set(schema["required"]):
        raise ValueError("Event must contain only run_id,event_id,schema_version,replay_timestamp,features")
    for name in ["run_id", "event_id"]:
        if not isinstance(event[name], str) or not 1 <= len(event[name]) <= 120:
            raise ValueError("Invalid Event ID")
    if event["schema_version"] != "1.0.0":
        raise ValueError("Unsupported Event version")
    timestamp = event["replay_timestamp"]
    if not isinstance(timestamp, str) or datetime.fromisoformat(timestamp.replace("Z", "+00:00")).utcoffset() is None:
        raise ValueError("Replay timestamp must include timezone")
    features = event["features"]
    spec = schema["properties"]["features"]
    if not isinstance(features, dict) or set(features) != set(spec["required"]):
        raise ValueError("Features do not match exact development allowlist; labels/metadata are forbidden")
    forbidden = {"label", "attack_cat", "ground_truth", "target", "record_id", "srcip", "dstip", "stime", "ltime"}
    if forbidden.intersection(features):
        raise ValueError("Labels or metadata must not enter features")
    for name, value in features.items():
        field = spec["properties"][name]
        allowed = field["type"] if isinstance(field["type"], list) else [field["type"]]
        if value is None:
            if "null" not in allowed:
                raise ValueError(f"Null not allowed: {name}")
        elif "string" in allowed:
            if not isinstance(value, str):
                raise ValueError(f"Expected string: {name}")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"Expected finite numeric value: {name}")
        elif name in {"sport", "dsport"} and (value != int(value) or not -1 <= value <= 65535):
            raise ValueError("Port encoding outside declared sentinel/range")


def load_replay(replay_path, manifest_path=None):
    replay_path = Path(replay_path).resolve()
    manifest_path = Path(manifest_path or replay_path.parent / "manifest.json").resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if file_sha256(replay_path) != manifest["replay_sha256"]:
        raise ValueError("Replay checksum mismatch")
    schema_path = (manifest_path.parent / manifest["schema_file"]).resolve()
    if schema_path.parent != manifest_path.parent or file_sha256(schema_path) != manifest["schema_sha256"]:
        raise ValueError("Invalid schema location/checksum")
    schema = json.loads(schema_path.read_text(encoding="utf-8-sig"))
    events, seen, run_ids = [], set(), set()
    with replay_path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                raise ValueError("Blank replay line")
            event = json.loads(line)
            validate_event(event, schema)
            identity = (event["run_id"], event["event_id"])
            if identity in seen:
                raise ValueError("Duplicate logical Event ID in replay")
            seen.add(identity); run_ids.add(event["run_id"]); events.append(event)
    if len(events) != manifest["event_count"] or not events or run_ids != {manifest["run_id"]}:
        raise ValueError("Replay count/run mismatch")
    return events, manifest, schema
