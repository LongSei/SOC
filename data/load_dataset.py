"""Interface input cho B: X đúng 43 features, targets chỉ train/validation; không tự chia lại."""
import json
from pathlib import Path

import pandas as pd

from data.prepare_split import sha256


def load_split(root: Path, split: str, with_labels: bool = False):
    root = Path(root)
    if split not in {"train", "validation", "test"}:
        raise ValueError("Unknown split")
    if split == "test" and with_labels:
        raise ValueError("Test targets belong to the evaluator, not the training input loader")
    manifest = json.loads(
    (root / "split_manifest.json").read_text(encoding="utf-8-sig")
    )
    if manifest.get("dataset_version") != "2.0.0":
        raise ValueError("B input requires the canonical A dataset v2")
    suffixes = ["features", "ids"] + (["ground_truth"] if with_labels else [])
    for suffix in suffixes:
        filename = f"{split}_{suffix}.csv"
        if sha256(root / filename) != manifest["artifacts"][filename]["sha256"]:
            raise ValueError(f"Checksum mismatch: {filename}")
    x = pd.read_csv(root / f"{split}_features.csv", keep_default_na=False,
                    na_values=[""], float_precision="round_trip")
    ids = pd.read_csv(root / f"{split}_ids.csv")
    if list(x.columns) != manifest["feature_columns"] or len(x.columns) != 43 or len(x) != len(ids):
        raise ValueError("Input shape/order mismatch")
    y = None
    if with_labels:
        truth = pd.read_csv(root / f"{split}_ground_truth.csv", keep_default_na=False)
        if not truth.record_id.equals(ids.record_id):
            raise ValueError("Target IDs do not align")
        y = truth.label
    return x, y, ids
