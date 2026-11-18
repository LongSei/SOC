"""Analyst Action Service for SOC Copilot (Human Oversight - FR-06, issue #32).

- Acknowledge, Request Evidence, Escalate, False Positive, Close.
- Transition kiểm theo case_status hiện tại; state + action ledger + audit trong một transaction.
- user_id lấy từ credential phía server (API truyền vào), không từ body client.
- Không có remediation mạng tự động.

Bảng transition là đề xuất development của C (chưa qua contract review): ``closed`` là trạng
thái cuối; không lặp lại cùng trạng thái (double click -> 409, không thêm audit).
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

from app.backend.models.contracts import ActionType, AlertOutput, CaseStatus
from app.backend.repositories.db import InvalidTransition, SOCRepository  # noqa: F401 (re-export)

OPEN, ACK, INV, ESC, FP, CLOSED = (
    CaseStatus.OPEN, CaseStatus.ACKNOWLEDGED, CaseStatus.INVESTIGATING,
    CaseStatus.ESCALATED, CaseStatus.FALSE_POSITIVE, CaseStatus.CLOSED,
)

# action -> (trạng thái mới, các trạng thái được phép đi từ đó)
TRANSITIONS: Dict[ActionType, Tuple[CaseStatus, Tuple[CaseStatus, ...]]] = {
    ActionType.ACKNOWLEDGE: (ACK, (OPEN,)),
    ActionType.REQUEST_EVIDENCE: (INV, (OPEN, ACK, ESC)),
    ActionType.ESCALATE: (ESC, (OPEN, ACK, INV)),
    ActionType.FALSE_POSITIVE: (FP, (OPEN, ACK, INV, ESC)),
    ActionType.CLOSE: (CLOSED, (OPEN, ACK, INV, ESC, FP)),
}


class ActionService:
    def __init__(self, repo: SOCRepository):
        self.repo = repo

    def execute_action(
        self,
        alert_id: str,
        action: ActionType,
        user_id: str,
        reason: Optional[str] = None,
    ) -> Optional[AlertOutput]:
        """Returns alert sau action, None nếu không có alert. Raises InvalidTransition."""
        new_status, allowed_from = TRANSITIONS[action]
        try:
            return self.repo.apply_action(alert_id, action, new_status, allowed_from, user_id, reason)
        except KeyError:
            return None
