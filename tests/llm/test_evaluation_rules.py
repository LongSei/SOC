"""Regression cho PASS/applicability và mẫu số user study; không chấm hộ người."""
from copy import deepcopy
from collections import Counter
import pytest
from llm.evaluation_rules import CRITERIA, METRICS, counterbalance, ratio, rubric_verdict, summarize_users


@pytest.fixture
def rubric():
    return dict.fromkeys(CRITERIA, 2), dict.fromkeys(CRITERIA, True)


@pytest.mark.parametrize("criterion", CRITERIA)
def test_one_failed_required_criterion_cannot_be_compensated(rubric, criterion):
    scores, applicable = rubric
    scores[criterion] = 0 if criterion == "readability" else 1
    assert rubric_verdict(scores, applicable=applicable) == "FAIL"


def test_readability_one_passes_but_critical_error_and_failure_override(rubric):
    scores, applicable = rubric
    scores["readability"] = 1
    assert rubric_verdict(scores, applicable=applicable) == "PASS"
    assert rubric_verdict(scores, applicable=applicable, critical_error=True) == "FAIL"
    assert rubric_verdict(scores, applicable=applicable, delivered=False) == "FAIL"


def test_na_requires_explicit_applicability_and_missing_is_unresolved(rubric):
    scores, applicable = rubric
    scores["citation_support"] = "N/A"
    with pytest.raises(ValueError):
        rubric_verdict(scores, applicable=applicable)
    applicable["citation_support"] = False
    assert rubric_verdict(scores, applicable=applicable) == "PASS"
    scores["evidence"] = "unresolved"
    assert rubric_verdict(scores, applicable=applicable) == "UNRESOLVED"
    applicable["evidence"] = False
    with pytest.raises(ValueError):
        rubric_verdict(scores, applicable=applicable)


@pytest.mark.parametrize("value", [True, 2.0, "2", -1, 3])
def test_invalid_score_cannot_be_mistaken_for_valid_rating(rubric, value):
    scores, applicable = rubric
    scores["evidence"] = value
    with pytest.raises(ValueError):
        rubric_verdict(scores, applicable=applicable)


def test_empty_denominator_is_unknown_and_metrics_do_not_relabel_rubric():
    assert ratio(0, 0)["value"] is None
    assert "queries" in METRICS["L05"] and "passing_briefs" in METRICS["L06"]
    assert "support" in METRICS["U03"]
    with pytest.raises(ValueError):
        ratio(2, 1)


@pytest.mark.parametrize("participants", [6, 8])
def test_design_balances_case_condition_and_never_repeats_case_per_person(participants):
    roster = counterbalance([f"P{i}" for i in range(participants)])
    assert len(roster) == 4 * participants
    assert len({(r["participant_id"], r["case_id"]) for r in roster}) == len(roster)
    counts = Counter((r["case_id"], r["condition"]) for r in roster)
    assert set(counts.values()) == {participants // 2}
    assert Counter(r["condition"] for r in roster if r["period"] == 1) == {"A": participants, "B": participants}


def test_user_missing_timeout_and_wrong_answers_keep_all_allocations():
    roster = counterbalance(["P1", "P2"])
    responses = [dict(roster[0], elapsed_seconds=20, timeout=False, correct_answers=2, correct_support=1),
                 dict(roster[1], elapsed_seconds=600, timeout=True, correct_answers=1, correct_support=0)]
    result = summarize_users(roster, responses)
    a, b = result["conditions"]["A"], result["conditions"]["B"]
    assert a["assigned_tasks"] == b["assigned_tasks"] == 4
    assert a["U02"] == ratio(3, 12) and a["U03"] == ratio(1, 12)
    assert a["completion"] == ratio(1, 4)
    assert a["missing_tasks"] == 2 and a["timeouts"] == 1
    assert b["missing_tasks"] == 4 and b["U01_median_seconds"] is None
    assert b["U02"] == ratio(0, 12)
    assert result["release_acceptance"] is False


@pytest.mark.parametrize("mutation", ["duplicate", "unknown", "time", "nan", "support", "bool"])
def test_malformed_or_wrong_case_response_rejected(mutation):
    roster = counterbalance(["P1"])
    response = dict(roster[0], elapsed_seconds=20, timeout=False, correct_answers=1, correct_support=1)
    rows = [response]
    if mutation == "duplicate": rows.append(deepcopy(response))
    elif mutation == "unknown": response["case_id"] = "missing"
    elif mutation == "time": response["elapsed_seconds"] = -1
    elif mutation == "nan": response["elapsed_seconds"] = float("nan")
    elif mutation == "support": response["correct_support"] = 2
    elif mutation == "bool": response["correct_answers"] = True
    with pytest.raises(ValueError):
        summarize_users(roster, rows)
