"""Monitor online v2 chạy liên tục (protocol data/protocols/online-monitor.v2.json).

Đọc event đã nhận qua ``GET /api/v1/runs/{run_id}/events`` (feature lấy từ sản phẩm), tự dựng reference từ
500 event ``not_flagged`` đầu run, rồi đo mỗi cửa sổ 250 event ngay khi đủ: PSI, cảnh báo tỷ lệ thiếu của ba
cột FTP/HTTP so với reference, chất lượng dữ liệu, alarm PSI kéo dài hai cửa sổ. Không dùng nhãn.

Nếu có ``evaluation/reports/v1.0.0-A-monitor-psi-recal/thresholds.v3.json`` (protocol online-monitor.v3,
hiệu chỉnh theo cửa sổ null) thì mỗi cửa sổ có thêm khối ``v3`` với ba kênh tách riêng: drift (40 feature,
không có ba cột FTP/HTTP), capture_trace (tỷ lệ thiếu ba cột FTP/HTTP) và data_quality. Các trường v2 giữ nguyên.

Nếu có ``thresholds.ttl.v1.json`` và ``ttl-support.v1.json`` trong ``evaluation/reports/v1.0.0-A-monitor-ttl-drift/``
(protocol ttl-drift.v1) thì mỗi cửa sổ có thêm khối ``ttl_drift`` riêng (kênh drift TTL không cần nhãn); khối v2/v3
không đổi. Khi đó có thêm run mô tả ``ttl_shift``: bản sao cohort control với sttl/dttl -1 từ event index 1000.

Sau khi chạy, mỗi run có thêm file trạng thái ``status/monitor-status.<run>.json`` (schema monitor-status.v1,
``evaluation/monitor_status.py``) để dashboard đọc.

Chạy trong CI (dựng server, gửi cohort control và shift qua simulator, monitor poll song song):
    python -m evaluation.monitor_live --output-dir OUT
"""
from __future__ import annotations

import argparse
import json
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

import pandas as pd

from evaluation import monitor_calibration as mc
from evaluation import monitor_status as ms
from evaluation import monitor_ttl_drift as mtd
from evaluation import online_monitor as om

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "data/protocols/online-monitor.v2.json"
COHORTS = ROOT / "data/fixtures/unsw-v2-monitor"
REFERENCE_SIZE = 500
WINDOW = 250
MISSING_ALERT = 0.20
DQ_STEP = 0.20
PAGE = 500
FTP_HTTP = om.MISSINGNESS
TTL_SHIFT_RUN, TTL_SHIFT_START, TTL_SHIFT = "monitor-control-ttl-shift", 1000, -1
SNAPSHOT_VERSION = 1


def is_flagged(state: Any) -> bool:
    """Event có alert từ prediction thành công (không gồm unscored/processing/not_flagged)."""
    state = str(state or "")
    return state.startswith(mtd.FLAGGED_STATES_PREFIX) or state == "internal_error"


class LiveMonitor:
    """Nhận từng item của API theo thứ tự lưu; trả báo cáo cửa sổ khi đủ event."""

    def __init__(self, columns: List[str], reference_size: int = REFERENCE_SIZE, window: int = WINDOW,
                 thresholds: Optional[Dict[str, Any]] = None, ttl: Optional[Dict[str, Any]] = None):
        self.columns = list(columns)
        self.thresholds = thresholds
        self.ttl = ttl if ttl and all(c in self.columns for c in ("state", *mtd.TTL)) else None
        self._ttl_reference: Optional[om.FrozenReference] = None
        self._buffer_states: List[bool] = []
        self._buffer_flagged: List[bool] = []
        self.reference_size, self.window = reference_size, window
        self.seen = 0
        self.warmup_skipped: Dict[str, int] = {}
        self._ref_rows: List[Dict[str, Any]] = []
        self.reference: Optional[om.FrozenReference] = None
        self.reference_missing: Dict[str, float] = {}
        self.reference_end_index: Optional[int] = None
        self._buffer: List[Dict[str, Any]] = []
        self._buffer_start: Optional[int] = None
        self.windows: List[Dict[str, Any]] = []
        self.features_by_event: Dict[str, Dict[str, Any]] = {}

    def _row(self, item: Dict[str, Any]) -> Dict[str, Any]:
        features = item.get("features") or {}
        if om.FORBIDDEN & {str(k).lower() for k in features}:
            raise ValueError("API trả trường nhãn/định danh trong features")
        return {c: features.get(c) for c in self.columns}

    def _frame(self, rows: List[Dict[str, Any]]) -> pd.DataFrame:
        frame = pd.DataFrame(rows, columns=self.columns)
        for col in self.columns:
            if col not in om.CATEGORICAL:
                frame[col] = pd.to_numeric(frame[col], errors="coerce")
        return frame

    def feed(self, item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        index = self.seen
        self.seen += 1
        row = self._row(item)
        self.features_by_event[item["event_id"]] = item.get("features") or {}
        if self.reference is None:
            if item.get("state") == "not_flagged":
                self._ref_rows.append(row)
            else:
                state = str(item.get("state"))
                self.warmup_skipped[state] = self.warmup_skipped.get(state, 0) + 1
            if len(self._ref_rows) == self.reference_size:
                self._freeze_reference(index)
            return None
        if self._buffer_start is None:
            self._buffer_start = index
        self._buffer.append(row)
        self._buffer_states.append(item.get("state") == "not_flagged")
        self._buffer_flagged.append(is_flagged(item.get("state")))
        if len(self._buffer) < self.window:
            return None
        report = self._evaluate(self._buffer, self._buffer_start)
        self._buffer, self._buffer_start, self._buffer_states, self._buffer_flagged = [], None, [], []
        return report

    def _freeze_reference(self, index: int) -> None:
        frame = self._frame(self._ref_rows)
        self.reference = om.FrozenReference.build(frame)
        self.reference_missing = {c: float(frame[c].isna().mean()) for c in self.columns}
        self.reference_end_index = index
        if self.ttl:
            self._ttl_reference = mtd.ttl_reference(frame)

    def snapshot(self) -> Dict[str, Any]:
        """Trạng thái đủ để dựng lại monitor ở lần chạy sau (``evaluation/monitor_follow.py --once``).

        Gồm hàng reference (tối đa ``reference_size``), cửa sổ đang gom và báo cáo các cửa sổ đã chấm. Không gồm
        ``features_by_event`` (chỉ dùng kiểm parity trong CI). Bins của reference dựng lại từ đúng các hàng đã lưu.
        """
        return {"snapshot_version": SNAPSHOT_VERSION, "columns": list(self.columns),
                "reference_size": self.reference_size, "window": self.window, "seen": self.seen,
                "warmup_skipped": dict(self.warmup_skipped), "ref_rows": list(self._ref_rows),
                "reference_end_index": self.reference_end_index, "buffer": list(self._buffer),
                "buffer_start": self._buffer_start, "buffer_states": list(self._buffer_states),
                "buffer_flagged": list(self._buffer_flagged), "windows": list(self.windows)}

    @classmethod
    def restore(cls, snap: Dict[str, Any], thresholds: Optional[Dict[str, Any]] = None,
                ttl: Optional[Dict[str, Any]] = None) -> "LiveMonitor":
        """Dựng lại từ ``snapshot()``; ngưỡng truyền lại như lúc tạo (không lưu trong snapshot)."""
        if snap.get("snapshot_version") != SNAPSHOT_VERSION:
            raise ValueError("snapshot LiveMonitor khác phiên bản")
        monitor = cls(list(snap["columns"]), int(snap["reference_size"]), int(snap["window"]),
                      thresholds=thresholds, ttl=ttl)
        monitor.seen = int(snap["seen"])
        monitor.warmup_skipped = {str(k): int(v) for k, v in snap["warmup_skipped"].items()}
        monitor._ref_rows = [dict(r) for r in snap["ref_rows"]]
        monitor._buffer = [dict(r) for r in snap["buffer"]]
        monitor._buffer_start = snap["buffer_start"]
        monitor._buffer_states = [bool(x) for x in snap["buffer_states"]]
        monitor._buffer_flagged = [bool(x) for x in snap["buffer_flagged"]]
        monitor.windows = list(snap["windows"])
        if snap["reference_end_index"] is not None:
            if len(monitor._ref_rows) != monitor.reference_size:
                raise ValueError("snapshot LiveMonitor: reference đã đóng nhưng thiếu hàng reference")
            monitor._freeze_reference(int(snap["reference_end_index"]))
        return monitor

    def _evaluate(self, rows: List[Dict[str, Any]], start: int) -> Dict[str, Any]:
        frame = self._frame(rows)
        result = self.reference.psi(frame)
        psi = result["psi"]
        top = sorted(psi.items(), key=lambda kv: kv[1], reverse=True)
        missing = {c: round(float(frame[c].isna().mean()), 4) for c in FTP_HTTP if c in frame}
        missing_alert = [c for c in missing if abs(missing[c] - self.reference_missing.get(c, 0.0)) >= MISSING_ALERT]
        dq = [c for c in self.columns if c not in FTP_HTTP
              and float(frame[c].isna().mean()) - self.reference_missing.get(c, 0.0) >= DQ_STEP]
        alarm = [k for k, v in top if v >= om.ALARM]
        previous = self.windows[-1]["alarm_features"] if self.windows else []
        report = {
            "window": len(self.windows), "start_index": start, "end_index": start + len(rows) - 1,
            "events": len(rows), "status": om.level(top[0][1]) if top else "ok",
            "max_feature": top[0][0] if top else None, "max_psi": round(top[0][1], 6) if top else None,
            "alarm_features": alarm, "warn_features": [k for k, v in top if om.WARN <= v < om.ALARM],
            "persistent_alarm_features": sorted(set(alarm) & set(previous)),
            "skipped_low_observed": result["skipped_low_observed"],
            "missing_rate": missing, "reference_missing_rate": {c: round(self.reference_missing.get(c, 0.0), 4)
                                                                for c in FTP_HTTP},
            "missingness_alert": missing_alert, "data_quality_columns": dq,
            "psi": {k: round(v, 6) for k, v in sorted(psi.items())},
        }
        if self.thresholds:
            stats = mc.window_stats({"ref": self.reference, "missing": self.reference_missing}, frame,
                                    self._buffer_states[:len(rows)])
            report["v3"] = {**mc.evaluate(stats, self.thresholds), "not_flagged_events": stats["not_flagged_events"]}
        if self.ttl and self._ttl_reference is not None:
            feats = mtd.window_features(frame, self.ttl["support"], self._ttl_reference,
                                        self._buffer_flagged[:len(rows)])
            report["ttl_drift"] = mtd.evaluate(feats, self.ttl["thresholds"])
        self.windows.append(report)
        return report

    def summary(self) -> Dict[str, Any]:
        return {"events_seen": self.seen, "reference_size": self.reference_size, "window": self.window,
                "reference_ready": self.reference is not None, "reference_end_index": self.reference_end_index,
                "warmup_skipped_by_state": self.warmup_skipped,
                "trailing_events_not_in_window": len(self._buffer), "windows": self.windows}


def manifest_sha256(prod_setup: Dict[str, Any]) -> Optional[str]:
    """sha256 của manifest.json của bundle production (None nếu bundle không có manifest)."""
    manifest = Path(prod_setup.get("bundle_path") or ROOT / str(prod_setup.get("bundle_dir"))) / "manifest.json"
    return om.sha256(manifest) if manifest.is_file() else None


def poll_run(get_page: Callable[[Optional[str]], Dict[str, Any]], monitor: LiveMonitor, expected: int,
             timeout: float = 600, interval: float = 0.5, on_window: Optional[Callable] = None) -> Dict[str, Any]:
    """Poll API tới khi thấy ``expected`` event; giữ cursor của trang chưa đầy để đọc tiếp khi có event mới."""
    cursor: Optional[str] = None
    seen_ids = set()
    lag_ms: List[int] = []
    deadline = time.monotonic() + timeout
    while len(seen_ids) < expected and time.monotonic() < deadline:
        page = get_page(cursor)
        fresh = [item for item in page["items"] if item["event_id"] not in seen_ids]
        now_ms = int(time.time() * 1000)
        for item in fresh:
            seen_ids.add(item["event_id"])
            if item.get("received_at_ms"):
                lag_ms.append(now_ms - int(item["received_at_ms"]))
            report = monitor.feed(item)
            if report and on_window:
                on_window(report)
        if page.get("next_cursor"):
            cursor = page["next_cursor"]
        elif not fresh:
            time.sleep(interval)
    lag_ms.sort()
    return {"events_read": len(seen_ids), "expected": expected, "complete": len(seen_ids) >= expected,
            "poll_lag_ms": {"n": len(lag_ms), "median": lag_ms[len(lag_ms) // 2] if lag_ms else None,
                            "p90": lag_ms[int(len(lag_ms) * 0.9)] if lag_ms else None}}


def feature_parity(sent: Iterable[Dict[str, Any]], read: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    compared, mismatched, missing = 0, [], []
    for event in sent:
        got = read.get(event["event_id"])
        if got is None:
            missing.append(event["event_id"])
            continue
        compared += 1
        expected = json.loads(json.dumps(event["features"], sort_keys=True))
        if json.loads(json.dumps(got, sort_keys=True)) != expected:
            mismatched.append(event["event_id"])
    return {"compared": compared, "mismatched": len(mismatched), "missing": len(missing),
            "examples": (mismatched + missing)[:5], "passed": compared > 0 and not mismatched and not missing}


def acceptance(control: Dict[str, Any], shift: Dict[str, Any], switch_index: int,
               parity_ok: bool) -> Dict[str, Any]:
    control_alerts = [w["window"] for w in control["windows"] if w["missingness_alert"]]
    after = [w for w in shift["windows"] if w["start_index"] >= switch_index]
    a3 = bool(after) and all(set(FTP_HTTP) <= set(w["missingness_alert"]) for w in after)
    alerted = [w for w in shift["windows"] if w["missingness_alert"]]
    first = alerted[0] if alerted else None
    latency = (first["end_index"] - switch_index + 1) if first else None
    a4 = bool(first) and first["start_index"] >= switch_index - WINDOW and latency is not None \
        and latency <= 2 * WINDOW
    return {
        "A1_feature_parity_api_vs_payload": parity_ok,
        "A2_control_no_missingness_alert": not control_alerts,
        "A3_shift_all_post_switch_windows_alert_all_three": a3,
        "A4_shift_first_alert_timely_not_early": a4,
        "details": {"control_windows_with_missingness_alert": control_alerts,
                    "shift_windows_fully_after_switch": [w["window"] for w in after],
                    "shift_first_alert_window": first["window"] if first else None,
                    "detection_latency_events_after_switch": latency, "switch_index": switch_index},
    }


def descriptive(control: Dict[str, Any], shift: Dict[str, Any], switch_index: int) -> Dict[str, Any]:
    windows = control["windows"]
    after = [w for w in shift["windows"] if w["start_index"] >= switch_index]
    top: Dict[str, float] = {}
    for w in after:
        for k, v in w["psi"].items():
            top[k] = max(top.get(k, 0.0), v)
    return {
        "control_windows": len(windows),
        "control_psi_alarm_windows": sum(w["status"] == "alarm" for w in windows),
        "control_psi_warn_windows": sum(w["status"] == "warn" for w in windows),
        "control_persistent_alarm_windows": sum(bool(w["persistent_alarm_features"]) for w in windows),
        "shift_post_switch_top_psi": dict(sorted(top.items(), key=lambda kv: -kv[1])[:8]),
    }


def descriptive_v3(control: Dict[str, Any], shift: Dict[str, Any], switch_index: int,
                   thresholds: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Ngưỡng v3 áp vào hai run CI (mô tả; cohort trộn V_A và V_B nên không độc lập với calibration)."""
    if not thresholds:
        return None
    cw = [w for w in control["windows"] if "v3" in w]
    after = [w for w in shift["windows"] if "v3" in w and w["start_index"] >= switch_index]
    before = [w for w in shift["windows"] if "v3" in w and w["end_index"] < switch_index]
    count = lambda ws, k: sum(bool(w["v3"][k]) for w in ws)
    return {"thresholds": {k: thresholds.get(k) for k in ("variant", "drift_threshold", "missing_threshold", "dq_step")},
            "control_windows": len(cw), "control_any_alarm": count(cw, "any_alarm"),
            "control_drift_alarm": count(cw, "drift_alarm"), "control_capture_trace_alarm": count(cw, "capture_trace_alarm"),
            "shift_pre_switch_windows": len(before), "shift_pre_switch_any_alarm": count(before, "any_alarm"),
            "shift_post_switch_windows": len(after), "shift_post_switch_any_alarm": count(after, "any_alarm"),
            "shift_post_switch_drift_alarm": count(after, "drift_alarm"),
            "shift_post_switch_capture_trace_alarm": count(after, "capture_trace_alarm")}


def descriptive_ttl(runs: Dict[str, Any], switch_index: int, ttl: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Kênh ttl_drift (ttl-drift.v1) trên các run CI (mô tả; cohort trộn V_A và V_B)."""
    if not ttl:
        return None

    def count(windows):
        ws = [w for w in windows if "ttl_drift" in w]
        return {"windows": len(ws), "alarm": sum(w["ttl_drift"]["alarm"] for w in ws),
                "alarm_windows": [w["window"] for w in ws if w["ttl_drift"]["alarm"]]}

    out: Dict[str, Any] = {"thresholds_file": ttl.get("thresholds_file"),
                           "control": count(runs["control"]["monitor"]["windows"]),
                           "shift_bytes_ftp_cohort": count(runs["shift"]["monitor"]["windows"])}
    if "ttl_shift" in runs:
        windows = runs["ttl_shift"]["monitor"]["windows"]
        sw = runs["ttl_shift"]["switch_event_index"]
        out["ttl_shift"] = {"switch_event_index": sw, "shift": TTL_SHIFT,
                            "before": count([w for w in windows if w["end_index"] < sw]),
                            "after": count([w for w in windows if w["start_index"] >= sw]),
                            "straddle": count([w for w in windows if w["start_index"] < sw <= w["end_index"]])}
    return out


def summary_markdown(report: Dict[str, Any]) -> str:
    acc = report["acceptance"]
    lines = ["# Monitor online v2: chạy liên tục, reference từ luồng bình thường đầu run", "",
             f"Protocol `{report['protocol']}` (sha256 `{report['protocol_sha256']}`), commit `{report['commit']}`.", "",
             "| Điều kiện khai báo trước | Kết quả |", "|---|---|"]
    for key, value in acc.items():
        if key != "details":
            lines.append(f"| {key} | {'đạt' if value else 'không đạt'} |")
    d = acc["details"]
    lines += ["", f"Độ trễ phát hiện ở run shift: {d['detection_latency_events_after_switch']} event sau điểm chuyển "
              f"(event index {d['switch_index']}).", ""]
    for name in ("control", "shift"):
        run = report["runs"][name]
        lines += [f"## Run {name}", "",
                  f"Reference đóng ở event index {run['monitor']['reference_end_index']}; bỏ qua lúc khởi động: "
                  f"{run['monitor']['warmup_skipped_by_state']}; độ trễ poll median {run['poll']['poll_lag_ms']['median']} ms.", "",
                  "| Cửa sổ | Event | PSI | Feature max | PSI max | Alarm kéo dài | Tỷ lệ thiếu FTP/HTTP | Cảnh báo thiếu |",
                  "|---:|---|---|---|---:|---|---|---|"]
        for w in run["monitor"]["windows"]:
            miss = ", ".join(f"{k}={v}" for k, v in w["missing_rate"].items())
            lines.append(f"| {w['window']} | {w['start_index']}-{w['end_index']} | {w['status']} | {w['max_feature']} | "
                         f"{w['max_psi']} | {', '.join(w['persistent_alarm_features']) or '-'} | {miss} | "
                         f"{', '.join(w['missingness_alert']) or '-'} |")
        lines.append("")
    desc = report["descriptive"]
    lines += ["## Mô tả (không phải điều kiện đạt)", "",
              f"- Run control: {desc['control_psi_alarm_windows']}/{desc['control_windows']} cửa sổ PSI alarm, "
              f"{desc['control_psi_warn_windows']} warn, {desc['control_persistent_alarm_windows']} cửa sổ có alarm kéo dài.",
              f"- PSI cao nhất sau điểm chuyển ở run shift: {desc['shift_post_switch_top_psi']}.", ""]
    v3 = report.get("descriptive_v3")
    if v3:
        lines += ["## Ngưỡng v3 hiệu chỉnh theo cửa sổ null (mô tả)", "",
                  f"Ngưỡng: {v3['thresholds']}.", "",
                  f"- Run control: any_alarm {v3['control_any_alarm']}/{v3['control_windows']} cửa sổ "
                  f"(drift {v3['control_drift_alarm']}, capture_trace {v3['control_capture_trace_alarm']}).",
                  f"- Run shift trước điểm chuyển: any_alarm {v3['shift_pre_switch_any_alarm']}/{v3['shift_pre_switch_windows']}.",
                  f"- Run shift sau điểm chuyển: any_alarm {v3['shift_post_switch_any_alarm']}/{v3['shift_post_switch_windows']} "
                  f"(drift {v3['shift_post_switch_drift_alarm']}, capture_trace {v3['shift_post_switch_capture_trace_alarm']}).", ""]
        for name in ("control", "shift"):
            lines += [f"| {name}: cửa sổ | drift stat | drift | feature | capture_trace | not_flagged |", "|---:|---:|---|---|---|---:|"]
            for w in report["runs"][name]["monitor"]["windows"]:
                if "v3" not in w:
                    continue
                x = w["v3"]
                lines.append(f"| {w['window']} | {x['drift_statistic']} | {x['drift_alarm']} | "
                             f"{', '.join(x['drift_features'][:3]) or '-'} | {', '.join(x['capture_trace_columns']) or '-'} | "
                             f"{x['not_flagged_events']} |")
            lines.append("")
    ttl = report.get("descriptive_ttl")
    if ttl:
        lines += ["## Kênh ttl_drift (ttl-drift.v1, mô tả)", "",
                  f"Ngưỡng: `{ttl['thresholds_file']}`. Run control: {ttl['control']['alarm']}/{ttl['control']['windows']} "
                  f"cửa sổ alarm. Run shift (bytes/FTP-HTTP): {ttl['shift_bytes_ftp_cohort']['alarm']}/"
                  f"{ttl['shift_bytes_ftp_cohort']['windows']}."]
        if "ttl_shift" in ttl:
            t = ttl["ttl_shift"]
            lines.append(f"Run ttl_shift (sttl/dttl {t['shift']:+d} từ event {t['switch_event_index']}): trước "
                         f"{t['before']['alarm']}/{t['before']['windows']}, giáp {t['straddle']['alarm']}/"
                         f"{t['straddle']['windows']}, sau {t['after']['alarm']}/{t['after']['windows']}.")
        lines += ["", "| run: cửa sổ | Event | ttl_drift | Đặc trưng alarm | oos_triple | psi_sttl | flagged |",
                  "|---|---|---|---|---:|---:|---:|"]
        for name in ("control", "shift", "ttl_shift"):
            if name not in report["runs"]:
                continue
            for w in report["runs"][name]["monitor"]["windows"]:
                if "ttl_drift" not in w:
                    continue
                x = w["ttl_drift"]
                lines.append(f"| {name}: {w['window']} | {w['start_index']}-{w['end_index']} | {x['alarm']} | "
                             f"{', '.join(x['features']) or '-'} | {x['values'].get('oos_triple')} | "
                             f"{x['values'].get('psi_sttl')} | {x['flagged_events']} |")
        lines.append("")
    return "\n".join(lines)


def run(output_dir: Path, commit: str, rate: float = 100.0) -> int:
    from evaluation import online_pipeline as op
    from simulator.events import load_replay
    from simulator.http_replay import simulate

    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Choose a new output directory")
    columns = list(json.loads((ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json")
                              .read_text(encoding="utf-8-sig"))["feature_columns"])
    tokens = {u: secrets.token_urlsafe(24) for u in ("analyst-a", "reader-1", "sim-ingest")}
    thresholds = mc.load_thresholds()
    ttl = mtd.load_live_config()
    # Production theo registry (#188): thiếu/hỏng registry thì ModelSetupError, không dựng server.
    models = op.resolve_models(op.REGISTRY)
    prod_setup = models["production"]
    runs: Dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        port = op.free_port()
        base = f"http://127.0.0.1:{port}"
        log_path = tmp / "server.log"
        with log_path.open("w") as log:
            proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.backend.main:app", "--host", "127.0.0.1",
                                     "--port", str(port)], cwd=ROOT, env=op.server_env(tokens, tmp / "soc.db", port, prod_setup),
                                    stdout=log, stderr=subprocess.STDOUT)
        try:
            op.wait_ready(base, proc)
            api = op.Api(base, tokens)
            plan = [(name, COHORTS / name / "runtime/replay.jsonl") for name in ("control", "shift")]
            if ttl:
                mtd.ttl_shift_cohort(COHORTS / "control/runtime/replay.jsonl", tmp / "ttl-shift", TTL_SHIFT_RUN,
                                     TTL_SHIFT_START, TTL_SHIFT)
                plan.append(("ttl_shift", tmp / "ttl-shift/runtime/replay.jsonl"))
            for name, replay in plan:
                events, manifest, _ = load_replay(replay)
                run_id = events[0]["run_id"]
                monitor = LiveMonitor(columns, thresholds=thresholds, ttl=ttl)

                def get_page(cursor, run_id=run_id):
                    query = f"limit={PAGE}" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else "")
                    status, body = api.call("GET", f"/api/v1/runs/{urllib.parse.quote(run_id)}/events?{query}")
                    if status != 200:
                        raise RuntimeError(f"events list HTTP {status}")
                    return body

                sim_result: Dict[str, Any] = {}
                sender = threading.Thread(target=lambda: sim_result.update(report=simulate(
                    replay, base + "/api/v1/events", tmp / f"sim-{name}", rate=rate, api_key=tokens["sim-ingest"])))
                sender.start()
                accepted_hint = len(events)
                poll = poll_run(get_page, monitor, accepted_hint, timeout=900)
                sender.join()
                accepted = om.accepted_events(events, sim_result["report"])
                parity = feature_parity(accepted, monitor.features_by_event)
                runs[name] = {"run_id": run_id, "sent": len(events), "accepted": len(accepted),
                              "finished_at": ms.utc_timestamp(),
                              "switch_event_index": manifest.get("switch_event_index"), "poll": poll,
                              "feature_parity": parity, "monitor": monitor.summary()}
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
            server_log = log_path.read_text(errors="replace")
    for token in tokens.values():
        server_log = server_log.replace(token, "***")
    switch = runs["shift"]["switch_event_index"]
    parity_ok = all(runs[n]["feature_parity"]["passed"] for n in ("control", "shift"))
    acc = acceptance(runs["control"]["monitor"], runs["shift"]["monitor"], switch, parity_ok)
    report = {"protocol": str(PROTOCOL.relative_to(ROOT)), "protocol_sha256": om.sha256(PROTOCOL), "commit": commit,
              "production": {"source": "registry", "registry": models.get("registry"),
                             "bundle": prod_setup.get("bundle_dir") or "ml/bundle",
                             "model_version": prod_setup.get("model_version"), "threshold": prod_setup.get("threshold"),
                             "manifest_sha256": manifest_sha256(prod_setup)},
              "thresholds_v3": (str(mc.THRESHOLDS.relative_to(ROOT)) if thresholds else None),
              "runs": runs, "acceptance": acc,
              "descriptive": descriptive(runs["control"]["monitor"], runs["shift"]["monitor"], switch),
              "descriptive_v3": descriptive_v3(runs["control"]["monitor"], runs["shift"]["monitor"], switch, thresholds),
              "descriptive_ttl": descriptive_ttl(runs, switch, ttl)}
    output_dir.mkdir(parents=True)
    (output_dir / "monitor-v2-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    (output_dir / "summary.md").write_text(summary_markdown(report))
    (output_dir / "server.log").write_text(server_log)
    # File trạng thái monitor-status.v1 cho dashboard, một file cho mỗi run (ghi nguyên tử).
    for name in runs:
        ms.write_status_atomic(ms.from_report(report, name), output_dir / "status" / f"monitor-status.{name}.json")
    ok = all(v for k, v in acc.items() if k != "details")
    print(json.dumps({k: v for k, v in acc.items() if k != "details"}, ensure_ascii=False))
    return 0 if ok else 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--commit", default="unknown")
    parser.add_argument("--rate", type=float, default=100.0)
    args = parser.parse_args(argv)
    return run(args.output_dir, args.commit, args.rate)


if __name__ == "__main__":
    raise SystemExit(main())
