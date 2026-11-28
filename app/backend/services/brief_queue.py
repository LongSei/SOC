"""Worker hàng đợi brief bền trên SQLite (Component C, issue #32).

Luồng: ingest ghi alert + BriefJob(queued) trong một transaction rồi trả response; worker
nền nhận lease job, gọi generator (stub/gemini qua BriefRunner, hoặc mock của C), rồi ghi
kết quả chỉ khi lease còn là của mình (attempt khớp). Không có queue trong RAM:

- Restart: lease của process cũ được trả về ``queued`` (attempts giữ nguyên, giới hạn bởi
  ``SOC_BRIEF_MAX_ATTEMPTS``); job quá ``SOC_BRIEF_DEADLINE_S`` -> expired, alert brief failed.
- Worker chết giữa chừng: lease hết hạn (``SOC_BRIEF_LEASE_S``) -> job được nhận lại.
- Kết quả của attempt cũ tới muộn -> "stale", không ghi đè kết quả mới.
- Generator trả BriefResult failure -> lưu failure (terminal). Lỗi khi ghi -> retry có backoff.

Chỉ C ghi state; worker không đổi priority/score/case_status.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable, List, Optional

from app.backend.core.config import settings
from app.backend.models.contracts import BriefJob, BriefResultInput
from app.backend.repositories.db import SOCRepository

log = logging.getLogger("soc-brief-queue")


def default_generate(job: BriefJob) -> BriefResultInput:
    if settings.brief_worker == "mock":
        from app.backend.services.brief_dispatcher import BriefDispatcher

        return BriefDispatcher().execute_mock_worker(job)
    from app.backend.services.brief_worker import get_brief_runner

    return get_brief_runner().run(job)


class BriefQueue:
    def __init__(self, db_path: Optional[str] = None,
                 generate: Optional[Callable[[BriefJob], BriefResultInput]] = None):
        self.db_path = db_path
        self.generate = generate or default_generate
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._threads: List[threading.Thread] = []

    def repo(self) -> SOCRepository:
        return SOCRepository(self.db_path)

    # ------------------------------------------------------------------ one job
    def process_one(self, job_id: Optional[str] = None) -> Optional[str]:
        """Nhận và xử lý tối đa một job. Returns outcome hoặc None nếu không có job."""
        repo = self.repo()
        claimed = repo.claim_brief_job(job_id)
        if claimed is None:
            return None
        job, attempt = claimed
        try:
            result = self.generate(job)
            ids = (result.job_id, result.run_id, result.event_id, result.alert_id)
            if ids != (job.job_id, job.run_id, job.event_id, job.alert_id):
                raise ValueError("ERR_WORKER_ID_MISMATCH")
        except Exception as exc:  # generator lỗi ngoài dự kiến: thử lại trong giới hạn attempts
            log.error("Brief job %s attempt %d lỗi: %s", job.job_id, attempt, type(exc).__name__)
            return repo.retry_or_fail_brief_job(job.job_id, attempt, "ERR_WORKER_EXCEPTION")
        try:
            outcome = repo.complete_brief_job(job.job_id, attempt, result)
        except Exception as exc:
            log.error("Không ghi được BriefResult job %s: %s", job.job_id, type(exc).__name__)
            return repo.retry_or_fail_brief_job(job.job_id, attempt, "ERR_RESULT_STORE")
        if outcome == "stale":
            log.warning("Bỏ kết quả cũ của job %s attempt %d (lease đã đổi).", job.job_id, attempt)
        return outcome

    def drain(self, limit: int = 1000) -> int:
        done = 0
        while done < limit and self.process_one() is not None:
            done += 1
        return done

    # ------------------------------------------------------------------ threads
    def notify(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if self.process_one() is not None:
                    continue
            except Exception as exc:  # không để thread chết vì lỗi DB tạm thời
                log.error("Brief queue loop lỗi: %s", type(exc).__name__)
            self._wake.wait(1.0)
            self._wake.clear()

    def start(self, workers: int) -> None:
        if self._threads:
            return
        self._stop.clear()
        for index in range(max(1, workers)):
            thread = threading.Thread(target=self._loop, name=f"brief-queue-{index}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        for thread in self._threads:
            thread.join(timeout)
        self._threads = []

    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads)


_queue: Optional[BriefQueue] = None
_queue_lock = threading.Lock()


def get_brief_queue() -> BriefQueue:
    global _queue
    with _queue_lock:
        if _queue is None:
            _queue = BriefQueue()
        return _queue


def reset_brief_queue() -> None:
    global _queue
    with _queue_lock:
        if _queue is not None:
            _queue.stop()
        _queue = None
