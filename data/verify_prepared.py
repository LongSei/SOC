"""Đọc lại file đã xuất: checksum, no-label, ID alignment, stratify/seed và overlap."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from data.prepare_split import inspect_overlap, sha256, split_rows


def verify_prepared(root: Path, input_root: Path | None = None):
    manifest = json.loads(
    (root / "split_manifest.json").read_text(encoding="utf-8-sig")
    )
    expected_files = {f"{name}_{suffix}.csv" for name in ["train", "validation", "test"]
                      for suffix in ["features", "ids", "metadata", "ground_truth"]}
    if set(manifest["artifacts"]) != expected_files:
        raise ValueError("Expected all twelve artifact checksums")
    for name, meta in manifest["artifacts"].items():
        if sha256(root / name) != meta["sha256"]:
            raise ValueError(f"Artifact checksum mismatch: {name}")
    frames, truths, identities, metadata_frames, positions = [], [], [], [], {}
    offset = 0
    for name, stats in manifest["splits"].items():
        # Chỉ blank là missing; không coi literal '-'/'NA' là missing.
        x = pd.read_csv(root / f"{name}_features.csv", keep_default_na=False,
                        na_values=[""], float_precision="round_trip", dtype_backend="pyarrow")
        ids = pd.read_csv(root / f"{name}_ids.csv")
        metadata = pd.read_csv(root / f"{name}_metadata.csv", dtype="string[pyarrow]", keep_default_na=False)
        y = pd.read_csv(root / f"{name}_ground_truth.csv", keep_default_na=False)
        if list(x.columns) != manifest["feature_columns"] or len(x.columns) != 43:
            raise ValueError("Wrong feature columns")
        if set(x.columns) & {"label", "attack_cat", "record_id", "source_row", "source_file", "srcip", "dstip", "stime", "ltime"}:
            raise ValueError("Feature leakage")
        if not len(x) == len(ids) == len(y) == len(metadata) == stats["rows"]:
            raise ValueError("Row alignment/count mismatch")
        if not ids.record_id.equals(y.record_id):
            raise ValueError("Ground truth ID order mismatch")
        if list(metadata.columns) != manifest["metadata_columns"]:
            raise ValueError("Wrong metadata columns")
        if not np.array_equal(ids.record_id.to_numpy(), metadata.record_id.to_numpy()):
            raise ValueError("Metadata ID order mismatch")
        order_hash = hashlib.sha256("\n".join(ids.record_id).encode()).hexdigest()
        if order_hash != stats["id_order_sha256"]:
            raise ValueError("ID order hash mismatch")
        if not y.label.isin([0, 1]).all() or y.attack_cat.eq("Backdoors").any():
            raise ValueError("Unmapped label")
        if y.loc[y.label.eq(0), "attack_cat"].eq("").any():
            raise ValueError("Missing benign attack category")
        actual_labels = {str(k): int(v) for k, v in y.label.value_counts().items()}
        if actual_labels != stats["label_counts"]:
            raise ValueError("Label counts mismatch")
        actual_missing = {k: int(v) for k, v in x.isna().sum().items() if v}
        if actual_missing != stats["missing_by_feature"]:
            raise ValueError("Missing values changed")
        for column in ["sport", "dsport"]:
            if not (x[column].eq(-1) | x[column].between(0, 65535)).all():
                raise ValueError("Invalid normalized port")
        positions[name] = np.arange(offset, offset + len(x))
        offset += len(x)
        frames.append(x)
        truths.append(y[["label", "attack_cat"]])
        identities.append(ids)
        metadata_frames.append(metadata)
    ids = pd.concat(identities, ignore_index=True)
    truth = pd.concat(truths, ignore_index=True)
    metadata = pd.concat(metadata_frames, ignore_index=True)
    if not ids.record_id.is_unique or len(ids) != manifest["rows_after_exact_raw_dedup"]:
        raise ValueError("Record IDs overlap across splits or cohort is incomplete")
    if len(ids) + manifest["rows_removed"] != manifest["raw_rows"]:
        raise ValueError("Dedup counts do not reconcile")
    # Dựng lại thứ tự nguồn trước shuffle từ file/dòng; chạy lại seed và so ID order.
    source_order = ids.sort_values(["source_file", "source_row"]).index.to_numpy()
    source_ids = ids.record_id.iloc[source_order].reset_index(drop=True)
    source_truth = truth.iloc[source_order].reset_index(drop=True)
    is_grouped = manifest.get("split_method") == "stratified_feature_groups_v2"
    if is_grouped:
        from data.prepare_grouped import grouped_split
        ordered_features = pd.concat(frames, ignore_index=True).iloc[source_order].reset_index(drop=True)
        again = grouped_split(ordered_features, source_truth, manifest["seed"])
        del ordered_features
    else:
        again = split_rows(source_truth, manifest["seed"])
    for name, indexes in again.items():
        expected = source_ids.iloc[indexes].tolist()
        if expected != ids.record_id.iloc[positions[name]].tolist():
            raise ValueError(f"Seed/order not reproducible: {name}")
    overlap = inspect_overlap(pd.concat(frames, ignore_index=True), truth, positions)
    if is_grouped:
        overlap["split_changed_to_remove_overlap"] = True
        if not overlap["benchmark_ready"]:
            raise ValueError("Canonical v2 feature groups overlap")
    if overlap != manifest["feature_overlap"]:
        raise ValueError("Serialized feature overlap differs from manifest")
    if input_root is not None:
        for name, checksum in manifest["source_checksums"].items():
            if sha256(input_root / name) != checksum:
                raise ValueError(f"Source checksum mismatch: {name}")
        source_map = {0: "srcip", 2: "dstip", 28: "stime", 29: "ltime",
                      4: "proto", 1: "sport_raw", 3: "dsport_raw"}
        fields = manifest["metadata_columns"][1:]
        for name, group in ids.groupby("source_file", sort=False):
            raw = pd.read_csv(input_root / name, header=None, usecols=list(source_map),
                              dtype="string[pyarrow]", keep_default_na=False)
            raw = raw.rename(columns=source_map)
            expected = raw.iloc[group.source_row.to_numpy() - 1][fields].reset_index(drop=True)
            actual = metadata.loc[group.index, fields].reset_index(drop=True)
            if not expected.equals(actual):
                raise ValueError(f"Metadata differs from original source values: {name}")
    return {"status": "pass", "checks": [
        "all twelve artifact checksums match", "43 model columns; no labels, IP/time or ID",
        "row counts and ground truth ID order match", "IDs are unique and disjoint across splits",
        "metadata has no targets and has the same record_id order as features/ids/ground truth",
        "raw/dedup/split row counts reconcile", "binary labels and category mapping valid",
        "missing values retained; normalized ports within declared domain",
        "seed 42 stratified split reproduced from source row order",
        "exact overlap reproduced from exported CSV files",
    ], "metadata_source_values_verified": input_root is not None,
        "feature_overlap": overlap, "benchmark_ready": overlap["benchmark_ready"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_root", type=Path)
    parser.add_argument("--input-root", type=Path, help="Đối chiếu metadata với mọi dòng nguồn đã giữ")
    args = parser.parse_args()
    result = verify_prepared(args.output_root, args.input_root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
