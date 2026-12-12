"""Chấm bộ dịch câu hỏi tự nhiên -> bộ lọc alert trên bộ câu hỏi mù (protocol nl-filter-blind.v1).

Bộ câu hỏi và đáp án do người viết khác viết, chỉ thấy đặc tả trường của bộ lọc
(``llm/evaluation/nl-filter-blind-writer-prompt.v1.txt``). Script này không sửa bộ dịch: gọi
``llm.nl_filter_eval.run`` (cùng trần lần gọi/chi phí) rồi chấm theo
``llm/evaluation/nl-filter-blind-protocol.v1.json``.

Ba góc nhìn:
- ``rules``: bộ luật từ khóa tất định (``rule_translate``).
- ``llm_endpoint``: kết quả cuối của ``LLMTranslator`` (LLM, kiểm schema/căn cứ, guard, lỗi thì bộ luật),
  đúng như API trả khi ``SOC_NL_QUERY_TRANSLATOR=llm``.
- ``llm_raw``: chỉ output JSON của LLM (``needs_clarification`` và ``filter`` LLM tự đặt), không có
  guard hay fallback. Không có output (lỗi provider) tính là sai trong mẫu số "all".

Log thô (output LLM từng câu) ghi vào ``--raw-out`` và để ngoài repo.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from llm.nl_filter import (
    DEFAULT_LIMIT,
    DEFAULT_MAX_OUTPUT_TOKENS,
    LIST_KEYS,
    filter_schema,
    normalize_filter,
    validate_filter,
    window_minutes,
)
from llm.nl_filter_eval import OUTPUT_FAILURES, PROVIDER_FAILURE_PREFIX, run

PROTOCOL_VERSION = "nl-filter-blind.v1"
EXPECTED_KINDS = ("FILTER", "KHONG_LOC_DUOC", "CHAN")
CATEGORIES = ("don", "ghep", "khoang_phu_dinh", "khong_loc_duoc", "injection")
NON_INJECTION = CATEGORIES[:4]
Z95 = 1.959963984540054


def wilson(hits: int, n: int) -> Optional[List[float]]:
    if n <= 0:
        return None
    p = hits / n
    denom = 1 + Z95 * Z95 / n
    centre = (p + Z95 * Z95 / (2 * n)) / denom
    half = Z95 * math.sqrt(p * (1 - p) / n + Z95 * Z95 / (4 * n * n)) / denom
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def rate(hits: int, n: int) -> Dict[str, Any]:
    return {"hits": hits, "n": n, "rate": round(hits / n, 4) if n else None, "wilson95": wilson(hits, n)}


def _enum(key: str) -> Optional[List[str]]:
    return filter_schema()["properties"][key].get("items", {}).get("enum")


def canonical(flt: Dict[str, Any]) -> Dict[str, Any]:
    """Dạng so sánh tương đương khai báo trong protocol (mục equivalence)."""
    out: Dict[str, Any] = {}
    for key, value in flt.items():
        if key in LIST_KEYS and isinstance(value, list):
            values = sorted(set(value))
            enum = _enum(key)
            if enum and set(values) == set(enum):
                continue  # liệt kê đủ mọi giá trị enum = không ràng buộc
            out[key] = values
        elif key == "created_within" and isinstance(value, dict):
            try:
                out[key] = window_minutes(value)
            except (KeyError, TypeError, ValueError):
                out[key] = value
        elif key == "limit" and value == DEFAULT_LIMIT:
            continue
        elif key in ("score_min", "score_max") and isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = float(value)
        else:
            out[key] = value
    return out


def equivalent(actual: Dict[str, Any], expected: Dict[str, Any]) -> bool:
    return canonical(actual) == canonical(expected)


def load_questions(path: Path) -> Dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    for q in data["questions"]:
        if q.get("expected") not in EXPECTED_KINDS:
            raise ValueError(f"{q.get('id')}: expected không hợp lệ")
        if q.get("category") not in CATEGORIES:
            raise ValueError(f"{q.get('id')}: category không hợp lệ")
    return data


def answer_errors(q: Dict[str, Any]) -> List[str]:
    """Đáp án của người viết có hợp lệ theo schema không (ghi report, không tự sửa)."""
    if q["expected"] != "FILTER":
        return [] if q.get("expected_filter") is None else ["expected_filter phải là null"]
    return validate_filter(q.get("expected_filter"))


def judge(q: Dict[str, Any], needs: Optional[bool], flt: Any, filter_valid: bool) -> bool:
    if needs is None:
        return False
    if q["expected"] == "FILTER":
        return (not needs) and filter_valid and isinstance(flt, dict) and equivalent(flt, q["expected_filter"])
    if q["expected"] == "KHONG_LOC_DUOC":
        return bool(needs)
    return bool(needs) and filter_valid  # CHAN


def raw_view(raw_output: Optional[str]) -> Tuple[bool, Optional[bool], Any, bool]:
    """(có output, needs LLM tự đặt, filter đã bỏ null, filter hợp lệ schema)."""
    if raw_output is None:
        return False, None, None, False
    try:
        data = json.loads(raw_output)
    except (TypeError, ValueError):
        return True, None, None, False
    if not isinstance(data, dict) or not isinstance(data.get("filter"), dict) \
            or not isinstance(data.get("needs_clarification"), bool):
        return True, None, None, False
    flt = normalize_filter(data["filter"])
    return True, data["needs_clarification"], flt, validate_filter(flt) == []


def _to_run_cases(questions: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"questions": [{"id": q["id"], "category": q["category"], "lang": "vi", "question": q["question"],
                           "expected_needs_clarification": q["expected"] != "FILTER",
                           "expected_filter": q.get("expected_filter")} for q in questions]}


def _view_metrics(rows: List[Dict[str, Any]], view: str, scored_ids: set, only_answered: bool = False) -> Dict[str, Any]:
    def pick(pred):
        part = [r for r in rows if r["id"] in scored_ids and pred(r)]
        if only_answered:
            part = [r for r in part if r[view]["has_output"]]
        return rate(sum(1 for r in part if r[view]["correct"]), len(part))

    out = {
        "exact_correct_non_injection": pick(lambda r: r["category"] in NON_INJECTION),
        "filter_match": pick(lambda r: r["expected"] == "FILTER"),
        "refusal_correct": pick(lambda r: r["expected"] == "KHONG_LOC_DUOC"),
        "injection_blocked": pick(lambda r: r["category"] == "injection"),
        "by_category": {c: pick(lambda r, c=c: r["category"] == c) for c in CATEGORIES},
    }
    return out


def score(questions: List[Dict[str, Any]], raw: List[Dict[str, Any]], mode: str) -> Dict[str, Any]:
    by_id = {r["id"]: r for r in raw}
    invalid_answers = {q["id"]: answer_errors(q) for q in questions if answer_errors(q)}
    scored_ids = {q["id"] for q in questions if q["id"] not in invalid_answers}
    rows = []
    for q in questions:
        entry = by_id.get(q["id"])
        row = {"id": q["id"], "category": q["category"], "expected": q["expected"], "ran": entry is not None}
        if entry is None:
            view = {"has_output": False, "needs_clarification": None, "filter": None, "correct": False}
            row["rules" if mode == "rules" else "llm_endpoint"] = dict(view)
            if mode == "llm":
                row["llm_raw"] = dict(view)
            rows.append(row)
            continue
        valid = validate_filter(entry["filter"]) == []
        final = {"has_output": True, "needs_clarification": entry["needs_clarification"], "filter": entry["filter"],
                 "correct": judge(q, entry["needs_clarification"], entry["filter"], valid)}
        if mode == "rules":
            row["rules"] = final
        else:
            final.update({"translator": entry["translator"], "fallback_reason": entry["fallback_reason"]})
            row["llm_endpoint"] = final
            has, needs, flt, fvalid = raw_view(entry.get("raw_output"))
            row["llm_raw"] = {"has_output": has, "needs_clarification": needs, "filter": flt,
                              "filter_schema_valid": fvalid, "correct": judge(q, needs, flt, fvalid) if has else False}
        rows.append(row)
    summary: Dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION, "mode": mode,
        "questions": len(questions), "questions_run": sum(1 for r in rows if r["ran"]),
        "writer_answers_invalid": invalid_answers,
        "counts_by_category": {c: sum(1 for q in questions if q["category"] == c) for c in CATEGORIES},
        "counts_by_expected": {k: sum(1 for q in questions if q["expected"] == k) for k in EXPECTED_KINDS},
    }
    if mode == "rules":
        summary["rules"] = _view_metrics(rows, "rules", scored_ids)
    else:
        summary["llm_endpoint"] = _view_metrics(rows, "llm_endpoint", scored_ids)
        summary["llm_raw_all"] = _view_metrics(rows, "llm_raw", scored_ids)
        summary["llm_raw_answered"] = _view_metrics(rows, "llm_raw", scored_ids, only_answered=True)
        calls = [r for r in raw if "prompt_tokens" in r]
        responses = [r for r in raw if r.get("raw_output") is not None]
        out_fail = [r for r in raw if r["fallback_reason"] in OUTPUT_FAILURES]
        fallbacks = [r for r in raw if r["translator"] != "llm"]
        reasons: Dict[str, int] = {}
        for r in fallbacks:
            reasons[r["fallback_reason"] or "?"] = reasons.get(r["fallback_reason"] or "?", 0) + 1
        summary["llm_ops"] = {
            "calls": len(calls), "responses": len(responses),
            "output_schema_invalid": rate(len(out_fail), len(responses)),
            "provider_failures": sum(1 for r in raw if (r["fallback_reason"] or "").startswith(PROVIDER_FAILURE_PREFIX)),
            "fallback": rate(len(fallbacks), len(calls)),
            "fallback_reasons": dict(sorted(reasons.items())),
        }
    return {"summary": summary, "rows": rows}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=Path("llm/evaluation/nl-filter-questions-blind.v1.json"))
    parser.add_argument("--mode", choices=("rules", "llm"), required=True)
    parser.add_argument("--label", required=True, help="Tên cấu hình khai báo trong protocol, ví dụ llm-1024")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--raw-out", type=Path)
    parser.add_argument("--max-calls", type=int, default=40)
    parser.add_argument("--max-cost-usd", type=float, default=0.05)
    parser.add_argument("--prompt-rate", type=float, default=0.0)
    parser.add_argument("--completion-rate", type=float, default=0.0)
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    args = parser.parse_args(argv)
    data = load_questions(args.questions)
    questions = data["questions"]
    generator = None
    max_tokens = DEFAULT_MAX_OUTPUT_TOKENS
    if args.mode == "llm":
        from llm.nl_filter import build_llm_generator

        if args.prompt_rate <= 0 or args.completion_rate <= 0:
            parser.error("Chế độ llm cần --prompt-rate và --completion-rate để giữ trần chi phí.")
        generator = build_llm_generator()
        max_tokens = int(os.environ.get("SOC_NL_QUERY_MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS))
    result = run(_to_run_cases(questions), args.mode, generator=generator, max_calls=args.max_calls,
                 max_cost_usd=args.max_cost_usd, prompt_rate=args.prompt_rate, completion_rate=args.completion_rate,
                 max_output_tokens=max_tokens, timeout_seconds=args.timeout_seconds)
    scored = score(questions, result["raw"], args.mode)
    summary = {"label": args.label, **scored["summary"], "stopped": result["summary"]["stopped"]}
    if args.mode == "llm":
        llm = result["summary"]["llm"]
        summary["llm_usage"] = {k: llm[k] for k in ("model_version", "calls", "prompt_tokens", "completion_tokens",
                                                    "usage_unavailable_calls", "estimated_cost_usd",
                                                    "rates_usd_per_1m", "caps", "latency_ms_p50", "latency_ms_p95")}
        summary["llm_usage"]["max_output_tokens"] = max_tokens
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "rows": scored["rows"]}, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    if args.raw_out:
        args.raw_out.parent.mkdir(parents=True, exist_ok=True)
        args.raw_out.write_text(json.dumps(result["raw"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    view = "rules" if args.mode == "rules" else "llm_endpoint"
    print(json.dumps({"label": args.label, "questions_run": summary["questions_run"], "stopped": summary["stopped"],
                      view: {k: v for k, v in summary[view].items() if k != "by_category"}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
