"""Hiệu chỉnh ngưỡng drift monitor theo cửa sổ null (protocol data/protocols/online-monitor.v3.json).

Không đọc nhãn. Trạng thái not_flagged lấy từ model production chấm lại. Ba kênh tách riêng:
- drift: PSI trên 40 feature không thuộc ba cột FTP/HTTP;
- capture_trace: lệch tỷ lệ thiếu của ba cột FTP/HTTP (dấu vết đợt ghi), alarm riêng;
- data_quality: tỷ lệ thiếu tăng ở cột khác (giữ 0,20 như v2).

Phần đánh giá cửa sổ (``window_stats``, ``evaluate``) được ``evaluation/monitor_live.py`` dùng chung để
áp ngưỡng đã hiệu chỉnh vào run live trong CI.

Chạy trên máy thuê (không chạy trên máy cá nhân):
    python -m evaluation.monitor_calibration --dataset-root DS_V2 --output-dir OUT
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from evaluation import online_monitor as om

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "data/protocols/online-monitor.v3.json"
THRESHOLDS = ROOT / "evaluation/reports/v1.0.0-A-monitor-psi-recal/thresholds.v3.json"
FTP_HTTP = om.MISSINGNESS
REFERENCE_SIZE, WINDOW, WINDOWS_PER_RUN = 500, 250, 4
MIN_NOT_FLAGGED = 100
DQ_STEP = 0.20
ALPHA_DRIFT, ALPHA_MISSING = 0.03, 0.01
ACCEPT_FA, ACCEPT_DETECT, MIN_NULL_WINDOWS = 0.05, 0.80, 20
SCALE_QUANTILE, SCALE_FLOOR = 0.90, 0.05
GLOBAL_GRID = [round(0.25 + 0.05 * k, 2) for k in range(int(round((5.00 - 0.25) / 0.05)) + 1)]
STANDARDIZED_GRID = [round(1.0 + 0.1 * k, 1) for k in range(int(round((20.0 - 1.0) / 0.1)) + 1)]
MISSING_GRID = [round(0.05 * k, 2) for k in range(1, 11)]
VARIANTS = ("all/global", "all/standardized", "not_flagged/global", "not_flagged/standardized")
TIE = 0.01
PERIOD_BOUNDARY = 1422748800  # 2015-02-01T00:00:00Z
TRAIN_MAX_RUNS = 100
BOOTSTRAP, SEED = 2000, 42
NOISE_COLUMNS = ("dur", "sbytes", "dbytes", "sload", "dload", "sjit", "djit", "sintpkt", "dintpkt", "tcprtt",
                 "synack", "ackdat", "smeansz", "dmeansz")
BYTE_COLUMNS = ("sbytes", "dbytes")
PRIMARY = {"S1_mix_other_period_50": ("mix", 0.50), "S2_bytes_x2": ("bytes", 2.0),
           "S3_ftp_http_encoding_50": ("encoding", 0.50), "S4_scale_noise_0.5": ("noise", 0.5)}
DOSES = {"S1_mix_other_period_10": ("mix", 0.10), "S1_mix_other_period_25": ("mix", 0.25),
         "S2_bytes_x1.25": ("bytes", 1.25), "S2_bytes_x1.5": ("bytes", 1.5), "S2_bytes_x3": ("bytes", 3.0),
         "S3_ftp_http_encoding_10": ("encoding", 0.10), "S3_ftp_http_encoding_25": ("encoding", 0.25),
         "S4_scale_noise_0.25": ("noise", 0.25), "S4_scale_noise_1.0": ("noise", 1.0)}


# --- Thống kê --------------------------------------------------------------------------------
def wilson(k: int, n: int, z: float = 1.959964) -> Dict[str, Any]:
    if n == 0:
        return {"k": k, "n": n, "rate": None, "low": None, "high": None}
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return {"k": k, "n": n, "rate": round(p, 6), "low": round(max(0.0, centre - half), 6),
            "high": round(min(1.0, centre + half), 6)}


def cluster_bootstrap(flags: Sequence[bool], clusters: Sequence[Any], reps: int = BOOTSTRAP,
                      seed: int = SEED) -> Dict[str, Any]:
    """Khoảng 95% của tỷ lệ cửa sổ alarm khi lấy mẫu lại theo run (cửa sổ cùng run dùng chung reference)."""
    if not flags:
        return {"low": None, "high": None, "clusters": 0}
    by: Dict[Any, List[int]] = {}
    for f, c in zip(flags, clusters):
        by.setdefault(c, []).append(int(bool(f)))
    sums = np.array([sum(v) for v in by.values()], dtype=float)
    sizes = np.array([len(v) for v in by.values()], dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(sums), size=(reps, len(sums)))
    rates = sums[idx].sum(axis=1) / sizes[idx].sum(axis=1)
    return {"low": round(float(np.quantile(rates, 0.025)), 6), "high": round(float(np.quantile(rates, 0.975)), 6),
            "clusters": len(sums)}


def smallest_passing(grid: Sequence[float], values: Sequence[float], alpha: float) -> Optional[float]:
    """Giá trị nhỏ nhất trên lưới sao cho tỷ lệ values >= g không vượt alpha."""
    arr = np.asarray(values, dtype=float)
    if arr.size == 0:
        return None
    for g in grid:
        if float(np.mean(arr >= g)) <= alpha:
            return float(g)
    return None


# --- Cửa sổ ----------------------------------------------------------------------------------
def drift_columns(columns: Iterable[str]) -> List[str]:
    return [c for c in columns if c not in FTP_HTTP]


def reference_state(frame: pd.DataFrame) -> Dict[str, Any]:
    return {"ref": om.FrozenReference.build(frame),
            "missing": {c: float(frame[c].isna().mean()) for c in frame.columns}}


def window_stats(reference: Dict[str, Any], frame: pd.DataFrame,
                 not_flagged: Optional[Sequence[bool]] = None) -> Dict[str, Any]:
    """PSI (mọi event và chỉ not_flagged), lệch tỷ lệ thiếu ba cột FTP/HTTP, chất lượng dữ liệu."""
    ref = reference["ref"]
    cols = drift_columns(ref.columns)
    psi_all = ref.psi(frame)
    out: Dict[str, Any] = {"events": int(len(frame)),
                           "psi_all": {c: psi_all["psi"][c] for c in cols},
                           "psi_ftp_http_observed": {c: psi_all["psi"][c] for c in FTP_HTTP if c in psi_all["psi"]},
                           "ftp_http_skipped_low_observed": psi_all["skipped_low_observed"]}
    if not_flagged is not None:
        mask = np.asarray(not_flagged, dtype=bool)
        out["not_flagged_events"] = int(mask.sum())
        if mask.sum() >= MIN_NOT_FLAGGED:
            sub = ref.psi(frame.loc[mask])
            out["psi_not_flagged"] = {c: sub["psi"][c] for c in cols}
        else:
            out["psi_not_flagged"] = None
    rates = {c: float(frame[c].isna().mean()) for c in FTP_HTTP if c in frame}
    out["missing_rate"] = rates
    out["missing_delta"] = {c: abs(rates[c] - reference["missing"].get(c, 0.0)) for c in rates}
    out["dq_columns"] = [c for c in cols if float(frame[c].isna().mean()) - reference["missing"].get(c, 0.0) >= DQ_STEP]
    return out


def drift_statistic(stats: Dict[str, Any], variant: str, scales: Optional[Dict[str, float]] = None
                    ) -> Tuple[Optional[float], Dict[str, float]]:
    scope, kind = variant.split("/")
    psi = stats["psi_all"] if scope == "all" else stats.get("psi_not_flagged")
    if psi is None:
        return None, {}
    if kind == "global":
        values = dict(psi)
    else:
        values = {c: v / max(SCALE_FLOOR, (scales or {}).get(c, SCALE_FLOOR)) for c, v in psi.items()}
    return (max(values.values()) if values else 0.0), values


def evaluate(stats: Dict[str, Any], thresholds: Dict[str, Any]) -> Dict[str, Any]:
    """Áp ngưỡng đã hiệu chỉnh lên một cửa sổ."""
    variant = thresholds["variant"]
    stat, values = drift_statistic(stats, variant, thresholds.get("scales"))
    t = thresholds["drift_threshold"]
    drift_features = sorted([c for c, v in values.items() if v >= t], key=lambda c: -values[c])
    drift = stat is not None and stat >= t
    miss_d = max(stats["missing_delta"].values()) if stats["missing_delta"] else 0.0
    miss_cols = [c for c, v in stats["missing_delta"].items() if v >= thresholds["missing_threshold"]]
    capture = bool(miss_cols)
    dq = bool(stats["dq_columns"])
    return {"drift_statistic": None if stat is None else round(stat, 6), "drift_alarm": bool(drift),
            "drift_insufficient": stat is None, "drift_features": drift_features[:10],
            "capture_trace_statistic": round(miss_d, 6), "capture_trace_alarm": capture,
            "capture_trace_columns": miss_cols, "data_quality_alarm": dq,
            "any_alarm": bool(drift or capture or dq)}


def load_thresholds(path: Path = THRESHOLDS) -> Optional[Dict[str, Any]]:
    path = Path(path)
    if not path.is_file():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc.get("selected")


# --- Dữ liệu ---------------------------------------------------------------------------------
def _sha256(path: Path) -> str:
    return om.sha256(path)


def load_split(dataset_root: Path, split: str, columns: List[str]) -> pd.DataFrame:
    manifest = json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))
    for suffix in ("features", "ids", "metadata"):
        name = f"{split}_{suffix}.csv"
        if _sha256(dataset_root / name) != manifest["artifacts"][name]["sha256"]:
            raise ValueError(f"Checksum mismatch: {name}")
    features = pd.read_csv(dataset_root / f"{split}_features.csv", low_memory=False)
    if list(features.columns) != columns:
        raise ValueError("Unexpected feature columns")
    ids = pd.read_csv(dataset_root / f"{split}_ids.csv", usecols=["record_id"], dtype=str)
    meta = pd.read_csv(dataset_root / f"{split}_metadata.csv", usecols=["record_id", "stime"], dtype={"record_id": str})
    if not (len(ids) == len(meta) == len(features)) or not (ids["record_id"].to_numpy() == meta["record_id"].to_numpy()).all():
        raise ValueError(f"{split}: ids/metadata/features lệch")
    frame = features.copy()
    for col in columns:
        if col not in om.CATEGORICAL:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["_record_id"] = ids["record_id"].to_numpy()
    frame["_stime"] = pd.to_numeric(meta["stime"], errors="coerce").to_numpy()
    return frame


def parity(record_ids: Iterable[str]) -> np.ndarray:
    return np.array([int(hashlib.sha256(r.encode("utf-8")).hexdigest(), 16) % 2 for r in record_ids])


def period_blocks(frame: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    out = {}
    for name, mask in (("P1", frame["_stime"] < PERIOD_BOUNDARY), ("P2", frame["_stime"] >= PERIOD_BOUNDARY)):
        out[name] = frame.loc[mask].sort_values(["_stime", "_record_id"], kind="stable").reset_index(drop=True)
    return out


def build_runs(not_flagged: np.ndarray, reference_size: int = REFERENCE_SIZE, window: int = WINDOW,
               windows_per_run: int = WINDOWS_PER_RUN) -> Tuple[List[Dict[str, Any]], int]:
    """Run tuần tự không chồng lấn: reference = ``reference_size`` vị trí not_flagged đầu tiên, rồi cửa sổ liên tiếp."""
    runs, start, n = [], 0, len(not_flagged)
    dropped_tail = 0
    while start < n:
        ref_pos, pos = [], start
        while pos < n and len(ref_pos) < reference_size:
            if not_flagged[pos]:
                ref_pos.append(pos)
            pos += 1
        end = pos + window * windows_per_run
        if len(ref_pos) < reference_size or end > n:
            dropped_tail = n - start
            break
        runs.append({"start": start, "reference": np.asarray(ref_pos),
                     "warmup_flagged": pos - start - reference_size,
                     "windows": [np.arange(pos + k * window, pos + (k + 1) * window) for k in range(windows_per_run)]})
        start = end
    return runs, dropped_tail


# --- Dịch tổng hợp ---------------------------------------------------------------------------
def transform(frame: pd.DataFrame, kind: str, level: float, rng: np.random.Generator,
              other: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    out = frame.reset_index(drop=True).copy()
    n = len(out)
    if kind == "mix":
        m = rng.random(n) < level
        if other is None or len(other) < n:
            raise ValueError("Cần block đợt còn lại đủ dài")
        donor = other.reset_index(drop=True).iloc[:n]
        for c in out.columns:
            col = out[c].astype(object) if c in om.CATEGORICAL else out[c].copy()
            col[m] = donor[c].to_numpy()[m]
            out[c] = col
    elif kind == "bytes":
        for c in BYTE_COLUMNS:
            out[c] = out[c] * level
    elif kind == "encoding":
        m = rng.random(n) < level
        for c in FTP_HTTP:
            col = out[c].copy()
            obs = col.notna().to_numpy()
            col[m & obs] = np.nan
            col[m & ~obs] = 0.0
            out[c] = col
    elif kind == "noise":
        for c in NOISE_COLUMNS:
            out[c] = out[c] * np.exp(rng.normal(0.0, level, size=n))
    else:
        raise ValueError(kind)
    return out


def _seed(*parts: Any) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


# --- Model production cho trạng thái not_flagged ------------------------------------------------
class StateScorer:
    """not_flagged = chấm thành công và điểm < ngưỡng (chế độ binary-review). Lỗi chấm không phải not_flagged."""

    def __init__(self, registry_path: Optional[Path] = None):
        from evaluation import online_pipeline as op
        from ml.adapter import PredictionAdapter

        models = op.resolve_models(registry_path if registry_path is not None else op.REGISTRY)
        setup = op.production_setup(models)
        self.adapter = PredictionAdapter(bundle_dir=setup["load_dir"], threshold_override=setup.get("threshold"))
        self.info = {"source": models["source"], "registry": models.get("registry"),
                     "bundle": setup.get("bundle_dir") or "ml/bundle", "model_version": self.adapter.model_version,
                     "threshold": self.adapter.threshold, "threshold_source": self.adapter.threshold_source}
        self.errors = 0

    def not_flagged(self, frame: pd.DataFrame, columns: List[str]) -> np.ndarray:
        data = frame[columns].rename(columns=getattr(self.adapter, "aliases", {}) or {})
        try:
            scores = self.adapter.predict_proba_df(data).to_numpy()
        except Exception:  # noqa: BLE001 - lỗi chấm: không coi là not_flagged
            self.errors += len(frame)
            return np.zeros(len(frame), dtype=bool)
        return scores < float(self.adapter.threshold)


# --- Chạy hiệu chỉnh ---------------------------------------------------------------------------


def run_family(blocks: Dict[str, pd.DataFrame], flags: Dict[str, np.ndarray], columns: List[str], split: str,
               family: str, scorer: Optional[StateScorer], synthetic: bool, max_runs: Optional[int] = None
               ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Cửa sổ null (và nếu ``synthetic`` thì dịch tổng hợp, dịch đợt thật) cho một tập."""
    records: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    runs_by_period = {}
    for period in ("P1", "P2"):
        runs, dropped = build_runs(flags[period])
        total = len(runs)
        if max_runs is not None and len(runs) > max_runs:
            pick = np.unique(np.linspace(0, len(runs) - 1, max_runs).round().astype(int))
            runs = [runs[i] for i in pick]
        runs_by_period[period] = runs
        meta[period] = {"rows": int(len(blocks[period])), "runs_available": total, "runs_used": len(runs),
                        "tail_rows_dropped": int(dropped),
                        "warmup_flagged_total": int(sum(r["warmup_flagged"] for r in runs))}
    transforms = {**PRIMARY, **DOSES} if synthetic else {}
    for period in ("P1", "P2"):
        other_period = "P2" if period == "P1" else "P1"
        block, other = blocks[period], blocks[other_period]
        for r_index, run in enumerate(runs_by_period[period]):
            ref_frame = block.iloc[run["reference"]][columns]
            reference = reference_state(ref_frame)
            base = {"split": split, "family": family, "period": period, "run": f"{split}:{family}:{period}:{r_index}"}
            for w_index, idx in enumerate(run["windows"]):
                frame = block.iloc[idx][columns].reset_index(drop=True)
                nf = flags[period][idx]
                st = window_stats(reference, frame, nf)
                records.append({**base, "case": "null", "window": w_index, "flagged_share": round(1 - float(nf.mean()), 4),
                                "stats": st})
            if not synthetic:
                continue
            rng_block = np.random.default_rng(_seed(split, period, r_index, "donor"))
            span = WINDOW * WINDOWS_PER_RUN
            donor_start = int(rng_block.integers(0, max(1, len(other) - span)))
            donor = other.iloc[donor_start:donor_start + span][columns].reset_index(drop=True)
            for name, (kind, level) in transforms.items():
                rng = np.random.default_rng(_seed(split, period, r_index, name))
                for w_index, idx in enumerate(run["windows"]):
                    frame = block.iloc[idx][columns].reset_index(drop=True)
                    piece = donor.iloc[w_index * WINDOW:(w_index + 1) * WINDOW] if kind == "mix" else None
                    shifted = transform(frame, kind, level, rng, piece)
                    nf = scorer.not_flagged(shifted, columns)
                    st = window_stats(reference, shifted, nf)
                    records.append({**base, "case": name, "window": w_index,
                                    "flagged_share": round(1 - float(nf.mean()), 4), "stats": st})
            others = runs_by_period[other_period]
            if others:
                partner = others[r_index % len(others)]
                case = f"real_{period}_to_{other_period}"
                for w_index, idx in enumerate(partner["windows"]):
                    frame = other.iloc[idx][columns].reset_index(drop=True)
                    nf = flags[other_period][idx]
                    st = window_stats(reference, frame, nf)
                    records.append({**base, "case": case, "window": w_index,
                                    "flagged_share": round(1 - float(nf.mean()), 4), "stats": st})
    return records, meta


def calibrate(null_va: List[Dict[str, Any]], synthetic_va: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Chọn ngưỡng từng biến thể và biến thể theo luật khai báo trước, chỉ trên V_A."""
    deltas = [max(r["stats"]["missing_delta"].values()) if r["stats"]["missing_delta"] else 0.0 for r in null_va]
    missing_t = smallest_passing(MISSING_GRID, deltas, ALPHA_MISSING)
    candidates = {}
    for variant in VARIANTS:
        scope, kind = variant.split("/")
        key = "psi_all" if scope == "all" else "psi_not_flagged"
        scales = None
        if kind == "standardized":
            usable = [r["stats"][key] for r in null_va if r["stats"].get(key) is not None]
            scales = {c: round(max(SCALE_FLOOR, float(np.quantile([u[c] for u in usable], SCALE_QUANTILE))), 6)
                      for c in usable[0]} if usable else {}
        stats = []
        for r in null_va:
            s, _ = drift_statistic(r["stats"], variant, scales)
            stats.append(-1.0 if s is None else s)
        grid = GLOBAL_GRID if kind == "global" else STANDARDIZED_GRID
        t = smallest_passing(grid, stats, ALPHA_DRIFT)
        th = {"variant": variant, "drift_threshold": t, "scales": scales, "missing_threshold": missing_t,
              "dq_step": DQ_STEP}
        if t is None or missing_t is None:
            candidates[variant] = {"thresholds": th, "feasible": False}
            continue
        detect = {}
        for name in PRIMARY:
            rows = [r for r in synthetic_va if r["case"] == name]
            detect[name] = float(np.mean([evaluate(r["stats"], th)["any_alarm"] for r in rows])) if rows else None
        fa_drift = float(np.mean([evaluate(r["stats"], th)["drift_alarm"] for r in null_va]))
        candidates[variant] = {"thresholds": th, "feasible": True, "null_drift_alarm_rate_V_A": round(fa_drift, 6),
                               "primary_detection_V_A": {k: round(v, 6) for k, v in detect.items()},
                               "mean_primary_detection_V_A": round(float(np.mean(list(detect.values()))), 6)}
    feasible = [v for v in VARIANTS if candidates[v]["feasible"]]
    if not feasible:
        return {"selected": None, "candidates": candidates, "missing_threshold": missing_t}
    best = max(candidates[v]["mean_primary_detection_V_A"] for v in feasible)
    chosen = next(v for v in feasible if candidates[v]["mean_primary_detection_V_A"] >= best - TIE)
    return {"selected": candidates[chosen]["thresholds"], "candidates": candidates, "missing_threshold": missing_t}


def rates(rows: List[Dict[str, Any]], th: Dict[str, Any], channel: str = "any_alarm") -> Dict[str, Any]:
    flags = [evaluate(r["stats"], th)[channel] for r in rows]
    out = wilson(int(sum(flags)), len(flags))
    out["cluster_bootstrap_95"] = cluster_bootstrap(flags, [r["run"] for r in rows])
    return out


def persistent_rate(rows: List[Dict[str, Any]], th: Dict[str, Any]) -> Dict[str, Any]:
    """Cửa sổ thứ 2 trở đi của run có kênh drift alarm ở cả cửa sổ đó và cửa sổ trước."""
    by: Dict[str, Dict[int, bool]] = {}
    for r in rows:
        by.setdefault(r["run"], {})[r["window"]] = evaluate(r["stats"], th)["drift_alarm"]
    k = n = 0
    for windows in by.values():
        for w in sorted(windows):
            if w == 0:
                continue
            n += 1
            k += int(windows[w] and windows.get(w - 1, False))
    return wilson(k, n)


def summarize(records: List[Dict[str, Any]], th: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    keys = sorted({(r["split"], r["family"], r["case"]) for r in records})
    for split, family, case in keys:
        rows = [r for r in records if (r["split"], r["family"], r["case"]) == (split, family, case)]
        entry = {"any_alarm": rates(rows, th), "drift_alarm": rates(rows, th, "drift_alarm"),
                 "capture_trace_alarm": rates(rows, th, "capture_trace_alarm"),
                 "data_quality_alarm": rates(rows, th, "data_quality_alarm"),
                 "drift_insufficient": int(sum(evaluate(r["stats"], th)["drift_insufficient"] for r in rows)),
                 "by_period": {p: wilson(int(sum(evaluate(r["stats"], th)["any_alarm"] for r in rows if r["period"] == p)),
                                         sum(1 for r in rows if r["period"] == p)) for p in ("P1", "P2")}}
        if case == "null":
            runs: Dict[str, bool] = {}
            for r in rows:
                runs[r["run"]] = runs.get(r["run"], False) or evaluate(r["stats"], th)["any_alarm"]
            entry["run_any_alarm"] = wilson(int(sum(runs.values())), len(runs))
            entry["persistent_drift_two_windows"] = persistent_rate(rows, th)
            alarmed = [r["flagged_share"] for r in rows if evaluate(r["stats"], th)["any_alarm"]]
            calm = [r["flagged_share"] for r in rows if not evaluate(r["stats"], th)["any_alarm"]]
            entry["flagged_share_mean"] = {"alarm_windows": round(float(np.mean(alarmed)), 4) if alarmed else None,
                                           "quiet_windows": round(float(np.mean(calm)), 4) if calm else None}
            feats: Dict[str, int] = {}
            for r in rows:
                for f in evaluate(r["stats"], th)["drift_features"][:1]:
                    feats[f] = feats.get(f, 0) + 1
            entry["top_drift_feature_counts"] = dict(sorted(feats.items(), key=lambda kv: -kv[1])[:10])
        out[f"{split}/{family}/{case}"] = entry
    return out


def null_quantiles(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    stats = [max(r["stats"]["psi_all"].values()) for r in rows]
    return {q: round(float(np.quantile(stats, float(q))), 4) for q in ("0.5", "0.9", "0.95", "0.97", "0.99")} if stats else {}


def ftp_http_report(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    out = {}
    for case in ("null", "S3_ftp_http_encoding_50", "real_P1_to_P2", "real_P2_to_P1"):
        rows = [r for r in records if r["case"] == case and r["split"] == "V_B" and r["family"] == "contiguous"]
        if not rows:
            continue
        per = {}
        for c in FTP_HTTP:
            d = [r["stats"]["missing_delta"].get(c, 0.0) for r in rows]
            psi = [r["stats"]["psi_ftp_http_observed"][c] for r in rows if c in r["stats"]["psi_ftp_http_observed"]]
            per[c] = {"missing_delta_median": round(float(np.median(d)), 4), "missing_delta_max": round(float(np.max(d)), 4),
                      "observed_psi_windows": len(psi),
                      "observed_psi_median": round(float(np.median(psi)), 4) if psi else None}
        out[case] = per
    return out


def window_table(records: List[Dict[str, Any]], th: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    for r in records:
        if r["family"] != "contiguous" or r["case"] != "null" or r["split"] not in ("V_A", "V_B"):
            continue
        e = evaluate(r["stats"], th)
        rows.append({"split": r["split"], "period": r["period"], "run": r["run"].split(":")[-1], "window": r["window"],
                     "max_psi_all": round(max(r["stats"]["psi_all"].values()), 4),
                     "drift_statistic": e["drift_statistic"], "drift_alarm": e["drift_alarm"],
                     "top_feature": e["drift_features"][0] if e["drift_features"] else "",
                     "capture_trace_statistic": e["capture_trace_statistic"],
                     "capture_trace_alarm": e["capture_trace_alarm"], "data_quality_alarm": e["data_quality_alarm"],
                     "any_alarm": e["any_alarm"], "flagged_share": r["flagged_share"]})
    return rows


def acceptance(summary: Dict[str, Any]) -> Dict[str, Any]:
    null = summary.get("V_B/contiguous/null", {}).get("any_alarm", {})
    c1 = bool(null) and null["n"] >= MIN_NULL_WINDOWS and null["rate"] is not None and null["rate"] <= ACCEPT_FA
    det = {k: summary.get(f"V_B/contiguous/{k}", {}).get("any_alarm", {}).get("rate") for k in PRIMARY}
    c2 = all(v is not None and v >= ACCEPT_DETECT for v in det.values())
    real = summary.get("V_B/contiguous/real_P1_to_P2", {}).get("any_alarm", {}).get("rate")
    c3 = real is not None and real >= ACCEPT_DETECT
    return {"C1_null_false_alarm_le_0.05": c1, "C2_primary_synthetic_detection_ge_0.80": c2,
            "C3_real_P1_to_P2_detection_ge_0.80": c3,
            "details": {"null_V_B": null, "primary_detection_V_B": det, "real_P1_to_P2_V_B": real}}


def run(dataset_root: Path, output_dir: Path, commit: str, registry_path: Optional[Path] = None) -> int:
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Choose a new output directory")
    started = time.time()
    dataset_root = Path(dataset_root)
    columns = list(json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))["feature_columns"])
    scorer = StateScorer(registry_path)
    val = load_split(dataset_root, "validation", columns)
    train = load_split(dataset_root, "train", columns)
    val["_nf"] = scorer.not_flagged(val, columns)
    train["_nf"] = scorer.not_flagged(train, columns)
    par = parity(val["_record_id"])
    sets = {"V_A": val.loc[par == 0], "V_B": val.loc[par == 1], "train": train}
    counts = {k: int(len(v)) for k, v in sets.items()}
    if counts["V_A"] != 103124 or counts["V_B"] != 102817:
        raise ValueError(f"V_A/V_B lệch số dòng: {counts}")
    records: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    for split, frame in sets.items():
        blocks = period_blocks(frame)
        flags = {p: blocks[p]["_nf"].to_numpy(dtype=bool) for p in blocks}
        synthetic = split in ("V_A", "V_B")
        recs, m = run_family(blocks, flags, columns, split, "contiguous", scorer, synthetic,
                             max_runs=TRAIN_MAX_RUNS if split == "train" else None)
        records += recs
        meta[f"{split}/contiguous"] = m
        if split in ("V_A", "V_B"):
            shuffled = {}
            for p, b in blocks.items():
                order = np.random.default_rng(_seed(split, p, "shuffle", SEED)).permutation(len(b))
                shuffled[p] = b.iloc[order].reset_index(drop=True)
            sflags = {p: shuffled[p]["_nf"].to_numpy(dtype=bool) for p in shuffled}
            recs, m = run_family(shuffled, sflags, columns, split, "shuffled", None, False)
            records += recs
            meta[f"{split}/shuffled"] = m
    null_va = [r for r in records if (r["split"], r["family"], r["case"]) == ("V_A", "contiguous", "null")]
    synth_va = [r for r in records if r["split"] == "V_A" and r["family"] == "contiguous" and r["case"] in PRIMARY]
    cal = calibrate(null_va, synth_va)
    th = cal["selected"]
    report: Dict[str, Any] = {
        "protocol": str(PROTOCOL.relative_to(ROOT)), "protocol_sha256": om.sha256(PROTOCOL), "commit": commit,
        "labels_read": False, "dataset_manifest_sha256": om.sha256(dataset_root / "split_manifest.json"),
        "rows": counts, "state_model": {**scorer.info, "scoring_errors": scorer.errors},
        "not_flagged_share": {k: round(float(v["_nf"].mean()), 6) for k, v in sets.items()},
        "construction": meta, "calibration": cal,
        "null_max_psi_quantiles_V_A_all": null_quantiles(null_va),
        "old_v2_rule_on_null": {
            k: wilson(int(sum(max(r["stats"]["psi_all"].values()) >= 0.25 for r in rows)), len(rows))
            for k, rows in (("V_A", null_va), ("V_B", [r for r in records if (r["split"], r["family"], r["case"])
                                                         == ("V_B", "contiguous", "null")]))},
    }
    if th is not None:
        summary = summarize(records, th)
        report["summary_selected"] = summary
        report["acceptance"] = acceptance(summary)
        report["ftp_http_separate"] = ftp_http_report(records)
        report["all_variants_V_B"] = {}
        for variant, cand in cal["candidates"].items():
            if not cand["feasible"]:
                continue
            vt = cand["thresholds"]
            report["all_variants_V_B"][variant] = {
                "null_any_alarm": rates([r for r in records if (r["split"], r["family"], r["case"])
                                         == ("V_B", "contiguous", "null")], vt),
                "detection": {k: wilson(int(sum(evaluate(r["stats"], vt)["any_alarm"] for r in rows)), len(rows))
                              for k in list(PRIMARY) + ["real_P1_to_P2"]
                              for rows in [[r for r in records if (r["split"], r["family"], r["case"])
                                            == ("V_B", "contiguous", k)]]}}
        report["drift_only_detection_V_B"] = {
            k: summary.get(f"V_B/contiguous/{k}", {}).get("drift_alarm", {}).get("rate")
            for k in list(PRIMARY) + list(DOSES) + ["real_P1_to_P2", "real_P2_to_P1"]}
    else:
        report["acceptance"] = {"C1_null_false_alarm_le_0.05": False, "C2_primary_synthetic_detection_ge_0.80": False,
                                "C3_real_P1_to_P2_detection_ge_0.80": False,
                                "details": "Không biến thể nào đạt mục tiêu báo động giả trên lưới"}
    report["elapsed_seconds"] = round(time.time() - started, 1)
    output_dir.mkdir(parents=True)
    thresholds_doc = {"protocol": report["protocol"], "protocol_sha256": report["protocol_sha256"], "commit": commit,
                      "selected": th, "reference_size": REFERENCE_SIZE, "window": WINDOW,
                      "state_model": scorer.info,
                      "note": "Ngưỡng chọn trên cửa sổ null liên tiếp V_A; xác nhận trên V_B (xem calibration-report.json)."}
    (output_dir / "thresholds.v3.json").write_text(json.dumps(thresholds_doc, ensure_ascii=False, indent=2) + "\n")
    (output_dir / "calibration-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    if th is not None:
        table = pd.DataFrame(window_table(records, th))
        table.to_csv(output_dir / "null-windows.csv", index=False, lineterminator="\n")
    print(json.dumps({k: v for k, v in report["acceptance"].items() if k != "details"}, ensure_ascii=False))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataset-root", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--commit", default="unknown")
    p.add_argument("--registry", type=Path, help="Registry model (mặc định ml/registry/models.v1.json nếu có)")
    a = p.parse_args(argv)
    return run(a.dataset_root, a.output_dir, a.commit, a.registry)


if __name__ == "__main__":
    raise SystemExit(main())
