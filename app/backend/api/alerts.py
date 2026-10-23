"""Alerts API Router for SOC Copilot (Component C)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.backend.models.contracts import AlertOutput
from app.backend.repositories.db import SOCRepository

router = APIRouter(prefix="/api/v1", tags=["alerts"])


def get_repo() -> SOCRepository:
    return SOCRepository()


@router.get("/alerts", response_model=List[AlertOutput])
def list_alerts(
    priority: Optional[str] = Query(None, description="Filter by priority: Critical, High, Medium, Low, Unscored"),
    case_status: Optional[str] = Query(None, description="Filter by case status: open, acknowledged, etc."),
    brief_status: Optional[str] = Query(None, description="Filter by brief status: pending, ready, failed"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    repo: SOCRepository = Depends(get_repo),
) -> List[AlertOutput]:
    """List SOC alerts sorted by Priority DESC, Score DESC, Event ID ASC."""
    return repo.list_alerts(
        priority=priority,
        case_status=case_status,
        brief_status=brief_status,
        limit=limit,
        offset=offset,
    )


@router.get("/alerts/{alert_id}", response_model=AlertOutput)
def get_alert(alert_id: str, repo: SOCRepository = Depends(get_repo)) -> AlertOutput:
    """Retrieve full details of a specific alert."""
    alert = repo.get_alert(alert_id)
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Alert {alert_id} not found")
    return alert


@router.get("/alerts/{alert_id}/brief")
def get_alert_brief(alert_id: str, repo: SOCRepository = Depends(get_repo)) -> Dict[str, Any]:
    """Retrieve the Incident Brief result associated with an alert."""
    brief = repo.get_brief_for_alert(alert_id)
    if not brief:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Brief for alert {alert_id} not found or still pending.",
        )
    return brief
