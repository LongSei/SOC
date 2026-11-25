"""Chạy worker D (llm.worker.BriefWorker) bên trong backend C.

Chế độ (``SOC_BRIEF_WORKER``):
- ``mock``: brief mock cố định của C (mặc định, giữ tests v0.1); xử lý đồng bộ trong
  ``BriefDispatcher.execute_mock_worker``, không qua module này.
- ``stub``: BriefWorker D + retrieval thật trên corpus D, generator xác định của C
  (``c-deterministic-stub-v1``). Không gọi LLM; không được coi là LLM thật.
- ``gemini``: BriefWorker D + ``GeminiGenerator``. Thiếu key/cấu hình -> BriefResult
  failure ``ERR_LLM_CONFIG``; KHÔNG tự chuyển sang stub.
- ``disabled``: không tạo BriefJob; alert vẫn được lưu.

Bất biến: C là writer duy nhất của state. D chỉ trả BriefResult; mọi lỗi worker được đổi
thành BriefResult failure, alert không bao giờ bị xóa hay đổi priority/score.
Mặc định chạy nền (``SOC_BRIEF_ASYNC``) để request ingest không chờ LLM: simulator A dùng
timeout ngắn và retry, chặn request có thể gây retry chồng lên event đang xử lý dở.
"""
from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Optional

from app.backend.core.config import settings
from app.backend.models.contracts import BriefJob, BriefResultInput, BriefStatus

log = logging.getLogger("soc-brief-worker")

BRIEF_WORKER_MODES = ("mock", "stub", "gemini", "disabled")
STUB_MODEL_VERSION = "c-deterministic-stub-v1"
ROOT = Path(__file__).resolve().parents[3]


class DeterministicStubGenerator:
    """Generator xác định: chọn nguyên văn các bước đã retrieve, không gọi LLM."""

    model_version = STUB_MODEL_VERSION

    def generate(self, payload: str) -> str:
        data = json.loads(payload)
        items = list(data.get("allowed_checklist_items") or [])[:2]
        references = list(dict.fromkeys(item.rsplit("[", 1)[1].rstrip("]") for item in items if "[" in item))
        return json.dumps(
            {
                "summary": "Brief development tạo bằng stub xác định từ evidence và các bước xác minh "
                "được retrieve; chưa gọi LLM thật.",
                "checklist": items,
                "source_references": references,
                "uncertainty": "Chưa có ngữ cảnh điều tra đầy đủ; generator stub, không xác nhận xâm nhập.",
            },
            ensure_ascii=False,
        )


class BriefRunner:
    """Giữ một Retriever/BriefWorker cho cả process (IngestService được tạo lại mỗi request)."""

    def __init__(self, mode: str, env_file: Optional[Path] = None):
        if mode not in ("stub", "gemini"):
            raise ValueError(f"BriefRunner không chạy mode {mode!r}")
        from llm.prompt import PROMPT_VERSION
        from llm.retrieval import Retriever
        from llm.worker import BriefWorker

        self.mode = mode
        self.prompt_version = PROMPT_VERSION
        self.retriever = Retriever()
        self.config_error: Optional[str] = None
        generator: Any = None
        if mode == "stub":
            generator = DeterministicStubGenerator()
        else:
            try:
                from llm.config import Settings as LLMSettings
                from llm.gemini import GeminiGenerator

                generator = GeminiGenerator(LLMSettings.load(env_file or ROOT / ".env"))
            except (ValueError, OSError) as exc:
                # Không log nội dung exception: có thể chứa đường dẫn/cấu hình. Không fallback stub.
                self.config_error = "ERR_LLM_CONFIG"
                log.error("Gemini worker chưa cấu hình (%s); brief sẽ failure ERR_LLM_CONFIG", type(exc).__name__)
        self.generator_version = getattr(generator, "model_version", "unconfigured")
        self.worker = BriefWorker(self.retriever, generator) if generator is not None else None
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="brief-worker")

    def describe(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "generator": self.generator_version,
            "llm_real": self.mode == "gemini" and self.config_error is None,
            "config_error": self.config_error,
            "prompt_version": self.prompt_version,
            "corpus_version": self.retriever.corpus_version,
            "index_version": self.retriever.index_version,
        }

    def _failure(self, job: BriefJob, code: str) -> BriefResultInput:
        return BriefResultInput(
            job_id=job.job_id, run_id=job.run_id, event_id=job.event_id, alert_id=job.alert_id,
            schema_version="1.0.0", status="failure", error_code=code,
            summary="Chưa tạo được Incident Brief hợp lệ.", checklist=[],
            uncertainty="Không có kết luận điều tra từ lần xử lý này; cần kiểm tra lỗi hoặc cấu hình.",
            source_references=[], model_version=self.generator_version,
            prompt_version=self.prompt_version, corpus_version=self.retriever.corpus_version,
            index_version=self.retriever.index_version,
        )

    def run(self, job: BriefJob) -> BriefResultInput:
        """Luôn trả BriefResult khớp job; không ném exception ra ngoài."""
        if self.worker is None:
            return self._failure(job, self.config_error or "ERR_LLM_CONFIG")
        try:
            result = self.worker.process(job)
        except Exception as exc:  # BriefWorker chỉ bắt ValidationError/GenerationError
            log.error("Brief worker lỗi cho job %s: %s", job.job_id, type(exc).__name__)
            return self._failure(job, "ERR_WORKER_EXCEPTION")
        ids = (result.job_id, result.run_id, result.event_id, result.alert_id)
        if ids != (job.job_id, job.run_id, job.event_id, job.alert_id):
            return self._failure(job, "ERR_WORKER_ID_MISMATCH")
        return result

    def run_and_store(self, job: BriefJob, db_path: Optional[str]) -> BriefResultInput:
        from app.backend.repositories.db import SOCRepository

        repo = SOCRepository(db_path)
        result = self.run(job)
        try:
            repo.save_brief_result(result)
        except Exception as exc:
            log.error("Không lưu được BriefResult job %s: %s", job.job_id, type(exc).__name__)
            repo.update_alert_brief_status(job.alert_id, BriefStatus.FAILED)
        return result

    def submit(self, job: BriefJob, db_path: Optional[str]) -> Future:
        return self._executor.submit(self.run_and_store, job, db_path)


_runner: Optional[BriefRunner] = None
_runner_lock = threading.Lock()


def get_brief_runner() -> BriefRunner:
    global _runner
    with _runner_lock:
        if _runner is None or _runner.mode != settings.brief_worker:
            _runner = BriefRunner(settings.brief_worker)
        return _runner


def reset_brief_runner() -> None:
    """Dùng trong tests khi đổi mode/cấu hình."""
    global _runner
    with _runner_lock:
        _runner = None
