"""Kiểm luồng phiên trước khi phát: ghép nhiều fixture có tạo dịch capture_trace ngoài ý muốn không.

Kênh ``capture_trace`` của monitor v3 (``data/protocols/online-monitor.v3.json``) so tỷ lệ thiếu của ba cột FTP/HTTP
(``ct_flw_http_mthd``, ``is_ftp_login``, ``ct_ftp_cmd``) giữa cửa sổ 250 event và reference 500 event ``not_flagged``
đầu run. Hai đợt ghi của UNSW-NB15 mã hóa ba cột này khác nhau (P1 22/01: không thiếu; P2 17-18/02: gần như luôn
thiếu). Ghép fixture khác đợt vào một run (vd ``unsw-v2-demo-val`` thuộc P2 rồi ``unsw-v2-monitor/shift`` bắt đầu bằng
1.000 event P1) tạo một dịch đợt ghi thật ở chỗ nối, và kênh capture_trace báo đúng dịch đó. Kịch bản muốn luồng
"sạch" trước đoạn dịch có chủ đích thì phải chạy kiểm này trước khi phát.

Ngưỡng là ``missing_threshold`` đã khóa trong ``thresholds.v3.json`` (đọc qua ``monitor_calibration.load_thresholds``),
không chỉnh ở đây. Luật cửa sổ giống ``monitor_live.LiveMonitor``: reference là ``reference_size`` event
``not_flagged`` đầu tiên (event bị gắn cờ trong lúc khởi động bị bỏ khỏi reference nhưng vẫn tính vị trí), rồi các
cửa sổ ``window`` event liên tiếp (mọi trạng thái). Không có trạng thái (trước khi chạy model) thì coi mọi event là
``not_flagged``; ranh giới cửa sổ khi đó lệch so với phiên thật nhưng dịch đợt ghi (D khoảng 0,9 so với ngưỡng 0,15)
vẫn lộ rõ. Không đọc nhãn, không dùng test split.

Tái hiện cửa sổ monitor của một phiên (trạng thái từ model production chấm lại, cùng ngưỡng monitor đã khóa):
    python -m evaluation.monitor_stream_check \\
        --source data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl \\
        --source data/fixtures/unsw-v2-monitor/shift/runtime/replay.jsonl \\
        --ttl-segment 1500 2500 \\
        --bundle ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42 --threshold 0.617296224162088
``--source PATH:START:END`` lấy một lát event ``[START, END)`` của fixture.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from evaluation import monitor_calibration as mc
from evaluation import monitor_live as ml
from evaluation import monitor_ttl_drift as mtd
from evaluation import online_monitor as om

ROOT = Path(__file__).resolve().parents[1]
FTP_HTTP = tuple(om.MISSINGNESS)
SPLIT_MANIFEST = ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json"


def locked_missing_threshold() -> float:
    """Ngưỡng capture_trace đã khóa (protocol v3). Thiếu file ngưỡng là lỗi, không tự đặt giá trị khác."""
    selected = mc.load_thresholds()
    if not selected or selected.get("missing_threshold") is None:
        raise FileNotFoundError("Thiếu missing_threshold trong thresholds.v3.json")
    return float(selected["missing_threshold"])


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _missing_rates(rows: Sequence[Dict[str, Any]]) -> Dict[str, float]:
    n = len(rows)
    return {c: (sum(_is_missing(r.get(c)) for r in rows) / n if n else 0.0) for c in FTP_HTTP}


def _overlaps(first: int, last: int, segments: Sequence[Tuple[int, int]]) -> bool:
    return any(first < end and start <= last for start, end in segments)


def capture_trace_preflight(features: Sequence[Dict[str, Any]], *, not_flagged: Optional[Sequence[bool]] = None,
                            declared_shifts: Sequence[Tuple[int, int]] = (), threshold: Optional[float] = None,
                            reference_size: int = ml.REFERENCE_SIZE, window: int = ml.WINDOW) -> Dict[str, Any]:
    """Thống kê capture_trace theo cửa sổ của một luồng đã ghép; ``ok`` khi không có alarm ngoài đoạn khai báo.

    ``declared_shifts`` là các đoạn chỉ số ``[start, end)`` mà kịch bản cố ý đổi cách mã hóa ba cột FTP/HTTP; alarm
    trong cửa sổ chạm các đoạn này không làm ``ok`` sai. Dịch TTL không đụng ba cột nên không khai báo ở đây.
    """
    if threshold is None:
        threshold = locked_missing_threshold()
    if not_flagged is not None and len(not_flagged) != len(features):
        raise ValueError("not_flagged phải cùng độ dài với features")
    ref_rows: List[Dict[str, Any]] = []
    ref_end: Optional[int] = None
    index = 0
    for index, row in enumerate(features):
        if not_flagged is None or not_flagged[index]:
            ref_rows.append(row)
        if len(ref_rows) == reference_size:
            ref_end = index
            break
    out: Dict[str, Any] = {"threshold": threshold, "threshold_source": "thresholds.v3.json missing_threshold",
                           "reference_size": reference_size, "window": window,
                           "states": "given" if not_flagged is not None else "all_not_flagged_assumed",
                           "declared_shifts": [list(s) for s in declared_shifts], "events": len(features)}
    if ref_end is None:
        out.update({"reference_end_index": None, "windows": [], "unexpected_alarm_windows": [], "ok": False,
                    "reason": "không đủ event not_flagged cho reference"})
        return out
    ref_missing = _missing_rates(ref_rows)
    windows = []
    start = ref_end + 1
    while start + window <= len(features):
        rows = features[start:start + window]
        rates = _missing_rates(rows)
        delta = {c: abs(rates[c] - ref_missing[c]) for c in FTP_HTTP}
        stat = max(delta.values())
        alarm_cols = [c for c in FTP_HTTP if delta[c] >= threshold]
        last = start + window - 1
        windows.append({"window": len(windows), "first": start, "last": last,
                        "missing_rate": {c: round(v, 4) for c, v in rates.items()},
                        "statistic": round(stat, 6), "alarm": bool(alarm_cols), "alarm_columns": alarm_cols,
                        "in_declared_shift": _overlaps(start, last, declared_shifts)})
        start += window
    unexpected = [w["window"] for w in windows if w["alarm"] and not w["in_declared_shift"]]
    out.update({"reference_end_index": ref_end,
                "reference_missing_rate": {c: round(v, 4) for c, v in ref_missing.items()},
                "windows": windows, "trailing_events_not_in_window": len(features) - start,
                "unexpected_alarm_windows": unexpected, "ok": not unexpected})
    return out


def source_profile(features: Sequence[Dict[str, Any]], block: int = ml.WINDOW) -> List[Dict[str, Any]]:
    """Tỷ lệ thiếu ba cột FTP/HTTP theo từng block liên tiếp (mô tả, không ngưỡng)."""
    return [{"first": s, "last": min(s + block, len(features)) - 1,
             "missing_rate": {c: round(v, 4) for c, v in _missing_rates(features[s:s + block]).items()}}
            for s in range(0, len(features), block)]


# --- Ghép luồng và tái hiện monitor ------------------------------------------------------------
def parse_source(spec: str) -> Tuple[Path, Optional[int], Optional[int]]:
    parts = spec.rsplit(":", 2)
    if len(parts) == 3 and all(p == "" or p.lstrip("-").isdigit() for p in parts[1:]):
        return Path(parts[0]), (int(parts[1]) if parts[1] else None), (int(parts[2]) if parts[2] else None)
    return Path(spec), None, None


def load_events(path: Path) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def compose(sources: Sequence[Tuple[List[Dict[str, Any]], str]], ttl_segment: Optional[Tuple[int, int]] = None,
            ttl_shift: int = -1) -> List[Dict[str, Any]]:
    """Ghép các lát event theo thứ tự, thêm tiền tố nguồn vào event_id, sửa sttl/dttl trong ``ttl_segment``."""
    events: List[Dict[str, Any]] = []
    for rows, prefix in sources:
        for event in rows:
            event = json.loads(json.dumps(event))
            event["event_id"] = f"{prefix}-{event['event_id']}"
            events.append(event)
    if ttl_segment:
        for index in range(max(0, ttl_segment[0]), min(len(events), ttl_segment[1])):
            feats = events[index]["features"]
            for column in ("sttl", "dttl"):
                value = feats.get(column)
                if type(value) in (int, float):
                    feats[column] = int(min(mtd.TTL_MAX, max(mtd.TTL_MIN, value + ttl_shift)))
    return events


def replay_monitor(events: Sequence[Dict[str, Any]], flagged: Sequence[bool],
                   columns: Optional[List[str]] = None) -> Dict[str, Any]:
    """Đưa luồng vào ``LiveMonitor`` (ngưỡng v3 và ttl-drift.v1 đã khóa) với trạng thái cho trước."""
    if columns is None:
        columns = list(json.loads(SPLIT_MANIFEST.read_text(encoding="utf-8-sig"))["feature_columns"])
    monitor = ml.LiveMonitor(columns, thresholds=mc.load_thresholds(), ttl=mtd.load_live_config())
    for event, is_flagged in zip(events, flagged):
        monitor.feed({"event_id": event["event_id"], "features": event["features"],
                      "state": "brief_ready" if is_flagged else "not_flagged"})
    windows = []
    for w in monitor.windows:
        v3 = w.get("v3") or {}
        ttl = w.get("ttl_drift") or {}
        windows.append({"window": w["window"], "first": w["start_index"], "last": w["end_index"],
                        "capture_trace": bool(v3.get("capture_trace_alarm")),
                        "capture_trace_statistic": v3.get("capture_trace_statistic"),
                        "drift": bool(v3.get("drift_alarm")), "ttl_alarm": bool(ttl.get("alarm")),
                        "ttl_features": ttl.get("features", []), "missing_rate": w["missing_rate"]})
    return {"reference_end_index": monitor.reference_end_index, "flagged": int(sum(bool(x) for x in flagged)),
            "reference_missing_rate": {c: round(monitor.reference_missing.get(c, 0.0), 4) for c in FTP_HTTP},
            "windows": windows}


def score_flagged(events: Sequence[Dict[str, Any]], bundle: Path, threshold: float) -> List[bool]:
    from ml.adapter import PredictionAdapter

    adapter = PredictionAdapter(Path(bundle), threshold_override=threshold)
    frame = pd.DataFrame([e["features"] for e in events])
    return [bool(x) for x in adapter.predict_df(frame).tolist()]


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--source", action="append", required=True, help="PATH hoặc PATH:START:END (lặp lại theo thứ tự)")
    p.add_argument("--ttl-segment", type=int, nargs=2, metavar=("START", "END"))
    p.add_argument("--ttl-shift", type=int, default=-1)
    p.add_argument("--declared-shift", type=int, nargs=2, action="append", default=[], metavar=("START", "END"),
                   help="đoạn cố ý đổi mã hóa ba cột FTP/HTTP")
    p.add_argument("--bundle", type=Path, help="bundle model để chấm trạng thái (tái hiện monitor của phiên)")
    p.add_argument("--threshold", type=float, help="ngưỡng model đi kèm --bundle")
    p.add_argument("--output", type=Path)
    args = p.parse_args(argv)
    if (args.bundle is None) != (args.threshold is None):
        p.error("--bundle và --threshold đi cùng nhau")
    parts = []
    for i, spec in enumerate(args.source):
        path, start, end = parse_source(spec)
        parts.append((load_events(path)[start:end], f"s{i}"))
    events = compose(parts, tuple(args.ttl_segment) if args.ttl_segment else None, args.ttl_shift)
    feats = [e["features"] for e in events]
    declared = [tuple(s) for s in args.declared_shift]
    result: Dict[str, Any] = {"sources": args.source, "ttl_segment": args.ttl_segment, "events": len(events),
                              "preflight": capture_trace_preflight(feats, declared_shifts=declared)}
    if args.bundle is not None:
        flagged = score_flagged(events, args.bundle, args.threshold)
        result["preflight_with_states"] = capture_trace_preflight(
            feats, not_flagged=[not f for f in flagged], declared_shifts=declared)
        result["monitor_replay"] = replay_monitor(events, flagged)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0 if result["preflight"]["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
