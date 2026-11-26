"""Analyst Actions API Router for SOC Copilot (Component C)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.backend.core.security import Principal, require_analyst
from app.backend.models.contracts import AlertOutput, AnalystActionRequest
from app.backend.repositories.db import SOCRepository
from app.backend.services.action_service import ActionService, InvalidTransition

router = APIRouter(prefix="/api/v1", tags=["actions"])


def get_action_service() -> ActionService:
    return ActionService(SOCRepository())


@router.post(
    "/alerts/{alert_id}/actions",
    response_model=AlertOutput,
)
def record_analyst_action(
    alert_id: str,
    payload: AnalystActionRequest,
    principal: Principal = Depends(require_analyst),
    service: ActionService = Depends(get_action_service),
) -> Any:
    """Record an analyst triage decision (Acknowledge, Escalate, False Positive, Close).

    user_id ghi audit lấy từ credential phía server; ``user_id`` trong body (nếu có) bị bỏ qua.
    """
    try:
        updated_alert = service.execute_action(
            alert_id=alert_id,
            action=payload.action,
            user_id=principal.user_id,
            reason=payload.reason,
        )
    except InvalidTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    if not updated_alert:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Alert {alert_id} not found",
        )
    return updated_alert
