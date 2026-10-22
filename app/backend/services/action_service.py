"""Analyst Action Service for SOC Copilot (Human Oversight - FR-06).

Handles analyst triage decisions:
- Acknowledge, Escalate, False Positive, Close Case, Request Evidence.
- Enforces 100% audit logging.
- Prohibits automated network remediation.
"""
from __future__ import annotations

from typing import Optional

from app.backend.models.contracts import ActionType, AlertOutput, CaseStatus
from app.backend.repositories.db import SOCRepository


class ActionService:
    def __init__(self, repo: SOCRepository):
        self.repo = repo

    def execute_action(
        self,
        alert_id: str,
        action: ActionType,
        user_id: str = "analyst-default",
        reason: Optional[str] = None,
    ) -> Optional[AlertOutput]:
        alert = self.repo.get_alert(alert_id)
        if not alert:
            return None

        # Map action to new case status
        status_map = {
            ActionType.ACKNOWLEDGE: CaseStatus.ACKNOWLEDGED,
            ActionType.FALSE_POSITIVE: CaseStatus.FALSE_POSITIVE,
            ActionType.ESCALATE: CaseStatus.ESCALATED,
            ActionType.CLOSE: CaseStatus.CLOSED,
            ActionType.REQUEST_EVIDENCE: CaseStatus.INVESTIGATING,
        }
        new_status = status_map.get(action, CaseStatus.INVESTIGATING)

        # Update case status
        self.repo.update_alert_case_status(alert_id, new_status)

        # Record action in oversight ledger & audit log
        self.repo.record_action(
            alert_id=alert_id,
            action_type=action,
            user_id=user_id,
            reason=reason,
        )

        return self.repo.get_alert(alert_id)
