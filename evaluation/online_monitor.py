"""Nhánh giám sát và nhánh shadow chạy bên cạnh sản phẩm (protocol online-monitor.v1).

Chỉ đọc: không gửi gì vào sản phẩm ngoài việc đọc API, không đổi alert/priority/brief/model.
Ba phần tách biệt, nhãn chỉ vào phần cuối:

1. ``monitor``: drift, chất lượng dữ liệu và KPI vận hành từ stream đã nhận. Không nhận nhãn.
2. ``shadow``/``parity``: chấm lại payload đã nhận bằng bundle đang chạy (đối chiếu batch với serving)
   và bằng model ứng viên (chỉ ghi điểm). Không nhận nhãn.
3. ``evaluate``: đọc ground truth của cohort, tính precision/recall mô tả; FPR theo đợt ghi P1/P2 lấy đợt ghi
   từ stime phía evaluator (protocol online-monitor-registry-period-fpr.v1), không đưa vào monitor/shadow.

CLI:
    python -m evaluation.online_monitor reference --dataset-root DS_V2 --output REF.json
    python -m evaluation.online_monitor shift --replay R.jsonl --output-root OUT --run-id RUN
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "data/protocols/online-monitor.v1.json"
CATEGORICAL = ("proto", "state", "service")
MISSINGNESS = ("ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd")
EPS = 1e-4
WARN, ALARM = 0.10, 0.25
BINS, TOP_K = 10, 15
WINDOW = 250
MIN_OBSERVED = 100
MISSING_STEP = 0.20
DQ_STEP = 0.20
SHIFT_COLUMNS = ("sbytes", "dbytes", "sload", "dload")
SHIFT_FACTOR = 20
PARITY_TOL = 1e-9
FORBIDDEN = {"label", "attack_cat", "record_id", "srcip", "dstip", "stime", "ltime"}
PERIOD_PROTOCOL = ROOT / "data/protocols/online-monitor-registry-period-fpr.v1.json"
# Đợt ghi UNSW-NB15 (temporal-shift.v1, simple-rule-baseline.v1): ngày UTC của stime < 2015-02-01 là P1.
PERIOD_BOUNDARY_EPOCH = 1422748800  # 2015-02-01T00:00:00Z
PERIODS = ("P1", "P2", "unknown")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# --- Reference đóng băng ------------------------------------------------------------------
class FrozenReference:
    """Bins và phân phối kỳ vọng dựng từ train, lưu được ra JSON.

    Cách chia bin giống ``evaluation.drift.Reference`` (có test parity): numeric theo 9 quantile nội,
    categorical top-15 + other, thiếu là bin cuối.
    """

    def __init__(self, data: Dict[str, Any]):
        self.data = data
        self.columns: List[str] = list(data["columns"])
        self.bins = data["bins"]
        self.expected = {c: np.asarray(v, dtype=float) for c, v in data["expected"].items()}
        self.expected_observed = {c: np.asarray(v, dtype=float) for c, v in data["expected_observed"].items()}
        self.train_missing_rate = data["train_missing_rate"]

    @classmethod
    def build(cls, train: pd.DataFrame) -> "FrozenReference":
        bins: Dict[str, Any] = {}
        for col in train.columns:
            s = train[col]
            if col in CATEGORICAL:
                bins[col] = {"kind": "cat", "top": s.dropna().astype(str).value_counts().head(TOP_K).index.tolist()}
            else:
                v = pd.to_numeric(s, errors="coerce").dropna().to_numpy()
                edges = np.unique(np.quantile(v, np.linspace(0, 1, BINS + 1)[1:-1])) if len(v) else np.array([])
                bins[col] = {"kind": "num", "edges": [float(x) for x in edges]}
        data = {"columns": list(train.columns), "bins": bins, "expected": {}, "expected_observed": {},
                "train_rows": int(len(train)),
                "train_missing_rate": {c: round(float(train[c].isna().mean()), 6) for c in train.columns}}
        ref = cls({**data, "expected": {}, "expected_observed": {}})
        data["expected"] = {c: ref.distribution(train[c], c).tolist() for c in train.columns}
        data["expected_observed"] = {c: ref.distribution(train[c], c, observed_only=True).tolist()
                                     for c in MISSINGNESS if c in train.columns}
        return cls(data)

    def distribution(self, s: pd.Series, col: str, observed_only: bool = False) -> np.ndarray:
        spec = self.bins[col]
        if spec["kind"] == "cat":
            vals = s.astype("string")
            counts = [int((vals == c).sum()) for c in spec["top"]]
            nan = int(s.isna().sum())
            counts += [len(s) - sum(counts) - nan, nan]
        else:
            v = pd.to_numeric(s, errors="coerce")
            nan = int(v.isna().sum())
            idx = np.searchsorted(np.asarray(spec["edges"], dtype=float), v.dropna().to_numpy(), side="right")
            counts = np.bincount(idx, minlength=len(spec["edges"]) + 1).tolist() + [nan]
        if observed_only:
            counts = counts[:-1]
        arr = np.asarray(counts, dtype=float)
        return arr / arr.sum() if arr.sum() else arr

    def psi(self, frame: pd.DataFrame) -> Dict[str, Any]:
        values, skipped = {}, []
        for col in self.columns:
            if col in MISSINGNESS:
                if int(frame[col].notna().sum()) < MIN_OBSERVED:
                    skipped.append(col)
                    continue
                a, e = self.distribution(frame[col], col, observed_only=True), self.expected_observed[col]
            else:
                a, e = self.distribution(frame[col], col), self.expected[col]
            e, a = np.clip(e, EPS, None), np.clip(a, EPS, None)
            values[col] = float(np.sum((a - e) * np.log(a / e)))
        return {"psi": values, "skipped_low_observed": skipped}


def level(value: float) -> str:
    return "alarm" if value >= ALARM else ("warn" if value >= WARN else "ok")


def build_reference(dataset_root: Path) -> Dict[str, Any]:
    dataset_root = Path(dataset_root)
    manifest = json.loads((dataset_root / "split_manifest.json").read_text())
    path = dataset_root / "train_features.csv"
    if sha256(path) != manifest["artifacts"]["train_features.csv"]["sha256"]:
        raise ValueError("train_features.csv checksum mismatch")
    train = pd.read_csv(path, low_memory=False)
    if list(train.columns) != list(manifest["feature_columns"]):
        raise ValueError("Unexpected train feature columns")
    ref = FrozenReference.build(train)
    return {"protocol": "soc-online-monitor-v1", "source": "train_features.csv (dataset v2)",
            "dataset_manifest_sha256": sha256(dataset_root / "split_manifest.json"),
            "train_features_sha256": manifest["artifacts"]["train_features.csv"]["sha256"], **ref.data}


# --- Cohort dịch phân phối ----------------------------------------------------------------
def shift_cohort(replay: Path, output_root: Path, run_id: str) -> Dict[str, Any]:
    """Bản dịch phân phối xác định của một replay; giữ schema, đổi run_id, không mang nhãn."""
    from simulator.events import canonical_bytes, file_sha256, load_replay, validate_event

    output_root = Path(output_root)
    if output_root.exists():
        raise FileExistsError("Choose a new shifted cohort directory")
    events, manifest, schema = load_replay(replay)
    shifted = []
    for event in events:
        event = json.loads(json.dumps(event))
        event["run_id"] = run_id
        for col in SHIFT_COLUMNS:
            value = event["features"].get(col)
            if type(value) in (int, float):
                event["features"][col] = value * SHIFT_FACTOR
        validate_event(event, schema)
        shifted.append(event)
    runtime = output_root / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "replay.jsonl").write_bytes(b"\n".join(canonical_bytes(e) for e in shifted) + b"\n")
    shutil.copyfile(Path(replay).parent / manifest["schema_file"], runtime / "event.schema.json")
    out = {k: manifest[k] for k in ("dataset_version", "schema_file", "schema_status") if k in manifest}
    out.update(purpose="monitor_check_shifted_copy_not_for_detection", source_replay_sha256=file_sha256(replay),
               transform=f"{'/'.join(SHIFT_COLUMNS)} x{SHIFT_FACTOR}", event_count=len(shifted), run_id=run_id,
               schema_sha256=file_sha256(runtime / "event.schema.json"),
               replay_sha256=file_sha256(runtime / "replay.jsonl"))
    (runtime / "manifest.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    return out


# --- Stream đã nhận -----------------------------------------------------------------------
def accepted_events(events: List[Dict[str, Any]], sim_report: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Event được sản phẩm nhận (2xx, payload khớp hash) theo thứ tự gửi."""
    from simulator.events import canonical_bytes

    by_id = {(r["run_id"], r["event_id"]): r for r in sim_report["events"]}
    out = []
    for event in events:
        r = by_id.get((event["run_id"], event["event_id"]))
        if r is None or r.get("http_status") is None or not 200 <= r["http_status"] < 300:
            continue
        if hashlib.sha256(canonical_bytes(event)).hexdigest() != r["payload_sha256"]:
            raise ValueError("Payload in replay differs from payload sent")
        out.append(event)
    return out


def feature_frame(events: List[Dict[str, Any]], columns: List[str]) -> pd.DataFrame:
    rows = []
    for event in events:
        features = event["features"]
        if FORBIDDEN & set(features):
            raise ValueError("Forbidden field in features")
        rows.append({c: features.get(c) for c in columns})
    frame = pd.DataFrame(rows, columns=columns)
    for col in columns:
        if col not in CATEGORICAL:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame


# --- 1. Monitor (không nhãn) --------------------------------------------------------------
def drift_windows(frame: pd.DataFrame, ref: FrozenReference, window: int = WINDOW) -> List[Dict[str, Any]]:
    out, previous_missing = [], None
    # Cửa sổ đủ cỡ, bỏ phần dư cuối như drift offline; stream ngắn hơn một cửa sổ thì đo cả stream.
    count = len(frame) // window if len(frame) >= window else (1 if len(frame) else 0)
    for index in range(count):
        part = frame.iloc[index * window:(index + 1) * window]
        result = ref.psi(part)
        psi = result["psi"]
        top = sorted(psi.items(), key=lambda kv: kv[1], reverse=True)
        missing = {c: round(float(part[c].isna().mean()), 4) for c in MISSINGNESS if c in part}
        step = {c: abs(missing[c] - previous_missing[c]) for c in missing} if previous_missing else {}
        dq = [c for c in ref.columns if c not in MISSINGNESS
              and float(part[c].isna().mean()) - ref.train_missing_rate.get(c, 0.0) >= DQ_STEP]
        out.append({
            "window": index, "events": int(len(part)),
            "status": level(top[0][1]) if top else "ok",
            "max_feature": top[0][0] if top else None, "max_psi": round(top[0][1], 6) if top else None,
            "alarm_features": [k for k, v in top if v >= ALARM],
            "warn_features": [k for k, v in top if WARN <= v < ALARM],
            "skipped_low_observed": result["skipped_low_observed"],
            "missing_rate": missing,
            "missingness_shift": [c for c, d in step.items() if d >= MISSING_STEP],
            "data_quality_columns": dq,
            "psi": {k: round(v, 6) for k, v in sorted(psi.items())},
        })
        previous_missing = missing
    return out


def operational_kpis(accepted: int, traces: List[Optional[Dict[str, Any]]], alerts: List[Dict[str, Any]],
                     first_action_ms: Dict[str, Optional[int]], action_types: Dict[str, List[str]]) -> Dict[str, Any]:
    states: Dict[str, int] = {}
    pred_error_not_flagged = 0
    for t in traces:
        state = (t or {}).get("state", "missing")
        states[state] = states.get(state, 0) + 1
        pred = (t or {}).get("prediction") or {}
        if pred.get("status") == "error" and state == "not_flagged":
            pred_error_not_flagged += 1
    priority, brief = {}, {}
    for a in alerts:
        priority[a["priority"]] = priority.get(a["priority"], 0) + 1
        brief[a["brief_status"]] = brief.get(a["brief_status"], 0) + 1
    unscored = priority.get("Unscored", 0)
    flagged = len(alerts) - unscored
    done = brief.get("ready", 0) + brief.get("failed", 0)
    latencies = sorted(v - a["created_at_ms"] for a in alerts
                       if (v := first_action_ms.get(a["alert_id"])) is not None)
    actioned = [aid for aid, types in action_types.items() if types]
    fp = [aid for aid in actioned if "false_positive" in action_types[aid]]

    def quantile(q):
        return None if not latencies else latencies[min(len(latencies) - 1, int(q * (len(latencies) - 1) + 0.5))]

    return {
        "accepted_events": accepted, "event_states": dict(sorted(states.items())),
        "prediction_error_but_not_flagged": pred_error_not_flagged,
        "alerts": len(alerts), "alerts_by_priority": dict(sorted(priority.items())),
        "alerts_by_brief_status": dict(sorted(brief.items())),
        "unscored_rate": round(unscored / accepted, 6) if accepted else None,
        "flag_rate": round(flagged / accepted, 6) if accepted else None,
        "brief_failure_rate": round(brief.get("failed", 0) / done, 6) if done else None,
        "brief_pending": brief.get("pending", 0),
        "time_to_first_action_ms": {"n": len(latencies), "median": quantile(0.5), "p90": quantile(0.9)},
        "actioned_alerts": len(actioned), "analyst_false_positive": len(fp),
        "analyst_false_positive_rate": round(len(fp) / len(actioned), 6) if actioned else None,
    }


# --- 2. Parity và shadow (không nhãn) -----------------------------------------------------
def score_events(predict: Callable[[dict], dict], events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [predict(json.loads(json.dumps(e))) for e in events]


def parity(served: List[Optional[Dict[str, Any]]], rescored: List[Dict[str, Any]]) -> Dict[str, Any]:
    compared, max_diff, binary_mismatch, status_mismatch = 0, 0.0, 0, 0
    for s, r in zip(served, rescored):
        if not s or s.get("status") != "success":
            continue
        if r.get("status") != "success":
            status_mismatch += 1
            continue
        compared += 1
        max_diff = max(max_diff, abs(float(s["score"]) - float(r["score"])))
        binary_mismatch += int(int(s["binary_prediction"]) != int(r["binary_prediction"]))
    return {"compared": compared, "max_abs_score_diff": max_diff, "binary_mismatch": binary_mismatch,
            "status_mismatch": status_mismatch,
            "passed": compared > 0 and max_diff <= PARITY_TOL and binary_mismatch == 0 and status_mismatch == 0}


def _rank(values: List[float]) -> np.ndarray:
    return pd.Series(values, dtype=float).rank(method="average").to_numpy()


def shadow(served: List[Optional[Dict[str, Any]]], candidate: List[Dict[str, Any]]) -> Dict[str, Any]:
    pairs = [(s, c) for s, c in zip(served, candidate)
             if s and s.get("status") == "success" and c.get("status") == "success"]
    table = {"both_flag": 0, "production_only": 0, "candidate_only": 0, "neither": 0}
    for s, c in pairs:
        ps, pc = int(s["binary_prediction"]), int(c["binary_prediction"])
        key = "both_flag" if ps and pc else "production_only" if ps else "candidate_only" if pc else "neither"
        table[key] += 1
    rho = None
    if len(pairs) >= 3:
        a, b = _rank([s["score"] for s, _ in pairs]), _rank([c["score"] for _, c in pairs])
        if a.std() > 0 and b.std() > 0:
            rho = round(float(np.corrcoef(a, b)[0, 1]), 6)
    n = len(pairs)
    return {"compared": n, "candidate_errors": sum(c.get("status") != "success" for c in candidate),
            "agreement": table, "agreement_rate": round((table["both_flag"] + table["neither"]) / n, 6) if n else None,
            "production_flagged": table["both_flag"] + table["production_only"],
            "candidate_flagged": table["both_flag"] + table["candidate_only"], "spearman_score": rho}


# --- 3. Evaluator (có nhãn, tách riêng) ---------------------------------------------------
def read_ground_truth(path: Path) -> Dict[str, int]:
    with Path(path).open(newline="", encoding="utf-8") as stream:
        return {(r["run_id"], r["event_id"]): int(r["label"]) for r in csv.DictReader(stream)}


def period_of_stime(value: Any) -> str:
    """P1/P2 theo ngày UTC của stime (giây epoch); trống hoặc không đọc được là unknown."""
    try:
        seconds = float(str(value).strip())
    except (TypeError, ValueError):
        return "unknown"
    if not math.isfinite(seconds):
        return "unknown"
    return "P1" if seconds < PERIOD_BOUNDARY_EPOCH else "P2"


def read_evaluator_periods(path: Path) -> Dict[Any, str]:
    """Đợt ghi theo (run_id, event_id) từ cột stime của ground truth (chỉ evaluator đọc file này)."""
    with Path(path).open(newline="", encoding="utf-8") as stream:
        return {(r["run_id"], r["event_id"]): period_of_stime(r.get("stime")) for r in csv.DictReader(stream)}


def wilson(successes: int, total: int, z: float = 1.959963984540054) -> Optional[List[float]]:
    if total <= 0:
        return None
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return [round(max(0.0, centre - half), 6), round(min(1.0, centre + half), 6)]


def fpr_by_period(labels: Dict[Any, int], periods: Dict[Any, str],
                  predicted: Dict[Any, Optional[int]]) -> Dict[str, Any]:
    """FPR theo đợt ghi; benign không có prediction tính là không gắn cờ và vẫn trong mẫu số."""
    out: Dict[str, Any] = {}
    for per in PERIODS:
        keys = [k for k in labels if periods.get(k, "unknown") == per]
        benign = [k for k in keys if labels[k] == 0]
        attacks = [k for k in keys if labels[k] == 1]
        fp = sum(1 for k in benign if predicted.get(k) == 1)
        tp = sum(1 for k in attacks if predicted.get(k) == 1)
        missing = sum(1 for k in benign if predicted.get(k) is None)
        scored = len(benign) - missing
        out[per] = {"rows": len(keys), "attacks": len(attacks), "benign": len(benign), "fp": fp, "tp": tp,
                    "benign_no_prediction": missing, "evaluable": bool(benign),
                    "fpr": round(fp / len(benign), 6) if benign else None,
                    "fpr_wilson_95": wilson(fp, len(benign)),
                    "fpr_scored_only": round(fp / scored, 6) if scored else None,
                    "recall": round(tp / len(attacks), 6) if attacks else None}
    return out


def confusion(labels: Dict[Any, int], predicted: Dict[Any, Optional[int]]) -> Dict[str, Any]:
    """Event không có dự đoán (Unscored, không được nhận) tính là không phát hiện; mẫu số đủ."""
    tp = fp = fn = tn = missing = 0
    for key, y in labels.items():
        p = predicted.get(key)
        if p is None:
            missing += 1
            p = 0
        tp += int(y == 1 and p == 1); fp += int(y == 0 and p == 1)
        fn += int(y == 1 and p == 0); tn += int(y == 0 and p == 0)
    return {"events": len(labels), "attacks": tp + fn, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "no_prediction_counted_as_negative": missing,
            "precision": round(tp / (tp + fp), 6) if tp + fp else None,
            "recall": round(tp / (tp + fn), 6) if tp + fn else None}


# --- Báo cáo ------------------------------------------------------------------------------
def summary_markdown(report: Dict[str, Any]) -> str:
    lines = ["# Giám sát online và shadow (online-monitor.v1)", "",
             f"- Commit: `{report.get('commit', '?')}`. Model đang chạy: `{report['production']['model_version']}` "
             f"(ngưỡng {report['production']['threshold']}). Candidate: {report['candidate'].get('model_version') or report['candidate'].get('status')}.",
             "- Monitor và shadow không nhận nhãn; evaluator đọc nhãn riêng. Cohort demo từ validation: số chỉ mô tả.", ""]
    for name, c in report["cohorts"].items():
        k = c["kpis"]
        lines += [f"## Cohort `{name}` (run `{c['run_id']}`)", "",
                  f"- Gửi {c['sent']}, nhận {c['accepted']}. Trạng thái event: {k['event_states']}.",
                  f"- Alert {k['alerts']} {k['alerts_by_priority']}; brief {k['alerts_by_brief_status']}; "
                  f"tỷ lệ gắn cờ {k['flag_rate']}, Unscored {k['unscored_rate']}, brief lỗi {k['brief_failure_rate']}.",
                  f"- Thời gian tới hành động đầu tiên (ms): {k['time_to_first_action_ms']}; analyst đánh dấu FP "
                  f"{k['analyst_false_positive']}/{k['actioned_alerts']}.",
                  f"- ML lỗi mà vẫn Not flagged: {k['prediction_error_but_not_flagged']}.",
                  f"- Parity (chấm lại bằng bundle đang chạy): {c['parity']}.",
                  f"- Shadow: {c['shadow']}.", "",
                  "| Cửa sổ | Event | Status | PSI lớn nhất | Alarm | Bỏ qua (ít giá trị) | Đổi tỷ lệ thiếu | Chất lượng dữ liệu |",
                  "|---:|---:|---|---|---|---|---|---|"]
        for w in c["drift_windows"]:
            lines.append(f"| {w['window']} | {w['events']} | {w['status']} | {w['max_feature']} {w['max_psi']} | "
                         f"{', '.join(w['alarm_features']) or '-'} | {', '.join(w['skipped_low_observed']) or '-'} | "
                         f"{', '.join(w['missingness_shift']) or '-'} | {', '.join(w['data_quality_columns']) or '-'} |")
        if c.get("evaluation"):
            lines += ["", "Evaluator (nhãn, mô tả):", ""]
            for model, m in c["evaluation"].items():
                if model != "fpr_by_period":
                    lines.append(f"- {model}: {m}")
            by_period = c["evaluation"].get("fpr_by_period")
            if by_period:
                lines += ["", "FPR theo đợt ghi (stime phía evaluator; benign không có prediction tính là không gắn cờ):",
                          "", "| Model | Đợt | Benign | FP | FPR | Wilson 95% | Benign thiếu prediction | Attack | Recall |",
                          "|---|---|---:|---:|---|---|---:|---:|---|"]
                for model, per in by_period.items():
                    for name in PERIODS:
                        m = per.get(name) or {}
                        lines.append(f"| {model} | {name} | {m.get('benign')} | {m.get('fp')} | {m.get('fpr')} | "
                                     f"{m.get('fpr_wilson_95')} | {m.get('benign_no_prediction')} | {m.get('attacks')} | "
                                     f"{m.get('recall')} |")
        lines.append("")
    if {"demo", "shifted"} <= set(report["cohorts"]):
        lines += ["## PSI các cột bị nhân: demo so với shifted (mô tả, không phải luật)", "",
                  "| Cửa sổ | " + " | ".join(SHIFT_COLUMNS) + " |", "|---:|" + "---|" * len(SHIFT_COLUMNS)]
        pairs = zip(report["cohorts"]["demo"]["drift_windows"], report["cohorts"]["shifted"]["drift_windows"])
        for d, s in pairs:
            cells = [f"{d['psi'].get(c, '-')} / {s['psi'].get(c, '-')}" for c in SHIFT_COLUMNS]
            lines.append(f"| {d['window']} | " + " | ".join(cells) + " |")
        lines.append("")
    lines += ["## Acceptance khai báo trước", ""]
    lines += [f"- {k}: {v}" for k, v in report["acceptance"].items()]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("reference")
    r.add_argument("--dataset-root", type=Path, required=True)
    r.add_argument("--output", type=Path, required=True)
    s = sub.add_parser("shift")
    s.add_argument("--replay", type=Path, required=True)
    s.add_argument("--output-root", type=Path, required=True)
    s.add_argument("--run-id", required=True)
    a = p.parse_args(argv)
    if a.cmd == "reference":
        if a.output.exists():
            p.error("output đã tồn tại; không ghi đè")
        a.output.parent.mkdir(parents=True, exist_ok=True)
        a.output.write_text(json.dumps(build_reference(a.dataset_root), indent=1) + "\n")
        print(a.output.name, sha256(a.output))
    else:
        print(json.dumps(shift_cohort(a.replay, a.output_root, a.run_id), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
