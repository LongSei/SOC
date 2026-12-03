"""Pilot development: giữ toàn bộ mẫu số, không tự chấm rubric con người."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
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
    """Pilot có cap theo run, full roster và artifacts phục hồi; không tự resume."""
    from llm.evaluate import BudgetGenerator
    from llm.telemetry import BudgetPolicy, BudgetTracker

    if type(max_requests) is not int or max_requests < 0:
        raise ValueError("Pilot budget must be a nonnegative integer")
    # Check ở function entry để Python caller không vượt check riêng của CLI.
    budget = BudgetGenerator(generator, max_requests)
    tracker = BudgetTracker(BudgetPolicy(max_calls=max_requests))
    cases_path, output_dir = Path(cases_path), Path(output_dir)
    suite = json.loads(cases_path.read_text(encoding="utf-8"))
    cases = suite["cases"]
    if not cases or any(not isinstance(c.get("id"), str) or not c["id"].strip() for c in cases):
        raise ValueError("Pilot needs nonempty case IDs")
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate pilot case ID")
    if any(c.get("forced_fault") not in (None, "timeout", "schema") for c in cases):
        raise ValueError("Unknown forced fault")
    if retriever is None:
        retriever = Retriever()
    prepared = [(case, case_job(case)) for case in cases]
    estimated_calls = sum(bool(retriever.for_job(job)) and not case.get("forced_fault")
                          for case, job in prepared)
    if estimated_calls > max_requests:
        raise ValueError("Pilot vượt giới hạn số lần gọi; chưa gọi API.")
    records = [
        dict(case_id=case["id"], input=job.model_dump(), state="not_run", mode="not_run",
             retrieved_passages=[], expected_source=case.get("expected_source"),
             expected_error=case.get("expected_error"), actual_error=None, result=None,
             elapsed_seconds=None, provider_attempts=0, human_review_status="not_reviewed")
        for case, job in prepared
    ]
    provenance = dict(
        suite_id=suite["suite_id"], case_ids=[r["case_id"] for r in records],
        max_requests=max_requests, retries=0, model=generator.model_version,
        prompt_version=PROMPT_VERSION, corpus_version=retriever.corpus_version,
        index_version=retriever.index_version,
        cases_sha256=hashlib.sha256(cases_path.read_bytes()).hexdigest(),
        base_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        source_hashes={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted((ROOT / "llm").glob("*.py"))},
        acceptance=False, human_reviewed_cases=0,
    )
    output_dir.mkdir(parents=True, exist_ok=False)
    def write_json(name, value):
        target = output_dir / name
        temporary = output_dir / ("." + name + ".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, target)
    write_json("protocol.json", provenance)
    # Blank forms và full ledger được lưu trước lượt gọi đầu tiên.
    with (output_dir / "human_reviews.csv").open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["case_id", "reviewer_slot", "reviewer_name", "criterion",
                                "score_0_1_2_or_unresolved", "critical_error", "brief_quote", "reference_evidence", "reason"])
        writer.writeheader()
        for case in cases:
            for slot in ("R1", "R2"):
                for criterion in CRITERIA:
                    writer.writerow(dict(case_id=case["id"], reviewer_slot=slot, criterion=criterion))
    def flush():
        write_json("cases.json", records)
    interrupted = False
    def summarize():
        retrieval_records = [r for r in records if r["expected_source"]]
        hits = sum(r["expected_source"] in {p["source_id"] for p in r["retrieved_passages"]} for r in retrieval_records)
        faults = [r for r in records if r["expected_error"]]
        return dict(
            suite_id=suite["suite_id"], recorded_at_utc=datetime.now(timezone.utc).isoformat(),
            status=("interrupted" if interrupted else "incomplete" if any(r["state"] == "not_run" for r in records)
                    else "error" if any(r["state"] == "error" for r in records) else "complete"),
            interrupted=interrupted, case_count=len(cases), recorded_count=len(records),
            completed_count=sum(r["state"] == "completed" for r in records),
            runner_error_count=sum(r["state"] == "error" for r in records),
            not_run_count=sum(r["state"] == "not_run" for r in records),
            live_request_upper_bound=estimated_calls, max_requests=max_requests,
            provider_attempts=budget.calls, reserved_calls=tracker.calls_used,
            model=generator.model_version, prompt_version=PROMPT_VERSION,
            corpus_version=retriever.corpus_version, index_version=retriever.index_version,
            schema_valid_success_count=sum(bool(r["result"]) and r["result"]["status"] == "success" for r in records),
            error_count=sum(r["actual_error"] is not None for r in records),
            development_retrieval_hit_at_3=dict(hits=hits, denominator=len(retrieval_records)),
            fault_expectations=dict(matched=sum(r["state"] == "completed" and r["expected_error"] == r["actual_error"] for r in faults),
                                    denominator=len(faults)),
            human_reviewed_cases=0, rubric_pass_rate=None, acceptance=False,
            source_hashes=provenance["source_hashes"], cases_sha256=provenance["cases_sha256"],
            base_commit=provenance["base_commit"], code_state="source hashes captured before calls",
            limitations=["synthetic development, not common benchmark", "forced faults are simulated, not real outages",
                         "no human rubric scores yet", "no SOC/user productivity claim",
                         "complete records ledger does not mean quality pass; inspect states/results/errors",
                         "no automatic resume; reconcile existing outputs and approve budget before a new run"],
        )
    flush()
    try:
        for (case, job), record in zip(prepared, records):
            start = time.perf_counter()
            worker = None
            try:
                passages = retriever.for_job(job)
                forced = bool(case.get("forced_fault"))
                record["mode"] = "forced_fault" if forced else ("live" if passages else "no_source")
                record["retrieved_passages"] = [{"source_id": p.source_id, "text": p.text} for p in passages]
                active = FaultGenerator(case["forced_fault"]) if forced else budget
                worker = BriefWorker(retriever, active, budget_tracker=None if forced else tracker)
                result = worker.process(job)
                record.update(state="completed", result=result.model_dump(), actual_error=result.error_code)
            except KeyboardInterrupt:
                record.update(state="error", actual_error="ERR_PILOT_INTERRUPTED")
                raise
            except Exception as exc:
                record.update(state="error", actual_error="UNEXPECTED_" + type(exc).__name__)
            finally:
                if worker is not None and worker.last_telemetry is not None and not case.get("forced_fault"):
                    record["provider_attempts"] = worker.last_telemetry.attempts
                record["elapsed_seconds"] = round(time.perf_counter() - start, 3)
                flush()
            print(json.dumps(dict(completed=sum(r["state"] == "completed" for r in records),
                                  total=len(cases), case_id=case["id"], error_code=record["actual_error"])), flush=True)
    except KeyboardInterrupt:
        interrupted = True
        raise
    finally:
        flush()
        summary = summarize()
        write_json("summary.json", summary)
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
