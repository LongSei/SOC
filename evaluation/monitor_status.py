"""Xuất file trạng thái monitor theo lô (schema ``evaluation/schemas/monitor-status.v1.schema.json``).

Sau mỗi lần chạy monitor (``evaluation/monitor_live.py``), file này tóm tắt trạng thái để dashboard đọc:
thời điểm kết thúc (UTC), protocol và ngưỡng đã khóa của từng kênh, model đang chấm trạng thái, số cửa sổ đã chấm,
alarm của cửa sổ cuối cho ba kênh (drift v3, capture_trace v3, ttl_drift) và cờ ``degraded`` (= alarm của
``ttl_drift``). Chỉ thống kê không cần nhãn. Không có nhãn, attack_cat, score hay tỷ lệ dạng phần trăm.

Kênh thiếu file ngưỡng hoặc chưa có cửa sổ nào được chấm thì ghi ``available: false`` kèm lý do, không bịa số.
File ghi nguyên tử: ghi file tạm cùng thư mục, fsync, rồi ``os.replace``; người đọc không bao giờ thấy file dở.

Xuất từ report đã có của monitor v2:
    python -m evaluation.monitor_status --report OUT/monitor-v2-report.json --run control --output STATUS.json
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "evaluation/schemas/monitor-status.v1.schema.json"
SCHEMA_VERSION = "monitor-status.v1"
CHANNELS = ("drift", "capture_trace", "ttl_drift")
# Không được xuất hiện trong file trạng thái, dù là tên trường hay giá trị chuỗi.
FORBIDDEN_TOKENS = ("label", "attack_cat", "score", "probability", "binary_prediction", "record_id",
                    "srcip", "dstip", "stime", "ltime")


# --- Tiện ích -------------------------------------------------------------------------------
def utc_timestamp(value: Optional[Any] = None) -> str:
    """Chuẩn hóa thời điểm về chuỗi UTC ``YYYY-MM-DDTHH:MM:SSZ`` (mặc định: bây giờ)."""
    if value is None:
        moment = datetime.now(timezone.utc)
    elif isinstance(value, (int, float)):
        moment = datetime.fromtimestamp(float(value), timezone.utc)
    elif isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("Thời điểm phải có múi giờ")
        moment = value.astimezone(timezone.utc)
    else:
        text = str(value).replace("Z", "+00:00")
        moment = datetime.fromisoformat(text)
        if moment.tzinfo is None:
            raise ValueError("Thời điểm phải có múi giờ")
        moment = moment.astimezone(timezone.utc)
    return moment.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rel(path: Path) -> str:
    path = Path(path)
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.name


def load_threshold_doc(path: Path) -> Optional[Dict[str, Any]]:
    """Đọc cả file ngưỡng (protocol, sha256, selected); None nếu không có file."""
    path = Path(path)
    if not path.is_file():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["_file"] = _rel(path)
    return doc


def _number(value: Any) -> Optional[float]:
    if value is None:
        return None
    x = float(value)
    return None if x != x else round(x, 6)


def _unavailable(reason: str) -> Dict[str, Any]:
    return {"available": False, "reason": reason}


def _protocol(doc: Dict[str, Any]) -> Dict[str, str]:
    return {"id": str(doc["protocol"]), "sha256": str(doc["protocol_sha256"])}


# --- Dựng trạng thái ------------------------------------------------------------------------
def _v3_channels(windows: List[Dict[str, Any]], doc: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    if not doc:
        reason = "thiếu file ngưỡng v3 (online-monitor.v3)"
        return {"drift": _unavailable(reason), "capture_trace": _unavailable(reason)}
    scored = [w["v3"] for w in windows if "v3" in w]
    if not scored:
        reason = "chưa có cửa sổ nào được chấm theo v3"
        return {"drift": _unavailable(reason), "capture_trace": _unavailable(reason)}
    selected, last = doc["selected"], scored[-1]
    base = {"available": True, "protocol": _protocol(doc), "thresholds_file": doc["_file"],
            "windows_evaluated": len(scored)}
    drift_name = "psi_max" if str(selected["variant"]).endswith("/global") else "psi_max_standardized"
    drift = {**base, "alarm_windows": sum(bool(x["drift_alarm"]) for x in scored), "alarm": bool(last["drift_alarm"]),
             "alarm_reasons": [str(c) for c in last.get("drift_features") or []],
             "statistics": [{"name": drift_name, "value": _number(last.get("drift_statistic")),
                             "threshold": float(selected["drift_threshold"]), "direction": "upper"}]}
    capture = {**base, "alarm_windows": sum(bool(x["capture_trace_alarm"]) for x in scored),
               "alarm": bool(last["capture_trace_alarm"]),
               "alarm_reasons": [str(c) for c in last.get("capture_trace_columns") or []],
               "statistics": [{"name": "missing_rate_delta_max", "value": _number(last.get("capture_trace_statistic")),
                               "threshold": float(selected["missing_threshold"]), "direction": "upper"}]}
    return {"drift": drift, "capture_trace": capture}


def _ttl_channel(windows: List[Dict[str, Any]], doc: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not doc:
        return _unavailable("thiếu file ngưỡng ttl-drift.v1")
    scored = [w["ttl_drift"] for w in windows if "ttl_drift" in w]
    if not scored:
        return _unavailable("chưa có cửa sổ nào được chấm theo ttl-drift.v1")
    last = scored[-1]
    statistics, disabled = [], []
    for name, spec in doc["selected"]["features"].items():
        if spec.get("threshold") is None:
            disabled.append(name)
            continue
        statistics.append({"name": name, "value": _number((last.get("values") or {}).get(name)),
                           "threshold": float(spec["threshold"]), "direction": spec["direction"]})
    return {"available": True, "protocol": _protocol(doc), "thresholds_file": doc["_file"],
            "windows_evaluated": len(scored), "alarm_windows": sum(bool(x["alarm"]) for x in scored),
            "alarm": bool(last["alarm"]), "alarm_reasons": [str(f) for f in last.get("features") or []],
            "statistics": statistics, "disabled_statistics": disabled}


def build_status(monitor: Dict[str, Any], *, run_id: str, run_finished_at: Any, commit: str,
                 monitor_protocol: Dict[str, str], model: Dict[str, Any],
                 v3_doc: Optional[Dict[str, Any]], ttl_doc: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """``monitor`` là ``LiveMonitor.summary()`` của một run."""
    windows = list(monitor.get("windows") or [])
    channels = {**_v3_channels(windows, v3_doc), "ttl_drift": _ttl_channel(windows, ttl_doc)}
    ttl = channels["ttl_drift"]
    status = {
        "schema_version": SCHEMA_VERSION,
        "run_finished_at": utc_timestamp(run_finished_at),
        "run_id": str(run_id),
        "commit": str(commit or "unknown"),
        "monitor_protocol": {"id": str(monitor_protocol["id"]), "sha256": str(monitor_protocol["sha256"])},
        "model": {"model_version": model.get("model_version"),
                  "bundle_manifest_sha256": model.get("bundle_manifest_sha256"),
                  **({"source": model["source"]} if model.get("source") else {})},
        "events_seen": int(monitor.get("events_seen") or 0),
        "reference_ready": bool(monitor.get("reference_ready")),
        "windows_evaluated": len(windows),
        "channels": {name: channels[name] for name in CHANNELS},
        "degraded": bool(ttl["alarm"]) if ttl["available"] else None,
    }
    validate_status(status)
    return status


def model_info(production: Dict[str, Any]) -> Dict[str, Any]:
    """Model chấm trạng thái từ khối ``production`` của report.

    Hash là sha256 của manifest.json của bundle, ghi lúc chạy. Report cũ không có hash thì để null, không tính lại
    từ checkout hiện tại (bundle có thể đã khác lúc chạy).
    """
    return {"model_version": production.get("model_version"),
            "bundle_manifest_sha256": production.get("manifest_sha256"), "source": production.get("source")}


def from_report(report: Dict[str, Any], run_name: str, *, report_mtime: Optional[float] = None) -> Dict[str, Any]:
    """Trạng thái của một run trong ``monitor-v2-report.json``."""
    if run_name not in report.get("runs", {}):
        raise KeyError(f"Report không có run {run_name!r}; có: {sorted(report.get('runs', {}))}")
    run = report["runs"][run_name]
    finished = run.get("finished_at") or report.get("finished_at")
    if finished is None:
        if report_mtime is None:
            raise ValueError("Report không ghi finished_at; cần --finished-at hoặc mtime của report")
        finished = report_mtime
    # File ngưỡng lấy đúng theo report (run không dùng kênh nào thì kênh đó ghi available: false).
    v3_file = report.get("thresholds_v3")
    ttl_file = (report.get("descriptive_ttl") or {}).get("thresholds_file")
    v3_doc = load_threshold_doc(ROOT / v3_file) if v3_file else None
    ttl_doc = load_threshold_doc(ROOT / ttl_file) if ttl_file else None
    return build_status(run["monitor"], run_id=run.get("run_id") or run_name, run_finished_at=finished,
                        commit=report.get("commit", "unknown"),
                        monitor_protocol={"id": report["protocol"], "sha256": report["protocol_sha256"]},
                        model=model_info(report.get("production") or {}), v3_doc=v3_doc, ttl_doc=ttl_doc)


# --- Kiểm và ghi ----------------------------------------------------------------------------
def _walk(value: Any, path: str = "$") -> Iterable[tuple]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield ("key", f"{path}.{key}", str(key))
            yield from _walk(child, f"{path}.{key}")
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from _walk(child, f"{path}[{i}]")
    elif isinstance(value, str):
        yield ("value", path, value)


def forbidden_content(doc: Dict[str, Any]) -> List[str]:
    """Trả danh sách vị trí chứa nhãn/score hoặc ký hiệu phần trăm (rỗng nếu sạch)."""
    problems = []
    for kind, path, text in _walk(doc):
        low = text.lower()
        if kind == "key" and any(token in low for token in FORBIDDEN_TOKENS):
            problems.append(f"{path}: tên trường cấm")
        elif kind == "value" and (low in FORBIDDEN_TOKENS or "%" in text):
            problems.append(f"{path}: giá trị cấm")
    return problems


def validate_status(doc: Dict[str, Any], schema_path: Path = SCHEMA_PATH) -> None:
    """Kiểm theo JSON Schema và quy tắc không nhãn; lỗi thì ``ValueError``."""
    import jsonschema

    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.path))
    if errors:
        e = errors[0]
        raise ValueError(f"monitor-status.v1 không hợp lệ tại {'/'.join(map(str, e.path)) or '$'}: {e.message}")
    problems = forbidden_content(doc)
    if problems:
        raise ValueError("monitor-status.v1 chứa nội dung cấm: " + "; ".join(problems[:5]))
    ttl = doc["channels"]["ttl_drift"]
    expected = ttl["alarm"] if ttl["available"] else None
    if doc["degraded"] != expected:
        raise ValueError("degraded phải bằng channels.ttl_drift.alarm (null khi kênh không có)")


def write_status_atomic(doc: Dict[str, Any], path: Path) -> Path:
    """Kiểm rồi ghi nguyên tử: file tạm cùng thư mục, fsync, ``os.replace``. Lỗi thì giữ nguyên file cũ."""
    validate_status(doc)
    data = (json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=False) + "\n").encode("utf-8")
    return write_bytes_atomic(data, path, mode=0o644)  # dashboard đọc bằng user khác trong container


def write_bytes_atomic(data: bytes, path: Path, mode: int = 0o644) -> Path:
    """Ghi nguyên tử (file tạm cùng thư mục, fsync, ``os.replace``); lỗi thì giữ nguyên file cũ."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", type=Path, required=True, help="monitor-v2-report.json")
    parser.add_argument("--run", default="control", help="tên run trong report (control, shift, ttl_shift)")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--finished-at", default=None,
                        help="thời điểm kết thúc (ISO 8601 có múi giờ) nếu report không ghi; mặc định mtime của report")
    args = parser.parse_args(argv)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    if args.finished_at:
        report.setdefault("runs", {}).get(args.run, {})["finished_at"] = args.finished_at
    status = from_report(report, args.run, report_mtime=args.report.stat().st_mtime)
    write_status_atomic(status, args.output)
    print(json.dumps({"output": str(args.output), "windows_evaluated": status["windows_evaluated"],
                      "degraded": status["degraded"],
                      "alarms": {k: v.get("alarm") for k, v in status["channels"].items()}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
