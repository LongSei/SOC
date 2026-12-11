"""Đánh giá dịch theo thời gian (protocol data/protocols/temporal-shift.v1.json).

Train model baseline trên một đợt ghi của UNSW-NB15 (P1 = 2015-01-22, P2 = 2015-02-17/18), chọn ngưỡng
trên V_A cùng đợt theo recall_target của DEC04, rồi chấm trên V_B cùng đợt và trên đợt còn lại. Chỉ đọc
train/validation; không mở test. Siêu tham số lấy từ bundle baseline seed-42 bằng sklearn.base.clone,
preprocessor fit lại chỉ trên phần train của đợt dùng để train.

Chạy trên máy thuê:
    python -m evaluation.temporal_shift --dataset-root DS --template-bundle BUNDLE --output-dir OUT
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

PROTOCOL_PATH = Path("data/protocols/temporal-shift.v1.json")
PERIOD_BOUNDARY = pd.Timestamp("2015-02-01", tz="UTC")
RECALL_TARGET = 0.995
FPR_MAX_ALPHA = 0.0025
ROBUST_RECALL = 0.98
MIN_ATTACKS = 500
FROZEN_T_R = 0.617296224162088
PERIODS = ("P1", "P2")
FORBIDDEN_FEATURES = {"srcip", "dstip", "stime", "ltime", "label", "attack_cat"}
Z95 = 1.959963984540054


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def period_of(stime: pd.Series) -> np.ndarray:
    """P1/P2 theo ngày UTC của stime (giây epoch); trống hoặc không đọc được là unknown."""
    seconds = pd.to_numeric(pd.Series(stime).astype("string").str.strip(), errors="coerce")
    moments = pd.to_datetime(seconds, unit="s", utc=True, errors="coerce")
    out = np.where(moments < PERIOD_BOUNDARY, "P1", "P2").astype(object)
    out[moments.isna().to_numpy()] = "unknown"
    return out.astype(str)


def validation_half(record_ids: Sequence[str]) -> np.ndarray:
    """V_A/V_B theo docs/decisions.yaml: sha256(record_id) mod 2, chẵn V_A."""
    halves = []
    for record_id in record_ids:
        value = int(hashlib.sha256(str(record_id).encode("utf-8")).hexdigest(), 16)
        halves.append("V_A" if value % 2 == 0 else "V_B")
    return np.asarray(halves, dtype=str)


def wilson(successes: int, total: int) -> Optional[List[float]]:
    if total <= 0:
        return None
    rate = successes / total
    denominator = 1 + Z95 * Z95 / total
    centre = (rate + Z95 * Z95 / (2 * total)) / denominator
    half = Z95 * math.sqrt(rate * (1 - rate) / total + Z95 * Z95 / (4 * total * total)) / denominator
    return [max(0.0, centre - half), min(1.0, centre + half)]


def threshold_for_recall(labels: np.ndarray, scores: np.ndarray, target: float = RECALL_TARGET) -> float:
    """Giá trị lớn nhất theta sao cho recall(score >= theta) >= target."""
    labels = np.asarray(labels, dtype=int)
    positives = np.sort(np.asarray(scores, dtype=float)[labels == 1])[::-1]
    if len(positives) == 0:
        raise ValueError("Không có attack để chọn ngưỡng")
    needed = int(math.ceil(target * len(positives)))
    return float(positives[needed - 1])


def average_precision(labels: np.ndarray, scores: np.ndarray) -> Optional[float]:
    labels = np.asarray(labels, dtype=int)
    if labels.sum() == 0:
        return None
    from sklearn.metrics import average_precision_score

    return float(average_precision_score(labels, scores))


def binary_metrics(labels: np.ndarray, scores: np.ndarray, threshold: float) -> Dict[str, Any]:
    labels = np.asarray(labels, dtype=int)
    flags = np.asarray(scores, dtype=float) >= threshold
    tp = int(np.sum((labels == 1) & flags))
    fn = int(np.sum((labels == 1) & ~flags))
    fp = int(np.sum((labels == 0) & flags))
    tn = int(np.sum((labels == 0) & ~flags))
    recall = tp / (tp + fn) if tp + fn else None
    precision = tp / (tp + fp) if tp + fp else None
    fpr = fp / (fp + tn) if fp + tn else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall else None)
    return {
        "threshold": float(threshold), "rows": int(len(labels)), "attacks": tp + fn, "benign": fp + tn,
        "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "recall": recall, "recall_wilson_95": wilson(tp, tp + fn),
        "precision": precision, "fpr": fpr, "fpr_wilson_95": wilson(fp, fp + tn),
        "f1": f1, "average_precision": average_precision(labels, scores),
        "fpr_within_alpha": None if fpr is None else bool(fpr <= FPR_MAX_ALPHA),
    }


def category_recall(categories: np.ndarray, labels: np.ndarray, scores: np.ndarray,
                    threshold: float) -> List[Dict[str, Any]]:
    labels = np.asarray(labels, dtype=int)
    categories = np.asarray(categories, dtype=str)
    flags = np.asarray(scores, dtype=float) >= threshold
    rows = []
    for category in sorted(set(categories[labels == 1])):
        mask = (labels == 1) & (categories == category)
        support = int(mask.sum())
        detected = int((mask & flags).sum())
        rows.append({"attack_cat": category, "support": support, "detected": detected,
                     "recall": detected / support, "recall_wilson_95": wilson(detected, support)})
    return rows


def evaluate_set(labels, categories, scores, threshold) -> Dict[str, Any]:
    report = binary_metrics(labels, scores, threshold)
    report["by_attack_cat"] = category_recall(categories, labels, scores, threshold)
    report["oracle_threshold_for_recall_target"] = (
        threshold_for_recall(labels, scores) if int(np.sum(labels)) else None)
    return report


def feature_columns_ok(columns: Sequence[str]) -> List[str]:
    columns = list(columns)
    leaked = sorted(set(columns) & FORBIDDEN_FEATURES)
    if leaked:
        raise ValueError("Feature list contains label/identity fields: " + ", ".join(leaked))
    return columns


def fit_arm(X_train: pd.DataFrame, y_train: np.ndarray, template_model, feature_columns: List[str],
            forbidden_columns: Sequence[str]):
    """Fit preprocessor mới (train-only, cùng cột cấm với bundle mẫu) và clone siêu tham số model mẫu."""
    from sklearn.base import clone

    from ml.features import transform_for_model
    from ml.preprocess import Preprocessor

    feature_columns_ok(feature_columns)
    forbidden = list(forbidden_columns)
    if not FORBIDDEN_FEATURES.issubset(forbidden):
        raise ValueError("Preprocessor phải loại srcip, dstip, stime, ltime, label, attack_cat")
    preprocessor = Preprocessor(forbidden_columns=forbidden)
    preprocessor.fit(X_train.loc[:, feature_columns])
    matrix = transform_for_model(preprocessor, X_train.loc[:, feature_columns], feature_columns)
    model = clone(template_model)
    model.fit(matrix, np.asarray(y_train, dtype=int))
    return preprocessor, model


def score_arm(preprocessor, model, X: pd.DataFrame, feature_columns: List[str]) -> np.ndarray:
    from ml.features import transform_for_model

    matrix = transform_for_model(preprocessor, X.loc[:, feature_columns], feature_columns)
    return np.asarray(model.predict_proba(matrix)[:, 1], dtype=float)


def psi_between(reference_frame: pd.DataFrame, other_frame: pd.DataFrame) -> Dict[str, float]:
    from evaluation.drift import Reference

    return Reference(reference_frame).psi(other_frame)


def decide(directions: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    reasons = []
    for name, direction in directions.items():
        if direction["selection_attacks"] < MIN_ATTACKS or direction["cross_period"]["attacks"] < MIN_ATTACKS:
            return {"verdict": "not_evaluable",
                    "reasons": [f"{name}: dưới {MIN_ATTACKS} attack ở V_A hoặc tập cross-period"]}
        cross = direction["cross_period"]
        if cross["recall"] < ROBUST_RECALL:
            reasons.append(f"{name}: recall cross-period {cross['recall']:.4f} < {ROBUST_RECALL}")
        if cross["fpr"] > FPR_MAX_ALPHA:
            reasons.append(f"{name}: FPR cross-period {cross['fpr']:.5f} > {FPR_MAX_ALPHA}")
    return {"verdict": "degrades" if reasons else "robust", "reasons": reasons}


def load_inputs(dataset_root: Path) -> Dict[str, pd.DataFrame]:
    """Đọc train/validation (features, ids, ground truth, stime); kiểm hash theo split_manifest."""
    from data.load_dataset import load_split

    manifest = json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))
    out = {}
    for split in ("train", "validation"):
        X, y, ids = load_split(dataset_root, split, with_labels=True)
        for name in (f"{split}_metadata.csv", f"{split}_ground_truth.csv"):
            if sha256_file(dataset_root / name) != manifest["artifacts"][name]["sha256"]:
                raise ValueError(f"Checksum mismatch: {name}")
        meta = pd.read_csv(dataset_root / f"{split}_metadata.csv", usecols=["record_id", "stime"],
                           dtype="string", keep_default_na=False)
        truth = pd.read_csv(dataset_root / f"{split}_ground_truth.csv", usecols=["record_id", "attack_cat"],
                            dtype="string", keep_default_na=False)
        record_ids = ids["record_id"].astype("string")
        if not meta["record_id"].equals(record_ids) or not truth["record_id"].equals(record_ids):
            raise ValueError(f"{split}: record_id không thẳng hàng giữa ids/metadata/ground_truth")
        info = pd.DataFrame({
            "record_id": record_ids.astype(str).to_numpy(),
            "label": np.asarray(y, dtype=int),
            "attack_cat": truth["attack_cat"].str.strip().to_numpy(),
            "period": period_of(meta["stime"]),
        })
        if split == "validation":
            info["half"] = validation_half(info["record_id"])
        out[f"{split}_X"] = X
        out[f"{split}_info"] = info
    return out


def counts_table(info: pd.DataFrame, split: str) -> List[Dict[str, Any]]:
    keys = ["period", "half"] if "half" in info.columns else ["period"]
    rows = []
    for key, group in info.groupby(keys, sort=True):
        key = key if isinstance(key, tuple) else (key,)
        rows.append({"split": split, **dict(zip(keys, key)), "rows": int(len(group)),
                     "attacks": int(group["label"].sum())})
    return rows


def run(dataset_root: Path, template_bundle: Path, output_dir: Path, commit: str = "unknown") -> Dict[str, Any]:
    from ml.adapter import PredictionAdapter

    output_dir.mkdir(parents=True, exist_ok=True)
    protocol_sha = sha256_file(PROTOCOL_PATH) if PROTOCOL_PATH.is_file() else None
    template = PredictionAdapter(template_bundle, threshold_override=FROZEN_T_R)
    feature_columns = feature_columns_ok(template.event_feature_columns)
    if list(template.model_feature_columns) != feature_columns:
        raise ValueError("Bundle mẫu phải có model features trùng event features (43F)")
    forbidden = list(template.preprocessor.forbidden_columns)

    data = load_inputs(dataset_root)
    tr_X, tr_i = data["train_X"], data["train_info"]
    va_X, va_i = data["validation_X"], data["validation_info"]
    unknown = {"train": int((tr_i["period"] == "unknown").sum()),
               "validation": int((va_i["period"] == "unknown").sum())}

    directions: Dict[str, Dict[str, Any]] = {}
    for own in PERIODS:
        other = "P2" if own == "P1" else "P1"
        train_mask = (tr_i["period"] == own).to_numpy()
        pre, model = fit_arm(tr_X.loc[train_mask], tr_i.loc[train_mask, "label"].to_numpy(),
                             template.model, feature_columns, forbidden)
        sel = ((va_i["period"] == own) & (va_i["half"] == "V_A")).to_numpy()
        sel_scores = score_arm(pre, model, va_X.loc[sel], feature_columns)
        threshold = threshold_for_recall(va_i.loc[sel, "label"].to_numpy(), sel_scores)

        def chunk(mask):
            scores = score_arm(pre, model, va_X.loc[mask], feature_columns)
            return evaluate_set(va_i.loc[mask, "label"].to_numpy(), va_i.loc[mask, "attack_cat"].to_numpy(),
                                scores, threshold)

        in_mask = ((va_i["period"] == own) & (va_i["half"] == "V_B")).to_numpy()
        cross_mask = (va_i["period"] == other).to_numpy()
        cross_vb = ((va_i["period"] == other) & (va_i["half"] == "V_B")).to_numpy()
        directions[f"train_{own}"] = {
            "train_period": own, "eval_other_period": other,
            "train_rows": int(train_mask.sum()), "train_attacks": int(tr_i.loc[train_mask, "label"].sum()),
            "selection_rows": int(sel.sum()), "selection_attacks": int(va_i.loc[sel, "label"].sum()),
            "threshold": threshold,
            "selection_recall_at_threshold": binary_metrics(va_i.loc[sel, "label"].to_numpy(), sel_scores,
                                                            threshold)["recall"],
            "in_period": chunk(in_mask),
            "cross_period": chunk(cross_mask),
            "cross_period_V_B": chunk(cross_vb),
        }

    pooled = {}
    for period in PERIODS:
        mask = ((va_i["period"] == period) & (va_i["half"] == "V_B")).to_numpy()
        scores = template.predict_proba_df(va_X.loc[mask, feature_columns]).to_numpy(dtype=float)
        pooled[f"V_B_{period}"] = evaluate_set(va_i.loc[mask, "label"].to_numpy(),
                                               va_i.loc[mask, "attack_cat"].to_numpy(), scores, FROZEN_T_R)

    p1 = (tr_i["period"] == "P1").to_numpy()
    p2 = (tr_i["period"] == "P2").to_numpy()
    psi = psi_between(tr_X.loc[p1, feature_columns], tr_X.loc[p2, feature_columns])

    report = {
        "protocol": str(PROTOCOL_PATH), "protocol_sha256": protocol_sha, "code_commit": commit,
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "dataset_manifest_sha256": sha256_file(dataset_root / "split_manifest.json"),
        "template_bundle": {"model_version": template.model_version,
                            "preprocessing_version": template.preprocessing_version,
                            "preprocessor_forbidden_columns": forbidden,
                            "params": {k: (v if isinstance(v, (int, float, str, bool, type(None))) else str(v))
                                       for k, v in template.model.get_params().items()}},
        "test_split_accessed": False,
        "counts": counts_table(tr_i, "train") + counts_table(va_i, "validation"),
        "unknown_period_rows_excluded": unknown,
        "directions": directions,
        "pooled_frozen_t_R": pooled,
        "psi_train_P1_vs_P2": dict(sorted(psi.items(), key=lambda item: -item[1])),
        "decision": decide(directions),
        "environment": environment(),
    }
    (output_dir / "temporal-shift.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    return report


def environment() -> Dict[str, str]:
    from importlib.metadata import PackageNotFoundError, version

    out = {"python": platform.python_version()}
    for name in ("numpy", "pandas", "scikit-learn", "scipy", "joblib"):
        try:
            out[name] = version(name)
        except PackageNotFoundError:
            out[name] = "not-installed"
    return out


def _pct(value: Optional[float], digits: int = 2) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def _ci(interval: Optional[List[float]], digits: int = 2) -> str:
    return "-" if not interval else f"[{100 * interval[0]:.{digits}f}, {100 * interval[1]:.{digits}f}]"


def summary_markdown(report: Dict[str, Any]) -> str:
    lines = [
        "# Dịch theo thời gian: train một đợt ghi, chạy trên đợt còn lại",
        "",
        f"Protocol `{report['protocol']}` (sha256 `{report['protocol_sha256']}`), commit `{report['code_commit']}`. "
        "Không mở test. Ngưỡng mỗi arm chọn trên V_A cùng đợt (recall >= 0,995).",
        "",
        f"**Kết luận theo luật khai báo trước: {report['decision']['verdict']}**",
    ]
    lines += [f"- {reason}" for reason in report["decision"]["reasons"]]
    lines += ["", "| Arm | Tập | Dòng | Attack | Ngưỡng | Recall [Wilson 95%] | FPR [Wilson 95%] | Precision | AP |",
              "|---|---|---:|---:|---:|---|---|---:|---:|"]
    for name, direction in report["directions"].items():
        for key, label in (("in_period", f"V_B {direction['train_period']} (cùng đợt)"),
                           ("cross_period", f"{direction['eval_other_period']} toàn bộ (đợt khác)"),
                           ("cross_period_V_B", f"V_B {direction['eval_other_period']} (đợt khác)")):
            m = direction[key]
            lines.append(f"| {name} | {label} | {m['rows']} | {m['attacks']} | {m['threshold']:.4f} | "
                         f"{_pct(m['recall'])} {_ci(m['recall_wilson_95'])} | {_pct(m['fpr'], 3)} "
                         f"{_ci(m['fpr_wilson_95'], 3)} | {_pct(m['precision'])} | "
                         f"{'-' if m['average_precision'] is None else format(m['average_precision'], '.4f')} |")
    for key, m in report["pooled_frozen_t_R"].items():
        lines.append(f"| pooled (bundle hiện tại, t_R) | {key} | {m['rows']} | {m['attacks']} | {m['threshold']:.4f} | "
                     f"{_pct(m['recall'])} {_ci(m['recall_wilson_95'])} | {_pct(m['fpr'], 3)} "
                     f"{_ci(m['fpr_wilson_95'], 3)} | {_pct(m['precision'])} | "
                     f"{'-' if m['average_precision'] is None else format(m['average_precision'], '.4f')} |")
    lines += ["", "## Recall theo loại tấn công trên đợt khác", ""]
    for name, direction in report["directions"].items():
        lines += [f"**{name}** (chấm trên {direction['eval_other_period']}, ngưỡng {direction['threshold']:.4f})", "",
                  "| attack_cat | Support | Phát hiện | Recall [Wilson 95%] |", "|---|---:|---:|---|"]
        for row in direction["cross_period"]["by_attack_cat"]:
            lines.append(f"| {row['attack_cat']} | {row['support']} | {row['detected']} | "
                         f"{_pct(row['recall'])} {_ci(row['recall_wilson_95'])} |")
        lines.append("")
    lines += ["## 10 feature lệch nhất giữa train P1 và train P2 (PSI)", "", "| Feature | PSI |", "|---|---:|"]
    for feature, value in list(report["psi_train_P1_vs_P2"].items())[:10]:
        lines.append(f"| {feature} | {value:.3f} |")
    lines += ["", "## Số dòng", "", "| Split | Đợt | Nửa | Dòng | Attack |", "|---|---|---|---:|---:|"]
    for row in report["counts"]:
        lines.append(f"| {row['split']} | {row['period']} | {row.get('half', '-')} | {row['rows']} | {row['attacks']} |")
    lines += ["", f"Dòng không xác định được đợt (đã loại): {report['unknown_period_rows_excluded']}.", ""]
    return "\n".join(lines)


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--template-bundle", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--commit", default=None)
    args = parser.parse_args(argv)
    report = run(args.dataset_root, args.template_bundle, args.output_dir, commit=args.commit or git_commit())
    print(json.dumps({"verdict": report["decision"], "output": str(args.output_dir)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
