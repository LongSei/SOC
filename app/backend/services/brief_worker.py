"""Chạy worker D (llm.worker.BriefWorker) bên trong backend C.

Chế độ (``SOC_BRIEF_WORKER``):
- ``mock``: brief mock cố định của C (mặc định, giữ tests v0.1); xử lý đồng bộ trong
  ``BriefDispatcher.execute_mock_worker``, không qua module này.
- ``stub``: BriefWorker D + retrieval thật trên corpus D, generator xác định của C
  (``c-deterministic-stub-v1``). Không gọi LLM; không được coi là LLM thật.
- ``gemini``: BriefWorker D + LLM thật. Provider chọn bằng ``LLM_PROVIDER`` của D
  (``llm.providers``): ``gemini`` (mặc định, ``GeminiGenerator`` như trước), ``openrouter`` hoặc
  ``gemini_then_openrouter`` (Gemini lỗi 429/5xx/timeout -> thử OpenRouter một lần). Thiếu
  key/cấu hình của provider cần dùng -> BriefResult failure ``ERR_LLM_CONFIG``; KHÔNG tự chuyển
  sang stub. BriefResult.model_version ghi model của provider HTTP cuối có attempt thật
  (``openrouter:<id>`` khi đã gửi request tới OpenRouter; OpenRouter bị skip vì budget/deadline
  thì giữ model Gemini, provider bị skip ghi trong telemetry ``provider_status``).
- ``disabled``: không tạo BriefJob; alert vẫn được lưu.

Bất biến: C là writer duy nhất của state. D chỉ trả BriefResult; mọi lỗi worker được đổi
thành BriefResult failure, alert không bao giờ bị xóa hay đổi priority/score.
Job được xếp trong hàng đợi bền SQLite (``brief_queue``); mặc định worker nền xử lý
(``SOC_BRIEF_ASYNC``) để request ingest không chờ LLM.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from app.backend.core.config import settings
from app.backend.models.contracts import BriefJob, BriefResultInput, BriefStatus  # noqa: F401 (re-export)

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

    def __init__(
        self,
        mode: str,
        env_file: Optional[Path] = None,
        *,
        max_calls: Optional[int] = None,
        telemetry_path: Optional[str | Path] = None,
    ):
        if mode not in ("stub", "gemini"):
            raise ValueError(f"BriefRunner không chạy mode {mode!r}")
        from llm.prompt import PROMPT_VERSION
        from llm.retrieval import Retriever
        from llm.telemetry import BudgetPolicy, BudgetTracker, JsonlTelemetrySink
        from llm.worker import BriefWorker

        self.mode = mode
        self.prompt_version = PROMPT_VERSION
        self.retriever = Retriever()
        self.config_error: Optional[str] = None
        self._telemetry_err_lock = threading.Lock()
        self.telemetry_errors: int = 0
        self.budget_tracker = (
            BudgetTracker(BudgetPolicy(max_calls=max_calls))
            if max_calls is not None
            else None
        )
        self.telemetry_sink: Any = None
        if telemetry_path:
            try:
                self.telemetry_sink = JsonlTelemetrySink(telemetry_path)
            except ValueError:
                log.error("SOC_LLM_TELEMETRY_PATH phải nằm dưới thư mục artifacts/; tắt telemetry sink")
                self.telemetry_sink = None

        generator: Any = None
        self.provider: Optional[str] = None
        if mode == "stub":
            generator = DeterministicStubGenerator()
        else:
            try:
                from llm.providers import build_generator, provider_mode

                path = env_file or ROOT / ".env"
                self.provider = "invalid"  # không echo giá trị env sai
                self.provider = provider_mode(path)
                generator = build_generator(path, self.provider)
            except (ValueError, OSError) as exc:
                # Không log nội dung exception: có thể chứa đường dẫn/cấu hình. Không fallback stub.
                self.config_error = "ERR_LLM_CONFIG"
                log.error("LLM worker (provider %s) chưa cấu hình (%s); brief sẽ failure ERR_LLM_CONFIG",
                          self.provider, type(exc).__name__)
        self.generator = generator
        self.generator_version = getattr(generator, "model_version", "unconfigured")
        self.provider_chain = list(getattr(generator, "chain", ()) or ()) or None
        self.worker = (
            BriefWorker(
                self.retriever,
                generator,
                budget_tracker=self.budget_tracker,
                telemetry_sink=self._emit_telemetry if self.telemetry_sink is not None else None,
            )
            if generator is not None
            else None
        )

    def _emit_telemetry(self, record: Any) -> None:
        if self.telemetry_sink is None:
            return
        try:
            self.telemetry_sink(record)
        except Exception:
            with self._telemetry_err_lock:
                self.telemetry_errors += 1
            log.warning("Ghi telemetry D thất bại (tổng lỗi: %d); giữ nguyên kết quả brief", self.telemetry_errors)

    def describe(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "generator": self.generator_version,
            "provider": getattr(self, "provider", None),
            "provider_chain": getattr(self, "provider_chain", None),
            "llm_real": self.mode == "gemini" and self.config_error is None,
            "config_error": self.config_error,
            "prompt_version": self.prompt_version,
            "corpus_version": self.retriever.corpus_version,
            "index_version": self.retriever.index_version,
            "budget": self.budget_tracker.snapshot() if self.budget_tracker is not None else None,
            "telemetry_enabled": self.telemetry_sink is not None,
            "telemetry_errors": self.telemetry_errors,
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
        generator = getattr(self.worker, "generator", None)
        begin_job = getattr(generator, "begin_job", None)
        if callable(begin_job):
            begin_job()  # provider dự phòng: reset model đã dùng trên thread này
        try:
            result = self.worker.process(job)
        except Exception as exc:  # BriefWorker chỉ bắt ValidationError/GenerationError
            log.error("Brief worker lỗi cho job %s: %s", job.job_id, type(exc).__name__)
            return self._failure(job, "ERR_WORKER_EXCEPTION")
        ids = (result.job_id, result.run_id, result.event_id, result.alert_id)
        if ids != (job.job_id, job.run_id, job.event_id, job.alert_id):
            return self._failure(job, "ERR_WORKER_ID_MISMATCH")
        served = getattr(generator, "model_version", None)
        if callable(begin_job) and isinstance(served, str) and served != result.model_version:
            # Worker D đọc model_version trước khi gọi provider; ghi lại model của provider HTTP
            # cuối có attempt thật (success: model đã sinh brief; failure: request cuối đã gửi tới
            # đâu, provider bị skip trước request không tính). Contract BriefResult không đổi.
            result = BriefResultInput.model_validate({**result.model_dump(), "model_version": served})
            log.info("Brief job %s: model thực tế %s (provider dự phòng)", job.job_id, served)
        return result



_runner: Optional[BriefRunner] = None
_runner_lock = threading.Lock()


def get_brief_runner() -> BriefRunner:
    global _runner
    with _runner_lock:
        if _runner is None or _runner.mode != settings.brief_worker:
            _runner = BriefRunner(
                settings.brief_worker,
                max_calls=settings.brief_max_calls,
                telemetry_path=settings.brief_telemetry_path or None,
            )
        return _runner


def reset_brief_runner() -> None:
    """Dùng trong tests khi đổi mode/cấu hình."""
    global _runner
    with _runner_lock:
        _runner = None
