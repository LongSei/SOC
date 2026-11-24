"""Bộ input v2 của A: giữ cohort/dedup v1, chia theo nhóm 43 features để không overlap."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from data.prepare_split import (REPO_ROOT, clean_records, deduplicate_raw, extract_metadata,
                               read_sources, sha256, split_rows, write_prepared)

PROTOCOL = REPO_ROOT / "data/protocols/unsw-nb15-prepare-split.v2.yaml"
METHOD = "stratified_feature_groups_v2"


def grouped_split(features: pd.DataFrame, truth: pd.DataFrame, seed: int):
    """Exact label targets của 80/10/10; mọi row cùng 43 features chỉ ở một split.

    Nhóm nhiều dòng được phân trước theo size giảm dần (tie shuffle theo seed),
    chọn split ngẫu nhiên theo sức chứa còn lại. Nhóm singleton điền chính xác
    phần quota còn lại. Không thể fit thì fail, không phá nhóm hoặc đổi tỷ lệ ngầm.
    """
    groups = features.groupby(list(features.columns), sort=False, dropna=False,
                              observed=True).ngroup().to_numpy(dtype="int64")
    if truth.label.groupby(groups).nunique().gt(1).any():
        raise ValueError("Conflicting binary targets in one feature group; stop, do not invent a label")
    counts = np.bincount(groups)
    _, first = np.unique(groups, return_index=True)
    group_labels = truth.label.to_numpy()[first]
    row_labels = truth.label.to_numpy()
    reference = split_rows(truth, seed)
    names = ["train", "validation", "test"]
    assigned = np.full(len(counts), -1, dtype="int8")
    rng = np.random.default_rng(seed)
    for label in [0, 1]:
        remaining = np.array([np.count_nonzero(row_labels[reference[n]] == label) for n in names])
        candidates = np.flatnonzero(group_labels == label)
        multiple = rng.permutation(candidates[counts[candidates] > 1])
        multiple = multiple[np.argsort(-counts[multiple], kind="stable")]
        for group in multiple:
            size = counts[group]
            fits = np.flatnonzero(remaining >= size)
            if not len(fits):
                raise ValueError("Group sizes cannot satisfy exact quotas; no split was exported")
            weights = remaining[fits].astype(float)
            destination = int(rng.choice(fits, p=weights / weights.sum()))
            assigned[group] = destination
            remaining[destination] -= size
        singles = rng.permutation(candidates[counts[candidates] == 1])
        if int(remaining.sum()) != len(singles):
            raise ValueError("Singleton quota mismatch")
        offset = 0
        for destination, amount in enumerate(remaining):
            assigned[singles[offset:offset + amount]] = destination
            offset += amount
    if (assigned < 0).any():
        raise ValueError("Unassigned feature groups")
    result = {name: rng.permutation(np.flatnonzero(assigned[groups] == i))
              for i, name in enumerate(names)}
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            if np.intersect1d(groups[result[left]], groups[result[right]]).size:
                raise ValueError("Feature groups overlap")
    return result


def prepare(input_root: Path, output_root: Path):
    if output_root.exists():
        raise FileExistsError("Use a new output directory; v1 is retained unchanged")
    protocol = yaml.safe_load(
    PROTOCOL.read_text(encoding="utf-8-sig")
    )
    raw, sources, inventory, checksums = read_sources(input_root, protocol)
    raw_count = len(raw)
    kept, ids = deduplicate_raw(raw, sources)
    del raw, sources
    metadata = extract_metadata(kept, ids)
    features, truth, repairs, notes = clean_records(kept, inventory, protocol)
    del kept
    print("Assigning disjoint feature groups, seed 42...", flush=True)
    splits = grouped_split(features, truth, protocol["split"]["seed"])
    report = write_prepared(output_root, features, truth, ids, metadata, splits,
                            PROTOCOL, checksums, raw_count, repairs, notes)
    report["dataset_version"] = "2.0.0"
    report["split_method"] = METHOD
    report["pipeline_code_sha256"] = sha256(Path(__file__))
    report["feature_overlap"]["split_changed_to_remove_overlap"] = True
    report["input_contract_ready"] = True
    report["benchmark_accepted"] = False
    report["port_semantics_status"] = "A v2 input rule: numeric exporter tokens; -1 sentinel; not a TCP/UDP validity claim for ICMP/ESP"
    report["limitations"][0] = "v2 preserves all raw-dedup records; grouping prevents overlap of the 43 parsed features across splits."
    report["limitations"].append("Nested feature_overlap.benchmark_ready only reports the overlap check; no model metrics or milestone acceptance are implied.")
    (output_root / "split_manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"splits": {k: v["rows"] for k, v in report["splits"].items()},
                      "overlap": report["feature_overlap"]}, indent=2), flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.input_root, args.output_root)
