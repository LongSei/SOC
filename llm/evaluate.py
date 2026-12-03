"""Đánh giá D: retrieval offline, brief đã lưu hoặc Gemini live có budget rõ."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import time
import threading

from llm.corpus_build import canonical, read_json
from llm.gemini import GenerationError, GeminiGenerator
from llm.generation import ContextWrapper, generate_with_context
from llm.input_validation import validate_job
from llm.prompt import GeneratedBrief, PROMPT_VERSION
from llm.quality import validate_quality
from llm.retrieval import Retriever
from llm.worker import BriefWorker, summary_context
from app.backend.models.contracts import BriefResultInput


class BudgetGenerator(ContextWrapper):
    def __init__(self, generator, maximum):
        if type(maximum) is not int or maximum < 0:
            raise ValueError("Evaluation budget must be a nonnegative integer")
        if getattr(generator, "max_retries", 0) != 0:
            raise ValueError("Evaluation requires retries=0")
        self.generator, self.maximum, self.calls = generator, maximum, 0
        self.model_version = generator.model_version
        self._local = threading.local()
        self._lock = threading.Lock()

    def generate(self, payload):
        return self.generate_with_context(payload)

    def generate_with_context(self, payload, *, budget_tracker=None, remaining_seconds=None):
        self._reset_metrics("SKIPPED_EVALUATION_BUDGET")
        with self._lock:
            if self.calls >= self.maximum:
                raise GenerationError("ERR_EVALUATION_BUDGET")
            self.calls += 1
        try:
            return generate_with_context(self.generator, payload, budget_tracker=budget_tracker,
                                         remaining_seconds=remaining_seconds)
        finally:
            self._copy_metrics()
            metrics = self.get_last_call_metrics()
            # Không gọi transport (deadline/budget preflight) không tính như
            # provider attempt; fake generator không metrics vẫn tính 1 call.
            if metrics is not None:
                with self._lock:
                    self.calls += metrics["attempts"] - 1


def retrieval_metrics(expected, actual):
    relevant, retrieved = set(expected), list(actual)
    if not relevant:
        return dict(hit_at_k=None, recall_at_k=None, mrr_at_k=None, abstained=not retrieved)
    first = next((i for i, key in enumerate(retrieved, 1) if key in relevant), None)
    return dict(hit_at_k=int(first is not None), recall_at_k=len(relevant & set(retrieved)) / len(relevant),
                mrr_at_k=1 / first if first else 0.0, abstained=not retrieved)


def check_brief(job, result, passages, retriever):
    """Checks cấu trúc/provenance, KHÔNG phải semantic/human rubric score."""
    checks = {"identity": all(getattr(job, k) == getattr(result, k) for k in ("job_id", "run_id", "event_id", "alert_id")),
              "schema_version": result.schema_version == "1.0.0",
              "corpus_version": result.corpus_version == retriever.corpus_version,
              "index_version": result.index_version == retriever.index_version,
              "prompt_version": result.prompt_version == PROMPT_VERSION,
              "model_version_present": bool(result.model_version)}
    if result.status == "failure":
        checks["failure_contract"] = bool(result.error_code) and not result.checklist and not result.source_references
        return checks
    checks["success_contract"] = result.error_code is None
    try:
        # Core prepends context after generator schema validation; assess generated fields separately.
        prefix = summary_context(job) + " "
        checks["core_summary_context"] = result.summary.startswith(prefix) and result.summary.count(prefix) == 1
        checks["core_disclaimer"] = bool(retriever.disclaimer) and (result.uncertainty or "").startswith(retriever.disclaimer) and result.uncertainty.count(retriever.disclaimer) == 1
        if not checks["core_summary_context"] or not checks["core_disclaimer"]:
            return checks
        summary = result.summary[len(prefix):]
        uncertainty = result.uncertainty[len(retriever.disclaimer):]
        brief = GeneratedBrief(summary=summary, checklist=result.checklist,
                               uncertainty=uncertainty, source_references=result.source_references)
        checks["generated_schema"] = True
        sources, allowed = set(result.source_references), {p.source_id for p in passages}
        citations = set(re.findall(r"\[([^\[\]\n]+)\]", "\n".join([result.summary, *result.checklist, result.uncertainty])))
        checks["citation_resolves"] = bool(sources) and sources <= allowed and citations == sources
        checks["every_step_cited"] = all(any(f"[{s}]" in item for s in sources) for item in result.checklist)
        validate_quality(job, brief, passages)
        checks["source_step_and_safety_rules"] = True
    except Exception:
        checks["source_step_and_safety_rules"] = False
    return checks


def validate_suite(suite, retriever):
    if suite.get("corpus_version") != retriever.corpus_version:
        raise ValueError("Suite must pin the exact corpus_version; remap gold after corpus change")
    cases = suite.get("retrieval", []) + suite.get("briefs", [])
    if not cases or any(not isinstance(c.get("case_id"), str) or not c["case_id"].strip() for c in cases) or len({c["case_id"] for c in cases}) != len(cases):
        raise ValueError("Require nonempty, unique case_id across the suite")
    if type(suite.get("k", 3)) is not int or not 1 <= suite.get("k", 3) <= 10:
        raise ValueError("Invalid retrieval k")
    known = {p.source_id for p in retriever.passages}
    for case in suite.get("retrieval", []):
        gold = case.get("relevant_source_ids")
        if not isinstance(case.get("query"), str) or not case["query"].strip() or not isinstance(gold, list) or any(not isinstance(x, str) for x in gold) or len(set(gold)) != len(gold):
            raise ValueError("Retrieval cases need query and unique relevant_source_ids")
        if not set(gold) <= known or (not gold and case.get("out_of_scope") is not True):
            raise ValueError("Gold IDs must exist; empty gold must explicitly be out_of_scope")
    for case in suite.get("briefs", []):
        validate_job(case["job"])
        if case.get("expected_status") not in {"success", "failure"}:
            raise ValueError("Brief expected_status must be explicit")
        if case["expected_status"] == "failure" and not case.get("expected_error"):
            raise ValueError("Failure case needs expected_error")
    targets = suite.get("targets", {})
    if any(type(value) not in {int, float} or not math.isfinite(value) or not 0 <= value <= 1 for value in targets.values()):
        raise ValueError("Targets must be finite ratios in [0,1]")
    if set(targets) - {"hit_at_k", "recall_at_k", "mrr_at_k", "out_of_scope_abstention"}:
        raise ValueError("Unknown evaluation target")


def evaluate(suite_path, corpus_path, output_dir, *, generator=None, max_requests=0, mode="offline"):
    if mode not in {"offline", "live"} or type(max_requests) is not int or max_requests < 0:
        raise ValueError("Invalid evaluation mode/budget")
    if mode == "live" and (generator is None or max_requests < 1):
        raise ValueError("Live mode requires generator and positive max_requests")
    if mode == "offline" and generator is not None:
        raise ValueError("Offline mode must not have a generator")
    suite_path, output_dir = Path(suite_path), Path(output_dir)
    suite = read_json(suite_path)
    config = suite.get("retrieval_config", {})
    if not isinstance(config, dict) or set(config) - {"min_query_coverage"}:
        raise ValueError("Unknown retrieval_config")
    # Suite must be self-contained: ambient server settings cannot change evaluation.
    retriever = Retriever(corpus_path, min_query_coverage=config.get("min_query_coverage", 0))
    validate_suite(suite, retriever)
    output_dir.mkdir(parents=True, exist_ok=False)
    k = suite.get("k", 3)
    retriever.k = k
    budget = BudgetGenerator(generator, max_requests) if generator else None
    records = []
    for group in ("retrieval", "briefs"):
        records.extend(dict(case_id=c["case_id"], group=group, state="not_run", passed=False) for c in suite.get(group, []))
    source_root = Path(__file__).resolve().parent
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source_root, text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=source_root, text=True).strip())
    except (OSError, subprocess.SubprocessError):
        commit, dirty = None, None
    protocol = dict(suite=suite, suite_sha256=hashlib.sha256(suite_path.read_bytes()).hexdigest(), mode=mode,
                    max_requests=max_requests, prompt_version=PROMPT_VERSION,
                    corpus_version=retriever.corpus_version, index_version=retriever.index_version,
                    code_commit=commit, dirty=dirty, source_hashes={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                                                  for p in sorted(source_root.glob("*.py"))},
                    started_at=datetime.now(timezone.utc).isoformat())
    (output_dir / "protocol.json").write_text(json.dumps(protocol, ensure_ascii=False, indent=2), encoding="utf-8")
    interrupted = False
    def flush():
        (output_dir / "cases.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    flush()
    try:
        for record in records:
            case = next(c for c in suite[record["group"]] if c["case_id"] == record["case_id"])
            start = time.perf_counter()
            try:
                if record["group"] == "retrieval":
                    hits = retriever.search(case["query"], k=k)
                    metrics = retrieval_metrics(case["relevant_source_ids"], [p.source_id for p in hits])
                    record.update(query=case["query"], relevant_source_ids=case["relevant_source_ids"],
                                  retrieved=[dict(source_id=p.source_id, score=p.score, metadata=p.metadata) for p in hits],
                                  metrics=metrics, passed=bool(metrics["hit_at_k"]) if case["relevant_source_ids"] else metrics["abstained"])
                else:
                    job = validate_job(case["job"])
                    before = canonical(job.model_dump())
                    hits = retriever.for_job(job)
                    if mode == "offline":
                        if "recorded_result" not in case:
                            record.update(state="not_run", reason="offline: no recorded_result; provider not called")
                            continue
                        result = BriefResultInput.model_validate(case["recorded_result"])
                        record["result_origin"] = "recorded; provider execution not verified"
                    else:
                        calls_before = budget.calls
                        result = BriefWorker(retriever, budget).process(job)
                        record["provider_attempts"] = budget.calls - calls_before
                        record["result_origin"] = "live-provider" if budget.calls > calls_before else "provider skipped"
                    checks = check_brief(job, result, hits, retriever)
                    checks["input_unchanged"] = canonical(job.model_dump()) == before
                    checks["expected_status"] = result.status == case["expected_status"]
                    checks["expected_error"] = result.error_code == case.get("expected_error")
                    record.update(checks=checks, passed=all(checks.values()), result=result.model_dump(),
                                  input=job.model_dump(), retrieved_source_ids=[p.source_id for p in hits])
                record["state"] = "completed"
            except Exception as exc:
                # Không ghi exception message: có thể chứa dữ liệu provider hoặc secret.
                record.update(state="error", error_code="UNEXPECTED_" + type(exc).__name__, passed=False)
            finally:
                record["elapsed_ms"] = round((time.perf_counter() - start) * 1000, 3)
                flush()
    except KeyboardInterrupt:
        interrupted = True
    answerable = [r for r in records if r["group"] == "retrieval" and r.get("relevant_source_ids")]
    # Include retrieval exceptions in denominators, using suite definitions rather than only completed outputs.
    answerable_count = sum(bool(c["relevant_source_ids"]) for c in suite.get("retrieval", []))
    out_count = len(suite.get("retrieval", [])) - answerable_count
    metrics = {key: sum(r.get("metrics", {}).get(key) or 0 for r in answerable) / answerable_count if answerable_count else None
               for key in ("hit_at_k", "recall_at_k", "mrr_at_k")}
    metrics["out_of_scope_abstention"] = sum(r.get("metrics", {}).get("abstained", False) for r in records
                                            if r["group"] == "retrieval" and r.get("relevant_source_ids") == []) / out_count if out_count else None
    gates = {name: metrics[name] is not None and metrics[name] >= threshold for name, threshold in suite.get("targets", {}).items()}
    if not suite.get("targets"):
        gates["retrieval_cases"] = all(r["passed"] for r in records if r["group"] == "retrieval")
    gates["retrieval_out_of_scope_cases"] = all(r["passed"] for r in records if r["group"] == "retrieval" and r.get("relevant_source_ids") == [])
    gates["all_cases_accounted"] = all(r["state"] == "completed" for r in records)
    brief_records = [r for r in records if r["group"] == "briefs"]
    gates["brief_checks"] = all(r["passed"] for r in brief_records)
    errors = sum(r["state"] == "error" for r in records)
    gates["no_runner_errors"] = errors == 0
    times = sorted(r["elapsed_ms"] for r in brief_records if r["state"] == "completed")
    summary = dict(status="pass" if all(gates.values()) and not interrupted else "fail", interrupted=interrupted,
                   mode=mode, corpus_version=retriever.corpus_version, index_version=retriever.index_version,
                   prompt_version=PROMPT_VERSION,
                   scheduled=len(records), completed=sum(r["state"] == "completed" for r in records),
                   not_run=sum(r["state"] == "not_run" for r in records), errors=errors,
                   case_passed=sum(r["passed"] for r in records), case_failed=sum(not r["passed"] for r in records),
                   answerable_denominator=answerable_count, out_of_scope_denominator=out_count,
                   brief_denominator=len(brief_records), provider_attempts=budget.calls if budget else 0,
                   metrics=metrics, gates=gates,
                   brief_processing_latency_ms=dict(measurement="worker success/failure" if mode == "live" else "recorded-result validation only",
                                                    samples=len(times), p50=times[math.ceil(.5 * len(times)) - 1] if times else None,
                                                    p95=times[math.ceil(.95 * len(times)) - 1] if times else None),
                   failures=[r["case_id"] for r in records if not r["passed"]],
                   human_reviewed_cases=0, semantic_rubric_pass_rate=None,
                   limitations=["Development evaluation; gold relevance supplied by suite author, not independently approved.",
                                "Recorded result is not proof of provider execution; offline makes zero provider calls.",
                                "Automated checks are not semantic entailment/human review or E2E application acceptance.",
                                "Brief latency includes completed success/failure worker calls; not HTTP ingestion-to-alert SLO."])
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    report = ["# Báo cáo đánh giá D", "", f"Trạng thái: **{summary['status']}**; mode: {mode}.", "",
              f"Scheduled: {summary['scheduled']}; completed: {summary['completed']}; not_run: {summary['not_run']}; errors: {errors}.",
              f"Provider attempts: {summary['provider_attempts']}; human-reviewed: 0; semantic rubric: chưa đánh giá.", "",
              "| Metric | Value | Denominator |", "|---|---:|---:|"]
    report.extend(f"| {name} | {value if value is not None else 'N/A'} | {out_count if name == 'out_of_scope_abstention' else answerable_count} |" for name, value in metrics.items())
    report.extend(["", "## Gates", ""] + [f"- {name}: {'PASS' if passed else 'FAIL'}" for name, passed in gates.items()])
    report.extend(["", "## Ca không đạt", ""] + [f"- `{case_id}`" for case_id in summary["failures"]])
    report.extend(["", "## Giới hạn", ""] + [f"- {line}" for line in summary["limitations"]])
    (output_dir / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description="Evaluator D; offline không gọi API, live có budget")
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--max-requests", type=int, default=0)
    parser.add_argument("--env-file", type=Path, default=Path("llm/.env"))
    parser.add_argument("--record-responses", type=Path, help="Opt-in local directory under artifacts; may contain sensitive candidates")
    args = parser.parse_args()
    generator = None
    if args.mode == "live":
        from llm.config import Settings
        settings = Settings.load(args.env_file)
        if settings.max_retries != 0:
            parser.error("Evaluation requires retries=0; every provider attempt counts")
        generator = GeminiGenerator(settings)
        if args.record_responses:
            from llm.recording import RecordingGenerator
            generator = RecordingGenerator(generator, args.record_responses)
    elif args.record_responses:
        parser.error("Response recording requires live mode")
    result = evaluate(args.suite, args.corpus, args.output_dir, generator=generator,
                      max_requests=args.max_requests, mode=args.mode)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["status"] == "pass" else 1)


if __name__ == "__main__":
    main()
