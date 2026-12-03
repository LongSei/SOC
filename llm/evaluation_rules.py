"""Quy tắc offline cho rubric và worksheet user study; không tự chấm nội dung."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median

CRITERIA = ("evidence", "completeness", "citation_support", "playbook_adherence", "uncertainty", "readability")
METRICS = {
    "L01": "supported_claims / checked_factual_claims",
    "L02": "correct_required_fields / applicable_required_fields",
    "L03": "existing_supporting_citations / checked_citations",
    "L04": "supported_steps_meeting_preconditions / proposed_steps",
    "L05": "queries_with_relevant_top_k / answerable_queries",
    "L06": "passing_briefs / all_required_brief_inputs",
    "U01": "elapsed_seconds: median, nearest_rank_p95, completion, timeout by condition",
    "U02": "correct_answers / all_assigned_answers",
    "U03": "answers_with_correct_support / all_assigned_answers_requiring_evidence",
}


def ratio(numerator, denominator):
    if any(type(v) is not int or v < 0 for v in (numerator, denominator)) or numerator > denominator:
        raise ValueError("Mẫu số/tử số phải là số nguyên hợp lệ")
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def rubric_verdict(scores, *, applicable, critical_error=False, delivered=True):
    """Chỉ kiểm quy tắc đã có điểm: không suy ra điểm từ schema/guard/LLM judge."""
    if set(scores) != set(CRITERIA) or set(applicable) != set(CRITERIA):
        raise ValueError("Phải ghi đủ sáu tiêu chí và applicability")
    for key in CRITERIA:
        value = scores[key]
        if type(applicable[key]) is not bool or (value not in (None, "unresolved", "N/A")
                                               and (type(value) is not int or value not in (0, 1, 2))):
            raise ValueError("Điểm hoặc applicability không hợp lệ")
        if not applicable[key] and key not in ("citation_support", "playbook_adherence"):
            raise ValueError("Tiêu chí bắt buộc không được N/A")
        if value == "N/A" and applicable[key]:
            raise ValueError("N/A cần lý do applicability đã được người chấm xác nhận")
        if not applicable[key] and value != "N/A":
            raise ValueError("Tiêu chí không áp dụng phải ghi N/A, không để ô trống")
    if critical_error or not delivered:
        return "FAIL"
    active = [key for key in CRITERIA if applicable[key]]
    if any(type(scores[key]) is int and scores[key] < (1 if key == "readability" else 2) for key in active):
        return "FAIL"
    if any(scores[key] in (None, "unresolved") for key in active):
        return "UNRESOLVED"
    return "PASS"


def counterbalance(participants):
    if not participants or len(set(participants)) != len(participants) or any(not isinstance(p, str) or not p.strip() for p in participants):
        raise ValueError("Participant IDs phải duy nhất, không rỗng")
    sequences = (
        (("A", (1, 2)), ("B", (3, 4))),
        (("B", (1, 2)), ("A", (3, 4))),
        (("A", (3, 4)), ("B", (1, 2))),
        (("B", (3, 4)), ("A", (1, 2))),
    )
    return [dict(participant_id=p, case_id=f"UC-{case:02d}", condition=condition,
                 sequence=i % 4 + 1, period=period, order=order)
            for i, p in enumerate(participants)
            for period, (condition, cases) in enumerate(sequences[i % 4], 1)
            for order, case in enumerate(cases, 1)]


def summarize_users(assignments, responses, *, time_limit_seconds=600):
    """Mỗi task có 3 câu hỏi/3 yêu cầu dẫn chứng theo protocol đề xuất.

    Input là điểm do người chấm nhập; không tự xác nhận đáp án/source đúng.
    Missing/dropout/timeout giữ nguyên allocation denominator.
    """
    if not assignments or not math.isfinite(time_limit_seconds) or time_limit_seconds <= 0:
        raise ValueError("Cần allocations và time limit hợp lệ")
    def key(row):
        return tuple(row[k] for k in ("participant_id", "case_id", "condition"))
    roster = {key(row): row for row in assignments}
    if len(roster) != len(assignments) or any(k[2] not in ("A", "B") for k in roster):
        raise ValueError("Allocation trùng hoặc condition sai")
    observed = {}
    for row in responses:
        k = key(row)
        if k not in roster or k in observed:
            raise ValueError("Response trùng hoặc không có trong allocation")
        elapsed = row.get("elapsed_seconds")
        if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0 or elapsed > time_limit_seconds:
            raise ValueError("Thời gian không hợp lệ")
        if type(row.get("timeout")) is not bool:
            raise ValueError("Timeout phải là boolean")
        for field in ("correct_answers", "correct_support"):
            if type(row.get(field)) is not int or not 0 <= row[field] <= 3:
                raise ValueError("Điểm phải trong 0..3; chưa trả lời tính 0")
        if row["correct_support"] > row["correct_answers"]:
            raise ValueError("Căn cứ đúng phải đi cùng câu trả lời đúng")
        observed[k] = row
    result = {"status": "development_summary_not_acceptance", "release_acceptance": False, "conditions": {}}
    for condition in ("A", "B"):
        keys = [k for k in roster if k[2] == condition]
        rows = [observed[k] for k in keys if k in observed]
        # Thời gian missing không được bịa thành 600; timeout đã ghi dùng cutoff 600.
        times = sorted(time_limit_seconds if r["timeout"] else r["elapsed_seconds"] for r in rows)
        result["conditions"][condition] = {
            "assigned_tasks": len(keys), "recorded_tasks": len(rows), "missing_tasks": len(keys) - len(rows),
            "timeouts": sum(r["timeout"] for r in rows),
            "completion": ratio(sum(not r["timeout"] for r in rows), len(keys)),
            "U01_median_seconds": median(times) if times else None,
            "U01_p95_seconds": times[math.ceil(.95 * len(times)) - 1] if times else None,
            "U01_observed_denominator": len(times),
            "U02": ratio(sum(r["correct_answers"] for r in rows), 3 * len(keys)),
            "U03": ratio(sum(r["correct_support"] for r in rows), 3 * len(keys)),
        }
    result["limitations"] = ["Điểm do người chấm cung cấp, chưa xác minh độc lập.",
                             "Không suy hiệu quả SOC hoặc tác động riêng LLM; chưa có target verdict.",
                             "Thời gian chỉ trên task đã ghi; luôn xem cùng missing/completion/accuracy."]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare-user-study", "summarize-user-study"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--participants", type=int, default=8)
    parser.add_argument("--assignments", type=Path)
    parser.add_argument("--responses", type=Path)
    args = parser.parse_args()
    if args.action == "prepare-user-study":
        if not 1 <= args.participants <= 100:
            parser.error("participants phải trong 1..100; đây là template, chưa tuyển người")
        assignments = counterbalance([f"P-{i:02d}" for i in range(1, args.participants + 1)])
        body = dict(status="proposed_not_recruited", assignments=assignments)
    else:
        if not args.assignments or not args.responses:
            parser.error("Cần --assignments và --responses JSON")
        body = summarize_users(json.loads(args.assignments.read_text(encoding="utf-8"))["assignments"],
                               json.loads(args.responses.read_text(encoding="utf-8")))
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / "summary.json").write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.action == "prepare-user-study":
        with (args.output_dir / "worksheet.csv").open("x", encoding="utf-8", newline="") as stream:
            columns = ["participant_id", "case_id", "condition", "sequence", "period", "order", "started_at",
                       "elapsed_seconds", "timeout", "q1_answer", "q1_evidence", "q2_answer", "q2_evidence", "q3_answer",
                       "q3_evidence", "correct_answers", "correct_support", "grader_id", "consent_record", "notes"]
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            writer.writerows(assignments)
    print(json.dumps({"status": body["status"], "provider_calls": 0, "acceptance": False}))


if __name__ == "__main__":
    main()
