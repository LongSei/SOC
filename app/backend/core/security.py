"""Xác thực và phân quyền API của SOC Copilot (Component C, issue #28).

Mặc định FAIL CLOSED: chưa cấu hình credential thì mọi API (trừ /health, /ready) trả 401.
``SOC_AUTH_MODE=dev-open`` mở toàn bộ cho phát triển cục bộ và phải được đặt rõ ràng.

Vai trò (role):
- ``reader``: đọc alert/brief/audit/tài liệu tham chiếu.
- ``analyst``: reader + action triage (ack/FP/escalate/close/request evidence).
- ``ingest``: chỉ POST Event; không đọc case, không action.
- ``worker``: chỉ callback BriefResult; không action, không ingest.

Credential (cấu hình phía server, không đưa vào bundle UI):
- ``SOC_AUTH_TOKENS="role:user_id:token,role:user_id:token"`` (nhiều role cho một token: lặp dòng).
- Key cũ vẫn dùng được: ``SOC_API_KEY`` -> analyst ``analyst``; ``SOC_INGEST_API_KEY`` -> ingest
  ``ingest`` (không có thì SOC_API_KEY cũng được ingest như trước); ``SOC_WORKER_API_KEY`` ->
  worker ``llm-worker``.
Gửi kèm ``Authorization: Bearer <token>``, ``X-API-Key``, ``X-Worker-Key`` hoặc cookie phiên
``soc_session`` (HttpOnly, SameSite=Strict, tạo qua ``POST /api/v1/session``).
user_id dùng cho audit luôn lấy từ credential, không lấy từ body client.
"""
from __future__ import annotations

import hmac
import logging
from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Optional, Tuple

from fastapi import HTTPException, Request

from app.backend.core.config import settings

log = logging.getLogger("soc-security")

ROLES = ("reader", "analyst", "ingest", "worker")
IMPLIED_ROLES = {"analyst": {"reader"}}
SESSION_COOKIE = "soc_session"
AUTH_MODES = ("keys", "dev-open")


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: FrozenSet[str]
    source: str  # "token" | "dev-open"

    def has(self, role: str) -> bool:
        return role in self.roles


DEV_OPEN_PRINCIPAL = Principal("dev-open-user", frozenset(ROLES), "dev-open")


def auth_mode() -> str:
    mode = (settings.auth_mode or "keys").strip().lower()
    return mode if mode in AUTH_MODES else "keys"  # giá trị lạ -> fail closed


def _expand(roles: set) -> FrozenSet[str]:
    out = set(roles)
    for role in roles:
        out |= IMPLIED_ROLES.get(role, set())
    return frozenset(out)


def parse_token_spec(spec: str) -> List[Tuple[str, str, str]]:
    """``role:user_id:token`` cách nhau dấu phẩy. Bỏ qua mục sai (log tên role, không log token)."""
    entries = []
    for raw in (spec or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        parts = raw.split(":", 2)
        if len(parts) != 3 or parts[0] not in ROLES or not parts[1] or len(parts[2]) < 16:
            log.error("Bỏ qua một mục SOC_AUTH_TOKENS không hợp lệ (cần role:user_id:token, token >= 16 ký tự)")
            continue
        entries.append((parts[0], parts[1], parts[2]))
    return entries


def token_registry() -> Dict[str, Principal]:
    grants: Dict[str, Tuple[str, set]] = {}

    def grant(token: str, role: str, user_id: str) -> None:
        if not token:
            return
        uid, roles = grants.get(token, (user_id, set()))
        roles.add(role)
        grants[token] = (uid, roles)

    for role, user_id, token in parse_token_spec(settings.auth_tokens):
        grant(token, role, user_id)
    grant(settings.api_key, "analyst", "analyst")
    grant(settings.ingest_api_key or settings.api_key, "ingest", "ingest")
    grant(settings.worker_api_key, "worker", "llm-worker")
    return {token: Principal(uid, _expand(roles), "token") for token, (uid, roles) in grants.items()}


def lookup(token: Optional[str]) -> Optional[Principal]:
    if not token:
        return None
    found = None
    for known, principal in token_registry().items():
        if hmac.compare_digest(known.encode(), token.encode()):  # so khớp hằng thời gian
            found = principal
    return found


def presented_tokens(request: Request) -> List[str]:
    tokens = []
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        tokens.append(auth[7:].strip())
    for header in ("x-api-key", "x-worker-key"):
        if request.headers.get(header):
            tokens.append(request.headers[header])
    if request.cookies.get(SESSION_COOKIE):
        tokens.append(request.cookies[SESSION_COOKIE])
    return tokens


def authenticate(request: Request) -> Optional[Principal]:
    if auth_mode() == "dev-open":
        return DEV_OPEN_PRINCIPAL
    for token in presented_tokens(request):
        principal = lookup(token)
        if principal is not None:
            return principal
    return None


def require_role(role: str):
    if role not in ROLES:
        raise ValueError(role)

    async def dependency(request: Request) -> Principal:
        principal = authenticate(request)
        if principal is None:
            raise HTTPException(status_code=401, detail="AUTH_REQUIRED",
                                headers={"WWW-Authenticate": "Bearer"})
        if not principal.has(role):
            raise HTTPException(status_code=403, detail=f"ROLE_REQUIRED:{role}")
        request.state.principal = principal
        return principal

    dependency.__name__ = f"require_{role}"
    return dependency


require_reader = require_role("reader")
require_analyst = require_role("analyst")
require_ingest = require_role("ingest")
require_worker = require_role("worker")

# Tên cũ (prototype/server.py và router cũ import các tên này).
require_api_key = require_analyst
require_ingest_key = require_ingest
require_worker_key = require_worker


def key_matches(supplied: Optional[str], expected: str) -> bool:
    """So khớp an toàn; expected rỗng không bao giờ khớp."""
    return bool(expected) and supplied is not None and hmac.compare_digest(supplied, expected)


def describe_auth() -> Dict[str, object]:
    """Cho /api/v1/status và /ready: không lộ token, chỉ mode và số credential theo role."""
    registry = token_registry()
    per_role = {role: sum(1 for p in registry.values() if role in p.roles) for role in ROLES}
    mode = auth_mode()
    return {"mode": mode, "fail_closed": mode == "keys", "credentials_per_role": per_role}
