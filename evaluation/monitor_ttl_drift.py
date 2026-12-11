"""Kênh drift TTL không cần nhãn cho monitor online (protocol data/protocols/ttl-drift.v1.json).

Sáu đặc trưng theo cửa sổ, không đọc nhãn:
- hi_ttl_share: tỷ lệ sttl thuộc {62, 63, 254, 255} (alarm khi thấp);
- oos_triple: tỷ lệ (sttl, dttl, ct_state_ttl) ngoài support train (alarm khi cao);
- oos_state_triple: tỷ lệ (state, sttl, dttl, ct_state_ttl) ngoài support train (alarm khi cao);
- psi_sttl, psi_dttl: PSI so với reference đầu run (alarm khi cao);
- flagged_in_support: trong event flagged, tỷ lệ có bộ TTL thuộc support train (alarm khi thấp).

Kênh ``ttl_drift`` tách khỏi kênh drift/capture_trace/data_quality của v3. ``evaluation/monitor_live.py`` và
``evaluation/online_pipeline.py`` dùng ``window_features``/``evaluate``/``offline_windows``.

Khóa ngưỡng trên V_A và kiểm trên V_B (chạy trên máy thuê, không chạy trên máy cá nhân):
    python -m evaluation.monitor_ttl_drift --dataset-root DS_V2 --output-dir OUT
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from evaluation import monitor_calibration as mc
from evaluation import online_monitor as om

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "data/protocols/ttl-drift.v1.json"
REPORT_DIR = ROOT / "evaluation/reports/v1.0.0-A-monitor-ttl-drift"
THRESHOLDS = REPORT_DIR / "thresholds.ttl.v1.json"
SUPPORT = REPORT_DIR / "ttl-support.v1.json"
TTL = ("sttl", "dttl", "ct_state_ttl")
HI_TTL = (62.0, 63.0, 254.0, 255.0)
TTL_MIN, TTL_MAX = 0, 255
BENIGN_TTL = {"sttl": 31.0, "dttl": 29.0, "ct_state_ttl": 0.0}
SUPPORT_MIN_COUNT = 10
MIN_FLAGGED = 10
REFERENCE_SIZE, WINDOW = mc.REFERENCE_SIZE, mc.WINDOW
FEATURES = {"hi_ttl_share": "lower", "oos_triple": "upper", "oos_state_triple": "upper",
            "psi_sttl": "upper", "psi_dttl": "upper", "flagged_in_support": "lower"}
LISTED = ("hi_ttl_share", "oos_triple", "psi_sttl", "psi_dttl", "flagged_in_support")
RATE_GRID = [round(0.005 * k, 3) for k in range(0, 201)]
PSI_GRID = [round(0.25 + 0.05 * k, 2) for k in range(int(round((20.0 - 0.25) / 0.05)) + 1)]
SUPPORT_GRID = [round(0.05 * k, 2) for k in range(0, 21)]
RATE_FLOOR, PSI_FLOOR, MARGIN, FLAGGED_MARGIN = 0.02, 0.5, 1.5, 0.25
ACCEPT_DETECT, ACCEPT_FA, MIN_NULL_WINDOWS = 0.95, 0.01, 200
HOP_SHIFTS = (-1, -2, -5, 1)
FRACTIONS = (1.0, 0.5, 0.2)
FLAGGED_STATES_PREFIX = "brief_"
EXPECTED_ROWS = {"V_A": 103124, "V_B": 102817}


# --- Support train ---------------------------------------------------------------------------
def _fmt(value: Any) -> str:
    if value is None:
        return "nan"
    try:
        x = float(value)
    except (TypeError, ValueError):
        return str(value)
    return "nan" if math.isnan(x) else format(x, "g")


def _num(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def triple_keys(frame: pd.DataFrame) -> pd.Series:
    parts = [_num(frame[c]).map(_fmt) for c in TTL]
    return parts[0].str.cat(parts[1:], sep="|")


def state_triple_keys(frame: pd.DataFrame) -> pd.Series:
    state = frame["state"].astype("string").fillna("nan").astype(str)
    return state.str.cat(triple_keys(frame), sep="|")


def build_support(train: pd.DataFrame, min_count: int = SUPPORT_MIN_COUNT) -> Dict[str, Any]:
    """Đếm khóa TTL trên train (không nhãn). Support = khóa xuất hiện ít nhất ``min_count`` lần."""
    triples = triple_keys(train).value_counts()
    states = state_triple_keys(train).value_counts()
    return {"protocol": "soc-monitor-ttl-drift-v1", "rows": int(len(train)), "min_count": int(min_count),
            "key_format": {"triple": "sttl|dttl|ct_state_ttl", "state_triple": "state|sttl|dttl|ct_state_ttl"},
            "triple_counts": {str(k): int(v) for k, v in triples.items()},
            "state_triple_counts": {str(k): int(v) for k, v in states.items()},
            "triple_keys_in_support": int((triples >= min_count).sum()),
            "state_triple_keys_in_support": int((states >= min_count).sum()),
            "rows_in_triple_support": int(triples[triples >= min_count].sum()),
            "rows_in_state_triple_support": int(states[states >= min_count].sum())}


class Support:
    def __init__(self, doc: Dict[str, Any]):
        m = int(doc.get("min_count", SUPPORT_MIN_COUNT))
        self.triples = {k for k, v in doc["triple_counts"].items() if v >= m}
        self.state_triples = {k for k, v in doc["state_triple_counts"].items() if v >= m}

    def in_triple(self, frame: pd.DataFrame) -> np.ndarray:
        return triple_keys(frame).isin(self.triples).to_numpy()

    def in_state_triple(self, frame: pd.DataFrame) -> np.ndarray:
        return state_triple_keys(frame).isin(self.state_triples).to_numpy()


# --- Cửa sổ ----------------------------------------------------------------------------------
def ttl_reference(frame: pd.DataFrame) -> om.FrozenReference:
    """Reference PSI cho sttl/dttl từ frame reference của run (bins như v2)."""
    return om.FrozenReference.build(frame[["sttl", "dttl"]].apply(_num))


def window_features(frame: pd.DataFrame, support: Support, reference: om.FrozenReference,
                    flagged: Optional[Sequence[bool]] = None) -> Dict[str, Any]:
    n = int(len(frame))
    sttl = _num(frame["sttl"])
    in_triple = support.in_triple(frame)
    psi = reference.psi(frame[["sttl", "dttl"]].apply(_num))["psi"]
    out: Dict[str, Any] = {
        "events": n,
        "hi_ttl_share": float(sttl.isin(HI_TTL).mean()) if n else None,
        "oos_triple": float(1.0 - in_triple.mean()) if n else None,
        "oos_state_triple": float(1.0 - support.in_state_triple(frame).mean()) if n else None,
        "psi_sttl": float(psi["sttl"]), "psi_dttl": float(psi["dttl"]),
        "flagged_events": None, "flagged_in_support": None,
    }
    if flagged is not None:
        mask = np.asarray(flagged, dtype=bool)
        out["flagged_events"] = int(mask.sum())
        if mask.sum() >= MIN_FLAGGED:
            out["flagged_in_support"] = float(in_triple[mask].mean())
    return out


def evaluate(features: Dict[str, Any], thresholds: Dict[str, Any],
             only: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """Áp ngưỡng đã khóa. Đặc trưng tắt (threshold None) hoặc không có giá trị thì không alarm."""
    names = list(only) if only is not None else list(FEATURES)
    alarmed, insufficient = [], []
    for name in names:
        spec = thresholds["features"].get(name) or {}
        t = spec.get("threshold")
        value = features.get(name)
        if t is None:
            continue
        if value is None:
            insufficient.append(name)
            continue
        if (spec["direction"] == "upper" and value >= t) or (spec["direction"] == "lower" and value <= t):
            alarmed.append(name)
    return {"alarm": bool(alarmed), "features": alarmed, "insufficient": insufficient,
            "values": {k: (None if features.get(k) is None else round(float(features[k]), 6)) for k in names},
            "flagged_events": features.get("flagged_events")}


def lock_thresholds(null_features: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Khóa ngưỡng từng đặc trưng trên cửa sổ null V_A theo luật khai báo trước."""
    out: Dict[str, Any] = {}
    for name, direction in FEATURES.items():
        values = [f[name] for f in null_features if f.get(name) is not None]
        spec: Dict[str, Any] = {"direction": direction, "null_windows_with_value": len(values), "threshold": None}
        if not values:
            spec["disabled_reason"] = "không có cửa sổ null có giá trị"
            out[name] = spec
            continue
        if direction == "upper":
            e = float(max(values))
            grid, floor = (PSI_GRID, PSI_FLOOR) if name.startswith("psi_") else (RATE_GRID, RATE_FLOOR)
            pick = [g for g in grid if g > e and g >= max(floor, MARGIN * e) - 1e-12]
            spec["null_extreme_V_A"] = round(e, 6)
            spec["threshold"] = pick[0] if pick else None
        else:
            e = float(min(values))
            spec["null_extreme_V_A"] = round(e, 6)
            if name == "hi_ttl_share":
                pick = [g for g in RATE_GRID if g < e and g <= e / 2 + 1e-12] if e > 0 else []
            else:
                pick = [g for g in SUPPORT_GRID if g <= e - FLAGGED_MARGIN + 1e-12]
            spec["threshold"] = pick[-1] if pick else None
        if spec["threshold"] is None:
            spec["disabled_reason"] = "không có giá trị trên lưới thỏa luật biên"
        out[name] = spec
    return {"features": out, "channel": "OR các đặc trưng đang bật"}


def load_live_config(thresholds_path: Path = THRESHOLDS, support_path: Path = SUPPORT) -> Optional[Dict[str, Any]]:
    """Cấu hình cho monitor live; None nếu chưa có file ngưỡng/support."""
    thresholds_path, support_path = Path(thresholds_path), Path(support_path)
    if not (thresholds_path.is_file() and support_path.is_file()):
        return None
    doc = json.loads(thresholds_path.read_text(encoding="utf-8"))
    support_doc = json.loads(support_path.read_text(encoding="utf-8"))
    return {"thresholds": doc["selected"], "support": Support(support_doc),
            "thresholds_file": str(thresholds_path.relative_to(ROOT)) if thresholds_path.is_relative_to(ROOT)
            else thresholds_path.name}


def offline_windows(frame: pd.DataFrame, not_flagged: Sequence[bool], flagged: Sequence[bool],
                    config: Dict[str, Any], reference_size: int = REFERENCE_SIZE,
                    window: int = WINDOW) -> Dict[str, Any]:
    """Một run: reference = ``reference_size`` event not_flagged đầu tiên, rồi các cửa sổ ``window`` liên tiếp."""
    nf = np.asarray(not_flagged, dtype=bool)
    fl = np.asarray(flagged, dtype=bool)
    ref_pos, pos = [], 0
    while pos < len(frame) and len(ref_pos) < reference_size:
        if nf[pos]:
            ref_pos.append(pos)
        pos += 1
    if len(ref_pos) < reference_size:
        return {"reference_ready": False, "windows": []}
    reference = ttl_reference(frame.iloc[ref_pos])
    windows = []
    start = pos
    while start + window <= len(frame):
        idx = np.arange(start, start + window)
        feats = window_features(frame.iloc[idx].reset_index(drop=True), config["support"], reference, fl[idx])
        windows.append({"window": len(windows), "start_index": int(start), "end_index": int(start + window - 1),
                        **evaluate(feats, config["thresholds"])})
        start += window
    return {"reference_ready": True, "reference_end_index": int(pos - 1), "windows": windows,
            "alarm_windows": sum(w["alarm"] for w in windows)}


# --- Nhiễu TTL -------------------------------------------------------------------------------
def perturb(frame: pd.DataFrame, kind: str, level: float, fraction: float, rng: np.random.Generator) -> pd.DataFrame:
    """hop: cộng ``level`` vào sttl/dttl (kẹp [0, 255], ô trống giữ trống); benign: TTL = 31/29/0.

    Mỗi event bị nhiễu độc lập với xác suất ``fraction``; state và cột khác giữ nguyên.
    """
    out = frame.reset_index(drop=True).copy()
    mask = rng.random(len(out)) < fraction if fraction < 1.0 else np.ones(len(out), dtype=bool)
    if kind == "hop":
        for c in ("sttl", "dttl"):
            v = _num(out[c])
            shifted = (v + int(level)).clip(lower=TTL_MIN, upper=TTL_MAX).where(v.notna())
            out[c] = v.where(~mask, shifted)
    elif kind == "benign":
        for c, value in BENIGN_TTL.items():
            v = _num(out[c])
            out[c] = v.where(~mask, value)
    else:
        raise ValueError(kind)
    return out


def perturbations(hops: Sequence[int] = HOP_SHIFTS) -> List[Tuple[str, str, float, float]]:
    items = []
    for p in FRACTIONS:
        for k in hops:
            items.append((f"hop_{k:+d}@{p:g}", "hop", float(k), p))
        items.append((f"benign_ttl@{p:g}", "benign", 0.0, p))
    return items


def ttl_shift_cohort(replay: Path, output_root: Path, run_id: str, start_index: int, shift: int = -1) -> Dict[str, Any]:
    """Bản sao replay đổi run_id, sttl/dttl cộng ``shift`` từ event ``start_index`` (cho CI, không mang nhãn)."""
    from simulator.events import canonical_bytes, file_sha256, load_replay, validate_event

    output_root = Path(output_root)
    if output_root.exists():
        raise FileExistsError("Choose a new TTL-shift cohort directory")
    events, manifest, schema = load_replay(replay)
    out_events = []
    for i, event in enumerate(events):
        event = json.loads(json.dumps(event))
        event["run_id"] = run_id
        if i >= start_index:
            for c in ("sttl", "dttl"):
                value = event["features"].get(c)
                if type(value) in (int, float):
                    event["features"][c] = int(min(TTL_MAX, max(TTL_MIN, value + shift)))
        validate_event(event, schema)
        out_events.append(event)
    runtime = output_root / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "replay.jsonl").write_bytes(b"\n".join(canonical_bytes(e) for e in out_events) + b"\n")
    shutil.copyfile(Path(replay).parent / manifest["schema_file"], runtime / "event.schema.json")
    out = {k: manifest[k] for k in ("dataset_version", "schema_file", "schema_status") if k in manifest}
    out.update(purpose="monitor_check_ttl_shift_copy_not_for_detection", source_replay_sha256=file_sha256(replay),
               transform=f"sttl/dttl {shift:+d} từ event index {start_index}", event_count=len(out_events),
               run_id=run_id, switch_event_index=start_index,
               schema_sha256=file_sha256(runtime / "event.schema.json"),
               replay_sha256=file_sha256(runtime / "replay.jsonl"))
    (runtime / "manifest.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    return out


# --- Chấm trạng thái -------------------------------------------------------------------------
def score_states(scorer: "mc.StateScorer", frame: pd.DataFrame, columns: List[str]) -> Tuple[np.ndarray, np.ndarray]:
    """(not_flagged, flagged). Lỗi chấm: cả hai False (không coi là bình thường, không coi là alert)."""
    data = frame[columns].rename(columns=getattr(scorer.adapter, "aliases", {}) or {})
    try:
        scores = scorer.adapter.predict_proba_df(data).to_numpy(dtype=float)
    except Exception:  # noqa: BLE001
        scorer.errors += len(frame)
        z = np.zeros(len(frame), dtype=bool)
        return z, z.copy()
    t = float(scorer.adapter.threshold)
    ok = np.isfinite(scores)
    return ok & (scores < t), ok & (scores >= t)


# --- Chạy khóa ngưỡng và kiểm ------------------------------------------------------------------
def run_split(blocks: Dict[str, pd.DataFrame], states: Dict[str, Tuple[np.ndarray, np.ndarray]], columns: List[str],
              split: str, support: Support, scorer: Optional["mc.StateScorer"], perturb_windows: bool,
              v3: Optional[Dict[str, Any]], max_runs: Optional[int] = None,
              items: Optional[List[Tuple[str, str, float, float]]] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """``items`` thay danh sách nhiễu mặc định (``perturbations()``), dùng cho protocol sau như monitor-dec04-recal.v1."""
    records: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    for period in ("P1", "P2"):
        block = blocks[period]
        nf_all, fl_all = states[period]
        runs, dropped = mc.build_runs(nf_all)
        total = len(runs)
        if max_runs is not None and len(runs) > max_runs:
            pick = np.unique(np.linspace(0, len(runs) - 1, max_runs).round().astype(int))
            runs = [runs[i] for i in pick]
        meta[period] = {"rows": int(len(block)), "runs_available": total, "runs_used": len(runs),
                        "tail_rows_dropped": int(dropped)}
        for r_index, run in enumerate(runs):
            ref_frame = block.iloc[run["reference"]][columns]
            reference = ttl_reference(ref_frame)
            v3_ref = mc.reference_state(ref_frame) if v3 else None
            base = {"split": split, "period": period, "run": f"{split}:{period}:{r_index}"}
            for w_index, idx in enumerate(run["windows"]):
                frame = block.iloc[idx][columns].reset_index(drop=True)
                feats = window_features(frame, support, reference, fl_all[idx])
                rec = {**base, "case": "null", "fraction": None, "window": w_index, "features": feats,
                       "flagged_share": round(float(fl_all[idx].mean()), 4)}
                if v3:
                    rec["v3"] = mc.evaluate(mc.window_stats(v3_ref, frame, nf_all[idx]), v3)
                records.append(rec)
            if not perturb_windows:
                continue
            for name, kind, level, fraction in (perturbations() if items is None else items):
                rng = np.random.default_rng(mc._seed(split, period, r_index, name))
                for w_index, idx in enumerate(run["windows"]):
                    frame = block.iloc[idx][columns].reset_index(drop=True)
                    shifted = perturb(frame, kind, level, fraction, rng)
                    nf, fl = score_states(scorer, shifted, columns)
                    feats = window_features(shifted, support, reference, fl)
                    rec = {**base, "case": name.split("@")[0], "fraction": fraction, "window": w_index,
                           "features": feats, "flagged_share": round(float(fl.mean()), 4)}
                    if v3:
                        rec["v3"] = mc.evaluate(mc.window_stats(v3_ref, shifted, nf), v3)
                    records.append(rec)
    return records, meta


def rate(flags: List[bool], clusters: List[str]) -> Dict[str, Any]:
    out = mc.wilson(int(sum(flags)), len(flags))
    out["cluster_bootstrap_95"] = mc.cluster_bootstrap(flags, clusters)
    return out


def summarize(records: List[Dict[str, Any]], th: Dict[str, Any]) -> Dict[str, Any]:
    groups: Dict[Tuple[str, str, Any], List[Dict[str, Any]]] = {}
    for r in records:
        groups.setdefault((r["split"], r["case"], r["fraction"]), []).append(r)
    out: Dict[str, Any] = {}
    for (split, case, fraction), rows in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1], -(kv[0][2] or 2))):
        evals = [evaluate(r["features"], th) for r in rows]
        clusters = [r["run"] for r in rows]
        listed = [evaluate(r["features"], th, LISTED)["alarm"] for r in rows]
        entry = {"windows": len(rows), "ttl_drift_alarm": rate([e["alarm"] for e in evals], clusters),
                 "listed_features_only_alarm": mc.wilson(int(sum(listed)), len(listed)),
                 "by_feature": {f: mc.wilson(int(sum(f in e["features"] for e in evals)), len(evals)) for f in FEATURES},
                 "flagged_in_support_insufficient": int(sum("flagged_in_support" in e["insufficient"] for e in evals)),
                 "flagged_share_mean": round(float(np.mean([r["flagged_share"] for r in rows])), 4),
                 "by_period": {p: mc.wilson(int(sum(e["alarm"] for e, r in zip(evals, rows) if r["period"] == p)),
                                            sum(1 for r in rows if r["period"] == p)) for p in ("P1", "P2")},
                 "feature_medians": {f: (round(float(np.median(v)), 6) if v else None)
                                     for f in FEATURES for v in [[r["features"][f] for r in rows
                                                                  if r["features"].get(f) is not None]]}}
        if rows and "v3" in rows[0]:
            entry["v3_any_alarm"] = mc.wilson(int(sum(r["v3"]["any_alarm"] for r in rows)), len(rows))
            entry["v3_drift_alarm"] = mc.wilson(int(sum(r["v3"]["drift_alarm"] for r in rows)), len(rows))
        if case == "null":
            runs: Dict[str, bool] = {}
            for e, r in zip(evals, rows):
                runs[r["run"]] = runs.get(r["run"], False) or e["alarm"]
            entry["run_any_alarm"] = mc.wilson(int(sum(runs.values())), len(runs))
        key = f"{split}/{case}" + ("" if fraction is None else f"@{fraction:g}")
        out[key] = entry
    return out


def acceptance(summary: Dict[str, Any]) -> Dict[str, Any]:
    null = summary.get("V_B/null", {}).get("ttl_drift_alarm", {})
    hop = summary.get("V_B/hop_-1@1", {}).get("ttl_drift_alarm", {})
    benign = summary.get("V_B/benign_ttl@1", {}).get("ttl_drift_alarm", {})
    t1 = hop.get("rate") is not None and hop["rate"] >= ACCEPT_DETECT
    t2 = benign.get("rate") is not None and benign["rate"] >= ACCEPT_DETECT
    t3 = null.get("rate") is not None and null["n"] >= MIN_NULL_WINDOWS and null["rate"] <= ACCEPT_FA
    return {"T1_hop_minus1_full_detect_ge_0.95": bool(t1), "T2_benign_ttl_full_detect_ge_0.95": bool(t2),
            "T3_null_false_alarm_le_0.01": bool(t3),
            "details": {"hop_-1@1_V_B": hop, "benign_ttl@1_V_B": benign, "null_V_B": null}}


def window_table(records: List[Dict[str, Any]], th: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    for r in records:
        if r["case"] != "null" or r["split"] not in ("V_A", "V_B"):
            continue
        e = evaluate(r["features"], th)
        row = {"split": r["split"], "period": r["period"], "run": r["run"].split(":")[-1], "window": r["window"]}
        row.update({f: ("" if r["features"].get(f) is None else round(float(r["features"][f]), 6)) for f in FEATURES})
        row.update({"flagged_events": r["features"].get("flagged_events"), "ttl_drift_alarm": e["alarm"],
                    "alarm_features": ";".join(e["features"])})
        rows.append(row)
    return rows


def summary_markdown(report: Dict[str, Any]) -> str:
    acc = report["acceptance"]
    lines = ["# Kênh drift TTL (ttl-drift.v1): khóa trên V_A, kiểm trên V_B", "",
             f"Protocol `{report['protocol']}` (sha256 `{report['protocol_sha256']}`), commit `{report['commit']}`. "
             "Không đọc nhãn, không dùng test.", "", "| Điều kiện | Kết quả |", "|---|---|"]
    for k, v in acc.items():
        if k != "details":
            lines.append(f"| {k} | {'đạt' if v else 'không đạt'} |")
    lines += ["", "## Ngưỡng (V_A)", "", "| Đặc trưng | Chiều | Cực trị null V_A | Ngưỡng |", "|---|---|---:|---:|"]
    for f, s in report["thresholds"]["features"].items():
        lines.append(f"| {f} | {s['direction']} | {s.get('null_extreme_V_A')} | {s['threshold'] if s['threshold'] is not None else 'tắt'} |")
    lines += ["", "## Tỷ lệ cửa sổ ttl_drift alarm", "",
              "| Tập/trường hợp | Cửa sổ | Alarm | Wilson 95% | Chỉ 5 đặc trưng danh sách | flagged TB |", "|---|---:|---:|---|---:|---:|"]
    for key, e in report["summary"].items():
        a = e["ttl_drift_alarm"]
        lines.append(f"| {key} | {e['windows']} | {a['k']} ({a['rate']}) | [{a['low']}; {a['high']}] | "
                     f"{e['listed_features_only_alarm']['rate']} | {e['flagged_share_mean']} |")
    return "\n".join(lines) + "\n"


def run(dataset_root: Path, output_dir: Path, commit: str, registry_path: Optional[Path] = None,
        v3_thresholds: Path = mc.THRESHOLDS) -> int:
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Choose a new output directory")
    started = time.time()
    dataset_root = Path(dataset_root)
    columns = list(json.loads((dataset_root / "split_manifest.json").read_text(encoding="utf-8-sig"))["feature_columns"])
    scorer = mc.StateScorer(registry_path)
    v3 = mc.load_thresholds(v3_thresholds)
    val = mc.load_split(dataset_root, "validation", columns)
    train = mc.load_split(dataset_root, "train", columns)
    support_doc = build_support(train[columns])
    support = Support(support_doc)
    for frame in (val, train):
        nf, fl = score_states(scorer, frame, columns)
        frame["_nf"], frame["_fl"] = nf, fl
    par = mc.parity(val["_record_id"])
    sets = {"V_A": val.loc[par == 0], "V_B": val.loc[par == 1], "train": train}
    counts = {k: int(len(v)) for k, v in sets.items()}
    if EXPECTED_ROWS and any(counts[k] != v for k, v in EXPECTED_ROWS.items()):
        raise ValueError(f"V_A/V_B lệch số dòng: {counts}")
    output_dir.mkdir(parents=True)
    (output_dir / "ttl-support.v1.json").write_text(json.dumps(support_doc, ensure_ascii=False, indent=2) + "\n")

    def blocks_states(frame: pd.DataFrame):
        blocks = mc.period_blocks(frame)
        return blocks, {p: (b["_nf"].to_numpy(dtype=bool), b["_fl"].to_numpy(dtype=bool)) for p, b in blocks.items()}

    meta: Dict[str, Any] = {}
    # Bước 1: khóa ngưỡng chỉ trên null V_A, ghi file trước khi đụng tới V_B.
    b, s = blocks_states(sets["V_A"])
    null_va, meta["V_A"] = run_split(b, s, columns, "V_A", support, None, False, v3)
    th = lock_thresholds([r["features"] for r in null_va])
    thresholds_doc = {"protocol": str(PROTOCOL.relative_to(ROOT)), "protocol_sha256": om.sha256(PROTOCOL),
                      "commit": commit, "selected": th, "reference_size": REFERENCE_SIZE, "window": WINDOW,
                      "support_file": "ttl-support.v1.json", "support_min_count": SUPPORT_MIN_COUNT,
                      "state_model": scorer.info, "locked_on": f"V_A null liên tiếp, {len(null_va)} cửa sổ",
                      "locked_at_seconds": round(time.time() - started, 1)}
    (output_dir / "thresholds.ttl.v1.json").write_text(json.dumps(thresholds_doc, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"locked": {k: v["threshold"] for k, v in th["features"].items()}}, ensure_ascii=False), flush=True)
    # Bước 2: nhiễu trên V_A (mô tả), V_B (kiểm), null train (mô tả).
    records = list(null_va)
    va_synth, _ = run_split(b, s, columns, "V_A", support, scorer, True, v3)
    records += [r for r in va_synth if r["case"] != "null"]
    b, s = blocks_states(sets["V_B"])
    recs, meta["V_B"] = run_split(b, s, columns, "V_B", support, scorer, True, v3)
    records += recs
    b, s = blocks_states(sets["train"])
    recs, meta["train"] = run_split(b, s, columns, "train", support, None, False, v3, max_runs=mc.TRAIN_MAX_RUNS)
    records += recs
    summary = summarize(records, th)
    report = {"protocol": thresholds_doc["protocol"], "protocol_sha256": thresholds_doc["protocol_sha256"],
              "commit": commit, "labels_read": False,
              "dataset_manifest_sha256": om.sha256(dataset_root / "split_manifest.json"), "rows": counts,
              "state_model": {**scorer.info, "scoring_errors": scorer.errors},
              "flagged_share": {k: round(float(v["_fl"].mean()), 6) for k, v in sets.items()},
              "support": {k: v for k, v in support_doc.items() if not k.endswith("_counts")},
              "v3_thresholds_used": v3, "construction": meta, "thresholds": th, "summary": summary,
              "acceptance": acceptance(summary), "elapsed_seconds": round(time.time() - started, 1)}
    (output_dir / "ttl-drift-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    pd.DataFrame(window_table(records, th)).to_csv(output_dir / "null-windows.csv", index=False, lineterminator="\n")
    (output_dir / "summary.md").write_text(summary_markdown(report), encoding="utf-8")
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
