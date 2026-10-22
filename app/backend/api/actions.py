"""Analyst Actions API Router for SOC Copilot (Component C)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.backend.core.security import require_api_key
from app.backend.models.contracts import AlertOutput, AnalystActionRequest
from app.backend.repositories.db import SOCRepository
from app.backend.services.action_service import ActionService

router = APIRouter(prefix="/api/v1", tags=["actions"])


def get_action_service() -> ActionService:
    return ActionService(SOCRepository())


@router.post(
    "/alerts/{alert_id}/actions",
    response_model=AlertOutput,
    dependencies=[Depends(require_api_key)],
)
def record_analyst_action(
    alert_id: str,
    payload: AnalystActionRequest,
    service: ActionService = Depends(get_action_service),
) -> Any:
    """Record an analyst triage decision (Acknowledge, Escalate, False Positive, Close)."""
    updated_alert = service.execute_action(
        alert_id=alert_id,
        action=payload.action,
        user_id=payload.user_id or "analyst-default",
        reason=payload.reason,
    )
    if not updated_alert:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Alert {alert_id} not found",
        )
    return updated_alert
