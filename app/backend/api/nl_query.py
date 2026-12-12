"""Tìm alert bằng câu hỏi tự nhiên (issue #195, Component C). Chỉ đọc.

- ``POST /api/v1/alerts/nl-query``: dịch câu hỏi thành filter (bộ dịch của D trong
  ``llm.nl_filter``), trả filter + giải thích + ``needs_clarification``. ``execute=true`` (mặc định)
  và không cần làm rõ -> chạy truy vấn và trả ``items``/``total``; cần làm rõ -> không chạy.
  UI gọi với ``execute=false`` để analyst xem/sửa bộ lọc trước khi áp dụng.
- ``POST /api/v1/alerts/query``: chạy filter có cấu trúc (không gọi LLM). Trường lạ hoặc giá trị
  ngoài schema -> 422 ``INVALID_FILTER``. Đây là đường lọc thủ công, dùng được khi LLM lỗi/tắt.

Cả hai cần quyền reader như alerts API; không ghi alert/case/brief. Mỗi lần gọi ghi một dòng audit
(``ALERT_NL_QUERY`` / ``ALERT_FILTER_QUERY``) với câu hỏi đã cắt ngắn và filter, không ghi kết quả.
Bộ dịch: ``SOC_NL_QUERY_TRANSLATOR=rules`` (mặc định, tất định) hoặc ``llm`` (provider theo
``LLM_PROVIDER``; lỗi/thiếu key -> bộ luật kèm ``fallback_reason``). Rate limit theo principal:
``SOC_NL_QUERY_RATE_PER_S`` (mặc định 2/s, 0 = tắt) -> 429 ``RATE_LIMITED``.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.backend.core import counters
from app.backend.core.limits import RateLimiter
from app.backend.core.security import Principal, require_reader
from app.backend.repositories.alert_search import search_alerts
from app.backend.repositories.db import SOCRepository
from llm.nl_filter import (
    DEFAULT_MAX_CALLS_PER_MINUTE,
    FILTER_SCHEMA_VERSION,
    MAX_QUESTION_CHARS,
    CallBudget,
    LLMTranslator,
    QuestionError,
    RuleTranslator,
    build_llm_generator,
    clean_question,
    explain,
    normalize_filter,
    nl_timeout_seconds,
    rule_translate,
    validate_filter,
)

log = logging.getLogger("soc-nl-query")
router = APIRouter(prefix="/api/v1", tags=["alerts"])
AUDIT_QUESTION_CHARS = 120
nl_rate_limiter = RateLimiter()
TRANSLATOR_MODES = ("rules", "llm")


class NLQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    execute: bool = True
    offset: int = Field(0, ge=0, le=100_000)


class FilterQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: Dict[str, Any]
    offset: int = Field(0, ge=0, le=100_000)


class _ConfigErrorTranslator:
    """LLM được bật nhưng dựng provider lỗi (thiếu key...): luôn dùng bộ luật, nêu lý do."""

    model_version = None

    def translate(self, question: str):
        return rule_translate(question, fallback_reason="ERR_LLM_CONFIG")


_translator_lock = threading.Lock()
_translator_cache: Dict[str, Any] = {}


def translator_mode() -> str:
    mode = os.environ.get("SOC_NL_QUERY_TRANSLATOR", "rules").strip().lower()
    return mode if mode in TRANSLATOR_MODES else "rules"


def get_translator():
    mode = translator_mode()
    if mode == "rules":
        return RuleTranslator()
    with _translator_lock:
        if "llm" not in _translator_cache:
            try:
                calls = int(os.environ.get("SOC_NL_QUERY_LLM_CALLS_PER_MIN", DEFAULT_MAX_CALLS_PER_MINUTE))
                _translator_cache["llm"] = LLMTranslator(build_llm_generator(), timeout_seconds=nl_timeout_seconds(),
                                                         call_budget=CallBudget(calls))
            except ValueError as exc:  # thiếu key/cấu hình sai: không log giá trị
                log.warning("Bộ dịch LLM không dựng được (%s); dùng bộ luật từ khóa.", type(exc).__name__)
                _translator_cache["llm"] = _ConfigErrorTranslator()
        return _translator_cache["llm"]


def get_repo() -> SOCRepository:
    return SOCRepository()


def _rate_limited(principal: Principal) -> Optional[JSONResponse]:
    limit = int(os.environ.get("SOC_NL_QUERY_RATE_PER_S", "2"))
    if nl_rate_limiter.allow("nl:" + principal.user_id, 1, limit):
        return None
    counters.incr("nl_query_http_429")
    return JSONResponse({"detail": "Rate limit exceeded", "error_code": "RATE_LIMITED"},
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS, headers={"Retry-After": "1"})


def _run(flt: Dict[str, Any], offset: int) -> Dict[str, Any]:
    items, total = search_alerts(flt, offset=offset)
    return {"items": [item.model_dump() for item in items], "total": total}


@router.post("/alerts/nl-query")
def nl_query(payload: NLQueryRequest, principal: Principal = Depends(require_reader),
             translator=Depends(get_translator), repo: SOCRepository = Depends(get_repo)) -> Any:
    limited = _rate_limited(principal)
    if limited is not None:
        return limited
    try:
        question = clean_question(payload.question)
    except QuestionError as exc:
        return JSONResponse({"detail": "Invalid question", "error_code": str(exc)}, status_code=422)
    result = translator.translate(question)
    body = result.as_dict()
    executed = payload.execute and not result.needs_clarification
    body.update({"executed": executed, "items": [], "total": None})
    if executed:
        body.update(_run(result.filter, payload.offset))
    repo.record_audit(
        "ALERT_NL_QUERY", "alerts:nl-query", principal.user_id,
        {"question": question[:AUDIT_QUESTION_CHARS], "question_chars": len(question),
         "question_sha256": hashlib.sha256(question.encode("utf-8")).hexdigest(),
         "filter": result.filter, "schema_version": FILTER_SCHEMA_VERSION,
         "needs_clarification": result.needs_clarification, "unsupported_terms": result.unsupported_terms,
         "translator": result.translator, "fallback_reason": result.fallback_reason,
         "model_version": result.model_version, "executed": executed, "total": body["total"]},
    )
    counters.incr(f"nl_query_{result.translator}")
    if result.fallback_reason:
        counters.incr("nl_query_llm_fallback")
    return body


@router.post("/alerts/query")
def filter_query(payload: FilterQueryRequest, principal: Principal = Depends(require_reader),
                 repo: SOCRepository = Depends(get_repo)) -> Any:
    errors = validate_filter(payload.filter)
    if errors:
        return JSONResponse({"detail": "Invalid filter", "error_code": "INVALID_FILTER", "errors": errors},
                            status_code=422)
    flt = normalize_filter(payload.filter)
    body = {"schema_version": FILTER_SCHEMA_VERSION, "filter": flt, "explanation": explain(flt),
            **_run(flt, payload.offset)}
    repo.record_audit("ALERT_FILTER_QUERY", "alerts:query", principal.user_id,
                      {"filter": flt, "schema_version": FILTER_SCHEMA_VERSION, "total": body["total"]})
    return body
