from copy import deepcopy
import csv
import json

import pytest

from evaluation.brief_reviews import COLUMNS, CRITERIA, SCORE, audit, main


def forms(cases=("ok", "timeout")):
    return [{"case_id": case, "reviewer_slot": slot, "reviewer_name": name,
             "criterion": criterion, SCORE: "2", "critical_error": "none",
             "brief_quote": "", "reference_evidence": "", "reason": "Checked against input/source"}
            for case in cases for slot, name in (("R1", "Alice"), ("R2", "Bob")) for criterion in CRITERIA]


def test_missing_second_reviewer_never_becomes_full_completion():
    rows = forms()
    rows = [r for r in rows if r["reviewer_slot"] == "R1"]
    report = audit(["ok", "timeout"], rows)
    assert report["expected_cases"] == 2 and report["expected_review_cells"] == 24
    assert report["slots"]["R1"]["numeric_complete_cases"] == 2
    assert report["missing_score_cells"] == 12 and report["paired_completion_rate"] == 0
    assert report["semantic_pass_rate"] is None and report["release_acceptance"] is False


def test_unresolved_timeout_kept_in_denominator_and_no_score_imputation():
    rows = forms()
    for row in rows:
        if row["case_id"] == "timeout":
            row[SCORE] = "unresolved"
    report = audit(["ok", "timeout"], rows)
    assert report["unresolved_score_cells"] == 12
    assert report["paired_complete_cases"] == 1 and report["paired_completion_rate"] == .5


def test_disagreement_detected_without_averaging_or_adjudication():
    rows = forms(("ok",))
    rows[6][SCORE] = "0"
    rows[7]["critical_error"] = "ERR_CITATION"
    report = audit(["ok"], rows)
    assert report["disagreement_cells"] == 2
    assert report["status"] == "paired_reviews_complete_adjudication_pending"
    assert report["semantic_pass_rate"] is None


@pytest.mark.parametrize("name", ["ALICE", " Alice ", "Ａｌｉｃｅ"])
def test_one_attributed_identity_cannot_fill_two_slots(name):
    rows = forms(("ok",))
    for row in rows[6:]:
        row["reviewer_name"] = name
    report = audit(["ok"], rows)
    assert report["paired_complete_cases"] == 0
    assert "same_attributed_reviewer_in_both_slots" in report["cases"][0]["blockers"]


@pytest.mark.parametrize("column", ["reviewer_name", "critical_error", "reason"])
def test_numeric_score_without_required_metadata_is_not_complete(column):
    rows = forms(("ok",)); rows[0][column] = ""
    report = audit(["ok"], rows)
    assert report["numeric_cells_missing_attribution_reason_or_error_state"] == 1
    assert report["paired_complete_cases"] == 0


def test_inconsistent_identity_within_form_is_blocked():
    rows = forms(("ok",)); rows[0]["reviewer_name"] = "Carol"
    report = audit(["ok"], rows)
    assert report["paired_complete_cases"] == 0
    assert "R1:inconsistent_reviewer_identity" in report["cases"][0]["blockers"]


@pytest.mark.parametrize("edit", [lambda r: r.append(deepcopy(r[0])),
    lambda r: r[0].update(case_id="not-predeclared"), lambda r: r[0].update(reviewer_slot="LLM"),
    lambda r: r[0].update(criterion="invented"), lambda r: r[0].update(score_0_1_2_or_unresolved="3"),
    lambda r: r[0].update(score_0_1_2_or_unresolved="nan")])
def test_conflicts_unknown_cases_and_invalid_scores_rejected(edit):
    rows = forms(("ok",)); edit(rows)
    with pytest.raises(ValueError):
        audit(["ok"], rows)


@pytest.mark.parametrize("roster_key", ["cases", "case_plan"])
def test_cli_pins_inputs_returns_incomplete_and_does_not_overwrite(tmp_path, roster_key):
    roster = tmp_path / "cases.json"; roster.write_text(json.dumps({roster_key: [{"case_id": "ok"}]}))
    review = tmp_path / "forms.csv"
    with review.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS); writer.writeheader()
        writer.writerows(forms(("ok",))[:6])
    output = tmp_path / "report.json"
    args = ["--cases", str(roster), "--reviews", str(review), "--output", str(output)]
    assert main(args) == 2
    result = json.loads(output.read_text())
    assert len(result["inputs"]["reviews_sha256"]) == 64
    assert "Checked against input/source" not in output.read_text()
    original = output.read_bytes()
    with pytest.raises(SystemExit):
        main(args)
    assert output.read_bytes() == original


def test_roster_is_not_selected_from_available_successful_forms():
    report = audit(["ok", "missing", "timeout"], forms(("ok",)))
    assert report["expected_cases"] == 3 and report["paired_completion_rate"] == 1 / 3
    with pytest.raises(ValueError):
        audit(["ok", "ok"], forms(("ok",)))


def test_empty_wrong_header_csv_does_not_bypass_format_validation(tmp_path):
    roster = tmp_path / "cases.json"; roster.write_text('{"cases":[{"case_id":"ok"}]}')
    review = tmp_path / "forms.csv"; review.write_text("unexpected,headers\n")
    target = tmp_path / "out.json"
    with pytest.raises(SystemExit):
        main(["--cases", str(roster), "--reviews", str(review), "--output", str(target)])
    assert not target.exists()
