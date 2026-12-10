"""Core BriefJob → BriefResult; độc lập callback/queue/database C."""
import argparse
import json
from pathlib import Path
import re
import threading
import time
from typing import Callable, Protocol

from pydantic import ValidationError

from app.backend.models.contracts import BriefJob, BriefResultInput
from llm.config import ROOT, Settings
from llm.gemini import GenerationError, GeminiGenerator
from llm.generation import deadline_seconds as generator_deadline, manages_call_budget, generate_with_context
from llm.input_validation import load_job, validate_job
from llm.prompt import GeneratedBrief, PROMPT_VERSION, build_payload
from llm.runtime_config import runtime_retriever
from llm.retrieval import Retriever
from llm.quality import checklist_candidates, validate_quality
from llm.telemetry import BudgetTracker, TelemetryRecord, estimate_cost_usd


class Generator(Protocol):
    model_version: str

    def generate(self, payload: str) -> str: ...


REVIEW_REQUIRED_CORE = "Mô hình gắn cờ luồng này cần xem xét (Review Required)."


def summary_context(job: BriefJob, *, legacy: bool = False) -> str:
    """Kết luận do hệ thống gắn, không để LLM thay prediction/priority.

    Medium là mức gắn cờ duy nhất của policy binary-review, nên không gọi là "mức ưu tiên
    trung bình" (gợi thang nhiều bậc). ``legacy=True`` trả câu cũ để đối chiếu brief đã lưu.
    """
    binary = job.prediction.get("binary_prediction")
    if job.prediction.get("status") == "error" or job.priority == "Unscored" or binary is None:
        return "Luồng này chưa có kết quả phân loại đầy đủ để kết luận."
    if binary == 0:
        return "Mô hình chưa gắn cờ luồng này; cần đối chiếu thêm ngữ cảnh để đánh giá."
    if job.priority == "Medium" and not legacy:
        return REVIEW_REQUIRED_CORE
    priority = {"Critical": "khẩn cấp", "High": "cao", "Medium": "trung bình",
                "Low": "thấp", "Unscored": "chưa chấm điểm"}.get(job.priority, job.priority)
    return f"Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên {priority}."


# Phiên bản cách code ghép câu core vào summary. Prompt version không đủ phân biệt vì
# đổi câu Medium không đổi prompt (vẫn source-brief-v8). Worker live luôn dùng CURRENT.
CORE_ASSEMBLY_LEGACY = "core-summary-v1-priority-tier"
CORE_ASSEMBLY_CURRENT = "core-summary-v2-medium-review-required"
CORE_ASSEMBLIES = (CORE_ASSEMBLY_CURRENT, CORE_ASSEMBLY_LEGACY)


def summary_context_for(job: BriefJob, assembly: str) -> str:
    """Câu core theo đúng assembly đã tạo output; assembly lạ bị từ chối, không đoán."""
    if assembly == CORE_ASSEMBLY_CURRENT:
        return summary_context(job)
    if assembly == CORE_ASSEMBLY_LEGACY:
        return summary_context(job, legacy=True)
    raise ValueError("Unknown core assembly")


class BriefWorker:
    def __init__(
        self,
        retriever: Retriever,
        generator: Generator,
        *,
        budget_tracker: BudgetTracker | None = None,
        telemetry_sink: Callable[[TelemetryRecord], None] | None = None,
    ):
        self.retriever = retriever
        self.generator = generator
        self.budget_tracker = budget_tracker
        self.telemetry_sink = telemetry_sink
        self._telemetry_lock = threading.Lock()
        self._last_telemetry: TelemetryRecord | None = None

    @property
    def last_telemetry(self) -> TelemetryRecord | None:
        with self._telemetry_lock:
            return self._last_telemetry

    def process(self, job: BriefJob) -> BriefResultInput:
        total_start = time.perf_counter()
        deadline_seconds = generator_deadline(self.generator)
        # Đầu vào không hợp lệ bị reject trước LLM, không biến thành job thành công.
        job = validate_job(job.model_dump())

        retrieval_ms = 0.0

        common = dict(
            job_id=job.job_id, run_id=job.run_id, event_id=job.event_id,
            alert_id=job.alert_id, schema_version="1.0.0",
            model_version=self.generator.model_version, prompt_version=PROMPT_VERSION,
            corpus_version=self.retriever.corpus_version,
            index_version=self.retriever.index_version,
        )

        api_ms = 0.0
        validation_ms = 0.0
        t_val: float | None = None
        attempts = 0
        provider_status = "NOT_CALLED"
        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0
        usage_available = False
        provider_model_version = None
        code = None
        result: BriefResultInput | None = None

        try:
            t0 = time.perf_counter()
            try:
                passages = self.retriever.for_job(job)
            except Exception:
                # Retrieval có thể lỗi file/index/adapter. Không lộ exception
                # hoặc mất telemetry; C nhận failure cùng ID/version hiện hành.
                passages = []
                code = "ERR_RETRIEVAL_FAILED"
                provider_status = "SKIPPED_RETRIEVAL_FAILED"
            finally:
                retrieval_ms = (time.perf_counter() - t0) * 1000.0
            if not passages:
                if code is None:
                    code = "ERR_RETRIEVAL_NO_EVIDENCE"
                    provider_status = "SKIPPED_NO_EVIDENCE"
            else:
                try:
                    if not checklist_candidates(passages):
                        provider_status = "SKIPPED_NO_GUIDANCE"
                        raise GenerationError("ERR_RETRIEVAL_NO_GUIDANCE")
                    if deadline_seconds is not None and time.perf_counter() - total_start >= deadline_seconds:
                        raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED")
                    payload = build_payload(job, passages)
                    if len(payload.encode("utf-8")) > 60_000:
                        provider_status = "SKIPPED_INPUT_SIZE"
                        raise GenerationError("ERR_LLM_INPUT_SIZE")
                    if not manages_call_budget(self.generator) and self.budget_tracker is not None and not self.budget_tracker.reserve_call():
                        provider_status = "SKIPPED_BUDGET_EXCEEDED"
                        raise GenerationError("ERR_LLM_BUDGET_EXCEEDED")

                    t_api = time.perf_counter()
                    try:
                        if not manages_call_budget(self.generator):
                            attempts = 1
                        raw_output = generate_with_context(
                            self.generator, payload, budget_tracker=self.budget_tracker,
                            remaining_seconds=deadline_seconds - (time.perf_counter() - total_start) if deadline_seconds is not None else None,
                        )
                        attempts = 1
                        provider_status = "SUCCESS"
                    finally:
                        api_ms = (time.perf_counter() - t_api) * 1000.0
                        get_metrics = getattr(self.generator, "get_last_call_metrics", None)
                        if callable(get_metrics):
                            call_metrics = get_metrics()
                            if isinstance(call_metrics, dict):
                                attempts = int(call_metrics.get("attempts", attempts))
                                provider_status = str(call_metrics.get("provider_status", provider_status))
                                prompt_tokens = int(call_metrics.get("prompt_tokens", 0))
                                completion_tokens = int(call_metrics.get("completion_tokens", 0))
                                total_tokens = int(call_metrics.get("total_tokens", 0))
                                usage_available = bool(call_metrics.get("usage_available", False))
                                provider_model_version = call_metrics.get("provider_model_version")

                    t_val = time.perf_counter()
                    brief = GeneratedBrief.model_validate_json(raw_output)
                    sources = set(brief.source_references)
                    allowed = {p.source_id for p in passages}
                    if not sources <= allowed:
                        raise GenerationError("ERR_LLM_CITATION")
                    all_text = "\n".join([brief.summary, *brief.checklist, brief.uncertainty])
                    citations = set(re.findall(r"\[([^\[\]\n]+)\]", all_text))
                    if citations != sources or any(not item.strip() or not any(
                        f"[{source}]" in item for source in sources
                    ) for item in brief.checklist):
                        raise GenerationError("ERR_LLM_CITATION")
                    if not brief.summary.strip() or not brief.uncertainty.strip():
                        raise GenerationError("ERR_LLM_OUTPUT_SCHEMA")
                    validate_quality(job, brief, passages)
                    if deadline_seconds is not None and time.perf_counter() - total_start >= deadline_seconds:
                        raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED")
                    validation_ms = (time.perf_counter() - t_val) * 1000.0

                    # Kết luận phân loại lấy từ hệ thống; lời tóm tắt không lặp raw metadata.
                    details = brief.model_dump()
                    details["summary"] = summary_context(job) + " " + brief.summary.strip()
                    details["uncertainty"] = self.retriever.disclaimer + brief.uncertainty
                    result = BriefResultInput(**common, status="success", **details)
                    return result
                except ValidationError:
                    validation_ms = (time.perf_counter() - t_val) * 1000.0 if t_val is not None else 0.0
                    code = "ERR_LLM_OUTPUT_SCHEMA"
                except GenerationError as exc:
                    if t_val is not None:
                        validation_ms = (time.perf_counter() - t_val) * 1000.0
                    code = exc.code

            result = BriefResultInput(
                **common, status="failure", error_code=code,
                summary="Chưa tạo được Incident Brief hợp lệ.", checklist=[],
                uncertainty="Không có kết luận điều tra từ lần xử lý này; cần kiểm tra lỗi hoặc bổ sung bằng chứng.",
                source_references=[],
            )
            return result
        finally:
            total_ms = (time.perf_counter() - total_start) * 1000.0
            cost_usd = estimate_cost_usd(self.generator.model_version, prompt_tokens, completion_tokens)
            if manages_call_budget(self.generator) and not usage_available:
                cost_usd = None
            if self.budget_tracker is not None and attempts:
                self.budget_tracker.record_usage(total_tokens, cost_usd, usage_available=usage_available)
            final_status = result.status if result is not None else "failure"
            final_err = result.error_code if result is not None else (code or "ERR_UNKNOWN")
            record = TelemetryRecord(
                job_id=job.job_id,
                run_id=job.run_id,
                event_id=job.event_id,
                alert_id=job.alert_id,
                status=final_status,
                error_code=final_err,
                model_version=self.generator.model_version,
                prompt_version=PROMPT_VERSION,
                corpus_version=self.retriever.corpus_version,
                index_version=self.retriever.index_version,
                retrieval_ms=round(retrieval_ms, 3),
                api_ms=round(api_ms, 3),
                validation_ms=round(validation_ms, 3),
                total_ms=round(total_ms, 3),
                attempts=attempts,
                provider_status=provider_status,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                estimated_cost_usd=cost_usd,
                timestamp_epoch=round(time.time(), 3),
                usage_available=usage_available,
                provider_model_version=provider_model_version,
                cost_status="configured_estimate_not_invoice" if cost_usd is not None else "unknown",
            )
            with self._telemetry_lock:
                self._last_telemetry = record
            if self.telemetry_sink is not None:
                try:
                    self.telemetry_sink(record)
                except Exception:
                    # Monitoring failure must not discard the validated result.
                    pass


def main():
    parser = argparse.ArgumentParser(description="D worker: gọi Gemini thật, không ghi state C")
    parser.add_argument("--job", required=True)
    parser.add_argument("--retrieval-config", type=Path, help="Profile retrieval pin corpus/index/prompt, coverage và k")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env",
                        help="File cấu hình local; mặc định .env root repo")
    parser.add_argument("--output", required=True, help="Đường dẫn JSON local, nên trong artifacts/")
    args = parser.parse_args()
    try:
        worker = BriefWorker(runtime_retriever(args.env_file, args.retrieval_config),
                             GeminiGenerator(Settings.load(args.env_file)))
        result = worker.process(load_job(args.job))
    except (ValueError, OSError):
        raise SystemExit("Không thể nạp cấu hình/job/corpus; kiểm tra file local, không chia sẻ secret.") from None
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    print(json.dumps({"status": result.status, "error_code": result.error_code,
                      "output": str(target)}, ensure_ascii=True))
    if result.status != "success":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
