"""Core BriefJob → BriefResult; độc lập callback/queue/database C."""
import argparse
import json
from pathlib import Path
import re
from typing import Protocol

from pydantic import ValidationError

from app.backend.models.contracts import BriefJob, BriefResultInput
from llm.config import ROOT, Settings
from llm.gemini import GenerationError, GeminiGenerator
from llm.input_validation import load_job, validate_job
from llm.prompt import GeneratedBrief, PROMPT_VERSION, build_payload
from llm.runtime_config import runtime_retriever
from llm.retrieval import Retriever
from llm.quality import checklist_candidates, validate_quality


class Generator(Protocol):
    model_version: str

    def generate(self, payload: str) -> str: ...


def summary_context(job: BriefJob) -> str:
    """Kết luận do hệ thống gắn, không để LLM thay prediction/priority."""
    binary = job.prediction.get("binary_prediction")
    if job.prediction.get("status") == "error" or job.priority == "Unscored" or binary is None:
        return "Luồng này chưa có kết quả phân loại đầy đủ để kết luận."
    if binary == 0:
        return "Mô hình chưa gắn cờ luồng này; cần đối chiếu thêm ngữ cảnh để đánh giá."
    priority = {"Critical": "khẩn cấp", "High": "cao", "Medium": "trung bình",
                "Low": "thấp", "Unscored": "chưa chấm điểm"}.get(job.priority, job.priority)
    return f"Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên {priority}."


class BriefWorker:
    def __init__(self, retriever: Retriever, generator: Generator):
        self.retriever = retriever
        self.generator = generator

    def process(self, job: BriefJob) -> BriefResultInput:
        # Đầu vào không hợp lệ bị reject trước LLM, không biến thành job thành công.
        job = validate_job(job.model_dump())
        passages = self.retriever.for_job(job)
        common = dict(
            job_id=job.job_id, run_id=job.run_id, event_id=job.event_id,
            alert_id=job.alert_id, schema_version="1.0.0",
            model_version=self.generator.model_version, prompt_version=PROMPT_VERSION,
            corpus_version=self.retriever.corpus_version,
            index_version=self.retriever.index_version,
        )
        code = None
        if not passages:
            code = "ERR_RETRIEVAL_NO_EVIDENCE"
        else:
            try:
                if not checklist_candidates(passages):
                    raise GenerationError("ERR_RETRIEVAL_NO_GUIDANCE")
                payload = build_payload(job, passages)
                if len(payload.encode("utf-8")) > 60_000:
                    raise GenerationError("ERR_LLM_INPUT_SIZE")
                brief = GeneratedBrief.model_validate_json(self.generator.generate(payload))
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
                # Kết luận phân loại lấy từ hệ thống; lời tóm tắt không lặp raw metadata.
                details = brief.model_dump()
                details["summary"] = summary_context(job) + " " + brief.summary.strip()
                details["uncertainty"] = self.retriever.disclaimer + brief.uncertainty
                return BriefResultInput(**common, status="success", **details)
            except ValidationError:
                code = "ERR_LLM_OUTPUT_SCHEMA"
            except GenerationError as exc:
                code = exc.code
        return BriefResultInput(
            **common, status="failure", error_code=code,
            summary="Chưa tạo được Incident Brief hợp lệ.", checklist=[],
            uncertainty="Không có kết luận điều tra từ lần xử lý này; cần kiểm tra lỗi hoặc bổ sung bằng chứng.",
            source_references=[],
        )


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
