"""Số liệu vận hành (issue #40/#44): GET /api/v1/metrics và GET /metrics, cần quyền reader.

- ``durable``: đọc từ SQLite (bền qua restart): event/alert/prediction/brief/action/audit và
  hàng đợi (độ sâu, tuổi job lâu nhất, lỗi kết thúc).
- ``process``: bộ đếm trong process từ lúc khởi động (``since_ms``), reset khi restart: mã HTTP
  ingest (409/422/503/413/429), 413 body, 500.
Không có latency p95 ở đây: đo tải theo DEC05 (chưa chốt) bằng công cụ tải riêng.

``brief_results_by_status_error`` (JSON) và ``soc_brief_results_total`` (Prometheus) đếm BriefResult
đã lưu theo ``status``/``error_code``. Cần vì BriefResult failure (LLM 503/timeout/quota) vẫn đóng job
thành ``done``: ``soc_brief_jobs_terminal_by_error`` chỉ thấy job failed/expired, không thấy lỗi LLM.
Không đổi trạng thái job, schema DB hay contract BriefResult.

``GET /metrics`` trả cùng số liệu ở định dạng Prometheus text exposition 0.0.4 (viết tay, không
thêm dependency). Prometheus scrape bằng ``Authorization: Bearer <token reader>``. Label chỉ chứa
giá trị enum/mã lỗi/version do server đặt; không có feature, token hay user_id.

Họ ``soc_monitor_*`` đọc từ file trạng thái monitor theo lô (``SOC_MONITOR_STATUS_PATH``, schema
monitor-status.v1 của A), xem ``app/backend/services/monitor_status.py``. File thiếu/hỏng chỉ làm
``soc_monitor_status_available`` = 0, không làm hỏng scrape.
``soc_monitor_model_matches_serving`` cho biết file đó có thuộc model đang phục vụ hay không.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends, Response

from app.backend.core import counters
from app.backend.core.config import settings
from app.backend.core.database import db_transaction
from app.backend.core.security import require_reader
from app.backend.models.contracts import ActionType, BriefStatus, CaseStatus, PriorityLevel
from app.backend.repositories.db import SOCRepository
from app.backend.services import monitor_status
from app.backend.services.policy_engine import POLICY_MODES

router = APIRouter(prefix="/api/v1", tags=["metrics"])
prometheus_router = APIRouter(tags=["metrics"])

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
PREDICTION_STATUSES = ("success", "error")
BRIEF_JOB_STATUSES = ("queued", "leased", "done", "failed", "expired")
# BriefResult v1: status success|failure (BriefResultInput). Giá trị khác trong DB -> "other".
BRIEF_RESULT_STATUSES = ("success", "failure")
BRIEF_RESULT_NO_ERROR = "none"
BRIEF_RESULT_OTHER = "other"
# Tập error_code đã biết cho label Prometheus (giới hạn cardinality). Theo mã worker D đang phát ra
# (llm/gemini.py, llm/worker.py, llm/quality.py, llm/factuality.py) và BriefRunner của C
# (services/brief_worker.py). Mã ngoài tập (kể cả ERR_LLM_HTTP_<code> khác) gộp vào "other";
# JSON /api/v1/metrics vẫn giữ mã gốc. Thêm mã mới ở đây khi D thêm mã ổn định.
BRIEF_RESULT_ERROR_CODES = (
    # C: BriefRunner
    "ERR_LLM_CONFIG", "ERR_WORKER_EXCEPTION", "ERR_WORKER_ID_MISMATCH",
    # D: provider/transport
    "ERR_LLM_HTTP_400", "ERR_LLM_HTTP_401", "ERR_LLM_HTTP_403", "ERR_LLM_HTTP_404", "ERR_LLM_HTTP_408",
    "ERR_LLM_HTTP_429", "ERR_LLM_HTTP_500", "ERR_LLM_HTTP_502", "ERR_LLM_HTTP_503", "ERR_LLM_HTTP_504",
    "ERR_LLM_TIMEOUT", "ERR_LLM_NETWORK", "ERR_LLM_DEADLINE_EXCEEDED", "ERR_LLM_BUDGET_EXCEEDED",
    "ERR_LLM_INPUT_SCHEMA", "ERR_LLM_INPUT_SIZE", "ERR_LLM_RESPONSE", "ERR_LLM_RESPONSE_SIZE",
    "ERR_LLM_INCOMPLETE", "ERR_LLM_EMPTY",
    # D: retrieval và kiểm output
    "ERR_RETRIEVAL_FAILED", "ERR_RETRIEVAL_NO_EVIDENCE", "ERR_RETRIEVAL_NO_GUIDANCE",
    "ERR_LLM_OUTPUT_SCHEMA", "ERR_LLM_CITATION", "ERR_UNKNOWN",
    # D: guard chất lượng/factuality
    "ERR_LLM_PRIORITY_ASSERTION", "ERR_LLM_UNSUPPORTED_STEP", "ERR_LLM_DUPLICATE_STEP",
    "ERR_LLM_UNCONFIRMED_UNIT", "ERR_LLM_CONFIRMED_INCIDENT", "ERR_LLM_NUMERIC_ASSERTION",
    "ERR_LLM_SCORE_INTERPRETATION", "ERR_LLM_SAFETY_ASSERTION", "ERR_LLM_ORIGINAL_TIME_ASSERTION",
    "ERR_LLM_SOURCE_CHARACTERIZATION", "ERR_LLM_INVENTED_IP", "ERR_LLM_PREDICTION_STATE_ASSERTION",
    "ERR_LLM_PROTOCOL_ASSERTION", "ERR_LLM_SERVICE_ASSERTION",
)
INGEST_COUNTER_PREFIX = "ingest_http_"
REPO_ROOT = Path(__file__).resolve().parents[3]


def _group(conn, sql: str) -> Dict[str, int]:
    return {str(row[0]): row[1] for row in conn.execute(sql).fetchall()}


def _brief_results_by_status_error(conn) -> Dict[str, Dict[str, int]]:
    """BriefResult đã lưu theo status rồi error_code gốc (NULL/rỗng -> "none")."""
    out: Dict[str, Dict[str, int]] = {}
    for status, code, count in conn.execute(
            "SELECT status, error_code, COUNT(*) FROM brief_results GROUP BY status, error_code").fetchall():
        key = str(code) if code else BRIEF_RESULT_NO_ERROR
        bucket = out.setdefault(str(status), {})
        bucket[key] = bucket.get(key, 0) + count
    return out


def durable_metrics(db_path: str | None = None) -> Dict[str, Any]:
    repo = SOCRepository(db_path)
    with db_transaction(repo.db_path) as conn:
        scalar = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
        data = {
            "events_total": scalar("SELECT COUNT(*) FROM events"),
            "predictions_by_status": _group(conn, "SELECT status, COUNT(*) FROM predictions GROUP BY status"),
            "ml_errors_by_code": _group(conn, "SELECT error_code, COUNT(*) FROM predictions "
                                              "WHERE status != 'success' GROUP BY error_code"),
            "alerts_total": scalar("SELECT COUNT(*) FROM alerts"),
            "alerts_by_priority": _group(conn, "SELECT priority, COUNT(*) FROM alerts GROUP BY priority"),
            "alerts_by_brief_status": _group(conn, "SELECT brief_status, COUNT(*) FROM alerts GROUP BY brief_status"),
            "alerts_by_case_status": _group(conn, "SELECT case_status, COUNT(*) FROM alerts GROUP BY case_status"),
            "analyst_actions_by_type": _group(conn, "SELECT action_type, COUNT(*) FROM analyst_actions "
                                                    "GROUP BY action_type"),
            "audit_by_event_type": _group(conn, "SELECT event_type, COUNT(*) FROM audit_logs GROUP BY event_type"),
            "brief_results_by_status_error": _brief_results_by_status_error(conn),
        }
    data["brief_queue"] = repo.queue_metrics()
    return data


def metrics_snapshot() -> Dict[str, Any]:
    return {
        "durable": durable_metrics(),
        "process": {"since_ms": counters.STARTED_AT_MS, "counters": counters.snapshot()},
    }


@router.get("/metrics", dependencies=[Depends(require_reader)])
def metrics() -> Dict[str, Any]:
    return metrics_snapshot()


# ------------------------------------------------------------------ Prometheus exposition
Sample = Tuple[Dict[str, str], Any]


def _escape_label(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _escape_help(text: str) -> str:
    return text.replace("\\", "\\\\").replace("\n", "\\n")


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    number = float(value)
    if math.isnan(number):
        return "NaN"
    if math.isinf(number):
        return "+Inf" if number > 0 else "-Inf"
    return repr(number)


def _with_known(observed: Dict[str, int], known: Iterable[str]) -> Dict[str, int]:
    """Giá trị enum đã biết mà chưa có dòng nào -> 0 (series không biến mất); giữ giá trị lạ từ DB."""
    return {**{key: 0 for key in known}, **observed}


def _labelled(label: str, values: Dict[str, int]) -> List[Sample]:
    return [({label: key}, count) for key, count in sorted(values.items())]


def brief_result_samples(by_status_error: Dict[str, Dict[str, int]]) -> List[Sample]:
    """Sample ``soc_brief_results_total{status,error_code}`` với label có giới hạn.

    status ngoài success/failure -> "other"; error_code ngoài ``BRIEF_RESULT_ERROR_CODES`` -> "other";
    không có error_code -> "none". Cặp đã biết (success/none, failure/<mã đã biết>, failure/other) luôn
    có sample (0 nếu chưa có dòng) để increase()/delta() thấy lỗi đầu tiên của một mã.
    """
    known_codes = set(BRIEF_RESULT_ERROR_CODES)
    counts: Dict[Tuple[str, str], int] = {("success", BRIEF_RESULT_NO_ERROR): 0, ("failure", BRIEF_RESULT_OTHER): 0}
    counts.update({("failure", code): 0 for code in BRIEF_RESULT_ERROR_CODES})
    for status, codes in by_status_error.items():
        status_label = status if status in BRIEF_RESULT_STATUSES else BRIEF_RESULT_OTHER
        for code, count in codes.items():
            if code == BRIEF_RESULT_NO_ERROR:
                code_label = BRIEF_RESULT_NO_ERROR
            else:
                code_label = code if code in known_codes else BRIEF_RESULT_OTHER
            key = (status_label, code_label)
            counts[key] = counts.get(key, 0) + count
    return [({"status": status, "error_code": code}, count) for (status, code), count in sorted(counts.items())]


def _number_label(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return "not_configured"
    try:
        return repr(float(value))
    except (TypeError, ValueError):
        return "not_configured"


def model_info() -> Dict[str, str]:
    """Model/ngưỡng đang cấu hình, không tải model (scrape không được nạp bundle).

    mock: ``SOC_MODEL_VERSION`` và ngưỡng binary của mock (``SOC_THRESHOLD_MEDIUM``). bundle: bundle đã
    nạp trong process nếu có; chưa nạp thì đọc ``metadata.json`` của ``SOC_ML_BUNDLE_DIR`` và
    ``SOC_ML_THRESHOLD_OVERRIDE`` theo cùng thứ tự ưu tiên của adapter B.
    """
    policy_version = settings.policy_version or POLICY_MODES.get(settings.policy_mode, "unknown")
    info = {"ml_adapter": settings.ml_adapter, "policy_version": policy_version}
    if settings.ml_adapter == "mock":
        return {**info, "model_version": settings.model_version,
                "threshold": _number_label(settings.threshold_medium)}
    from app.backend.services import ml_adapter as ml

    loaded = ml._bundle_adapter
    if loaded is not None:
        return {**info, "model_version": str(loaded.model_version),
                "threshold": _number_label(getattr(loaded._adapter, "threshold", None))}
    bundle_dir = Path(settings.ml_bundle_dir)
    if not bundle_dir.is_absolute():
        bundle_dir = REPO_ROOT / bundle_dir
    try:
        metadata = json.loads((bundle_dir / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}
    threshold = settings.ml_threshold_override or metadata.get("threshold")
    return {**info, "model_version": str(metadata.get("model_version") or "unavailable"),
            "threshold": _number_label(threshold)}


def _families(snapshot: Dict[str, Any], info: Dict[str, str]) -> List[Tuple[str, str, str, List[Sample]]]:
    durable = snapshot["durable"]
    queue = durable["brief_queue"]
    process_counters = snapshot["process"]["counters"]
    ingest = {name[len(INGEST_COUNTER_PREFIX):]: count for name, count in process_counters.items()
              if name.startswith(INGEST_COUNTER_PREFIX)}
    other = {name: count for name, count in process_counters.items() if not name.startswith(INGEST_COUNTER_PREFIX)}
    return [
        ("soc_events_total", "counter", "Event đã nhận và lưu (bền, từ DB).",
         [({}, durable["events_total"])]),
        ("soc_predictions_total", "counter", "Prediction đã lưu theo status (success = có điểm, error = Unscored).",
         _labelled("status", _with_known(durable["predictions_by_status"], PREDICTION_STATUSES))),
        ("soc_prediction_errors_total", "counter", "Prediction lỗi (status khác success) theo error_code.",
         _labelled("error_code", durable["ml_errors_by_code"])),
        ("soc_alerts_total", "counter", "Alert đã tạo theo priority (Unscored là lỗi ML/thiếu điểm, không phải Normal).",
         _labelled("priority", _with_known(durable["alerts_by_priority"], [p.value for p in PriorityLevel]))),
        ("soc_alerts_by_brief_status", "gauge", "Alert hiện tại theo brief_status.",
         _labelled("brief_status", _with_known(durable["alerts_by_brief_status"], [b.value for b in BriefStatus]))),
        ("soc_alerts_by_case_status", "gauge", "Alert hiện tại theo case_status.",
         _labelled("case_status", _with_known(durable["alerts_by_case_status"], [c.value for c in CaseStatus]))),
        ("soc_analyst_actions_total", "counter", "Action của analyst theo loại.",
         _labelled("action_type", _with_known(durable["analyst_actions_by_type"], [a.value for a in ActionType]))),
        ("soc_audit_logs_total", "counter", "Bản ghi audit theo event_type.",
         _labelled("event_type", durable["audit_by_event_type"])),
        ("soc_brief_jobs", "gauge", "Brief job trong hàng đợi bền theo status.",
         _labelled("status", _with_known(queue["jobs_by_status"], BRIEF_JOB_STATUSES))),
        ("soc_brief_queue_depth", "gauge", "Brief job đang chờ hoặc đang lease (queued + leased).",
         [({}, queue["depth"])]),
        ("soc_brief_queue_oldest_active_age_seconds", "gauge",
         "Tuổi job queued/leased lâu nhất (giây); không có sample khi hàng đợi rỗng.",
         [({}, queue["oldest_active_age_s"])]),
        ("soc_brief_jobs_terminal_by_error", "gauge", "Brief job failed/expired theo last_error.",
         _labelled("last_error", queue["terminal_errors"])),
        ("soc_brief_results_total", "counter",
         "BriefResult đã lưu theo status và error_code (mã lạ gộp other). Gồm lỗi LLM/timeout/quota mà "
         "job vẫn done nên soc_brief_jobs_terminal_by_error không thấy.",
         brief_result_samples(durable.get("brief_results_by_status_error", {}))),
        ("soc_brief_jobs_retried", "gauge", "Brief job đã chạy hơn một lần (attempts > 1).",
         [({}, queue["jobs_retried"])]),
        ("soc_process_start_time_seconds", "gauge", "Thời điểm process khởi động; bộ đếm process reset từ đây.",
         [({}, snapshot["process"]["since_ms"] / 1000)]),
        ("soc_ingest_results_total", "counter",
         "Kết quả ingest theo mã HTTP từ lúc process khởi động (bộ đếm ingest_http_<code>).",
         _labelled("code", ingest)),
        ("soc_process_counter_total", "counter",
         "Bộ đếm khác trong process từ lúc khởi động (http_500, http_413_body_too_large, ...).",
         _labelled("counter", other)),
        ("soc_model_info", "gauge", "Model và ngưỡng đang cấu hình (giá trị luôn 1).",
         [(info, 1)]),
    ]


def render_prometheus(snapshot: Dict[str, Any], info: Dict[str, str],
                      monitor: Optional[Dict[str, Any]] = None,
                      serving: Optional[Dict[str, Optional[str]]] = None) -> str:
    """``monitor``: trạng thái monitor-status.v1 đã kiểm (None = không có, chỉ xuất available 0).

    ``serving``: model đang phục vụ để so với model trong file monitor; None thì lấy từ ``info`` (sha manifest
    bundle tính từ ``SOC_ML_BUNDLE_DIR`` khi adapter là bundle).
    """
    if serving is None:
        serving = monitor_status.serving_model(info)
    lines: List[str] = []
    for name, kind, help_text, samples in _families(snapshot, info) + monitor_status.families(monitor, serving):
        lines.append(f"# HELP {name} {_escape_help(help_text)}")
        lines.append(f"# TYPE {name} {kind}")
        for labels, value in samples:
            if value is None:
                continue
            rendered = ",".join(f'{key}="{_escape_label(val)}"' for key, val in labels.items())
            lines.append(f"{name}{{{rendered}}} {_format_value(value)}" if rendered
                         else f"{name} {_format_value(value)}")
    return "\n".join(lines) + "\n"


@prometheus_router.get("/metrics", dependencies=[Depends(require_reader)])
def prometheus_metrics() -> Response:
    return Response(render_prometheus(metrics_snapshot(), model_info(), monitor_status.current()),
                    media_type=PROMETHEUS_CONTENT_TYPE)
