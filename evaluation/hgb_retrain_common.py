"""Hàm dùng chung cho K1 (evaluation/fuzzers_overlap.py) và K5 (evaluation/dec04_cluster_ci.py).

Nguồn sao chép (các PR chưa merge vào main lúc viết, khi merge có thể thay bằng import):
- period_of, validation_half, wilson, sha256_file: evaluation/temporal_shift.py (#126), bản chép trong
  evaluation/lofo_audit.py (#155).
- fit_preprocessor, to_matrix, fit_model, proba, load_inputs, _canonical, vector_keys: evaluation/lofo_audit.py (#155).
- Nhóm TTL: cấu hình no_ttl của data/protocols/ml-ablation-shortcut.v1.json (#156).
- Luật ngưỡng: ml/experiments/threshold_sweep_b2.py của B (max_recall_threshold, min_fpr_threshold). Bản có trọng
  số ở đây chỉ dùng cho bootstrap; với trọng số bằng nhau phải cho đúng kết quả hàm của B (có test).

Không sửa code trong ml/. Không đọc test split.
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

FORBIDDEN_FEATURES = {"srcip", "dstip", "stime", "ltime", "label", "attack_cat"}
TTL_COLUMNS = ("sttl", "dttl", "ct_state_ttl")
PERIOD_BOUNDARY = pd.Timestamp("2015-02-01", tz="UTC")
PERIODS = ("P1", "P2")
SEEDS = (42, 43, 44, 45, 46)
T_R_TARGET_V_A = 0.998
FPR_ALPHA = 0.0025
FROZEN_T_R = 0.617296224162088
FROZEN_T_H = 0.9496288076093665
Z95 = 1.959963984540054
FAMILIES = ("Generic", "Exploits", "Fuzzers", "DoS", "Reconnaissance", "Analysis", "Backdoor", "Shellcode", "Worms")
TTL_STRATA = ("sttl_62", "sttl_254", "dttl_252", "other")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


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
    p = successes / total
    denominator = 1 + Z95 * Z95 / total
    centre = (p + Z95 * Z95 / (2 * total)) / denominator
    half = Z95 * math.sqrt(p * (1 - p) / total + Z95 * Z95 / (4 * total * total)) / denominator
    return [max(0.0, centre - half), min(1.0, centre + half)]


def rate(successes: int, total: int) -> Dict[str, Any]:
    return {"n": int(total), "k": int(successes), "rate": (successes / total) if total else None,
            "wilson_95": wilson(int(successes), int(total))}


def feature_columns_ok(columns: Sequence[str]) -> List[str]:
    columns = list(columns)
    leaked = sorted(set(columns) & FORBIDDEN_FEATURES)
    if leaked:
        raise ValueError("Feature list contains label/identity fields: " + ", ".join(leaked))
    return columns


def ttl_stratum(X: pd.DataFrame) -> np.ndarray:
    """Tầng TTL loại trừ nhau: sttl=62, sttl=254, dttl=252 (sttl khác 62/254), còn lại (kể cả ô trống)."""
    sttl = pd.to_numeric(X["sttl"], errors="coerce").to_numpy(dtype=float)
    dttl = pd.to_numeric(X["dttl"], errors="coerce").to_numpy(dtype=float)
    out = np.full(len(X), "other", dtype=object)
    out[dttl == 252] = "dttl_252"
    out[sttl == 254] = "sttl_254"
    out[sttl == 62] = "sttl_62"
    return out.astype(str)


# ---------------------------------------------------------------------------------------------------------------
# Luật ngưỡng (trọng số nguyên = số lần dòng xuất hiện trong mẫu bootstrap)


def max_recall_threshold_w(scores: np.ndarray, labels: np.ndarray, target: float = T_R_TARGET_V_A,
                           weights: Optional[np.ndarray] = None) -> float:
    """Ngưỡng lớn nhất (bao gồm, score >= t) giữ recall >= target; với weights None trùng hàm của B.

    Với trọng số nguyên w, kết quả bằng hàm của B chạy trên tập đã nhân bản mỗi dòng w lần.
    """
    scores = np.asarray(scores, dtype=float)
    pos = np.asarray(labels, dtype=int) == 1
    s = scores[pos]
    w = np.ones(len(s)) if weights is None else np.asarray(weights, dtype=float)[pos]
    keep = w > 0
    s, w = s[keep], w[keep]
    if not len(s):
        raise ValueError("No positive labels in subset")
    total = float(np.round(w.sum()))
    required = int(math.ceil(target * total))  # đúng như B, không thêm epsilon
    order = np.argsort(-s, kind="mergesort")
    cum = np.cumsum(w[order])
    j = int(np.searchsorted(cum, required - 1e-9, side="left"))
    return float(s[order][min(j, len(s) - 1)])


def min_fpr_threshold_w(scores: np.ndarray, labels: np.ndarray, alpha: float = FPR_ALPHA,
                        weights: Optional[np.ndarray] = None) -> float:
    """Ngưỡng nhỏ nhất giữ FP <= floor(alpha x số benign) (nextafter điểm benign thứ cap+1); như hàm của B."""
    scores = np.asarray(scores, dtype=float)
    neg = np.asarray(labels, dtype=int) == 0
    s = scores[neg]
    w = np.ones(len(s)) if weights is None else np.asarray(weights, dtype=float)[neg]
    keep = w > 0
    s, w = s[keep], w[keep]
    if not len(s):
        raise ValueError("No benign labels in subset")
    total = float(np.round(w.sum()))
    cap = int(math.floor(alpha * total))  # đúng như B
    if cap >= total:
        return 0.5
    order = np.argsort(-s, kind="mergesort")
    cum = np.cumsum(w[order])
    j = int(np.searchsorted(cum, cap + 1 - 1e-9, side="left"))
    return float(np.nextafter(s[order][j], math.inf))


# ---------------------------------------------------------------------------------------------------------------
# Khóa vector (như lofo_audit.py của #155)


def _canonical(frame: pd.DataFrame) -> pd.DataFrame:
    out = {}
    for column in frame.columns:
        series = frame[column]
        if pd.api.types.is_numeric_dtype(series.dtype) and not pd.api.types.is_bool_dtype(series.dtype):
            out[column] = series.astype("float64")
        else:
            out[column] = series.astype("string").fillna("<NA>").astype(str)
    return pd.DataFrame(out, index=frame.index)


def vector_keys(frames: Sequence[pd.DataFrame], columns: Sequence[str]) -> List[np.ndarray]:
    """Băm các cột đã chọn của nhiều frame ghép chung (kiểu dữ liệu thống nhất); NaN bằng NaN."""
    columns = list(columns)
    joined = pd.concat([f.loc[:, columns] for f in frames], axis=0, ignore_index=True)
    hashed = pd.util.hash_pandas_object(_canonical(joined), index=False).to_numpy(dtype=np.uint64)
    out, start = [], 0
    for frame in frames:
        out.append(hashed[start:start + len(frame)])
        start += len(frame)
    return out


# ---------------------------------------------------------------------------------------------------------------
# Model (như lofo_audit.py của #155; siêu tham số clone từ bundle mẫu của B)


def fit_preprocessor(X: pd.DataFrame, features: List[str], forbidden: Sequence[str]):
    from ml.preprocess import Preprocessor

    forbidden = list(forbidden)
    if not FORBIDDEN_FEATURES.issubset(forbidden):
        raise ValueError("Preprocessor phải loại srcip, dstip, stime, ltime, label, attack_cat")
    feature_columns_ok(features)
    preprocessor = Preprocessor(forbidden_columns=forbidden)
    preprocessor.fit(X.loc[:, features])
    if set(preprocessor.feature_columns) != set(features):
        raise ValueError("Preprocessor không giữ đúng feature list")
    return preprocessor


def to_matrix(preprocessor, X: pd.DataFrame, features: List[str]) -> pd.DataFrame:
    from ml.features import transform_for_model

    return transform_for_model(preprocessor, X.loc[:, features], features)


def fit_model(template_model, matrix: pd.DataFrame, labels: np.ndarray, seed: int):
    from sklearn.base import clone

    model = clone(template_model)
    model.set_params(random_state=int(seed))
    model.fit(matrix, np.asarray(labels, dtype=int))
    return model


def proba(model, matrix: pd.DataFrame) -> np.ndarray:
    classes = list(model.classes_)
    return np.asarray(model.predict_proba(matrix)[:, classes.index(1)], dtype=float)


def train_and_score(template_model, forbidden: Sequence[str], train_X: pd.DataFrame, train_labels: np.ndarray,
                    val_X: pd.DataFrame, features: List[str], seeds: Sequence[int], log=print) -> Dict[str, Any]:
    """Một preprocessor fit trên train đã cho, rồi một HGB cho mỗi seed; trả score validation theo seed."""
    import time

    prep = fit_preprocessor(train_X, features, forbidden)
    train_matrix = to_matrix(prep, train_X, features)
    val_matrix = to_matrix(prep, val_X, features)
    scores, info = {}, {}
    for seed in seeds:
        t0 = time.time()
        model = fit_model(template_model, train_matrix, train_labels, seed)
        scores[int(seed)] = proba(model, val_matrix)
        info[str(seed)] = {"n_iter": int(getattr(model, "n_iter_", -1)), "fit_seconds": round(time.time() - t0, 1)}
        log(f"  seed {seed}: n_iter={info[str(seed)]['n_iter']} {info[str(seed)]['fit_seconds']}s")
    return {"scores": scores, "models": info, "train_rows": int(len(train_X)),
            "train_attacks": int(np.sum(np.asarray(train_labels) == 1)), "preprocessor": prep}


# ---------------------------------------------------------------------------------------------------------------
# Dữ liệu


def load_inputs(dataset_root: Path, with_hosts: bool = False) -> Dict[str, Any]:
    """Đọc train/validation (features, ids, ground truth, metadata); kiểm hash theo split_manifest. Không mở test.

    srcip/dstip/stime chỉ dùng trong evaluator (tầng, cụm bootstrap), không vào feature của model.
    """
    from data.load_dataset import load_split

    manifest = json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))
    out: Dict[str, Any] = {}
    for split in ("train", "validation"):
        X, y, ids = load_split(dataset_root, split, with_labels=True)
        for name in (f"{split}_metadata.csv", f"{split}_ground_truth.csv"):
            if sha256_file(dataset_root / name) != manifest["artifacts"][name]["sha256"]:
                raise ValueError(f"Checksum mismatch: {name}")
        cols = ["record_id", "stime"] + (["srcip", "dstip"] if with_hosts and split == "validation" else [])
        meta = pd.read_csv(dataset_root / f"{split}_metadata.csv", usecols=cols, dtype="string",
                           keep_default_na=False)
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
            "ttl_stratum": ttl_stratum(X),
        })
        if split == "validation":
            info["half"] = validation_half(info["record_id"])
            info["stime"] = pd.to_numeric(meta["stime"].str.strip(), errors="coerce").to_numpy(dtype=float)
            if with_hosts:
                info["srcip"] = meta["srcip"].str.strip().to_numpy()
                info["dstip"] = meta["dstip"].str.strip().to_numpy()
        out[f"{split}_X"] = X
        out[f"{split}_info"] = info
    out["manifest_sha256"] = sha256_file(dataset_root / "split_manifest.json")
    return out


def load_template(template_bundle: Path):
    from ml.adapter import PredictionAdapter

    template = PredictionAdapter(template_bundle, threshold_override=FROZEN_T_R)
    base = feature_columns_ok(template.event_feature_columns)
    if list(template.model_feature_columns) != base:
        raise ValueError("Bundle mẫu phải có model features trùng event features (43F)")
    return template, base, list(template.preprocessor.forbidden_columns)


def template_info(template) -> Dict[str, Any]:
    return {"model_version": template.model_version, "preprocessing_version": template.preprocessing_version,
            "preprocessor_forbidden_columns": list(template.preprocessor.forbidden_columns),
            "params": {k: (v if isinstance(v, (int, float, str, bool, type(None))) else str(v))
                       for k, v in template.model.get_params().items()}}


def pct(value: Optional[float], digits: int = 2) -> str:
    return "n/a" if value is None else f"{100 * value:.{digits}f}%"


def ci_text(ci: Optional[Sequence[float]], digits: int = 2) -> str:
    return "n/a" if not ci else f"[{100 * ci[0]:.{digits}f}; {100 * ci[1]:.{digits}f}]"
