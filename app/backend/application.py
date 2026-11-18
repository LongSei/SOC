"""FastAPI Application Factory for SOC Copilot (Component C).

Inherited from the OtelTrace application factory:
- Modular router mounting
- Clean CORS middleware
- Automatic database schema initialization on startup lifespan
- GZip response compression
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.backend.api.actions import router as actions_router
from app.backend.api.alerts import router as alerts_router
from app.backend.api.audit import router as audit_router
from app.backend.api.briefs import router as briefs_router
from app.backend.api.health import router as health_router
from app.backend.api.ingest import router as ingest_router
from app.backend.api.references import router as references_router
from app.backend.api.session import router as session_router
from app.backend.core.config import settings
from app.backend.core.security import describe_auth
from app.backend.core.database import init_db
from app.backend.repositories.db import SOCRepository
from app.backend.services.brief_queue import get_brief_queue
from app.backend.services.brief_worker import BRIEF_WORKER_MODES, get_brief_runner

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("soc-copilot-app")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    log.info("Starting SOC Copilot Application (Component C)...")
    auth = describe_auth()
    if auth["mode"] == "dev-open":
        log.warning("SOC_AUTH_MODE=dev-open: API KHÔNG xác thực; chỉ dùng phát triển cục bộ.")
    elif not any(auth["credentials_per_role"].values()):
        log.warning("Chưa cấu hình credential: mọi API (trừ /health) trả 401 (fail closed).")
    init_db()
    if settings.brief_worker not in BRIEF_WORKER_MODES:
        raise ValueError(f"SOC_BRIEF_WORKER không hợp lệ: {settings.brief_worker!r}")
    queue = None
    if settings.auto_dispatch_brief and settings.brief_worker != "disabled":
        requeued = SOCRepository().requeue_orphaned_leases()
        if requeued:
            log.warning("%d brief job đang lease từ process trước được xếp lại (giới hạn attempts).", requeued)
        if settings.brief_worker in ("stub", "gemini"):
            get_brief_runner()  # nạp corpus/generator một lần khi khởi động
            log.info("Brief worker: %s", get_brief_runner().describe())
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


def create_app() -> FastAPI:
    app = FastAPI(
        title="SOC Copilot API",
        description="Intelligent Network Intrusion Detection & Incident Triage (Component C)",
        version="0.1.0",
        lifespan=lifespan,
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
        )
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    # Mount API Routers
    app.include_router(health_router)
    app.include_router(ingest_router)
    app.include_router(alerts_router)
    app.include_router(actions_router)
    app.include_router(briefs_router)
    app.include_router(audit_router)
    app.include_router(references_router)
    app.include_router(session_router)

    # Static SPA UI or fallback embedded dashboard
    dist_dir = Path(__file__).resolve().parent.parent / "ui" / "dist"
    if (dist_dir / "index.html").exists():
        if (dist_dir / "assets").exists():
            app.mount("/assets", StaticFiles(directory=str(dist_dir / "assets")), name="spa-assets")

        @app.get("/", include_in_schema=False)
        def serve_spa():
            return FileResponse(dist_dir / "index.html")
    else:
        # Minimal Built-in Web Shell (OtelTrace-inspired Dashboard)
        @app.get("/", response_class=HTMLResponse, tags=["ui"])
        def get_dashboard_ui() -> str:
            return """
        <!DOCTYPE html>
        <html lang="vi">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>SOC Copilot — Incident Triage Dashboard</title>
            <link href="https://cdn.jsdelivr.net/npm/tailwindcss@2.2.19/dist/tailwind.min.css" rel="stylesheet">
            <style>
                body { background-color: #0f172a; color: #f8fafc; font-family: ui-sans-serif, system-ui, sans-serif; }
                .badge-critical { background-color: #ef4444; color: white; }
                .badge-high { background-color: #f97316; color: white; }
                .badge-medium { background-color: #eab308; color: black; }
                .badge-low { background-color: #3b82f6; color: white; }
                .badge-unscored { background-color: #64748b; color: white; }
            </style>
        </head>
        <body class="p-6">
            <div class="max-w-7xl mx-auto">
                <header class="flex justify-between items-center mb-8 border-b border-slate-700 pb-4">
                    <div>
                        <h1 class="text-2xl font-bold tracking-tight text-white flex items-center gap-2">
                            🛡️ SOC Copilot <span class="text-xs font-mono uppercase bg-indigo-600 px-2 py-0.5 rounded text-white">v0.1.0 (Component C)</span>
                        </h1>
                        <p class="text-sm text-slate-400">Intelligent Network Intrusion Detection & Incident Triage — UNSW-NB15</p>
                    </div>
                    <div class="flex gap-4">
                        <button onclick="refreshAlerts()" class="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-sm font-semibold rounded-lg shadow">🔄 Tải lại</button>
                    </div>
                </header>

                <div class="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-8">
                    <div class="bg-slate-800 p-5 rounded-xl border border-slate-700">
                        <div class="text-xs uppercase font-medium text-slate-400">Tổng cảnh báo (Alerts)</div>
                        <div id="stat-total" class="text-3xl font-extrabold mt-1 text-white">0</div>
                    </div>
                    <div class="bg-slate-800 p-5 rounded-xl border border-slate-700">
                        <div class="text-xs uppercase font-medium text-slate-400">Ưu tiên cao (Critical / High)</div>
                        <div id="stat-critical" class="text-3xl font-extrabold mt-1 text-red-400">0</div>
                    </div>
                    <div class="bg-slate-800 p-5 rounded-xl border border-slate-700">
                        <div class="text-xs uppercase font-medium text-slate-400">Trạng thái Ingestion & Store</div>
                        <div class="text-sm font-semibold mt-2 text-emerald-400 flex items-center gap-1">● Sẵn sàng (SQLite WAL / Supabase-ready)</div>
                    </div>
                </div>

                <div class="bg-slate-800 rounded-xl border border-slate-700 overflow-hidden shadow-xl">
                    <div class="p-4 border-b border-slate-700 flex justify-between items-center">
                        <h2 class="text-lg font-semibold text-white">Hàng đợi Cảnh báo (Alert Triage Queue)</h2>
                        <span class="text-xs text-slate-400">Sắp xếp theo bất biến: Priority DESC, Score DESC, Event ID ASC</span>
                    </div>
                    <div class="overflow-x-auto">
                        <table class="w-full text-left text-sm text-slate-300">
                            <thead class="bg-slate-900 text-xs uppercase tracking-wider text-slate-400">
                                <tr>
                                    <th class="p-4">Alert ID</th>
                                    <th class="p-4">Event ID / Run</th>
                                    <th class="p-4">Priority</th>
                                    <th class="p-4">ML Score</th>
                                    <th class="p-4">Case Status</th>
                                    <th class="p-4">Brief</th>
                                    <th class="p-4 text-right">Hành động Analyst</th>
                                </tr>
                            </thead>
                            <tbody id="alerts-tbody" class="divide-y divide-slate-700">
                                <tr><td colspan="7" class="p-8 text-center text-slate-500">Đang tải dữ liệu cảnh báo...</td></tr>
                            </tbody>
                        </table>
                    </div>
                </div>
            </div>

            <script>
                async function refreshAlerts() {
                    try {
                        const res = await fetch('/api/v1/alerts');
                        const data = await res.json();
                        const tbody = document.getElementById('alerts-tbody');
                        let total = data.length;
                        let critical = 0;

                        if (total === 0) {
                            tbody.innerHTML = '<tr><td colspan="7" class="p-8 text-center text-slate-500">Chưa có cảnh báo nào trong hệ thống. Hãy gửi event từ simulator.</td></tr>';
                            document.getElementById('stat-total').innerText = '0';
                            document.getElementById('stat-critical').innerText = '0';
                            return;
                        }

                        tbody.innerHTML = data.map(a => {
                            if (a.priority === 'Critical' || a.priority === 'High') critical++;
                            let badgeClass = 'badge-low';
                            if (a.priority === 'Critical') badgeClass = 'badge-critical';
                            else if (a.priority === 'High') badgeClass = 'badge-high';
                            else if (a.priority === 'Medium') badgeClass = 'badge-medium';
                            else if (a.priority === 'Unscored') badgeClass = 'badge-unscored';

                            return `
                                <tr class="hover:bg-slate-700 transition">
                                    <td class="p-4 font-mono font-bold text-indigo-400">${a.alert_id}</td>
                                    <td class="p-4 text-xs font-mono text-slate-400">${a.event_id}<br><span class="text-slate-500">${a.run_id}</span></td>
                                    <td class="p-4"><span class="px-2.5 py-1 text-xs font-bold rounded-full ${badgeClass}">${a.priority}</span></td>
                                    <td class="p-4 font-mono">${a.score !== null ? a.score.toFixed(4) : 'N/A'}</td>
                                    <td class="p-4"><span class="px-2 py-0.5 text-xs rounded bg-slate-900 text-slate-300 uppercase">${a.case_status}</span></td>
                                    <td class="p-4"><span class="text-xs ${a.brief_status === 'ready' ? 'text-emerald-400' : 'text-amber-400'}">${a.brief_status}</span></td>
                                    <td class="p-4 text-right space-x-1">
                                        <button onclick="handleAction('${a.alert_id}', 'acknowledge')" class="px-2.5 py-1 bg-slate-700 hover:bg-slate-600 rounded text-xs">Xác nhận</button>
                                        <button onclick="handleAction('${a.alert_id}', 'escalate')" class="px-2.5 py-1 bg-amber-600 hover:bg-amber-700 rounded text-xs text-white">Chuyển cấp</button>
                                        <button onclick="handleAction('${a.alert_id}', 'false_positive')" class="px-2.5 py-1 bg-rose-700 hover:bg-rose-800 rounded text-xs text-white">False Positive</button>
                                        <button onclick="handleAction('${a.alert_id}', 'close')" class="px-2.5 py-1 bg-emerald-700 hover:bg-emerald-800 rounded text-xs text-white">Đóng</button>
                                    </td>
                                </tr>
                            `;
                        }).join('');

                        document.getElementById('stat-total').innerText = total;
                        document.getElementById('stat-critical').innerText = critical;
                    } catch (e) {
                        console.error(e);
                    }
                }

                async function handleAction(alertId, actionType) {
                    const reason = prompt(`Nhập lý do thực hiện hành động [${actionType}]:`, 'Xác minh bởi chuyên viên SOC');
                    if (reason === null) return;
                    await fetch(`/api/v1/alerts/${alertId}/actions`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ action: actionType, reason: reason, user_id: 'analyst-ui' })
                    });
                    refreshAlerts();
                }

                refreshAlerts();
                setInterval(refreshAlerts, 5000);
            </script>
        </body>
        </html>
        """

    return app
