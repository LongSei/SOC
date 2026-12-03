"""Harness local: thay dispatch mock của C trong app demo riêng, không sửa C.

Chạy loopback một process/worker. Callback qua ASGI transport gọi handler C thật.
Không phải queue bền vững hoặc cơ chế phân quyền production.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import threading
import time

import httpx
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.backend.api.ingest import get_ingest_service
from app.backend.application import create_app
from app.backend.core.config import settings as c_settings
from app.backend.models.contracts import BriefJob
from app.backend.repositories.db import SOCRepository
from app.backend.services.brief_dispatcher import BriefDispatcher
from app.backend.services.ingest_service import IngestService
from llm.config import ROOT, Settings
from llm.gemini import GeminiGenerator
from llm.runtime_config import runtime_retriever
from llm.worker import BriefWorker


@dataclass(frozen=True)
class Deferred:
    job_id: str


class DemoRepository(SOCRepository):
    """Chỉ bỏ qua sentinel của adapter demo, vẫn để C ghi job/state/result thật."""

    def complete_brief_job(self, job_id, attempt, result):
        # Deferred giữ lease đến callback thực; không coi sentinel là BriefResult.
        if isinstance(result, Deferred):
            return None
        return super().complete_brief_job(job_id, attempt, result)

    def save_brief_result(self, result):
        if isinstance(result, Deferred):
            return
        return super().save_brief_result(result)


class DeferredDispatcher(BriefDispatcher):
    def __init__(self, jobs, lock):
        self.jobs = jobs
        self.lock = lock

    def execute_mock_worker(self, job):
        # C đã save_brief_job trước khi tới đây. Không sinh hoặc lưu brief giả.
        with self.lock:
            self.jobs[job.job_id] = {"job": job, "state": "pending", "queued_at": time.perf_counter()}
        return Deferred(job.job_id)


def create_demo_app(worker: BriefWorker | None = None, *, env_file=ROOT / "llm" / ".env"):
    if not c_settings.auto_dispatch_brief:
        raise ValueError("Demo cần SOC_AUTO_DISPATCH_BRIEF=true để C tạo job.")
    active_worker = worker if worker is not None else BriefWorker(
        runtime_retriever(env_file), GeminiGenerator(Settings.load(env_file)))
    app = create_app(reference_retriever=lambda: active_worker.retriever)
    jobs: dict = {}
    lock = threading.Lock()
    app.state.demo_jobs = jobs
    app.state.demo_delivery_metrics = {}

    def demo_ingest_service():
        service = IngestService(DemoRepository())
        service.brief_dispatcher = DeferredDispatcher(jobs, lock)
        return service

    app.dependency_overrides[get_ingest_service] = demo_ingest_service

    @app.get("/demo/jobs")
    def list_jobs():
        with lock:
            return [{"job_id": key, "alert_id": value["job"].alert_id,
                     "state": value["state"]} for key, value in jobs.items()]

    @app.post("/demo/jobs/{job_id}/process")
    async def process_job(job_id: str):
        with lock:
            entry = jobs.get(job_id)
            if not entry:
                raise HTTPException(404, "Job không thuộc tiến trình demo này.")
            if entry["state"] != "pending":
                raise HTTPException(409, "Job đã/đang xử lý; không gọi model lại.")
            entry["state"] = "processing"
            job: BriefJob = entry["job"].model_copy(deep=True)
            queue_wait_ms = (time.perf_counter() - entry["queued_at"]) * 1000
        try:
            result = await run_in_threadpool(active_worker.process, job)
            # Thông qua API handler thật; cùng app/database server, không ghi SQL từ D.
            callback_start = time.perf_counter()
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://demo.local"
            ) as client:
                response = await client.post("/api/v1/briefs/results", json=result.model_dump())
                if response.status_code != 200:
                    raise RuntimeError("Callback chưa nhận kết quả.")
            with lock:
                entry["state"] = "delivered"
                app.state.demo_delivery_metrics[job_id] = {"queue_wait_ms": queue_wait_ms, "callback_ms": (time.perf_counter() - callback_start) * 1000, "callback_status": response.status_code}
            return {"job_id": job_id, "alert_id": job.alert_id,
                    "status": result.status, "error_code": result.error_code,
                    "callback_status": response.status_code}
        except Exception:
            with lock:
                entry["state"] = "delivery_or_processing_failed"
            # Không auto retry: có thể model đã chạy hoặc callback đã ghi.
            raise HTTPException(502, "Demo lỗi; không tự chạy lại để tránh gọi/ghi trùng.") from None

    return app


def main():
    parser = argparse.ArgumentParser(description="Harness D loopback, không dùng production")
    parser.add_argument("--port", type=int, default=30101)
    parser.add_argument("--env-file", type=Path, default=ROOT / "llm" / ".env")
    args = parser.parse_args()
    from app.backend.core.database import get_sqlite_path
    # Tránh vô tình ghi DB thật/memory hoặc khởi chạy nhiều worker.
    db_path = Path(get_sqlite_path()).resolve()
    artifact_root = (ROOT / "artifacts").resolve()
    if artifact_root not in db_path.parents:
        raise SystemExit("Đặt DATABASE_URL tới SQLite riêng trong artifacts/ trước khi chạy demo.")
    app = create_demo_app(env_file=args.env_file)
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=args.port, workers=1)


if __name__ == "__main__":
    main()
