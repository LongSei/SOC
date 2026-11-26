"""Read-only projection for event reconciliation; C remains the state owner."""
from fastapi import APIRouter, Depends, HTTPException, Path
from app.backend.core.security import require_reader
from app.backend.repositories.db import SOCRepository

router = APIRouter(prefix="/api/v1", tags=["event-trace"], dependencies=[Depends(require_reader)])


@router.get("/runs/{run_id}/events/{event_id}")
def event_trace(run_id: str = Path(min_length=1, max_length=120),
                event_id: str = Path(min_length=1, max_length=120)):
    result = SOCRepository().get_event_trace(run_id, event_id)
    if result is None:
        raise HTTPException(404, "EVENT_NOT_FOUND")
    return result
