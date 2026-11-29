"""Read-only completeness/disagreement audit of two attributed human CSV forms.

No LLM judge, score imputation, rubric threshold selection or adjudication.
The case roster must be supplied independently of successful model outputs.
"""
import argparse
import csv
import io
import json
from pathlib import Path
import unicodedata

from evaluation.paired_validation import digest, json_file

CRITERIA = ("evidence", "completeness", "citation_support", "playbook_adherence", "uncertainty", "readability")
SLOTS = ("R1", "R2")
SCORE = "score_0_1_2_or_unresolved"
COLUMNS = ("case_id", "reviewer_slot", "reviewer_name", "criterion", SCORE,
           "critical_error", "brief_quote", "reference_evidence", "reason")


def identity(name):
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def audit(case_ids, rows):
    if (not isinstance(case_ids, list) or not case_ids
            or any(not isinstance(c, str) or not c.strip() for c in case_ids)
            or len(set(case_ids)) != len(case_ids)):
        raise ValueError("Expected nonempty unique predeclared case IDs")
    expected = {(c, slot, criterion) for c in case_ids for slot in SLOTS for criterion in CRITERIA}
    cells = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(COLUMNS) or any(not isinstance(v, str) for v in row.values()):
            raise ValueError("Unexpected review CSV columns or malformed row")
        row = {k: v.strip() for k, v in row.items()}
        key = row["case_id"], row["reviewer_slot"], row["criterion"]
        if key not in expected:
            raise ValueError("Review references an undeclared case, slot or criterion")
        if key in cells:
            raise ValueError("Duplicate review cell; preserve separate revisions outside this input")
        if row[SCORE] not in {"", "unresolved", "0", "1", "2"}:
            raise ValueError("Score must be 0/1/2, unresolved or empty")
        cells[key] = row
    details = []
    missing = unresolved = incomplete = disagreements = 0
    slot_cases = {slot: {"submitted_cases": 0, "numeric_complete_cases": 0} for slot in SLOTS}
    for case in case_ids:
        slots, blockers = {}, []
        for slot in SLOTS:
            complete, submitted, names = 0, 0, set()
            for criterion in CRITERIA:
                row = cells.get((case, slot, criterion))
                if row is None or row[SCORE] == "":
                    missing += 1
                    continue
                if row["reviewer_name"]:
                    names.add(identity(row["reviewer_name"]))
                metadata = bool(row["reviewer_name"] and row["reason"] and row["critical_error"])
                submitted += metadata
                if row[SCORE] == "unresolved":
                    unresolved += 1
                elif metadata:
                    complete += 1
                else:
                    incomplete += 1
            if len(names) > 1:
                blockers.append(slot + ":inconsistent_reviewer_identity")
            slot_cases[slot]["submitted_cases"] += submitted == len(CRITERIA) and len(names) == 1
            numeric = complete == len(CRITERIA) and len(names) == 1
            slot_cases[slot]["numeric_complete_cases"] += numeric
            slots[slot] = {"numeric_complete": numeric, "reviewer_identity_count": len(names)}
            if not numeric:
                blockers.append(slot + ":missing_unresolved_or_incomplete_form")
            slots[slot]["identity"] = next(iter(names)) if len(names) == 1 else None
        if slots["R1"]["identity"] and slots["R1"]["identity"] == slots["R2"]["identity"]:
            blockers.append("same_attributed_reviewer_in_both_slots")
        differing = []
        for criterion in CRITERIA:
            pair = [cells.get((case, slot, criterion)) for slot in SLOTS]
            if all(r and r[SCORE] in {"0", "1", "2"} and r["critical_error"] for r in pair):
                if (pair[0][SCORE], pair[0]["critical_error"]) != (pair[1][SCORE], pair[1]["critical_error"]):
                    differing.append(criterion)
        disagreements += len(differing)
        # Do not publish quotes, reasons or source evidence in aggregate output.
        for slot in SLOTS:
            slots[slot].pop("identity")
        details.append({"case_id": case, "slots": slots, "pair_complete": not blockers,
                        "blockers": blockers, "disagreement_criteria": differing})
    paired = sum(c["pair_complete"] for c in details)
    return {"protocol_version": "soc-human-review-audit-dev-v1", "mode": "development",
            "release_acceptance": False, "expected_cases": len(case_ids), "expected_review_cells": len(expected),
            "input_rows": len(rows), "missing_score_cells": missing, "unresolved_score_cells": unresolved,
            "numeric_cells_missing_attribution_reason_or_error_state": incomplete,
            "slots": slot_cases, "paired_complete_cases": paired,
            "paired_completion_rate": paired / len(case_ids), "disagreement_cells": disagreements,
            "status": "paired_reviews_complete_adjudication_pending" if paired == len(case_ids) else "reviews_incomplete",
            "semantic_pass_rate": None, "cases": details,
            "limitations": ["Names are attributed in the CSV, not authenticated proof of independent human review.",
                            "No score averaging or imputation; unresolved/missing retain the full roster denominator.",
                            "This is a form audit, not semantic adjudication or validation of the source roster/brief versions."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True, help="JSON with predeclared cases[] or D case_plan[], each with case_id")
    parser.add_argument("--reviews", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("Output exists; choose a new report")
    roster = json_file(args.cases)
    keys = [k for k in ("cases", "case_plan") if isinstance(roster, dict) and k in roster]
    if len(keys) != 1 or not isinstance(roster[keys[0]], list) or any(not isinstance(c, dict) for c in roster[keys[0]]):
        parser.error("Expected cases roster")
    raw = args.reviews.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))
    if reader.fieldnames is None or len(reader.fieldnames) != len(set(reader.fieldnames)) or set(reader.fieldnames) != set(COLUMNS):
        parser.error("Unexpected, duplicate or absent CSV headers")
    report = audit([c.get("case_id") for c in roster[keys[0]]], list(reader))
    report["inputs"] = {"cases_sha256": digest(args.cases), "reviews_sha256": digest(args.reviews),
                        "evaluator_sha256": digest(Path(__file__))}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({k: report[k] for k in ("status", "expected_cases", "paired_complete_cases", "release_acceptance")}))
    return 0 if report["paired_complete_cases"] == report["expected_cases"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
