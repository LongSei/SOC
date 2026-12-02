import copy
import pytest

from llm.event_relevance_review import event_review
from llm.compare_job_retrieval import compile_cases
from llm.corpus_build import read_json
from tests.llm.test_compare_job_retrieval import comparison_inputs


def inputs(comparison_inputs):
    replay, annotations, _, retriever = comparison_inputs
    events = compile_cases(replay, read_json(annotations), retriever)
    rows = [dict(case_id=case["case_id"], track="event", gold=gold,
                 queries=dict(runtime="network evidence", focused="network"),
                 rankings={name: list(gold) for name in ("runtime", "generic", "focused")})
            for case, _, gold in events]
    return events, rows, retriever


def test_full_roster_sources_empty_reviews_and_correlated_events(comparison_inputs, monkeypatch):
    events, rows, retriever = inputs(comparison_inputs)
    before = copy.deepcopy(rows)
    monkeypatch.setattr(retriever, "search", lambda *a, **k: pytest.fail("Must not requery"))
    packet = event_review(events, rows, retriever)
    assert rows == before
    d = packet["diagnostics"]
    assert d["case_count"] == 2 and d["no_answer"] == 1
    assert d["unique_events"] == 1 and d["correlated_extra_projections"] == 1
    assert d["runtime_hit_ties"] == 1 and d["reviewed_pairs"] == 0
    assert packet["cases"][0]["sources"][0]["text"]
    assert packet["cases"][1]["sources"] == []
    assert all(r["reviewer"] is r["relevance"] is r["rationale"] is None for r in packet["reviews"])
    assert packet["approval"] is False


@pytest.mark.parametrize("mutation", ["duplicate", "missing", "extra", "gold", "track", "duplicate-source",
                                     "unknown-source", "over-k", "systems"])
def test_corrupt_rankings_rejected(comparison_inputs, mutation):
    events, rows, retriever = inputs(comparison_inputs)
    if mutation == "duplicate": rows.append(copy.deepcopy(rows[0]))
    if mutation == "missing": rows.pop()
    if mutation == "extra": rows.append(dict(case_id="other"))
    if mutation == "gold": rows[0]["gold"] = []
    if mutation == "track": rows[0]["track"] = "intent"
    if mutation == "duplicate-source": rows[0]["rankings"]["runtime"] *= 2
    if mutation == "unknown-source": rows[0]["rankings"]["runtime"] = ["missing"]
    if mutation == "over-k": rows[0]["rankings"]["runtime"] = [str(i) for i in range(retriever.k + 1)]
    if mutation == "systems": rows[0]["rankings"].pop("generic")
    with pytest.raises(ValueError):
        event_review(events, rows, retriever)


def test_metrics_recomputed_and_negative_false_answer_visible(comparison_inputs):
    events, rows, retriever = inputs(comparison_inputs)
    source = events[0][2][0]
    rows[0]["rankings"]["runtime"] = []
    rows[0]["metrics"] = {"runtime": {"hit_at_k": 1}}
    rows[1]["rankings"]["runtime"] = [source]
    packet = event_review(events, rows, retriever)
    assert packet["diagnostics"]["runtime_hit_losses"] == 1
    assert packet["cases"][0]["metrics"]["runtime"]["hit_at_k"] == 0
    assert packet["cases"][1]["metrics"]["runtime"]["abstained"] is False
    assert any(r["case_id"] == "empty" for r in packet["reviews"])
