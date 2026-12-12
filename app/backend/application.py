"""FastAPI Application Factory for SOC Copilot (Component C).

Inherited from the OtelTrace application factory:
- Modular router mounting
- Clean CORS middleware
- Automatic database schema initialization on startup lifespan
- GZip response compression
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.backend import __version__
from app.backend.api.actions import router as actions_router
from app.backend.api.alerts import router as alerts_router
from app.backend.api.nl_query import router as nl_query_router
from app.backend.api.audit import router as audit_router
from app.backend.api.briefs import router as briefs_router
from app.backend.api.health import router as health_router
from app.backend.api.health import status_router
from app.backend.api.ingest import router as ingest_router
from app.backend.api.metrics import prometheus_router
from app.backend.api.metrics import router as metrics_router
from app.backend.api.event_trace import router as event_trace_router
from app.backend.api.references import router as references_router
from app.backend.api.session import router as session_router
from app.backend.core import counters
from app.backend.core.config import API_DOCS_VALUES, api_docs_enabled, settings
from app.backend.core.limits import BodyLimitMiddleware
from app.backend.core.security import describe_auth, require_reader
from app.backend.core.database import init_db
from llm.reference_api import create_reference_router
from llm.runtime_config import runtime_retriever
from app.backend.repositories.db import SOCRepository
from app.backend.services.brief_queue import get_brief_queue
from app.backend.services.brief_worker import BRIEF_WORKER_MODES, get_brief_runner

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("soc-copilot-app")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    log.info("Starting SOC Copilot Application (Component C) v%s...", __version__)
    if os.getenv("SOC_DATA_DIR"):
        log.warning("SOC_DATA_DIR đã deprecated và không được dùng; cấu hình database bằng DATABASE_URL.")
    auth = describe_auth()
    if auth["mode"] == "dev-open":
        log.warning("SOC_AUTH_MODE=dev-open: API KHÔNG xác thực; chỉ dùng phát triển cục bộ.")
    elif not any(auth["credentials_per_role"].values()):
        log.warning("Chưa cấu hình credential: mọi API (trừ /health, /ready) trả 401 (fail closed).")
    init_db()
    if settings.brief_worker not in BRIEF_WORKER_MODES:
        raise ValueError(f"SOC_BRIEF_WORKER không hợp lệ: {settings.brief_worker!r}")
    queue = None
    if settings.auto_dispatch_brief and settings.brief_worker != "disabled":
        requeued = SOCRepository().requeue_orphaned_leases()
        if requeued:
            log.warning("%d brief job đang lease từ process trước được xếp lại (giới hạn attempts).", requeued)
        if settings.brief_worker in ("stub", "gemini"):
            # nạp corpus/generator một lần khi khởi động; lỗi profile retrieval -> dừng rõ ràng (F4)
            log.info("Brief worker: %s", _load_brief_runner().describe())
        queue = get_brief_queue()
        if settings.brief_worker != "mock" and settings.brief_async:
            queue.start(settings.brief_workers)
        else:
            # mock/đồng bộ: không có thread nền; xử lý nốt job đã commit trước restart.
            recovered = queue.drain()
            if recovered:
                log.warning("%d brief job tồn từ lần chạy trước đã được xử lý lại.", recovered)
    yield
    if queue is not None:
        queue.stop()
    log.info("Shutting down SOC Copilot Application.")


_UI_NOT_BUILT = """<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>SOC Copilot</title>
<style>body{font:15px/1.6 system-ui,sans-serif;max-width:640px;margin:48px auto;padding:0 16px;
background:#f7f7f5;color:#1d1d1b}code{background:#ecebe6;padding:1px 4px;border-radius:3px}
@media (prefers-color-scheme: dark){body{background:#17181a;color:#ececea}code{background:#2a2b2e}}</style>
</head><body><h1>SOC Copilot API</h1>
<p>Giao diện dashboard chưa được build. Chạy <code>npm ci --prefix app/ui &amp;&amp; npm run build --prefix app/ui</code>
rồi khởi động lại server.</p>
<p>Liveness: <code>/health</code>. Tài liệu API <code>/docs</code> chỉ có khi bật
<code>SOC_EXPOSE_API_DOCS</code> (mặc định chỉ bật với <code>SOC_AUTH_MODE=dev-open</code>).</p></body></html>"""


def _internal_error(request: Request, exc: Exception) -> JSONResponse:
    # Không trả stack trace/thông điệp lỗi cho client; log đủ để truy vết.
    counters.incr("http_500")
    log.error("Unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path, exc_info=exc)
    return JSONResponse({"detail": "Internal Server Error", "error_code": "INTERNAL_ERROR"}, status_code=500)


async def _request_validation(request: Request, exc: RequestValidationError):
    counters.incr("http_422_request_validation")
    return await request_validation_exception_handler(request, exc)


_RETRIEVAL_HINT = (
    "SOC_BRIEF_WORKER={mode} cần retrieval profile của D nạp được khi khởi động. Profile mặc định "
    "(llm/runtime/public-pdfs-reviewed.v1.json) đọc corpus build trong artifacts/ (Git ignore), nên "
    "checkout sạch chưa có. Đặt D_RETRIEVAL_CONFIG=llm/runtime/legacy-development.v1.json (corpus "
    "development có trong repo) hoặc build corpus theo llm/corpus/README.md; kiểm offline bằng "
    "`python -m llm.runtime_config`. Lỗi gốc: {error}"
)


def _load_brief_runner():
    """Nạp BriefRunner; profile retrieval lỗi -> RuntimeError nêu biến cần đặt (F4).

    Không đổi profile mặc định (quyết định của D), không fallback sang corpus khác.
    """
    try:
        return get_brief_runner()
    except ValueError as exc:
        message = _RETRIEVAL_HINT.format(mode=settings.brief_worker, error=exc)
        log.error(message)
        raise RuntimeError(message) from exc


def _active_reference_retriever():
    # The source reader must resolve against the same in-memory snapshot as C's worker.
    if settings.brief_worker in ("stub", "gemini"):
        return get_brief_runner().retriever
    return runtime_retriever()


def create_app(*, reference_retriever=None) -> FastAPI:
    # F1: tài liệu API chỉ công khai khi bật tường minh hoặc ở dev-open (RUNBOOK mục 6).
    docs = api_docs_enabled(settings)
    if settings.expose_api_docs not in API_DOCS_VALUES:
        log.warning("SOC_EXPOSE_API_DOCS=%r không hợp lệ (auto|true|false); tắt /docs.", settings.expose_api_docs)
    app = FastAPI(
        title="SOC Copilot API",
        description="Intelligent Network Intrusion Detection & Incident Triage (Component C)",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )

    # Middleware
    # Chỉ origin được cấu hình mới gọi API từ trình duyệt khác origin; mặc định same-origin.
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-API-Key"],
            expose_headers=["X-Total-Count"],
        )
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    # Ngoài cùng: giới hạn body (413) + header an toàn cho mọi response.
    app.add_middleware(BodyLimitMiddleware, max_body_bytes=lambda: settings.max_body_bytes)
    app.add_exception_handler(Exception, _internal_error)
    app.add_exception_handler(RequestValidationError, _request_validation)

    # Mount API Routers
    app.include_router(health_router)
    app.include_router(status_router)
    app.include_router(metrics_router)
    app.include_router(prometheus_router)
    app.include_router(event_trace_router)
    app.include_router(ingest_router)
    app.include_router(alerts_router)
    app.include_router(nl_query_router)
    app.include_router(actions_router)
    app.include_router(briefs_router)
    app.include_router(audit_router)
    app.include_router(references_router)
    app.include_router(session_router)
    app.include_router(create_reference_router(reference_retriever or _active_reference_retriever, require_reader))

    # Static SPA UI or fallback embedded dashboard
    dist_dir = Path(__file__).resolve().parent.parent / "ui" / "dist"
    if (dist_dir / "index.html").exists():
        if (dist_dir / "assets").exists():
            app.mount("/assets", StaticFiles(directory=str(dist_dir / "assets")), name="spa-assets")

        @app.get("/", include_in_schema=False)
        def serve_spa():
            return FileResponse(dist_dir / "index.html")
    else:
        # Không còn dashboard HTML nhúng (innerHTML + gọi API không xác thực, issue #36):
        # chỉ trang tĩnh hướng dẫn build UI React. Không có dữ liệu động trong trang.
        @app.get("/", response_class=HTMLResponse, include_in_schema=False)
        def ui_not_built() -> HTMLResponse:
            return HTMLResponse(_UI_NOT_BUILT)

    return app
