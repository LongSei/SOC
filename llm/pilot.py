"""Pilot development: giữ toàn bộ mẫu số, không tự chấm rubric con người."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import time

from llm.config import ROOT, Settings
from llm.gemini import GenerationError, GeminiGenerator
from llm.input_validation import validate_job
from llm.prompt import PROMPT_VERSION
from llm.retrieval import Retriever
from llm.worker import BriefWorker

DEFAULT_CASES = Path(__file__).parent / "pilot" / "cases.dev.json"
CRITERIA = ("evidence", "completeness", "citation_support", "playbook_adherence", "uncertainty", "readability")


class FaultGenerator:
    model_version = "fault-injection-not-gemini"

    def __init__(self, fault):
        self.fault = fault

    def generate(self, payload):
        if self.fault == "timeout":
            raise GenerationError("ERR_LLM_TIMEOUT")
        if self.fault == "schema":
            return "not-json"
        raise ValueError("Unknown forced fault")


def case_job(case):
    return validate_job({
        "job_id": "pilot-job-" + case["id"], "run_id": "hungnd-dev-pilot-v1",
        "event_id": "pilot-event-" + case["id"], "alert_id": "pilot-alert-" + case["id"],
        "allowed_evidence": {"features": case["features"]},
        "prediction": {"model_version": "synthetic-ml-fixture", **case["prediction"]},
        "priority": case["priority"],
    })


def run_pilot(cases_path, output_dir, generator, max_requests=9, *, retriever=None):
    """Cho phép inject corpus test; mặc định vẫn dùng runtime profile đã pin."""
    cases_path, output_dir = Path(cases_path), Path(output_dir)
    suite = json.loads(cases_path.read_text(encoding="utf-8"))
    cases = suite["cases"]
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate pilot case ID")
    if retriever is None:
        retriever = Retriever()
    prepared = [(case, case_job(case)) for case in cases]
    estimated_calls = sum(bool(retriever.for_job(job)) and not case.get("forced_fault")
                          for case, job in prepared)
    if estimated_calls > max_requests:
        raise ValueError("Pilot vượt giới hạn số lần gọi; chưa gọi API.")
    output_dir.mkdir(parents=True, exist_ok=False)  # Không ghi đè report/run cũ.
    records = []
    for case, job in prepared:
        start = time.perf_counter()
        passages = retriever.for_job(job)
        active = FaultGenerator(case["forced_fault"]) if case.get("forced_fault") else generator
        try:
            result = BriefWorker(retriever, active).process(job)
            output = result.model_dump()
            error = result.error_code
        except Exception as exc:
            # Không log message có thể chứa provider data/secret. Giữ case trong mẫu số.
            output = None
            error = "UNEXPECTED_" + type(exc).__name__
        record = {
            "case_id": case["id"], "input": job.model_dump(),
            "mode": "forced_fault" if case.get("forced_fault") else ("live" if passages else "no_source"),
            "retrieved_passages": [{"source_id": p.source_id, "text": p.text} for p in passages],
            "expected_source": case.get("expected_source"),
            "expected_error": case.get("expected_error"), "actual_error": error,
            "result": output, "elapsed_seconds": round(time.perf_counter() - start, 3),
            "human_review_status": "not_reviewed",
        }
        records.append(record)
        # Ghi incremental để không mất mẫu đã chạy khi process bị ngắt.
        (output_dir / "cases.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"completed": len(records), "total": len(cases),
                          "case_id": case["id"], "error_code": error}), flush=True)
    retrieval_records = [r for r in records if r["expected_source"]]
    hits = sum(r["expected_source"] in {p["source_id"] for p in r["retrieved_passages"]}
               for r in retrieval_records)
    faults = [r for r in records if r["expected_error"]]
    summary = {
        "suite_id": suite["suite_id"], "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "case_count": len(cases), "recorded_count": len(records),
        "live_request_upper_bound": estimated_calls, "model": generator.model_version,
        "prompt_version": PROMPT_VERSION, "corpus_version": retriever.corpus_version,
        "index_version": retriever.index_version,
        "schema_valid_success_count": sum(bool(r["result"]) and r["result"]["status"] == "success" for r in records),
        "error_count": sum(r["actual_error"] is not None for r in records),
        "development_retrieval_hit_at_3": {"hits": hits, "denominator": len(retrieval_records)},
        "fault_expectations": {"matched": sum(r["expected_error"] == r["actual_error"] for r in faults), "denominator": len(faults)},
        "human_reviewed_cases": 0, "rubric_pass_rate": None,
        "limitations": ["synthetic development, not common benchmark", "forced faults are simulated, not real outages", "no human rubric scores yet", "no SOC/user productivity claim"],
        "source_hashes": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in sorted((ROOT / "llm").glob("*.py"))},
        "cases_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
        "base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "code_state": "working tree; use source hashes, do not attribute run to future commit",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output_dir / "human_reviews.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["case_id", "reviewer_slot", "reviewer_name", "criterion", "score_0_1_2_or_unresolved", "critical_error", "brief_quote", "reference_evidence", "reason"])
        writer.writeheader()
        for case in cases:
            for slot in ("R1", "R2"):
                for criterion in CRITERIA:
                    writer.writerow({"case_id": case["id"], "reviewer_slot": slot, "criterion": criterion})
    return summary


def main():
    parser = argparse.ArgumentParser(description="Pilot development Gemini thật, không tự chấm người")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, default=ROOT / "llm" / ".env")
    parser.add_argument("--max-requests", type=int, default=9)
    parser.add_argument("--live", action="store_true", help="Bắt buộc để xác nhận gọi API thật")
    args = parser.parse_args()
    if not args.live:
        parser.error("Chỉ chạy khi có --live; xem cases trước khi gọi API.")
    settings = Settings.load(args.env_file)
    if settings.max_retries != 0:
        parser.error("Pilot cần retries=0 để giữ budget request rõ ràng.")
    run_pilot(args.cases, args.output_dir, GeminiGenerator(settings), args.max_requests)


if __name__ == "__main__":
    main()
