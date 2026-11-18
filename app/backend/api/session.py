"""Phiên trình duyệt cho dashboard (issue #28).

UI không chứa key: analyst/reader dán token một lần, server kiểm và đặt cookie ``soc_session``
HttpOnly + SameSite=Strict (JS không đọc được; trình duyệt không gửi cookie cho request
cross-site). Link mở tài liệu tham chiếu (thẻ <a>) cũng được xác thực bằng cookie này.
Chỉ token có role reader/analyst được tạo phiên; token ingest/worker bị từ chối.
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.backend.core.security import SESSION_COOKIE, auth_mode, authenticate, lookup

router = APIRouter(prefix="/api/v1/session", tags=["session"])
SESSION_MAX_AGE_S = 12 * 3600


class SessionRequest(BaseModel):
    token: str = Field(min_length=1, max_length=512)


def _describe(principal) -> Dict[str, Any]:
    return {"user_id": principal.user_id, "roles": sorted(principal.roles),
            "auth_mode": auth_mode(), "source": principal.source}


@router.get("")
def whoami(request: Request) -> Dict[str, Any]:
    principal = authenticate(request)
    if principal is None:
        raise HTTPException(status_code=401, detail="AUTH_REQUIRED")
    return _describe(principal)


@router.post("")
def create_session(payload: SessionRequest, request: Request, response: Response) -> Dict[str, Any]:
    principal = lookup(payload.token)
    if principal is None:
        raise HTTPException(status_code=401, detail="INVALID_TOKEN")
    if not (principal.has("reader") or principal.has("analyst")):
        raise HTTPException(status_code=403, detail="ROLE_REQUIRED:reader")
    response.set_cookie(
        SESSION_COOKIE, payload.token, max_age=SESSION_MAX_AGE_S, httponly=True,
        samesite="strict", secure=request.url.scheme == "https", path="/",
    )
    return _describe(principal)


@router.delete("")
def delete_session(response: Response) -> Dict[str, str]:
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"status": "logged_out"}
