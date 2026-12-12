"""Chấm score cho kênh lấy mẫu kiểm tra v3 (protocol data/protocols/audit-sampling.v3.json). Chạy trên máy thuê.

Ba score cho mỗi flow của validation và của testbed ns-3:

- ``s_v0``: bundle DEC04 (V0), suy luận qua ``ml.adapter.PredictionAdapter`` (kiểm hash bundle).
- ``s_v3``: bundle V3 seed 42, cùng adapter (Event 43 feature, model 40 feature).
- ``nov``: novelty IsolationForest fit lại trên Normal của train đúng cấu hình #155 (lofo-novelty.v1):
  preprocessor ``ml.preprocess.Preprocessor`` fit chỉ trên Normal train với 43 feature của bundle V0,
  cột categorical đổi sang mã nguyên, ``IsolationForest(n_estimators=100, max_samples='auto',
  contamination='auto', max_features=1.0, bootstrap=False, random_state=42)``; score = -score_samples.

Kiểm tái lập (lệch thì dừng): ``nov`` trên validation khớp ``full__novelty_if`` của artifact #155
(scores-validation.npz) và ``s_v0`` trên validation khớp score DEC04 đã commit; ``s_v0`` trên ns-3 khớp
``fixed/scores.jsonl`` của testbed. Chỉ đọc train và validation; xóa test_* trước khi chạy (do script máy thuê).
Đầu ra không có nhãn: nhãn validation lấy từ file đã commit, nhãn ns-3 từ ground_truth.jsonl, chỉ trong mô phỏng.

    python -m evaluation.audit_v3_scoring --dataset-root DS --v0-bundle B0 --v3-bundle B3 \
        --ns3-replay replay.jsonl --ns3-v0-scores scores.jsonl --lofo-npz scores-validation.npz --output-dir OUT
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import platform
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
V0_VALIDATION_SCORES = "ml/reports/v0.4.0-B-error-analysis-fixed/validation/scores/baseline/seed-42.csv"
FORBIDDEN_FEATURES = {"srcip", "dstip", "stime", "ltime", "label", "attack_cat"}
IF_PARAMS = {"n_estimators": 100, "max_samples": "auto", "contamination": "auto", "max_features": 1.0,
             "bootstrap": False, "random_state": 42}
MAX_ABS_DIFF = 1e-9


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def numeric_codes(matrix: pd.DataFrame) -> np.ndarray:
    """Cột categorical đổi sang mã nguyên theo vocabulary đã fit; cột số giữ nguyên (như #155)."""
    out = np.empty((len(matrix), matrix.shape[1]), dtype=np.float64)
    for j, column in enumerate(matrix.columns):
        series = matrix[column]
        if isinstance(series.dtype, pd.CategoricalDtype):
            out[:, j] = series.cat.codes.to_numpy(dtype=np.float64)
        else:
            out[:, j] = pd.to_numeric(series, errors="raise").to_numpy(dtype=np.float64)
    if not np.isfinite(out).all():
        raise ValueError("Ma trận novelty còn giá trị không hữu hạn")
    return out


class NoveltyModel:
    """Preprocessor + IsolationForest fit trên Normal của train (cấu hình #155, biến thể full)."""

    def __init__(self, features: Sequence[str], forbidden: Sequence[str], n_jobs: int = -1):
        leaked = sorted(set(features) & FORBIDDEN_FEATURES)
        if leaked:
            raise ValueError("Feature list chứa trường nhãn/định danh: " + ", ".join(leaked))
        if not FORBIDDEN_FEATURES.issubset(set(forbidden)):
            raise ValueError("Preprocessor phải loại srcip, dstip, stime, ltime, label, attack_cat")
        self.features = list(features)
        self.forbidden = list(forbidden)
        self.n_jobs = n_jobs
        self.prep = None
        self.forest = None

    def fit(self, X_normal: pd.DataFrame) -> "NoveltyModel":
        from sklearn.ensemble import IsolationForest
        from ml.preprocess import Preprocessor

        self.prep = Preprocessor(forbidden_columns=self.forbidden)
        self.prep.fit(X_normal.loc[:, self.features])
        if set(self.prep.feature_columns) != set(self.features):
            raise ValueError("Preprocessor không giữ đúng feature list")
        self.forest = IsolationForest(**IF_PARAMS, n_jobs=self.n_jobs)
        self.forest.fit(numeric_codes(self._matrix(X_normal)))
        return self

    def _matrix(self, X: pd.DataFrame) -> pd.DataFrame:
        from ml.features import transform_for_model

        return transform_for_model(self.prep, X.loc[:, self.features], self.features)

    def score(self, X: pd.DataFrame) -> np.ndarray:
        return -self.forest.score_samples(numeric_codes(self._matrix(X)))


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def ns3_frame(events: Sequence[Dict[str, Any]], columns: Sequence[str]) -> pd.DataFrame:
    return pd.DataFrame([{c: e["features"].get(c) for c in columns} for e in events])


def compare(name: str, got: np.ndarray, expected: np.ndarray) -> Dict[str, Any]:
    got, expected = np.asarray(got, dtype=float), np.asarray(expected, dtype=float)
    if got.shape != expected.shape:
        raise ValueError(f"{name}: kích thước lệch {got.shape} != {expected.shape}")
    diff = float(np.max(np.abs(got - expected))) if got.size else 0.0
    out = {"rows": int(got.size), "max_abs_diff": diff, "ok": diff <= MAX_ABS_DIFF}
    if not out["ok"]:
        raise ValueError(f"{name}: không tái lập được (chênh lớn nhất {diff})")
    return out


def run(args: argparse.Namespace) -> Dict[str, Any]:
    from data.load_dataset import load_split
    from ml.adapter import PredictionAdapter

    started = time.time()
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    t_r = 0.617296224162088
    v0 = PredictionAdapter(Path(args.v0_bundle), threshold_override=t_r)
    v3 = PredictionAdapter(Path(args.v3_bundle))
    features = list(v0.event_feature_columns)
    if list(v3.event_feature_columns) != features:
        raise ValueError("Bundle V3 phải nhận cùng 43 feature Event như V0")
    forbidden = list(v0.preprocessor.forbidden_columns)
    log = lambda m: print(f"[{time.time() - started:7.1f}s] {m}", flush=True)  # noqa: E731

    X_tr, y_tr, _ = load_split(Path(args.dataset_root), "train", with_labels=True)
    normal = np.asarray(y_tr, dtype=int) == 0
    log(f"train {len(X_tr)} dòng, Normal {int(normal.sum())}")
    nov_model = NoveltyModel(features, forbidden).fit(X_tr.loc[normal])
    del X_tr, y_tr
    log("IsolationForest fit xong")

    X_va, _, ids_va = load_split(Path(args.dataset_root), "validation", with_labels=False)
    rid = ids_va["record_id"].astype(str).to_numpy()
    val = pd.DataFrame({"record_id": rid,
                        "s_v0": v0.predict_proba_df(X_va).to_numpy(dtype=float),
                        "s_v3": v3.predict_proba_df(X_va).to_numpy(dtype=float),
                        "nov": nov_model.score(X_va)})
    log("validation chấm xong")
    checks: Dict[str, Any] = {}
    lofo = np.load(args.lofo_npz, allow_pickle=False)
    if not np.array_equal(lofo["record_id"].astype(str), rid):
        raise ValueError("Thứ tự record_id của artifact #155 lệch validation")
    checks["nov_validation_vs_lofo_npz"] = compare("nov validation", val["nov"].to_numpy(),
                                                   lofo["full__novelty_if"])
    ref = pd.read_csv(REPO_ROOT / V0_VALIDATION_SCORES, dtype={"record_id": str})
    if not np.array_equal(ref["record_id"].to_numpy(dtype=str), rid):
        raise ValueError("Thứ tự record_id của score DEC04 đã commit lệch validation")
    checks["s_v0_validation_vs_committed"] = compare("s_v0 validation", val["s_v0"].to_numpy(),
                                                     ref["score"].to_numpy(dtype=float))

    events = load_jsonl(Path(args.ns3_replay))
    frame = ns3_frame(events, features)
    ns3 = pd.DataFrame({"event_id": [str(e["event_id"]) for e in events],
                        "s_v0": v0.predict_proba_df(frame).to_numpy(dtype=float),
                        "s_v3": v3.predict_proba_df(frame).to_numpy(dtype=float),
                        "nov": nov_model.score(frame)})
    v0_ref = {str(r["event_id"]): float(r["score"]) for r in load_jsonl(Path(args.ns3_v0_scores))}
    if set(v0_ref) != set(ns3.event_id):
        raise ValueError("event_id của score ns-3 DEC04 lệch replay")
    checks["s_v0_ns3_vs_testbed_scores"] = compare("s_v0 ns-3", ns3["s_v0"].to_numpy(),
                                                   np.array([v0_ref[e] for e in ns3.event_id]))
    log("ns-3 chấm xong")

    val_path, ns3_path = out_dir / "validation-scores.csv.gz", out_dir / "ns3-scores.csv"
    with gzip.open(val_path, "wt", encoding="utf-8", newline="") as stream:
        val.to_csv(stream, index=False, float_format="%.17g")
    ns3.to_csv(ns3_path, index=False, float_format="%.17g")
    import sklearn

    report = {
        "protocol": "data/protocols/audit-sampling.v3.json",
        "commit": args.commit,
        "test_split_accessed": False,
        "features": features, "forbidden": forbidden, "if_params": IF_PARAMS,
        "if_max_samples": int(nov_model.forest.max_samples_), "normal_train_rows": int(normal.sum()),
        "bundles": {name: {"model_version": a.model_version, "manifest_sha256": sha256_file(Path(p) / "manifest.json"),
                           "model_sha256": sha256_file(Path(p) / "model.joblib"),
                           "model_feature_count": len(a.model_feature_columns)}
                    for name, a, p in (("V0", v0, args.v0_bundle), ("V3", v3, args.v3_bundle))},
        "inputs": {"ns3_replay_sha256": sha256_file(Path(args.ns3_replay)),
                   "ns3_v0_scores_sha256": sha256_file(Path(args.ns3_v0_scores)),
                   "lofo_npz_sha256": sha256_file(Path(args.lofo_npz))},
        "checks": checks,
        "outputs": {"validation_scores_sha256": sha256_file(val_path), "validation_rows": int(len(val)),
                    "ns3_scores_sha256": sha256_file(ns3_path), "ns3_rows": int(len(ns3))},
        "environment": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
                        "scikit_learn": sklearn.__version__, "seconds": round(time.time() - started, 1)},
    }
    (out_dir / "scoring-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n",
                                                 encoding="utf-8")
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("--dataset-root", "--v0-bundle", "--v3-bundle", "--ns3-replay", "--ns3-v0-scores", "--lofo-npz",
                 "--output-dir"):
        parser.add_argument(name, required=True)
    parser.add_argument("--commit", default="unknown")
    report = run(parser.parse_args(argv))
    print(json.dumps({"checks": report["checks"], "outputs": report["outputs"]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
