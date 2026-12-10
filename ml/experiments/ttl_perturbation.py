"""Nhiễu TTL lúc suy luận (protocol data/protocols/ttl-perturbation.v1.json).

So bundle DEC04 seed 42 (43 feature, t_R cố định) với biến thể no_ttl (bỏ sttl, dttl, ct_state_ttl, train lại cùng
recipe như ablation #156, t_R chọn trên V_A theo luật DEC04) khi bộ TTL của V_B bị thay bằng giá trị Normal điển hình
hoặc bị dịch số hop. Chỉ đọc train/validation; không mở test. Không sửa model DEC04, không xuất bundle mới.

Chạy trên máy thuê:
    python ml/experiments/ttl_perturbation.py --dataset-root DS --bundle BUNDLE --output-dir OUT [--restore-crlf]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PROTOCOL_PATH = Path("data/protocols/ttl-perturbation.v1.json")
T_R_DEC04 = 0.617296224162088
T_R_TARGET_V_A = 0.998
T_R_CONFIRM_V_B = 0.995
NO_TTL_SEEDS = (42, 43, 44)
EVAL_SEED = 42
PR156_NO_TTL_T_R = 0.7210418988995893
PR156_DEC04_V_B = {"TP": 5009, "FN": 8, "FP": 1350}
TTL_COLUMNS = ("sttl", "dttl", "ct_state_ttl")
BENIGN_SWAP_FIXED = {"sttl": 31, "dttl": 29, "ct_state_ttl": 0}
HOP_SHIFTS = (-10, -5, -2, -1, 1, 2, 5, 10)
DECISION_SHIFTS = (-5, -2, -1, 1, 2, 5)
DROP_TRIGGER_DEC04 = 0.10
DROP_MAX_NO_TTL = 0.02
TTL_MIN, TTL_MAX = 0, 255
PERIOD_BOUNDARY = pd.Timestamp("2015-02-01", tz="UTC")
FORBIDDEN_FEATURES = {"srcip", "dstip", "stime", "ltime", "label", "attack_cat"}
Z95 = 1.959963984540054
REOPEN_TEXT = "mở lại quyết định giữ TTL trước v1.0.0"
NO_REOPEN_TEXT = "không kích hoạt luật mở lại"


# ---------------------------------------------------------------- tiện ích chung

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def wilson(successes: int, total: int) -> Optional[List[float]]:
    if total <= 0:
        return None
    rate = successes / total
    denominator = 1 + Z95 * Z95 / total
    centre = (rate + Z95 * Z95 / (2 * total)) / denominator
    half = Z95 * math.sqrt(rate * (1 - rate) / total + Z95 * Z95 / (4 * total * total)) / denominator
    return [max(0.0, centre - half), min(1.0, centre + half)]


def period_of(stime: pd.Series) -> np.ndarray:
    """P1/P2 theo ngày UTC của stime (giây epoch); trống hoặc không đọc được là unknown (như #126)."""
    seconds = pd.to_numeric(pd.Series(stime).astype("string").str.strip(), errors="coerce")
    moments = pd.to_datetime(seconds, unit="s", utc=True, errors="coerce")
    out = np.where(moments < PERIOD_BOUNDARY, "P1", "P2").astype(object)
    out[moments.isna().to_numpy()] = "unknown"
    return out.astype(str)


def validation_half(record_ids: Sequence[str]) -> np.ndarray:
    """V_A/V_B theo docs/decisions.yaml: sha256(record_id) mod 2, chẵn V_A."""
    return np.asarray(["V_A" if int(hashlib.sha256(str(r).encode("utf-8")).hexdigest(), 16) % 2 == 0 else "V_B"
                       for r in record_ids], dtype=str)


def average_precision(labels: np.ndarray, scores: np.ndarray) -> Optional[float]:
    labels = np.asarray(labels, dtype=int)
    if labels.sum() == 0 or labels.sum() == len(labels):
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
    return {
        "threshold": float(threshold), "rows": int(len(labels)), "attacks": tp + fn, "benign": fp + tn,
        "TP": tp, "FP": fp, "FN": fn, "TN": tn, "alerts": tp + fp,
        "recall": tp / (tp + fn) if tp + fn else None, "recall_wilson_95": wilson(tp, tp + fn),
        "fpr": fp / (fp + tn) if fp + tn else None, "fpr_wilson_95": wilson(fp, fp + tn),
        "precision": tp / (tp + fp) if tp + fp else None,
        "average_precision": average_precision(labels, scores),
    }


def family_recall(categories: np.ndarray, labels: np.ndarray, scores: np.ndarray,
                  threshold: float) -> List[Dict[str, Any]]:
    labels = np.asarray(labels, dtype=int)
    categories = np.asarray(categories, dtype=str)
    flags = np.asarray(scores, dtype=float) >= threshold
    rows = []
    for category in sorted(set(categories[labels == 1])):
        mask = (labels == 1) & (categories == category)
        support, detected = int(mask.sum()), int((mask & flags).sum())
        rows.append({"attack_cat": category, "support": support, "detected": detected,
                     "recall": detected / support, "recall_wilson_95": wilson(detected, support)})
    return rows


def evaluate(labels: np.ndarray, categories: np.ndarray, periods: np.ndarray, scores: np.ndarray,
             threshold: float) -> Dict[str, Any]:
    out = {"V_B": binary_metrics(labels, scores, threshold)}
    for period in ("P1", "P2"):
        mask = periods == period
        out[f"V_B_{period}"] = binary_metrics(labels[mask], scores[mask], threshold)
    out["by_attack_cat"] = family_recall(categories, labels, scores, threshold)
    return out


# ---------------------------------------------------------------- nhiễu (không đọc nhãn)

def swap_ttl(frame: pd.DataFrame, values: Dict[str, float]) -> pd.DataFrame:
    """Thay các cột TTL có trong frame bằng hằng số; cột khác giữ nguyên."""
    out = frame.copy()
    for column, value in values.items():
        if column not in TTL_COLUMNS:
            raise ValueError(f"Chỉ được thay cột TTL, nhận {column}")
        if column in out.columns:
            out[column] = value
    return out


def shift_ttl(frame: pd.DataFrame, shift: int, columns: Sequence[str] = ("sttl", "dttl")) -> pd.DataFrame:
    """Cộng shift vào sttl/dttl, kẹp [0, 255]; ô trống giữ trống; ct_state_ttl không đổi."""
    out = frame.copy()
    for column in columns:
        if column not in ("sttl", "dttl"):
            raise ValueError(f"Chỉ dịch sttl/dttl, nhận {column}")
        values = pd.to_numeric(out[column], errors="raise")
        shifted = (values + int(shift)).clip(lower=TTL_MIN, upper=TTL_MAX)
        out[column] = shifted.where(values.notna())
    return out


def _key_frame(frame: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "state": frame["state"].astype("string").fillna("__NA__").to_numpy(),
        "sttl": pd.to_numeric(frame["sttl"], errors="coerce").to_numpy(),
        "dttl": pd.to_numeric(frame["dttl"], errors="coerce").to_numpy(),
    })


def ct_state_ttl_table(train: pd.DataFrame) -> Tuple[Dict[Tuple[str, float, float], float], Dict[str, Any]]:
    """Bảng (state, sttl, dttl) -> ct_state_ttl từ train, chỉ giữ khóa có đúng một giá trị (thuần)."""
    keys = _key_frame(train)
    keys["ct"] = pd.to_numeric(train["ct_state_ttl"], errors="coerce").to_numpy()
    keys = keys.dropna(subset=["sttl", "dttl", "ct"])
    grouped = keys.groupby(["state", "sttl", "dttl"], sort=True)["ct"]
    nunique, sizes, first = grouped.nunique(), grouped.size(), grouped.first()
    pure = nunique[nunique == 1].index
    table = {(str(s), float(a), float(b)): float(v) for (s, a, b), v in first.loc[pure].items()}
    stats = {"keys": int(len(nunique)), "pure_keys": int(len(pure)),
             "rows": int(sizes.sum()), "rows_in_pure_keys": int(sizes[nunique == 1].sum())}
    stats["row_purity"] = stats["rows_in_pure_keys"] / stats["rows"] if stats["rows"] else None
    return table, stats


def apply_ct_state_ttl_table(frame: pd.DataFrame,
                             table: Dict[Tuple[str, float, float], float]) -> Tuple[pd.DataFrame, int]:
    """Đặt ct_state_ttl theo bảng nếu khóa có trong bảng; ngược lại giữ nguyên. Trả về số dòng được tính lại."""
    out = frame.copy()
    keys = _key_frame(out)
    new = [table.get((s, float(a), float(b))) if not (pd.isna(a) or pd.isna(b)) else None
           for s, a, b in keys.itertuples(index=False, name=None)]
    mask = np.asarray([v is not None for v in new])
    values = pd.to_numeric(out["ct_state_ttl"], errors="coerce").to_numpy(dtype=float).copy()
    values[mask] = np.asarray([v for v in new if v is not None], dtype=float)
    out["ct_state_ttl"] = values
    return out, int(mask.sum())


def build_perturbations(frame: pd.DataFrame, train_mode: Optional[Dict[str, float]],
                        table: Optional[Dict[Tuple[str, float, float], float]]) -> List[Dict[str, Any]]:
    """Danh sách nhiễu theo protocol. Mỗi phần tử: name, family, shift, frame, note."""
    items = [{"name": "baseline", "family": "baseline", "shift": 0, "frame": frame, "note": "không nhiễu"}]
    items.append({"name": "benign_swap_fixed", "family": "benign_swap", "shift": None,
                  "frame": swap_ttl(frame, BENIGN_SWAP_FIXED), "note": json.dumps(BENIGN_SWAP_FIXED)})
    if train_mode is not None and any(float(train_mode[c]) != float(BENIGN_SWAP_FIXED[c]) for c in TTL_COLUMNS):
        items.append({"name": "benign_swap_train_mode", "family": "benign_swap", "shift": None,
                      "frame": swap_ttl(frame, train_mode), "note": json.dumps(train_mode)})
    for family, columns in (("hop_shift_both", ("sttl", "dttl")), ("hop_shift_sttl_only", ("sttl",)),
                            ("hop_shift_dttl_only", ("dttl",))):
        for k in HOP_SHIFTS:
            items.append({"name": f"{family}_{k:+d}", "family": family, "shift": k,
                          "frame": shift_ttl(frame, k, columns), "note": "ct_state_ttl giữ nguyên"})
    if table is not None:
        for k in HOP_SHIFTS:
            shifted, recomputed = apply_ct_state_ttl_table(shift_ttl(frame, k), table)
            items.append({"name": f"hop_shift_both_lookup_{k:+d}", "family": "hop_shift_both_lookup", "shift": k,
                          "frame": shifted, "note": f"ct_state_ttl tính lại theo bảng train cho {recomputed} dòng",
                          "ct_state_ttl_recomputed_rows": recomputed})
    return items


# ---------------------------------------------------------------- luật kết luận

def decide(results: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """results[model][perturbation] = evaluate(...). Luật decision_rule_declared_now của protocol."""
    def recall(model, name):
        return results[model][name]["V_B"]["recall"]

    rows, hits = [], []
    for k in DECISION_SHIFTS:
        name = f"hop_shift_both_{k:+d}"
        d_dec = recall("DEC04", "baseline") - recall("DEC04", name)
        d_no = recall("no_ttl", "baseline") - recall("no_ttl", name)
        hit = bool(d_dec > DROP_TRIGGER_DEC04 and d_no < DROP_MAX_NO_TTL)
        rows.append({"shift": k, "drop_DEC04": d_dec, "drop_no_ttl": d_no, "condition_met": hit})
        if hit:
            hits.append(k)
    return {
        "rule": (f"Tồn tại k trong {list(DECISION_SHIFTS)}: drop_DEC04(k) > {DROP_TRIGGER_DEC04:.2f} và "
                 f"drop_no_ttl(k) < {DROP_MAX_NO_TTL:.2f} (recall@t_R trên V_B, hop_shift_both)"),
        "per_shift": rows, "shifts_meeting_condition": hits,
        "all_shifts_meet_condition": len(hits) == len(DECISION_SHIFTS),
        "max_drop_DEC04": max(r["drop_DEC04"] for r in rows),
        "max_drop_no_ttl": max(r["drop_no_ttl"] for r in rows),
        "triggered": bool(hits),
        "verdict": REOPEN_TEXT if hits else NO_REOPEN_TEXT,
        "scope": "Đề xuất cho B; không đổi model, feature list, ngưỡng hay policy.",
    }


# ---------------------------------------------------------------- bundle

def restore_crlf_if_matches(bundle_dir: Path, output_dir: Path) -> Dict[str, Any]:
    """Chép bundle sang output_dir; artifact lệch hash chỉ được khôi phục CRLF khi hash sau đó khớp manifest."""
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    shutil.copy2(bundle_dir / "manifest.json", output_dir / "manifest.json")
    report: Dict[str, Any] = {}
    for name, details in manifest.get("artifacts", {}).items():
        data = (bundle_dir / name).read_bytes()
        expected = details.get("sha256")
        if hashlib.sha256(data).hexdigest() == expected:
            report[name] = "match"
        else:
            restored = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            if hashlib.sha256(restored).hexdigest() != expected:
                raise ValueError(f"{name}: hash không khớp manifest kể cả sau khi khôi phục CRLF; dừng")
            data = restored
            report[name] = "restored_crlf_match"
        (output_dir / name).write_bytes(data)
    return report


# ---------------------------------------------------------------- dữ liệu và model

def load_inputs(dataset_root: Path) -> Dict[str, Any]:
    """Train/validation (features, nhãn, attack_cat, đợt, nửa V_A/V_B); kiểm hash theo split_manifest. Không mở test."""
    from data.load_dataset import load_split

    manifest = json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))
    out: Dict[str, Any] = {}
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
        info = pd.DataFrame({"record_id": record_ids.astype(str).to_numpy(), "label": np.asarray(y, dtype=int),
                             "attack_cat": truth["attack_cat"].str.strip().to_numpy(),
                             "period": period_of(meta["stime"])})
        if split == "validation":
            info["half"] = validation_half(info["record_id"])
        out[f"{split}_X"], out[f"{split}_info"] = X, info
    return out


def no_ttl_features(base: Sequence[str]) -> List[str]:
    base = list(base)
    leaked = sorted(set(base) & FORBIDDEN_FEATURES)
    if leaked:
        raise ValueError("Feature list chứa cột nhãn/định danh: " + ", ".join(leaked))
    missing = [c for c in TTL_COLUMNS if c not in base]
    if missing:
        raise ValueError("Bundle thiếu cột TTL: " + ", ".join(missing))
    return [c for c in base if c not in TTL_COLUMNS]


def train_no_ttl(data: Dict[str, Any], template_model, forbidden: Sequence[str], features: List[str],
                 seeds: Sequence[int]) -> Dict[str, Any]:
    from sklearn.base import clone

    from ml.experiments.threshold_sweep_b2 import max_recall_threshold
    from ml.features import transform_for_model
    from ml.preprocess import Preprocessor

    if not FORBIDDEN_FEATURES.issubset(forbidden):
        raise ValueError("Preprocessor phải loại srcip, dstip, stime, ltime, label, attack_cat")
    tr_X, tr_i = data["train_X"], data["train_info"]
    va_X, va_i = data["validation_X"], data["validation_info"]
    preprocessor = Preprocessor(forbidden_columns=list(forbidden))
    preprocessor.fit(tr_X.loc[:, features])
    if list(preprocessor.feature_columns) != features:
        raise ValueError("Preprocessor không giữ đúng feature list no_ttl")
    train_matrix = transform_for_model(preprocessor, tr_X.loc[:, features], features)
    va_mask = (va_i["half"] == "V_A").to_numpy()
    va_matrix = transform_for_model(preprocessor, va_X.loc[va_mask, features], features)
    va_labels = va_i.loc[va_mask, "label"].to_numpy(dtype=int)
    models, per_seed = {}, {}
    for seed in seeds:
        t0 = time.time()
        model = clone(template_model)
        model.set_params(random_state=int(seed))
        model.fit(train_matrix, tr_i["label"].to_numpy(dtype=int))
        scores = np.asarray(model.predict_proba(va_matrix)[:, list(model.classes_).index(1)], dtype=float)
        per_seed[str(seed)] = {"t_R_on_V_A": float(max_recall_threshold(scores, va_labels, T_R_TARGET_V_A)),
                               "n_iter": int(getattr(model, "n_iter_", -1)),
                               "fit_seconds": round(time.time() - t0, 1)}
        models[seed] = model
    t_r = min(v["t_R_on_V_A"] for v in per_seed.values())

    def score(frame: pd.DataFrame, seed: int = EVAL_SEED) -> np.ndarray:
        matrix = transform_for_model(preprocessor, frame.loc[:, features], features)
        model = models[seed]
        return np.asarray(model.predict_proba(matrix)[:, list(model.classes_).index(1)], dtype=float)

    return {"t_R": t_r, "per_seed": per_seed, "score": score, "features": features}


def train_descriptives(train_X: pd.DataFrame, train_info: pd.DataFrame) -> Dict[str, Any]:
    benign = train_X.loc[(train_info["label"] == 0).to_numpy(), list(TTL_COLUMNS)]
    out: Dict[str, Any] = {"benign_rows": int(len(benign))}
    for column in ("sttl", "dttl"):
        counts = pd.to_numeric(benign[column], errors="coerce").value_counts().head(10)
        out[f"top10_{column}_benign_train"] = [{"value": float(v), "rows": int(n)} for v, n in counts.items()]
    triples = benign.apply(pd.to_numeric, errors="coerce").dropna().value_counts().head(5)
    out["top5_ttl_triples_benign_train"] = [
        {"sttl": float(k[0]), "dttl": float(k[1]), "ct_state_ttl": float(k[2]), "rows": int(n)}
        for k, n in triples.items()]
    first = out["top5_ttl_triples_benign_train"][0]
    out["train_mode_triple"] = {c: first[c] for c in TTL_COLUMNS}
    return out


def strip_frames(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{k: v for k, v in item.items() if k != "frame"} for item in items]


# ---------------------------------------------------------------- chạy

def run(dataset_root: Path, bundle_dir: Path, output_dir: Path, commit: str = "unknown",
        restore_crlf: bool = False) -> Dict[str, Any]:
    from ml.adapter import PredictionAdapter

    output_dir.mkdir(parents=True, exist_ok=True)
    progress = output_dir / "progress.log"

    def log(message: str) -> None:
        with progress.open("a", encoding="utf-8") as stream:
            stream.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n")

    bundle_restore = None
    if restore_crlf:
        restored_dir = output_dir / "bundle-restored"
        bundle_restore = restore_crlf_if_matches(bundle_dir, restored_dir)
        bundle_dir = restored_dir
    dec04 = PredictionAdapter(bundle_dir, threshold_override=T_R_DEC04)
    base = list(dec04.event_feature_columns)
    if len(base) != 43 or list(dec04.model_feature_columns) != base:
        raise ValueError("Bundle DEC04 phải có 43 feature, model features trùng event features")
    forbidden = list(dec04.preprocessor.forbidden_columns)
    features_no_ttl = no_ttl_features(base)

    log("load_start")
    data = load_inputs(dataset_root)
    va_X, va_i = data["validation_X"], data["validation_info"]
    vb = (va_i["half"] == "V_B").to_numpy()
    vb_X = va_X.loc[vb].reset_index(drop=True)
    labels = va_i.loc[vb, "label"].to_numpy(dtype=int)
    cats = va_i.loc[vb, "attack_cat"].to_numpy(dtype=str)
    periods = va_i.loc[vb, "period"].to_numpy(dtype=str)

    log("descriptives")
    descriptives = train_descriptives(data["train_X"], data["train_info"])
    table, table_stats = ct_state_ttl_table(data["train_X"])
    descriptives["ct_state_ttl_table"] = table_stats

    log("train_no_ttl_start")
    no_ttl = train_no_ttl(data, dec04.model, forbidden, features_no_ttl, NO_TTL_SEEDS)
    log(f"train_no_ttl_done t_R={no_ttl['t_R']}")

    items = build_perturbations(vb_X, descriptives["train_mode_triple"], table)
    results: Dict[str, Dict[str, Any]] = {"DEC04": {}, "no_ttl": {}}
    base_scores: Dict[str, np.ndarray] = {}
    invariance: Dict[str, float] = {}
    for item in items:
        s_dec = dec04.predict_proba_df(item["frame"].loc[:, base]).to_numpy(dtype=float)
        s_no = no_ttl["score"](item["frame"])
        if item["name"] == "baseline":
            base_scores = {"DEC04": s_dec, "no_ttl": s_no}
        results["DEC04"][item["name"]] = evaluate(labels, cats, periods, s_dec, T_R_DEC04)
        results["no_ttl"][item["name"]] = evaluate(labels, cats, periods, s_no, no_ttl["t_R"])
        for model, scores in (("DEC04", s_dec), ("no_ttl", s_no)):
            entry = results[model][item["name"]]
            entry["attack_score_mean_change"] = float(np.mean(scores[labels == 1] - base_scores[model][labels == 1]))
            entry["benign_score_mean_change"] = float(np.mean(scores[labels == 0] - base_scores[model][labels == 0]))
        invariance[item["name"]] = float(np.max(np.abs(s_no - base_scores["no_ttl"])))
        log(f"scored {item['name']}")

    for model in results:
        b = results[model]["baseline"]
        for name, entry in results[model].items():
            entry["delta_vs_baseline"] = {
                key: entry[key]["recall"] - b[key]["recall"] for key in ("V_B", "V_B_P1", "V_B_P2")}
            entry["delta_fpr_vs_baseline"] = {
                key: entry[key]["fpr"] - b[key]["fpr"] for key in ("V_B", "V_B_P1", "V_B_P2")}

    dec_base = results["DEC04"]["baseline"]["V_B"]
    report = {
        "protocol": str(PROTOCOL_PATH),
        "protocol_sha256": sha256_file(PROTOCOL_PATH) if PROTOCOL_PATH.is_file() else None,
        "code_commit": commit,
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "dataset_manifest_sha256": sha256_file(dataset_root / "split_manifest.json"),
        "test_split_accessed": False,
        "models": {
            "DEC04": {"model_version": dec04.model_version, "preprocessing_version": dec04.preprocessing_version,
                      "feature_count": len(base), "threshold": T_R_DEC04, "bundle_restore": bundle_restore,
                      "manifest_sha256": sha256_file(bundle_dir / "manifest.json")},
            "no_ttl": {"feature_count": len(features_no_ttl), "removed": list(TTL_COLUMNS),
                       "seeds_trained": list(NO_TTL_SEEDS), "eval_seed": EVAL_SEED,
                       "threshold": no_ttl["t_R"], "per_seed": no_ttl["per_seed"],
                       "threshold_rule": f"min qua seed của ngưỡng lớn nhất giữ recall >= {T_R_TARGET_V_A} trên V_A",
                       "params": {k: (v if isinstance(v, (int, float, str, bool, type(None))) else str(v))
                                  for k, v in dec04.model.get_params().items()}},
        },
        "reproduction_checks": {
            "DEC04_baseline_V_B": {k: dec_base[k] for k in ("TP", "FN", "FP")},
            "DEC04_expected_from_pr156_pr138": PR156_DEC04_V_B,
            "DEC04_matches": all(dec_base[k] == v for k, v in PR156_DEC04_V_B.items()),
            "no_ttl_t_R": no_ttl["t_R"], "no_ttl_t_R_pr156": PR156_NO_TTL_T_R,
            "no_ttl_t_R_abs_diff": abs(no_ttl["t_R"] - PR156_NO_TTL_T_R),
            "no_ttl_recall_V_B_baseline": results["no_ttl"]["baseline"]["V_B"]["recall"],
            "no_ttl_t_R_confirmed_on_V_B": bool(results["no_ttl"]["baseline"]["V_B"]["recall"] >= T_R_CONFIRM_V_B),
            "no_ttl_max_abs_score_change_under_perturbation": invariance,
        },
        "counts": {
            "V_B_rows": int(vb.sum()), "V_B_attacks": int(labels.sum()), "V_B_benign": int((labels == 0).sum()),
            "V_B_by_period": {p: {"rows": int((periods == p).sum()), "attacks": int(labels[periods == p].sum())}
                              for p in ("P1", "P2", "unknown")},
            "train_rows": int(len(data["train_info"])),
        },
        "train_descriptives": descriptives,
        "perturbations": strip_frames(items),
        "results": results,
        "decision": decide(results),
        "environment": environment(),
    }
    (output_dir / "ttl-perturbation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
    log("done")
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


# ---------------------------------------------------------------- báo cáo

def _pct(value: Optional[float], digits: int = 2) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def _ci(interval: Optional[List[float]], digits: int = 2) -> str:
    return "-" if not interval else f"[{100 * interval[0]:.{digits}f}; {100 * interval[1]:.{digits}f}]"


def _pts(value: Optional[float], digits: int = 2) -> str:
    return "-" if value is None else f"{100 * value:+.{digits}f}"


def summary_markdown(report: Dict[str, Any]) -> str:
    res, dec = report["results"], report["decision"]
    m = report["models"]
    lines = [
        "# Nhiễu TTL lúc suy luận: DEC04 seed 42 so với no_ttl",
        "",
        f"Protocol `{report['protocol']}` (sha256 `{report['protocol_sha256']}`), commit `{report['code_commit']}`. "
        f"Chỉ V_B; không mở test. DEC04: {m['DEC04']['feature_count']} feature, t_R = {m['DEC04']['threshold']}. "
        f"no_ttl: {m['no_ttl']['feature_count']} feature, seed {m['no_ttl']['eval_seed']}, t_R = {m['no_ttl']['threshold']} "
        "(chọn trên V_A theo luật DEC04).",
        "",
        f"## Kết luận theo luật khai báo trước: **{dec['verdict']}**",
        "",
        dec["rule"] + ".",
        "",
        "| Shift k | drop DEC04 (điểm %) | drop no_ttl (điểm %) | Thỏa điều kiện |",
        "|---:|---:|---:|---|",
    ]
    for row in dec["per_shift"]:
        lines.append(f"| {row['shift']:+d} | {100 * row['drop_DEC04']:.2f} | {100 * row['drop_no_ttl']:.2f} | "
                     f"{'có' if row['condition_met'] else 'không'} |")
    lines += ["", "## Recall@t_R và FPR trên V_B theo nhiễu", "",
              "| Nhiễu | Model | Recall V_B (TP/attack) [Wilson 95%] | dRecall | FPR V_B (FP/benign) [Wilson 95%] | "
              "Recall P1 | Recall P2 | FPR P1 | FPR P2 | Alert | AP |",
              "|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|"]
    for item in report["perturbations"]:
        name = item["name"]
        for model in ("DEC04", "no_ttl"):
            e = res[model][name]
            v, p1, p2 = e["V_B"], e["V_B_P1"], e["V_B_P2"]
            ap = "-" if v["average_precision"] is None else f"{v['average_precision']:.4f}"
            lines.append(
                f"| {name} | {model} | {_pct(v['recall'])} ({v['TP']}/{v['attacks']}) {_ci(v['recall_wilson_95'])} | "
                f"{_pts(e['delta_vs_baseline']['V_B'])} | {_pct(v['fpr'], 3)} ({v['FP']}/{v['benign']}) "
                f"{_ci(v['fpr_wilson_95'], 3)} | {_pct(p1['recall'])} | {_pct(p2['recall'])} | {_pct(p1['fpr'], 3)} | "
                f"{_pct(p2['fpr'], 3)} | {v['alerts']} | {ap} |")
    lines += ["", "## Recall@t_R theo họ trên V_B (detected/support, Wilson 95%)", ""]
    focus = ["baseline", "benign_swap_fixed"] + [f"hop_shift_both_{k:+d}" for k in HOP_SHIFTS]
    focus = [f for f in focus if f in res["DEC04"]]
    cats = [r["attack_cat"] for r in res["DEC04"]["baseline"]["by_attack_cat"]]
    for model in ("DEC04", "no_ttl"):
        lines += [f"### {model}", "", "| Nhiễu | " + " | ".join(cats) + " |", "|---|" + "---|" * len(cats)]
        for name in focus:
            rows = {r["attack_cat"]: r for r in res[model][name]["by_attack_cat"]}
            cells = [f"{rows[c]['detected']}/{rows[c]['support']} {_pct(rows[c]['recall'], 1)} "
                     f"{_ci(rows[c]['recall_wilson_95'], 1)}" for c in cats]
            lines.append(f"| {name} | " + " | ".join(cells) + " |")
        lines.append("")
    rc = report["reproduction_checks"]
    d = report["train_descriptives"]
    lines += ["## Kiểm tái lập và mô tả", "",
              f"- DEC04 không nhiễu trên V_B: {rc['DEC04_baseline_V_B']} (kỳ vọng {rc['DEC04_expected_from_pr156_pr138']}, "
              f"khớp: {rc['DEC04_matches']}).",
              f"- t_R no_ttl: {rc['no_ttl_t_R']} (#156: {rc['no_ttl_t_R_pr156']}, chênh {rc['no_ttl_t_R_abs_diff']:.3g}); "
              f"recall V_B không nhiễu {_pct(rc['no_ttl_recall_V_B_baseline'])}, qua xác nhận 0,995: "
              f"{rc['no_ttl_t_R_confirmed_on_V_B']}.",
              f"- no_ttl dưới mọi nhiễu: chênh score lớn nhất "
              f"{max(rc['no_ttl_max_abs_score_change_under_perturbation'].values()):.3g} (kỳ vọng 0 theo cấu trúc).",
              f"- Bộ TTL phổ biến nhất của benign train: {d['train_mode_triple']}; top 5: {d['top5_ttl_triples_benign_train']}.",
              f"- Bảng ct_state_ttl theo (state, sttl, dttl) trên train: {d['ct_state_ttl_table']}.",
              f"- Khôi phục bundle: {m['DEC04']['bundle_restore']}.",
              "", "Đếm V_B: " + json.dumps(report["counts"], ensure_ascii=False), ""]
    return "\n".join(lines)


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "unknown"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--commit", default=None)
    parser.add_argument("--restore-crlf", action="store_true",
                        help="Khôi phục CRLF trên bản sao bundle, chỉ khi hash sau khôi phục khớp manifest")
    args = parser.parse_args(argv)
    report = run(args.dataset_root, args.bundle, args.output_dir, commit=args.commit or git_commit(),
                 restore_crlf=args.restore_crlf)
    print(json.dumps({"verdict": report["decision"]["verdict"],
                      "max_drop_DEC04": report["decision"]["max_drop_DEC04"],
                      "max_drop_no_ttl": report["decision"]["max_drop_no_ttl"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
