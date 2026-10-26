"""Ingest API Router for SOC Copilot (Component C)."""
from __future__ import annotations

from typing import Any, Dict, List, Union

from fastapi import APIRouter, Depends, HTTPException, status

from app.backend.core.security import require_ingest_key
from app.backend.models.contracts import AlertOutput, EventInput
from app.backend.repositories.db import ConflictError, SOCRepository
from app.backend.services.ingest_service import IngestService

router = APIRouter(prefix="/api/v1", tags=["ingest"])


def get_ingest_service() -> IngestService:
    return IngestService(SOCRepository())


@router.post(
    "/events",
    response_model=Union[AlertOutput, List[AlertOutput]],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_ingest_key)],
)
def ingest_events(
    payload: Union[EventInput, List[EventInput]],
    service: IngestService = Depends(get_ingest_service),
) -> Any:
    """Ingest one or more network-flow events from dataset / simulator."""
    if isinstance(payload, list):
        results = []
        for event in payload:
            try:
                alert, _ = service.process_event(event)
                results.append(alert)
            except ConflictError as e:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
        return results

    try:
        alert, _ = service.process_event(payload)
        return alert
    except ConflictError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
