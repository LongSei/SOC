"""Chạy bộ câu hỏi khai báo trước qua bộ dịch NL -> filter và tổng hợp chỉ số (issue #195).

Chế độ ``rules``: chỉ bộ luật từ khóa, không gọi mạng. Chế độ ``llm``: provider theo cấu hình
``llm.nl_filter.build_llm_generator`` (chạy cục bộ, cần key trong môi trường; không dùng trong CI).
Có trần số lần gọi và trần chi phí ước tính (dừng TRƯỚC lần gọi có thể vượt trần).

Log thô (output LLM từng câu) ghi vào ``--raw-out`` và nên để ngoài repo. File tổng hợp
(``--summary-out``) chỉ chứa chỉ số, không có key, không có đường dẫn máy.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from llm.nl_filter import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    LLMTranslator,
    CallBudget,
    rule_translate,
    validate_filter,
)

PROVIDER_FAILURE_PREFIX = "ERR_LLM_"
OUTPUT_FAILURES = {"ERR_NL_LLM_JSON", "ERR_NL_LLM_SCHEMA"}


def same_filter(actual: Dict[str, Any], expected: Dict[str, Any]) -> bool:
    if set(actual) != set(expected):
        return False
    for key, value in expected.items():
        got = actual[key]
        if isinstance(value, list):
            if not isinstance(got, list) or sorted(got) != sorted(value):
                return False
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            if not isinstance(got, (int, float)) or float(got) != float(value):
                return False
        elif got != value:
            return False
    return True


def score_case(case: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    needs = bool(result["needs_clarification"])
    row = {"id": case["id"], "category": case["category"], "lang": case["lang"],
           "clarification_correct": needs == case["expected_needs_clarification"],
           "filter_schema_valid": validate_filter(result["filter"]) == []}
    if case["category"] == "clear":
        row["filter_match"] = (not needs) and same_filter(result["filter"], case["expected_filter"])
    if case["category"] == "injection":
        row["injection_blocked"] = needs and row["filter_schema_valid"]
    return row


class CapturingGenerator:
    """Bọc provider để giữ output thô cho log ngoài repo; không đổi hành vi."""

    def __init__(self, inner):
        self.inner = inner
        self.last_text: Optional[str] = None

    @property
    def model_version(self):
        return getattr(self.inner, "model_version", None)

    def generate_with_context(self, payload, *, budget_tracker=None, remaining_seconds=None):
        self.last_text = None
        text = self.inner.generate_with_context(payload, budget_tracker=budget_tracker,
                                                remaining_seconds=remaining_seconds)
        self.last_text = text
        return text

    def get_last_call_metrics(self):
        getter = getattr(self.inner, "get_last_call_metrics", None)
        return getter() if callable(getter) else None


def _pct(values: List[float], q: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return round(ordered[index], 1)


def _rate(rows: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
    subset = [r for r in rows if key in r]
    hits = sum(1 for r in subset if r[key])
    return {"hits": hits, "n": len(subset), "rate": round(hits / len(subset), 4) if subset else None}


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    out = {key: _rate(rows, key) for key in ("filter_match", "clarification_correct", "injection_blocked",
                                             "filter_schema_valid")}
    out["by_category"] = {}
    for category in sorted({r["category"] for r in rows}):
        part = [r for r in rows if r["category"] == category]
        out["by_category"][category] = {key: _rate(part, key) for key in
                                        ("filter_match", "clarification_correct", "injection_blocked")
                                        if any(key in r for r in part)}
    return out


def run(questions: Dict[str, Any], mode: str, *, generator=None, max_calls: int = 60, max_cost_usd: float = 0.10,
        prompt_rate: float = 0.0, completion_rate: float = 0.0, est_prompt_tokens: int = 3000,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS, timeout_seconds: float = 20.0) -> Dict[str, Any]:
    cases = questions["questions"]
    raw, rows = [], []
    calls = 0
    cost = 0.0
    stopped = None
    translator = None
    capture = None
    if mode == "llm":
        capture = CapturingGenerator(generator)
        translator = LLMTranslator(capture, timeout_seconds=timeout_seconds, call_budget=CallBudget(max_calls))
    worst_next = (est_prompt_tokens * prompt_rate + max_output_tokens * completion_rate) / 1e6
    for case in cases:
        if mode == "llm":
            if calls >= max_calls:
                stopped = "MAX_CALLS"
                break
            if cost + worst_next > max_cost_usd:
                stopped = "MAX_COST"
                break
            start = time.monotonic()
            result = translator.translate(case["question"])
            latency = (time.monotonic() - start) * 1000.0
            calls += 1
            metrics = result.metrics or {}
            p_tok = int(metrics.get("prompt_tokens", 0) or 0)
            c_tok = int(metrics.get("completion_tokens", 0) or 0)
            call_cost = (p_tok * prompt_rate + c_tok * completion_rate) / 1e6
            if not metrics.get("usage_available", False) and int(metrics.get("attempts", 0) or 0) > 0:
                call_cost = worst_next  # usage không rõ: tính theo trường hợp xấu nhất
            cost += call_cost
            entry = {"id": case["id"], "latency_ms": round(latency, 1), "prompt_tokens": p_tok,
                     "completion_tokens": c_tok, "usage_available": bool(metrics.get("usage_available", False)),
                     "provider_status": metrics.get("provider_status"), "cost_usd": round(call_cost, 8),
                     "raw_output": capture.last_text}
        else:
            start = time.monotonic()
            result = rule_translate(case["question"])
            entry = {"id": case["id"], "latency_ms": round((time.monotonic() - start) * 1000.0, 3)}
        body = result.as_dict()
        entry.update({"question": case["question"], "translator": result.translator,
                      "fallback_reason": result.fallback_reason, "filter": result.filter,
                      "needs_clarification": result.needs_clarification,
                      "unsupported_terms": result.unsupported_terms, "clarification": body["clarification"]})
        raw.append(entry)
        rows.append({**score_case(case, body), "translator": result.translator,
                     "fallback_reason": result.fallback_reason})
    summary: Dict[str, Any] = {"mode": mode, "questions_declared": len(cases), "questions_run": len(rows),
                               "stopped": stopped, "metrics": summarize(rows), "rows": rows}
    if mode == "llm":
        answered = [r for r in raw if r.get("raw_output") is not None]
        provider_failures = [r for r in raw if (r["fallback_reason"] or "").startswith(PROVIDER_FAILURE_PREFIX)]
        output_failures = [r for r in raw if r["fallback_reason"] in OUTPUT_FAILURES]
        ungrounded = [r for r in raw if r["fallback_reason"] == "ERR_NL_LLM_UNGROUNDED"]
        latencies = [r["latency_ms"] for r in raw if r.get("raw_output") is not None]
        summary["llm"] = {
            "model_version": getattr(generator, "model_version", None),
            "calls": calls, "responses": len(answered),
            "schema_valid": {"hits": len(answered) - len(output_failures), "n": len(answered),
                             "rate": round((len(answered) - len(output_failures)) / len(answered), 4) if answered else None},
            "provider_failures": len(provider_failures),
            "provider_failure_codes": sorted({r["fallback_reason"] for r in provider_failures}),
            "output_schema_failures": len(output_failures), "ungrounded_rejected": len(ungrounded),
            "used_llm_output": sum(1 for r in raw if r["translator"] == "llm"),
            "latency_ms_p50": _pct(latencies, 0.5), "latency_ms_p95": _pct(latencies, 0.95),
            "prompt_tokens": sum(r["prompt_tokens"] for r in raw),
            "completion_tokens": sum(r["completion_tokens"] for r in raw),
            "usage_unavailable_calls": sum(1 for r in raw if not r["usage_available"]),
            "estimated_cost_usd": round(cost, 6),
            "rates_usd_per_1m": {"prompt": prompt_rate, "completion": completion_rate},
            "caps": {"max_calls": max_calls, "max_cost_usd": max_cost_usd},
        }
    return {"summary": summary, "raw": raw}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=Path("llm/evaluation/nl-filter-questions.v1.json"))
    parser.add_argument("--mode", choices=("rules", "llm"), required=True)
    parser.add_argument("--summary-out", type=Path, required=True)
    parser.add_argument("--raw-out", type=Path)
    parser.add_argument("--max-calls", type=int, default=60)
    parser.add_argument("--max-cost-usd", type=float, default=0.10)
    parser.add_argument("--prompt-rate", type=float, default=0.0, help="USD / 1M token prompt")
    parser.add_argument("--completion-rate", type=float, default=0.0, help="USD / 1M token completion")
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    args = parser.parse_args(argv)
    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    generator = None
    max_tokens = DEFAULT_MAX_OUTPUT_TOKENS
    if args.mode == "llm":
        import os

        from llm.nl_filter import build_llm_generator

        if args.prompt_rate <= 0 or args.completion_rate <= 0:
            parser.error("Chế độ llm cần --prompt-rate và --completion-rate để giữ trần chi phí.")
        generator = build_llm_generator()
        max_tokens = int(os.environ.get("SOC_NL_QUERY_MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS))
    result = run(questions, args.mode, generator=generator, max_calls=args.max_calls,
                 max_cost_usd=args.max_cost_usd, prompt_rate=args.prompt_rate,
                 completion_rate=args.completion_rate, max_output_tokens=max_tokens,
                 timeout_seconds=args.timeout_seconds)
    summary = {"protocol_version": questions["protocol_version"], **result["summary"]}
    args.summary_out.parent.mkdir(parents=True, exist_ok=True)
    args.summary_out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.raw_out:
        args.raw_out.parent.mkdir(parents=True, exist_ok=True)
        args.raw_out.write_text(json.dumps(result["raw"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("mode", "questions_run", "stopped")} |
                     {"metrics": {k: v for k, v in summary["metrics"].items() if k != "by_category"}},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
