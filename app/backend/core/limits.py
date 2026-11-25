"""Giới hạn request và header an toàn (issue #36).

- ``BodyLimitMiddleware`` (ASGI thuần): body lớn hơn ``max_body_bytes`` -> 413 ``BODY_TOO_LARGE``,
  kiểm cả Content-Length khai báo lẫn số byte nhận thật (chunked / khai báo sai). Body được đọc
  hết trước khi tới router nên endpoint không bao giờ thấy body vượt giới hạn.
- Thêm header an toàn cho mọi response: nosniff, chặn nhúng frame, không gửi Referer.
- ``RateLimiter``: cửa sổ trượt 1 s theo principal, trong process (reset khi restart).
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict

from app.backend.core import counters

SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
]
_BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _json_response(status: int, body: Dict[str, Any]):
    payload = json.dumps(body).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]
    return headers, payload


class BodyLimitMiddleware:
    def __init__(self, app: Callable, max_body_bytes: Callable[[], int]):
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                names = {k.lower() for k, _ in message.get("headers", [])}
                extra = [h for h in SECURITY_HEADERS if h[0] not in names]
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        limit = self.max_body_bytes()
        if limit <= 0 or scope.get("method") not in _BODY_METHODS:
            await self.app(scope, receive, send_with_headers)
            return

        async def reject():
            counters.incr("http_413_body_too_large")
            headers, payload = _json_response(413, {"detail": "Request body too large",
                                                    "error_code": "BODY_TOO_LARGE", "max_bytes": limit})
            await send_with_headers({"type": "http.response.start", "status": 413, "headers": headers})
            await send_with_headers({"type": "http.response.body", "body": payload})

        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    if int(value) > limit:
                        await reject()
                        return
                except ValueError:
                    pass

        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body = message.get("body", b"")
            size += len(body)
            if size > limit:
                await reject()
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break

        buffered = b"".join(chunks)
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        await self.app(scope, replay, send_with_headers)


class RateLimiter:
    """Đếm số đơn vị (event) mỗi principal trong 1 s gần nhất."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: Dict[str, Deque[tuple[float, int]]] = {}

    def allow(self, key: str, units: int, limit_per_s: int) -> bool:
        if limit_per_s <= 0:
            return True
        now = time.monotonic()
        with self._lock:
            window = self._hits.setdefault(key, deque())
            while window and now - window[0][0] >= 1.0:
                window.popleft()
            used = sum(n for _, n in window)
            if used + units > limit_per_s:
                return False
            window.append((now, units))
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


ingest_rate_limiter = RateLimiter()
