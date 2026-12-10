"""Alerts API Router for SOC Copilot (Component C)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.backend.core.security import require_reader
from app.backend.models.contracts import AlertOutput, BriefStatus, CaseStatus, PriorityLevel
from app.backend.repositories.db import SOCRepository
from app.backend.services.feature_deviation import DEFAULT_TOP, MAX_TOP, compute_deviation, load_quantiles

router = APIRouter(prefix="/api/v1", tags=["alerts"], dependencies=[Depends(require_reader)])


def get_repo() -> SOCRepository:
    return SOCRepository()


@router.get("/alerts", response_model=List[AlertOutput])
def list_alerts(
    response: Response,
    priority: Optional[PriorityLevel] = Query(None, description="Critical, High, Medium, Low, Unscored"),
    case_status: Optional[CaseStatus] = Query(None, description="open, acknowledged, ..."),
    brief_status: Optional[BriefStatus] = Query(None, description="not_requested, pending, ready, failed"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    repo: SOCRepository = Depends(get_repo),
) -> List[AlertOutput]:
    """List SOC alerts sorted by Priority DESC, Score DESC (NULL last), Event ID ASC.

    Header ``X-Total-Count`` cho tổng số alert khớp bộ lọc (không phụ thuộc limit/offset), để UI
    biết danh sách đang bị cắt. Body giữ nguyên ``List[AlertOutput]``.
    """
    filters = dict(
        priority=priority.value if priority else None,
        case_status=case_status.value if case_status else None,
        brief_status=brief_status.value if brief_status else None,
    )
    items = repo.list_alerts(**filters, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(repo.count_alerts(**filters)["total"])
    return items


@router.get("/alerts/count")
def count_alerts(
    priority: Optional[PriorityLevel] = Query(None, description="Critical, High, Medium, Low, Unscored"),
    case_status: Optional[CaseStatus] = Query(None, description="open, acknowledged, ..."),
    brief_status: Optional[BriefStatus] = Query(None, description="not_requested, pending, ready, failed"),
    repo: SOCRepository = Depends(get_repo),
) -> Dict[str, Any]:
    """Tổng số alert và phân rã theo priority/case_status/brief_status, cùng bộ lọc với /alerts.

    Thẻ tổng số trên UI dùng endpoint này thay vì độ dài một trang danh sách.
    """
    return repo.count_alerts(
        priority=priority.value if priority else None,
        case_status=case_status.value if case_status else None,
        brief_status=brief_status.value if brief_status else None,
    )


@router.get("/alerts/{alert_id}", response_model=AlertOutput)
def get_alert(alert_id: str, repo: SOCRepository = Depends(get_repo)) -> AlertOutput:
    """Retrieve full details of a specific alert."""
    alert = repo.get_alert(alert_id)
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Alert {alert_id} not found")
    return alert


@router.get("/alerts/{alert_id}/feature-deviation")
def get_alert_feature_deviation(
    alert_id: str,
    top: int = Query(DEFAULT_TOP, ge=1, le=MAX_TOP),
    repo: SOCRepository = Depends(get_repo),
) -> Dict[str, Any]:
    """Feature lệch nhất của flow so với dải p10-p90 của train (chỉ đọc, không đổi alert).

    Mô tả vị trí so với phân bố train, không phải đóng góp của model hay ngưỡng tấn công.
    """
    alert = repo.get_alert(alert_id)
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Alert {alert_id} not found")
    result = compute_deviation(alert.flow_features, load_quantiles(), top=top)
    return {"alert_id": alert.alert_id, "run_id": alert.run_id, "event_id": alert.event_id, **result}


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
