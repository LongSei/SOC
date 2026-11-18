"""Ingest API Router for SOC Copilot (Component C).

- Event đơn: alert -> 201 (body Alert + outcome/duplicate); Not flagged -> 200, không có alert_id.
- Batch: toàn bộ item phải qua Pydantic trước khi xử lý (422 nếu sai). Nếu mọi item thành công
  -> 201; nếu có item conflict/invalid -> 207 với kết quả từng item, item khác vẫn được giữ.
- Trùng (run_id, event_id) cùng payload -> trả kết quả cũ; khác payload -> 409.
- Event invalid (cấu trúc/profile schema) -> 422 INVALID_EVENT, không ghi state, không gọi ML.
- Profile schema đã cấu hình mà không đọc được -> 503 EVENT_SCHEMA_UNAVAILABLE (fail closed).
"""
from __future__ import annotations

from typing import Any, Dict, List, Union

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.backend.core.security import require_ingest_key
from app.backend.models.contracts import EventInput
from app.backend.repositories.db import ConflictError, SOCRepository
from app.backend.services.ingest_service import EventSchemaUnavailable, IngestService, InvalidEventError

router = APIRouter(prefix="/api/v1", tags=["ingest"])


def get_ingest_service() -> IngestService:
    return IngestService(SOCRepository())


def _process(service: IngestService, event: EventInput) -> tuple[int, Dict[str, Any]]:
    ids = {"run_id": event.run_id, "event_id": event.event_id}
    try:
        alert, action, outcome = service.process_event(event)
    except ConflictError as exc:
        return status.HTTP_409_CONFLICT, {**ids, "error_code": "EVENT_PAYLOAD_CONFLICT", "detail": str(exc)}
    except InvalidEventError as exc:
        return status.HTTP_422_UNPROCESSABLE_CONTENT, {**ids, "error_code": "INVALID_EVENT", "errors": exc.errors}
    except EventSchemaUnavailable:
        # Profile schema đã cấu hình nhưng không đọc được: không nhận Event mà không kiểm.
        return status.HTTP_503_SERVICE_UNAVAILABLE, {**ids, "error_code": "EVENT_SCHEMA_UNAVAILABLE"}
    meta = {"outcome": outcome, "duplicate": action == "duplicate"}
    if alert is None:
        return status.HTTP_200_OK, {**ids, **meta}
    return status.HTTP_201_CREATED, {**alert.model_dump(mode="json"), **meta}


@router.post(
    "/events",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_ingest_key)],
)
def ingest_events(
    payload: Union[EventInput, List[EventInput]],
    service: IngestService = Depends(get_ingest_service),
) -> Any:
    """Ingest one or more network-flow events from dataset / simulator."""
    if isinstance(payload, list):
        processed = [_process(service, event) for event in payload]
        if any(code >= 400 for code, _ in processed):
            items = [{**body, "http_status": code} for code, body in processed]
            return JSONResponse(items, status_code=status.HTTP_207_MULTI_STATUS)
        return JSONResponse([body for _, body in processed], status_code=status.HTTP_201_CREATED)

    code, body = _process(service, payload)
    if code == status.HTTP_409_CONFLICT:
        return JSONResponse({"detail": body["detail"], "error_code": body["error_code"],
                             "run_id": body["run_id"], "event_id": body["event_id"]}, status_code=code)
    return JSONResponse(body, status_code=code)
