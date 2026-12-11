"""Đọc file trạng thái monitor theo lô (monitor-status.v1) cho GET /metrics.

Producer là monitor của A (``evaluation/monitor_status.py``, PR #162). Backend chỉ đọc file ở
``SOC_MONITOR_STATUS_PATH`` rồi xuất gauge ``soc_monitor_*``; không chạy monitor, không ghi state.

- Kiểm theo bản sao schema ``app/backend/schemas/monitor-status.v1.schema.json``, thêm quy tắc không nhãn
  và ``degraded == channels.ttl_drift.alarm``.
- Cache theo (inode, mtime, size): mỗi lần scrape chỉ ``stat``; chỉ đọc lại khi file đổi. Producer ghi nguyên tử
  (file tạm + rename) nên inode đổi mỗi lần ghi.
- Thiếu cấu hình, thiếu file, file hỏng hoặc sai schema: trả None. ``/metrics`` khi đó chỉ có
  ``soc_monitor_status_available 0``, không bịa số khác. Mọi lỗi được nuốt ở đây: scrape và ingest không hỏng.
- File thuộc model nào: so ``model.model_version`` (và ``model.bundle_manifest_sha256`` khi khác null) với model
  backend đang phục vụ, xuất ``soc_monitor_model_matches_serving`` (1/0). ``soc_monitor_degraded`` vẫn xuất đúng như
  file, nhưng chỉ là trạng thái hiện hành của model đang chạy khi match = 1 (luật SocTTLDriftDegraded yêu cầu
  match == 1; lệch thì SocMonitorModelMismatch báo). ``model_version`` null trong file = không xác định được
  model, tính là không khớp.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "monitor-status.v1.schema.json"
CHANNELS = ("drift", "capture_trace", "ttl_drift")
MAX_BYTES = 1 << 20  # file trạng thái chỉ vài KB; lớn hơn 1 MiB coi là hỏng
FORBIDDEN_TOKENS = ("label", "attack_cat", "score", "probability", "binary_prediction", "record_id",
                    "srcip", "dstip", "stime", "ltime")

Sample = Tuple[Dict[str, str], Any]
_validator = None


def _schema_validator():
    global _validator
    if _validator is None:
        from jsonschema import Draft202012Validator

        _validator = Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    return _validator


def _strings(value: Any, keys: bool = False):
    if isinstance(value, dict):
        for key, child in value.items():
            if keys:
                yield str(key)
            yield from _strings(child, keys)
    elif isinstance(value, list):
        for child in value:
            yield from _strings(child, keys)
    elif isinstance(value, str) and not keys:
        yield value


def validate(doc: Any) -> None:
    """ValueError nếu ``doc`` không phải monitor-status.v1 hợp lệ hoặc chứa nhãn/score/phần trăm."""
    errors = list(_schema_validator().iter_errors(doc))
    if errors:
        raise ValueError(f"sai schema monitor-status.v1: {errors[0].message[:200]}")
    if any(any(t in k.lower() for t in FORBIDDEN_TOKENS) for k in _strings(doc, keys=True)):
        raise ValueError("tên trường cấm trong monitor-status")
    if any(s.lower() in FORBIDDEN_TOKENS or "%" in s for s in _strings(doc)):
        raise ValueError("giá trị cấm trong monitor-status")
    ttl = doc["channels"]["ttl_drift"]
    if doc["degraded"] != (ttl["alarm"] if ttl["available"] else None):
        raise ValueError("degraded khác channels.ttl_drift.alarm")


def run_finished_epoch(doc: Dict[str, Any]) -> float:
    moment = datetime.strptime(doc["run_finished_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return moment.timestamp()


class MonitorStatusReader:
    """Đọc và cache file trạng thái; an toàn khi nhiều request scrape song song."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key: Optional[tuple] = None
        self._doc: Optional[Dict[str, Any]] = None

    def read(self, path: str) -> Optional[Dict[str, Any]]:
        if not path:
            return None
        try:
            st = os.stat(path)
        except OSError:
            with self._lock:
                self._key, self._doc = None, None
            return None
        key = (path, st.st_ino, st.st_mtime_ns, st.st_size)
        with self._lock:
            if key == self._key:
                return self._doc
        doc = self._load(path, st.st_size)
        with self._lock:
            self._key, self._doc = key, doc
        return doc

    @staticmethod
    def _load(path: str, size: int) -> Optional[Dict[str, Any]]:
        try:
            if size > MAX_BYTES:
                raise ValueError(f"file lớn hơn {MAX_BYTES} byte")
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
            validate(doc)
            run_finished_epoch(doc)
            return doc
        except Exception as exc:  # noqa: BLE001 - file hỏng không được làm hỏng /metrics
            logger.warning("Bỏ qua file trạng thái monitor không hợp lệ: %s: %s", type(exc).__name__, str(exc)[:200])
            return None


_reader = MonitorStatusReader()

REPO_ROOT = Path(__file__).resolve().parents[3]
UNKNOWN_MODEL_VERSIONS = ("", "unavailable", "unknown", "None")


def _bundle_manifest_sha256(bundle_dir: str) -> Optional[str]:
    """sha256 của ``manifest.json`` trong bundle đang cấu hình (cùng cách producer tính); None nếu không đọc được."""
    path = Path(bundle_dir)
    if not path.is_absolute():
        path = REPO_ROOT / path
    try:
        manifest = path / "manifest.json"
        if manifest.stat().st_size > MAX_BYTES:
            return None
        return hashlib.sha256(manifest.read_bytes()).hexdigest()
    except OSError:
        return None


def serving_model(info: Dict[str, str], bundle_dir: Optional[str] = None) -> Dict[str, Optional[str]]:
    """Model backend đang phục vụ: ``model_version`` từ ``model_info()`` và sha256 manifest bundle (adapter bundle).

    Adapter mock không có bundle nên sha là None. Không bao giờ raise.
    """
    version = info.get("model_version")
    sha = None
    if info.get("ml_adapter") == "bundle":
        try:
            if bundle_dir is None:
                from app.backend.core.config import settings

                bundle_dir = settings.ml_bundle_dir
            sha = _bundle_manifest_sha256(bundle_dir)
        except Exception:  # noqa: BLE001
            sha = None
    return {"model_version": None if version is None or str(version) in UNKNOWN_MODEL_VERSIONS else str(version),
            "bundle_manifest_sha256": sha}


def model_match(doc: Optional[Dict[str, Any]], serving: Optional[Dict[str, Optional[str]]]) -> Optional[bool]:
    """True khi file trạng thái thuộc đúng model đang phục vụ; None khi không có file.

    Cần ``model_version`` của file khác null và bằng model đang chạy; nếu file có ``bundle_manifest_sha256`` thì
    sha đó phải bằng sha manifest bundle đang chạy (producer theo traffic thật để sha null và chỉ so version).
    """
    if doc is None:
        return None
    serving = serving or {}
    model = doc.get("model") or {}
    version = model.get("model_version")
    if version is None or str(version) in UNKNOWN_MODEL_VERSIONS:
        return False
    if serving.get("model_version") is None or str(version) != serving["model_version"]:
        return False
    sha = model.get("bundle_manifest_sha256")
    if sha is not None and sha != serving.get("bundle_manifest_sha256"):
        return False
    return True


def current(path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Trạng thái hợp lệ ở ``SOC_MONITOR_STATUS_PATH`` (hoặc ``path``), None nếu không có. Không bao giờ raise."""
    try:
        if path is None:
            from app.backend.core.config import settings

            path = settings.monitor_status_path
        return _reader.read(path)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không đọc được trạng thái monitor: %s", type(exc).__name__)
        return None


# Quá số giây này kể từ lần chạy gần nhất thì số đã cũ (banner ghi "số liệu đã cũ"). Đặt qua
# SOC_MONITOR_STALE_AFTER_S; compose đặt 900 (3 x SOC_MONITOR_EVERY_S mặc định, khớp SocMonitorStale trong
# deployment/monitoring/alerts.yml). Mặc định 93600 (26 giờ) cho monitor theo lô hằng ngày ngoài compose.
def _stale_after_s() -> int:
    from app.backend.core.config import settings

    return settings.monitor_stale_after_s


STALE_AFTER_S = _stale_after_s()
DEGRADED_TITLE = "Detector suy giảm: rủi ro bỏ sót tăng"


def detector_health(doc: Optional[Dict[str, Any]], runbook_url: str,
                    now_s: Optional[float] = None,
                    serving: Optional[Dict[str, Optional[str]]] = None) -> Dict[str, Any]:
    """Trạng thái suy giảm cho GET /api/v1/status và banner UI (F13). Không bao giờ raise.

    Chỉ đọc file monitor-status.v1 đã kiểm; không đổi priority, score hay alert. ``degraded`` là giá trị của file
    (True/False, None khi kênh ttl_drift không có). ``model_match`` cho biết file có thuộc model đang phục vụ hay
    không (``model_match``; None khi không có file); UI chỉ hiện banner suy giảm khi degraded và model_match đều
    True. File cũ nhưng hợp lệ vẫn giữ ``degraded`` (như SocTTLDriftDegraded, không tự tắt khi file cũ) và báo thêm
    ``stale``. Không có file hợp lệ: ``available`` False, ``degraded`` và ``model_match`` None.
    """
    base: Dict[str, Any] = {"available": False, "degraded": None, "model_match": None, "run_finished_at": None,
                            "run_age_s": None, "stale": None, "windows_evaluated": None, "title": None,
                            "runbook_url": runbook_url or None}
    if doc is None:
        return base
    try:
        now = time.time() if now_s is None else now_s
        age = max(0.0, now - run_finished_epoch(doc))
        degraded = doc["degraded"] if isinstance(doc["degraded"], bool) else None
        match = bool(model_match(doc, serving))
        return {**base, "available": True, "degraded": degraded, "model_match": match,
                "run_finished_at": doc["run_finished_at"], "run_age_s": int(age), "stale": age > STALE_AFTER_S,
                "windows_evaluated": int(doc["windows_evaluated"]),
                "title": DEGRADED_TITLE if degraded and match else None}
    except Exception as exc:  # noqa: BLE001 - /api/v1/status không được hỏng vì file monitor
        logger.warning("Không tính được trạng thái suy giảm: %s", type(exc).__name__)
        return base


def families(doc: Optional[Dict[str, Any]],
             serving: Optional[Dict[str, Optional[str]]] = None) -> List[Tuple[str, str, str, List[Sample]]]:
    """Họ metric ``soc_monitor_*``. ``doc`` None: chỉ available = 0, các họ khác không có sample.

    ``serving``: model đang phục vụ (``serving_model``); None = không biết, match = 0.
    """
    match: List[Sample] = []
    run_info: List[Sample] = []
    last: List[Sample] = []
    windows: List[Sample] = []
    alarm: List[Sample] = []
    statistic: List[Sample] = []
    threshold: List[Sample] = []
    degraded: List[Sample] = []
    if doc is not None:
        match = [({}, bool(model_match(doc, serving)))]
        model = doc["model"]
        run_info = [({"run_id": doc["run_id"], "commit": doc["commit"],
                      "protocol": doc["monitor_protocol"]["id"],
                      "model_version": "unknown" if model["model_version"] is None else str(model["model_version"]),
                      "model_source": model.get("source") or "unknown"}, 1)]
        last = [({}, run_finished_epoch(doc))]
        windows = [({}, int(doc["windows_evaluated"]))]
        for name in CHANNELS:
            channel = doc["channels"][name]
            if not channel["available"]:
                continue
            alarm.append(({"channel": name}, bool(channel["alarm"])))
            for item in channel["statistics"]:
                labels = {"channel": name, "stat": item["name"]}
                if item["value"] is not None:
                    statistic.append((labels, float(item["value"])))
                threshold.append((labels, float(item["threshold"])))
        if doc["degraded"] is not None:
            degraded = [({}, bool(doc["degraded"]))]
    return [
        ("soc_monitor_status_available", "gauge",
         "1 = đọc được file trạng thái monitor theo lô hợp lệ (monitor-status.v1). 0 = chưa cấu hình "
         "SOC_MONITOR_STATUS_PATH, file thiếu, hỏng hoặc sai schema; khi đó không có số soc_monitor_* nào khác.",
         [({}, doc is not None)]),
        ("soc_monitor_model_matches_serving", "gauge",
         "1 = file trạng thái monitor thuộc đúng model backend đang phục vụ (model_version bằng nhau, và sha256 "
         "manifest bundle bằng nhau khi file có sha). 0 = khác model hoặc file không ghi model_version: không dùng "
         "soc_monitor_degraded để kết luận về model đang chạy. Không có sample khi không có file hợp lệ.", match),
        ("soc_monitor_run_info", "gauge",
         "Nguồn của file trạng thái monitor (giá trị luôn 1): run_id, commit, protocol, model_version và nguồn "
         "model (default/registry) mà monitor đã chấm. Không có sample khi không có file hợp lệ.", run_info),
        ("soc_monitor_last_run_timestamp_seconds", "gauge",
         "Thời điểm (Unix, UTC) lần chạy monitor theo lô gần nhất kết thúc (run_finished_at).", last),
        ("soc_monitor_windows_total", "gauge", "Số cửa sổ 250 event đã chấm trong lần chạy gần nhất.", windows),
        ("soc_monitor_channel_alarm", "gauge",
         "Alarm của cửa sổ cuối theo kênh (drift, capture_trace, ttl_drift); không có sample khi kênh không có.",
         alarm),
        ("soc_monitor_channel_statistic", "gauge",
         "Thống kê không cần nhãn của cửa sổ cuối theo kênh (PSI, tỷ lệ); không có sample khi không đủ dữ liệu.",
         statistic),
        ("soc_monitor_channel_threshold", "gauge",
         "Ngưỡng đã khóa theo protocol cho từng thống kê (để vẽ đường ngưỡng).", threshold),
        ("soc_monitor_degraded", "gauge",
         "1 = detector suy giảm (kênh ttl_drift báo ở cửa sổ cuối): rủi ro bỏ sót tăng. Chỉ là trạng thái của model "
         "đang chạy khi soc_monitor_model_matches_serving = 1. Không có sample khi kênh ttl_drift không có.", degraded),
    ]
