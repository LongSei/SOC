"""Audit Logs API Router for Full Traceability (FR-08)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query

from app.backend.core.security import require_reader
from app.backend.repositories.db import SOCRepository

router = APIRouter(prefix="/api/v1", tags=["audit"], dependencies=[Depends(require_reader)])


def get_repo() -> SOCRepository:
    return SOCRepository()


@router.get("/audit", response_model=List[Dict[str, Any]])
def list_audit_logs(
    entity_id: Optional[str] = Query(None, description="Filter logs by Alert ID or Run ID"),
    limit: int = Query(100, ge=1, le=500),
    repo: SOCRepository = Depends(get_repo),
) -> List[Dict[str, Any]]:
    """Retrieve immutable audit logs for traceability."""
    return repo.list_audit_logs(entity_id=entity_id, limit=limit)
