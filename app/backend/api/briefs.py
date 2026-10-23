"""Brief Results API Router (Component D Worker Interface)."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status

from app.backend.models.contracts import BriefResultInput
from app.backend.repositories.db import SOCRepository

router = APIRouter(prefix="/api/v1", tags=["briefs"])


def get_repo() -> SOCRepository:
    return SOCRepository()


@router.post("/briefs/results", status_code=status.HTTP_200_OK)
def submit_brief_result(
    result: BriefResultInput,
    repo: SOCRepository = Depends(get_repo),
) -> Dict[str, str]:
    """Callback endpoint for LLM Brief Worker (Component D) to deliver BriefResult."""
    repo.save_brief_result(result)
    repo.record_audit(
        event_type="BRIEF_RESULT_RECEIVED",
        entity_id=result.alert_id,
        user_id="llm-worker",
        details={
            "job_id": result.job_id,
            "status": result.status,
            "error_code": result.error_code,
            "prompt_version": result.prompt_version,
            "corpus_version": result.corpus_version,
        },
    )
    return {"status": "accepted", "job_id": result.job_id}
