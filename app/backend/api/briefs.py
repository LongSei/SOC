"""Brief Results API Router (Component D Worker Interface).

C là writer: callback chỉ được ghi BriefResult cho job C đã tạo, đúng run/event/alert,
một lần (idempotent khi gửi lại y hệt, 409 khi khác). Không đổi score/priority/case.
"""
from __future__ import annotations

from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, status

from app.backend.core.security import Principal, require_worker
from app.backend.models.contracts import BriefResultInput
from app.backend.repositories.db import (
    BriefResultRejected,
    ConflictError,
    SOCRepository,
    UnknownJobError,
    brief_result_audit_details,
)

router = APIRouter(prefix="/api/v1", tags=["briefs"])


def get_repo() -> SOCRepository:
    return SOCRepository()


@router.post(
    "/briefs/results",
    status_code=status.HTTP_200_OK,
)
def submit_brief_result(
    result: BriefResultInput,
    principal: Principal = Depends(require_worker),
    repo: SOCRepository = Depends(get_repo),
) -> Dict[str, str]:
    """Callback endpoint for LLM Brief Worker (Component D) to deliver BriefResult."""
    try:
        outcome = repo.accept_brief_result(result)
    except UnknownJobError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="UNKNOWN_JOB") from None
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except BriefResultRejected as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from None

    if outcome == "duplicate":
        return {"status": "duplicate", "job_id": result.job_id}

    repo.record_audit(
        event_type="BRIEF_RESULT_RECEIVED",
        entity_id=result.alert_id,
        user_id=principal.user_id,
        details={**brief_result_audit_details(result), "delivery": "callback"},
    )
    return {"status": "accepted", "job_id": result.job_id}
