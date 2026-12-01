"""Audit trùng/gần trùng của dataset v2 theo các key bỏ bớt feature.

Chỉ đọc features/ids của ba split và ground_truth của train/validation. Không mở
test_ground_truth.csv, không sửa split/nhãn/dedup và không đọc score model.
Key và mục đích được khai báo trước trong spec JSON (mặc định protocol v1).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import sys
import time

import numpy as np
import pandas as pd

from data.prepare_split import REPO_ROOT, sha256

DEFAULT_SPEC = REPO_ROOT / "data/protocols/unsw-nb15-near-duplicate-audit.v1.json"
SPLITS = ("train", "validation", "test")
LABELED = ("train", "validation")
PAIRS = (("train", "validation"), ("train", "test"), ("validation", "test"))


def text_sha256(path: Path) -> str:
    """SHA-256 của file text sau khi đổi CRLF thành LF.

    Dùng cho code/spec để hash giống nhau trên mọi hệ điều hành và khớp với nội
    dung lưu trong Git, kể cả khi checkout trên Windows đổi xuống dòng thành CRLF.
    Input dữ liệu vẫn dùng sha256 byte thô để so với split_manifest.
    """
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_spec(path: Path) -> dict:
    spec = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    names = [key["name"] for key in spec.get("keys", [])]
    if not names or len(names) != len(set(names)):
        raise ValueError("Spec keys must be non-empty and uniquely named")
    labels = spec.get("labels", {})
    if set(labels.get("read", [])) - set(LABELED) or "test" not in labels.get("never_read", []):
        raise ValueError("Spec must read labels only for train/validation and never for test")
    return spec


def load_inputs(root: Path):
    """Kiểm checksum theo split_manifest rồi ghép ba split; test không có nhãn."""
    root = Path(root)
    manifest_path = root / "split_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if manifest.get("dataset_version") != "2.0.0":
        raise ValueError("Audit requires the canonical A dataset v2")
    columns = manifest["feature_columns"]
    if len(columns) != 43 or len(set(columns)) != 43:
        raise ValueError("Expected 43 unique feature columns")
    needed = [f"{split}_{suffix}.csv" for split in SPLITS for suffix in ("features", "ids")]
    needed += [f"{split}_ground_truth.csv" for split in LABELED]
    hashes = {}
    for name in needed:
        actual = sha256(root / name)
        if actual != manifest["artifacts"][name]["sha256"]:
            raise ValueError(f"Checksum mismatch: {name}")
        hashes[name] = actual
    frames, split_codes, labels, cats = [], [], [], []
    for index, split in enumerate(SPLITS):
        x = pd.read_csv(root / f"{split}_features.csv", keep_default_na=False,
                        na_values=[""], float_precision="round_trip")
        ids = pd.read_csv(root / f"{split}_ids.csv", usecols=["record_id"])
        if list(x.columns) != columns or len(x) != len(ids):
            raise ValueError(f"Input shape/order mismatch: {split}")
        if split in LABELED:
            truth = pd.read_csv(root / f"{split}_ground_truth.csv", keep_default_na=False)
            if not truth.record_id.equals(ids.record_id):
                raise ValueError(f"Target IDs do not align: {split}")
            if not truth.label.isin([0, 1]).all():
                raise ValueError(f"Binary label outside 0/1: {split}")
            labels.append(truth.label.to_numpy(dtype="int8"))
            cats.append(truth.attack_cat.astype(str).to_numpy(dtype=object))
        else:
            labels.append(np.full(len(x), -1, dtype="int8"))
            cats.append(np.full(len(x), "", dtype=object))
        frames.append(x)
        split_codes.append(np.full(len(x), index, dtype="int8"))
    features = pd.concat(frames, ignore_index=True)
    data = {
        "features": features,
        "split": np.concatenate(split_codes),
        "label": np.concatenate(labels),
        "attack_cat": np.concatenate(cats),
    }
    return manifest, sha256(manifest_path), hashes, data


def group_codes(features: pd.DataFrame, columns: list[str]) -> np.ndarray:
    return features.groupby(columns, sort=False, dropna=False, observed=True).ngroup().to_numpy(dtype="int64")


def _size_quantiles(sizes: np.ndarray) -> dict:
    if not len(sizes):
        return {}
    p50, p90, p99 = np.percentile(sizes, [50, 90, 99])
    return {"p50": float(p50), "p90": float(p90), "p99": float(p99), "max": int(sizes.max())}


def _ratio(numerator: int, denominator: int):
    return numerator / denominator if denominator else None


def split_structure(counts: np.ndarray) -> dict:
    present = counts[counts > 0]
    rows = int(present.sum())
    largest = int(np.sort(present)[-10:].sum()) if len(present) else 0
    return {
        "rows": rows,
        "groups": int(len(present)),
        "rows_per_group": _ratio(rows, len(present)),
        "multi_row_groups": int((present > 1).sum()),
        "rows_in_multi_row_groups": int(present[present > 1].sum()),
        "rows_in_10_largest_groups": largest,
        "share_rows_in_10_largest_groups": _ratio(largest, rows),
        "group_size": _size_quantiles(present),
    }


def label_purity(codes, mask, label, attack_cat, n_groups) -> dict:
    """Độ thuần binary label theo nhóm trong một phạm vi có nhãn.

    minority_label_rows là cận dưới số dòng bị xử lý sai nếu mỗi nhóm chỉ nhận
    một quyết định duy nhất (bất kể chọn theo đại diện hay đa số).
    """
    pos = np.bincount(codes[mask & (label == 1)], minlength=n_groups)
    neg = np.bincount(codes[mask & (label == 0)], minlength=n_groups)
    mixed = (pos > 0) & (neg > 0)
    row_codes, row_label, row_cat = codes[mask], label[mask], attack_cat[mask]
    attack = row_label == 1
    a_codes, a_cat = row_codes[attack], row_cat[attack]
    n_codes = row_codes[~attack]
    attack_normal_major = neg[a_codes] > pos[a_codes]
    attack_tied = neg[a_codes] == pos[a_codes]
    per_cat = {}
    for category in sorted(set(a_cat)):
        selected = a_cat == category
        per_cat[category] = {
            "attack_rows": int(selected.sum()),
            "in_groups_with_both_labels": int(mixed[a_codes[selected]].sum()),
            "in_normal_majority_groups": int(attack_normal_major[selected].sum()),
            "in_tied_groups": int(attack_tied[selected].sum()),
        }
    pairs = pd.DataFrame({"group": a_codes, "cat": a_cat}).drop_duplicates()
    cat_counts = pairs.groupby("group").size()
    multi_cat = cat_counts.index[cat_counts > 1].to_numpy(dtype="int64")
    return {
        "labeled_rows": int(mask.sum()),
        "attack_rows": int(pos.sum()),
        "normal_rows": int(neg.sum()),
        "groups_with_both_labels": int(mixed.sum()),
        "rows_in_groups_with_both_labels": int((pos + neg)[mixed].sum()),
        "minority_label_rows": int(np.minimum(pos, neg)[mixed].sum()),
        "attack_rows_in_normal_majority_groups": int(attack_normal_major.sum()),
        "attack_rows_in_tied_groups": int(attack_tied.sum()),
        "normal_rows_in_attack_majority_groups": int((pos[n_codes] > neg[n_codes]).sum()),
        "attack_groups_with_multiple_attack_cat": int(len(multi_cat)),
        "attack_rows_in_multi_attack_cat_groups": int(pos[multi_cat].sum()),
        "by_attack_cat": per_cat,
    }


def validation_seen_in_train(codes, split, label, attack_cat, train_counts, n_groups) -> dict:
    """Dòng validation có key đã xuất hiện ở train, và nhãn đa số ở train có khớp không."""
    train = split == 0
    pos_t = np.bincount(codes[train & (label == 1)], minlength=n_groups)
    neg_t = np.bincount(codes[train & (label == 0)], minlength=n_groups)
    val = split == 1
    v_codes, v_label, v_cat = codes[val], label[val], attack_cat[val]
    seen = train_counts[v_codes] > 0
    train_major = np.where(pos_t[v_codes] > neg_t[v_codes], 1,
                           np.where(neg_t[v_codes] > pos_t[v_codes], 0, -1))
    by_label = {}
    for value, name in ((0, "normal"), (1, "attack")):
        selected = v_label == value
        by_label[name] = {
            "rows": int(selected.sum()),
            "key_seen_in_train": int((selected & seen).sum()),
            "train_majority_same_label": int((selected & seen & (train_major == value)).sum()),
            "train_majority_other_label": int((selected & seen & (train_major == 1 - value)).sum()),
            "train_tied": int((selected & seen & (train_major == -1)).sum()),
        }
    per_cat = {}
    attack = v_label == 1
    for category in sorted(set(v_cat[attack])):
        selected = attack & (v_cat == category)
        per_cat[category] = {
            "attack_rows": int(selected.sum()),
            "key_seen_in_train": int((selected & seen).sum()),
            "train_majority_attack": int((selected & seen & (train_major == 1)).sum()),
        }
    return {"by_label": by_label, "attack_by_attack_cat": per_cat}


def audit_key(features, columns, data) -> dict:
    codes = group_codes(features, columns)
    n_groups = int(codes.max()) + 1 if len(codes) else 0
    split, label, attack_cat = data["split"], data["label"], data["attack_cat"]
    counts = {name: np.bincount(codes[split == i], minlength=n_groups) for i, name in enumerate(SPLITS)}
    cross = {}
    for left, right in PAIRS:
        shared = (counts[left] > 0) & (counts[right] > 0)
        right_rows = int(counts[right].sum())
        cross[f"{left}__{right}"] = {
            "shared_groups": int(shared.sum()),
            f"{left}_rows_in_shared_groups": int(counts[left][shared].sum()),
            f"{right}_rows_in_shared_groups": int(counts[right][shared].sum()),
            f"{right}_share_in_shared_groups": _ratio(int(counts[right][shared].sum()), right_rows),
        }
    return {
        "columns_used": len(columns),
        "total_rows": int(len(codes)),
        "total_groups": n_groups,
        "by_split": {name: split_structure(counts[name]) for name in SPLITS},
        "cross_split": cross,
        "validation_seen_in_train": validation_seen_in_train(codes, split, label, attack_cat,
                                                             counts["train"], n_groups),
        "label_purity": {
            "validation": label_purity(codes, split == 1, label, attack_cat, n_groups),
            "train+validation": label_purity(codes, split <= 1, label, attack_cat, n_groups),
        },
    }


def sanity_checks(spec, results, manifest) -> dict:
    exact = [key["name"] for key in spec["keys"] if not key["drop"]]
    if not exact:
        return {"status": "not_run", "reason": "Spec has no key that keeps all 43 features", "checks": []}
    result = results[exact[0]]
    expected = manifest.get("feature_overlap", {}).get("unique_feature_groups")
    checks = [
        {"id": "groups_match_split_manifest", "expected": expected, "actual": result["total_groups"],
         "passed": result["total_groups"] == expected},
        {"id": "no_cross_split_overlap", "expected": 0,
         "actual": sum(pair["shared_groups"] for pair in result["cross_split"].values()),
         "passed": all(pair["shared_groups"] == 0 for pair in result["cross_split"].values())},
        {"id": "no_binary_conflict_train_validation", "expected": 0,
         "actual": result["label_purity"]["train+validation"]["groups_with_both_labels"],
         "passed": result["label_purity"]["train+validation"]["groups_with_both_labels"] == 0},
    ]
    return {"status": "passed" if all(c["passed"] for c in checks) else "failed",
            "key": exact[0], "checks": checks}


def _pct(value):
    return "n/a" if value is None else f"{100 * value:.2f}%"


def summary_markdown(report) -> str:
    lines = [
        "# Audit trùng/gần trùng UNSW dataset v2",
        "",
        f"Spec `{report['spec_path']}` (sha256 `{report['spec_sha256'][:12]}`), "
        f"dataset manifest sha256 `{report['dataset_manifest_sha256'][:12]}`, "
        f"sanity: **{report['sanity']['status']}**. Không đọc nhãn test, không đọc score model.",
        "",
        "## Cấu trúc nhóm theo split",
        "",
        "| Key | Split | Dòng | Nhóm | Dòng/nhóm | Dòng trong nhóm >1 | Nhóm lớn nhất |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for name, result in report["keys"].items():
        for split in SPLITS:
            s = result["by_split"][split]
            lines.append(f"| {name} | {split} | {s['rows']:,} | {s['groups']:,} | "
                         f"{s['rows_per_group']:.3f} | {s['rows_in_multi_row_groups']:,} | "
                         f"{s['group_size'].get('max', 0):,} |")
    lines += [
        "",
        "## Overlap giữa split",
        "",
        "| Key | Validation có key ở train | Attack validation có key ở train | Test có key ở train (chỉ features) |",
        "|---|---:|---:|---:|",
    ]
    for name, result in report["keys"].items():
        tv = result["cross_split"]["train__validation"]
        tt = result["cross_split"]["train__test"]
        attack = result["validation_seen_in_train"]["by_label"]["attack"]
        lines.append(f"| {name} | {tv['validation_rows_in_shared_groups']:,} "
                     f"({_pct(tv['validation_share_in_shared_groups'])}) | "
                     f"{attack['key_seen_in_train']:,}/{attack['rows']:,} | "
                     f"{tt['test_rows_in_shared_groups']:,} ({_pct(tt['test_share_in_shared_groups'])}) |")
    lines += [
        "",
        "## Độ thuần binary label (chỉ validation)",
        "",
        "| Key | Nhóm có cả hai nhãn | Dòng thiểu số (cận dưới lỗi theo nhóm) | Attack trong nhóm đa số normal | Attack trong nhóm hòa |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, result in report["keys"].items():
        p = result["label_purity"]["validation"]
        lines.append(f"| {name} | {p['groups_with_both_labels']:,} | {p['minority_label_rows']:,} | "
                     f"{p['attack_rows_in_normal_majority_groups']:,}/{p['attack_rows']:,} | "
                     f"{p['attack_rows_in_tied_groups']:,} |")
    lines += ["", "## Giới hạn", ""] + [f"- {item}" for item in report["limitations"]] + [""]
    return "\n".join(lines)


LIMITATIONS = [
    "Bằng nhau tuyệt đối trên giá trị đã parse; không đo gần trùng mờ (chia bin, khoảng cách).",
    "Overlap dưới key thô hơn exact43 không vi phạm contract split v2 (chỉ cam kết rời nhau trên 43 features); nó cho biết cấu trúc gần trùng có thể làm metric validation lạc quan.",
    "Test chỉ đo overlap theo features với train/validation; nhãn test không được đọc.",
    "Độ thuần ở đây tính trên mọi dòng của split, không chỉ dòng đã bị gắn cờ; độ thuần trong hàng đợi alert cần score của B.",
    "minority_label_rows là cận dưới lỗi khi mỗi nhóm nhận một quyết định; quy tắc chọn đại diện cụ thể có thể sai nhiều hơn.",
    "Số theo attack_cat nhỏ (ví dụ Worms) phải đọc theo số đếm, không chỉ tỷ lệ.",
]


def run(dataset_root: Path, output_dir: Path, spec_path: Path = DEFAULT_SPEC) -> dict:
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Use a new output directory; reports are not overwritten")
    started = time.perf_counter()
    spec = load_spec(spec_path)
    manifest, manifest_sha, input_hashes, data = load_inputs(dataset_root)
    features = data["features"]
    columns = list(features.columns)
    results = {}
    for key in spec["keys"]:
        missing = set(key["drop"]) - set(columns)
        if missing:
            raise ValueError(f"Key {key['name']} drops unknown columns: {sorted(missing)}")
        kept = [column for column in columns if column not in set(key["drop"])]
        print(f"Auditing key {key['name']} ({len(kept)} columns)...", flush=True)
        results[key["name"]] = {"drop": key["drop"], **audit_key(features, kept, data)}
    spec_path = Path(spec_path).resolve()
    try:
        spec_label = spec_path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        spec_label = spec_path.name
    report = {
        "audit_version": spec["audit_version"],
        "task_id": spec["task_id"],
        "status": "development_evidence",
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "hash_note": "code_sha256 và spec_sha256 tính sau khi đổi CRLF thành LF (khớp nội dung trong Git); input_sha256 và dataset_manifest_sha256 là byte thô.",
        "code_sha256": text_sha256(Path(__file__)),
        "spec_path": spec_label,
        "spec_sha256": text_sha256(spec_path),
        "dataset_version": manifest["dataset_version"],
        "dataset_manifest_sha256": manifest_sha,
        "input_sha256": input_hashes,
        "labels_read": list(LABELED),
        "test_labels_read": False,
        "model_scores_read": False,
        "environment": {"python": platform.python_version(), "pandas": pd.__version__,
                        "numpy": np.__version__, "platform": platform.platform()},
        "keys": results,
        "sanity": sanity_checks(spec, results, manifest),
        "limitations": LIMITATIONS,
    }
    report["runtime_seconds"] = round(time.perf_counter() - started, 2)
    output_dir.mkdir(parents=True)
    # newline="\n": trên Windows, text mode mặc định ghi CRLF, làm hash ghi lại
    # lúc tạo file lệch với bản trong Git sau khi commit.
    (output_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                            encoding="utf-8", newline="\n")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8", newline="\n")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset_root", type=Path, help="Thư mục dataset v2 đã giải nén (có split_manifest.json)")
    parser.add_argument("--output-dir", type=Path, required=True, help="Thư mục report mới, chưa tồn tại")
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    args = parser.parse_args(argv)
    report = run(args.dataset_root, args.output_dir, args.spec)
    print(json.dumps({"sanity": report["sanity"]["status"], "output": str(args.output_dir),
                      "runtime_seconds": report["runtime_seconds"]}, ensure_ascii=False), flush=True)
    return 0 if report["sanity"]["status"] == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
