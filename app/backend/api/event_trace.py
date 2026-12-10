"""Read-only projection for event reconciliation; C remains the state owner."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from app.backend.core.security import require_reader
from app.backend.repositories.db import SOCRepository

router = APIRouter(prefix="/api/v1", tags=["event-trace"], dependencies=[Depends(require_reader)])


@router.get("/runs")
def list_runs(limit: int = Query(50, ge=1, le=200)):
    return {"items": SOCRepository().list_runs(limit=limit)}


@router.get("/runs/{run_id}/events")
def list_run_events(
    run_id: str = Path(min_length=1, max_length=120),
    limit: int = Query(100, ge=1, le=500),
    cursor: Optional[str] = Query(None, pattern=r"^[0-9]{1,18}$"),
):
    items, last = SOCRepository().list_run_events(run_id, limit=limit, after=int(cursor) if cursor else 0)
    return {"run_id": run_id, "items": items, "next_cursor": None if last is None else str(last)}


@router.get("/runs/{run_id}/events/{event_id}")
def event_trace(run_id: str = Path(min_length=1, max_length=120),
                event_id: str = Path(min_length=1, max_length=120)):
    result = SOCRepository().get_event_trace(run_id, event_id)
    if result is None:
        raise HTTPException(404, "EVENT_NOT_FOUND")
    return result
