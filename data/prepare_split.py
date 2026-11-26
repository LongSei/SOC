"""Chuẩn bị UNSW theo protocol A+B; không impute, train hoặc gọi model."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import time

import numpy as np
import pandas as pd
import pyarrow
import sklearn
from sklearn.model_selection import train_test_split
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROTOCOL = REPO_ROOT / "data/protocols/unsw-nb15-prepare-split.v1.yaml"
METADATA_SOURCE_COLUMNS = ["srcip", "dstip", "stime", "ltime", "proto", "sport", "dsport"]
METADATA_RENAMES = {"sport": "sport_raw", "dsport": "dsport_raw"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_sources(input_root: Path, protocol: dict, repo_root=REPO_ROOT):
    """Xác nhận đúng 8 source checksums, đọc 4 raw CSV không có header."""
    manifest = pd.read_csv(repo_root / protocol["source_manifest"])
    checksums = {}
    for row in manifest.itertuples(index=False):
        path = input_root / row.file
        actual = sha256(path)
        if actual != row.sha256:
            raise ValueError(f"Source checksum mismatch: {row.file}")
        checksums[row.file] = actual
    inventory = pd.read_csv(repo_root / protocol["feature_inventory"])
    columns = inventory["column"].tolist()
    if len(columns) != 49 or len(set(columns)) != 49:
        raise ValueError("Expected 49 unique source columns")
    frames, sources = [], []
    for name in protocol["raw_files"]:
        # Arrow strings giảm bộ nhớ; giữ nguyên chuỗi để dedup, kể cả blank.
        frame = pd.read_csv(input_root / name, header=None, dtype="string[pyarrow]",
                            keep_default_na=False, encoding="utf-8", low_memory=False)
        if frame.shape[1] != 49:
            raise ValueError(f"Expected 49 columns: {name}")
        frame.columns = columns
        expected = int(manifest.loc[manifest.file == name, "rows_audited"].iloc[0])
        if len(frame) != expected:
            raise ValueError(f"Source row count mismatch: {name}")
        frames.append(frame)
        sources.append(pd.DataFrame({
            "source_file": pd.Series([name] * len(frame), dtype="string[pyarrow]"),
            "source_row": np.arange(1, len(frame) + 1),
        }))
        print(f"Read {name}: {len(frame):,} rows", flush=True)
    return pd.concat(frames, ignore_index=True), pd.concat(sources, ignore_index=True), inventory, checksums


def deduplicate_raw(raw: pd.DataFrame, sources: pd.DataFrame):
    """Chỉ so sánh 49 cột nguồn; metadata không tham gia dedup."""
    keep = ~raw.duplicated(keep="first")
    kept = raw.loc[keep].reset_index(drop=True)
    ids = sources.loc[keep].reset_index(drop=True).copy()
    file_number = ids.source_file.str.extract(r"_(\d+)\.csv$", expand=False)
    ids.insert(0, "record_id", "unsw-v1-" + file_number + "-" + ids.source_row.astype(str))
    if ids.record_id.duplicated().any():
        raise ValueError("Duplicate source record IDs")
    print(f"Raw exact dedup: {len(raw):,} -> {len(kept):,}; removed {int((~keep).sum()):,}", flush=True)
    return kept, ids


def extract_metadata(kept: pd.DataFrame, ids: pd.DataFrame):
    """Giữ IP/time và token port/proto gốc riêng; không có target hoặc model input."""
    if len(kept) != len(ids):
        raise ValueError("Metadata source and IDs differ in length")
    metadata = kept[METADATA_SOURCE_COLUMNS].reset_index(drop=True).copy()
    metadata = metadata.rename(columns=METADATA_RENAMES)
    metadata.insert(0, "record_id", ids.record_id.reset_index(drop=True))
    return metadata


def normalize_ports(values: pd.Series):
    """Parse số theo rule B; -1 là sentinel, chưa xác nhận semantics ICMP/ESP."""
    tokens = values.astype("string").str.strip()
    counts = tokens.value_counts(dropna=False)
    mapping, changes = {}, []
    for token, count in counts.items():
        text = "" if pd.isna(token) else str(token)
        try:
            if text.lower().startswith("0x"):
                number, kind = int(text, 16), "hex_to_decimal"
            elif text.isascii() and text.isdecimal():
                number, kind = int(text, 10), "decimal"
            else:
                raise ValueError("Not an integer port")
            if not 0 <= number <= 65535:
                number, kind = -1, "sentinel_minus_one"
        except ValueError:
            number, kind = -1, "sentinel_minus_one"
        mapping[token] = number
        if kind != "decimal":
            changes.append({"original_token": text, "count": int(count),
                            "output_value": number, "rule": kind})
    return tokens.map(mapping).astype("int64"), changes


def clean_records(kept: pd.DataFrame, inventory: pd.DataFrame, protocol: dict):
    """Parse representation; giữ missing, không học transform từ dữ liệu."""
    label = pd.to_numeric(kept.label.str.strip(), errors="raise")
    if not label.isin([0, 1]).all():
        raise ValueError("Unexpected binary label")
    label = label.astype("int64")
    category = kept.attack_cat.str.strip()
    backdoors = int(category.eq("Backdoors").sum())
    normal = (label.eq(0) & category.eq(""))
    category = category.replace({"Backdoors": "Backdoor"}).mask(normal, "Normal")
    if category.eq("").any():
        raise ValueError("Attack category still missing after approved mapping")
    features = kept.drop(columns=protocol["exclude_from_model"]).copy()
    repairs = []
    for column in ["sport", "dsport"]:
        features[column], changes = normalize_ports(features[column])
        for item in changes:
            mask = kept[column].str.strip().eq(item["original_token"])
            counts = kept.loc[mask].groupby(["proto", "state"], dropna=False).size()
            for (proto, state), count in counts.items():
                repairs.append(dict(item, column=column, proto=str(proto), state=str(state), count=int(count)))
    nominal = set(inventory.loc[inventory.Type.str.lower().eq("nominal"), "column"])
    for column in features:
        if column not in nominal and column not in {"sport", "dsport"}:
            values = features[column].str.strip()
            # Blank -> null là cách biểu diễn missing, không phải điền giá trị.
            features[column] = pd.to_numeric(values.mask(values.eq("")), errors="raise")
            numeric = features[column].to_numpy(dtype=float, na_value=np.nan)
            if np.isinf(numeric).any():
                raise ValueError(f"Unexpected infinity: {column}")
    if len(features.columns) != 43:
        raise ValueError("Expected exactly 43 model features")
    truth = pd.DataFrame({"label": label, "attack_cat": category})
    notes = {"Backdoors_to_Backdoor": backdoors, "blank_benign_to_Normal": int(normal.sum())}
    print("Cleaned ports/categories; retained numeric missing; 43 model features", flush=True)
    return features, truth, repairs, notes


def split_rows(truth: pd.DataFrame, seed: int):
    """80/20 rồi 50/50, stratify binary label; seed cố định ở cả hai lần."""
    positions = np.arange(len(truth))
    train, holdout = train_test_split(positions, test_size=0.2, random_state=seed,
                                     stratify=truth.label.to_numpy())
    validation, test = train_test_split(holdout, test_size=0.5, random_state=seed,
                                       stratify=truth.label.iloc[holdout].to_numpy())
    return {"train": train, "validation": validation, "test": test}


def inspect_overlap(features: pd.DataFrame, truth: pd.DataFrame, splits: dict):
    """Exact grouping trên 43 giá trị đã parse; không dùng hash-only equality."""
    print("Checking exact feature groups across splits...", flush=True)
    groups = features.groupby(list(features.columns), dropna=False, sort=False,
                              observed=True).ngroup().to_numpy(dtype="int64")
    result = {"comparison": "all_43_parsed_features; equal nulls; exact pandas grouping",
              "unique_feature_groups": int(np.unique(groups).size), "pairs": {}}
    names = list(splits)
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            common = np.intersect1d(groups[splits[left]], groups[splits[right]])
            result["pairs"][f"{left}__{right}"] = {
                "shared_feature_groups": int(len(common)),
                f"{left}_rows": int(np.isin(groups[splits[left]], common).sum()),
                f"{right}_rows": int(np.isin(groups[splits[right]], common).sum()),
            }
    labels_per_group = truth.label.groupby(groups).nunique()
    result["groups_with_conflicting_binary_labels"] = int(labels_per_group.gt(1).sum())
    result["split_changed_to_remove_overlap"] = False
    result["benchmark_ready"] = not any(p["shared_feature_groups"] for p in result["pairs"].values())
    return result


def write_prepared(output_root: Path, features, truth, ids, metadata, splits, protocol_path: Path,
                   source_checksums, raw_rows: int, repairs, label_notes):
    """Features 43 cột; IDs/metadata/ground truth riêng; không ghi đè run cũ."""
    if output_root.exists():
        raise FileExistsError(f"Refuse to overwrite existing output: {output_root}")
    if len(features) != len(truth) or len(ids) != len(truth) or not ids.record_id.is_unique:
        raise ValueError("Invalid row/ID alignment")
    expected_metadata = ["record_id", *[METADATA_RENAMES.get(c, c) for c in METADATA_SOURCE_COLUMNS]]
    if list(metadata.columns) != expected_metadata or not metadata.record_id.equals(ids.record_id):
        raise ValueError("Invalid metadata columns or ID order")
    forbidden = {"record_id", "source_file", "source_row", "srcip", "dstip", "stime", "ltime", "label", "attack_cat"}
    if len(features.columns) != 43 or forbidden.intersection(features.columns):
        raise ValueError("Unexpected model columns or metadata leakage")
    positions = np.concatenate(list(splits.values()))
    if not np.array_equal(np.sort(positions), np.arange(len(features))):
        raise ValueError("Splits overlap or do not cover every row exactly once")
    protocol = yaml.safe_load(
        protocol_path.read_text(encoding="utf-8-sig")
    )
    output_root.mkdir(parents=True)
    summary = {"task_id": "v0.1.0-A", "created_at_utc": datetime.now(timezone.utc).isoformat(),
               "protocol_sha256": sha256(protocol_path), "code_sha256": sha256(Path(__file__)),
               "source_checksums": source_checksums, "raw_rows": raw_rows,
               "metadata_columns": expected_metadata,
               "port_semantics_status": "B_review_pending: numeric parsing is not proof of TCP/UDP port semantics for ICMP/ESP; -1 is a sentinel",
               "rows_after_exact_raw_dedup": len(features), "rows_removed": raw_rows - len(features),
               "feature_columns": list(features.columns), "seed": protocol["split"]["seed"], "stratify": "label",
               "label_mapping_counts_after_dedup": label_notes, "port_repairs_after_dedup": repairs,
               "environment": {"python": platform.python_version(), "pandas": pd.__version__,
                               "numpy": np.__version__, "scikit-learn": sklearn.__version__,
                               "pyarrow": pyarrow.__version__}, "splits": {}}
    summary["feature_overlap"] = inspect_overlap(features, truth, splits)
    for name, positions in splits.items():
        x = features.iloc[positions].reset_index(drop=True)
        identity = ids.iloc[positions].reset_index(drop=True)
        context = metadata.iloc[positions].reset_index(drop=True)
        y = truth.iloc[positions].reset_index(drop=True)
        y.insert(0, "record_id", identity.record_id)
        for suffix, frame in [("features", x), ("ids", identity), ("metadata", context), ("ground_truth", y)]:
            frame.to_csv(output_root / f"{name}_{suffix}.csv", index=False)
        summary["splits"][name] = {
            "rows": len(x), "fraction": len(x) / len(features),
            "label_counts": {str(k): int(v) for k, v in y.label.value_counts().sort_index().items()},
            "attack_category_counts": {str(k): int(v) for k, v in y.attack_cat.value_counts().sort_index().items()},
            "missing_by_feature": {k: int(v) for k, v in x.isna().sum().items() if v},
            "id_order_sha256": hashlib.sha256("\n".join(identity.record_id).encode()).hexdigest(),
        }
        print(f"Wrote {name}: {len(x):,} rows", flush=True)
    summary["artifacts"] = {p.name: {"sha256": sha256(p), "size_bytes": p.stat().st_size}
                            for p in sorted(output_root.glob("*.csv"))}
    summary["limitations"] = [
        "Raw exact dedup does not guarantee disjoint model features; see overlap report before B trains/benchmarks.",
        "No imputer/scaler/encoder/model fitted. Numeric missing remains blank in CSV; service '-' is unchanged.",
        "Features contain no ID; align rows with ids.csv and ground_truth.csv using pinned checksums/order.",
        "Metadata preserves original IP/time/proto/port tokens separately; no automatic time-series or original-clock claims.",
        "Special hexadecimal tokens occur in ICMP and ESP records; -1 merges uninterpreted values under B's rule, not confirmed corrupt transport ports.",
        "No model evaluation performed; class/overlap checks are dataset preparation diagnostics only.",
    ]
    (output_root / "split_manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    if args.output_root.exists():
        parser.error("Output directory already exists; choose a new run directory")
    started = time.monotonic()
    protocol = yaml.safe_load(
    DEFAULT_PROTOCOL.read_text(encoding="utf-8-sig")
    )
    raw, sources, inventory, checksums = read_sources(args.input_root, protocol)
    count = len(raw)
    kept, ids = deduplicate_raw(raw, sources)
    del raw, sources
    metadata = extract_metadata(kept, ids)
    features, truth, repairs, notes = clean_records(kept, inventory, protocol)
    del kept
    splits = split_rows(truth, protocol["split"]["seed"])
    report = write_prepared(args.output_root, features, truth, ids, metadata, splits, DEFAULT_PROTOCOL,
                            checksums, count, repairs, notes)
    print(json.dumps({"rows": report["rows_after_exact_raw_dedup"], "splits": {
        k: v["rows"] for k, v in report["splits"].items()}, "overlap": report["feature_overlap"]}, indent=2))
    print(f"Finished in {time.monotonic() - started:.1f}s; output: {args.output_root}")


if __name__ == "__main__":
    main()
