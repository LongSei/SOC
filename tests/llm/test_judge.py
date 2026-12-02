import json

import pytest

from llm.judge import validate_judgment, judge_run
from llm.pilot import CRITERIA
from llm.retrieval import Retriever
from llm.input_validation import load_job


def judgment(source_id, quote):
    return dict(critical_error=False, criteria=[dict(criterion=c, score=1, reason="Test fixture reasoning only",
                brief_quote="Quan sát", source_id=source_id, source_quote=quote) for c in CRITERIA])


def test_judge_rejects_invented_quotes_and_duplicate_criteria(corpus_bundle):
    r = Retriever(corpus_bundle[0])
    passages = r.search("network traffic")
    data = judgment(passages[0].source_id, passages[0].text[:20])
    assert validate_judgment(json.dumps(data), dict(summary="Quan sát", checklist=[]), passages)
    data["criteria"][0]["source_quote"] = "invented quote"
    with pytest.raises(ValueError, match="invented"):
        validate_judgment(json.dumps(data), dict(summary="Quan sát", checklist=[]), passages)
    data = judgment(passages[0].source_id, passages[0].text[:20])
    data["criteria"][1]["criterion"] = data["criteria"][0]["criterion"]
    with pytest.raises(ValueError, match="duplicate"):
        validate_judgment(json.dumps(data), dict(summary="Quan sát", checklist=[]), passages)


def make_run(tmp_path, corpus_bundle):
    r = Retriever(corpus_bundle[0])
    run = tmp_path / "run"
    run.mkdir()
    from llm.prompt import PROMPT_VERSION
    from llm.worker import BriefWorker
    from tests.llm.test_evaluation import ChoosingGenerator
    job = load_job("tests/llm/fixtures/brief_job.dev.json")
    class Candidate(ChoosingGenerator):
        def generate(self, payload):
            brief = json.loads(super().generate(payload))
            brief["summary"] = "Quan sát"
            return json.dumps(brief)
    result = BriefWorker(r, Candidate()).process(job).model_dump()
    failure = dict(result, status="failure", error_code="ERR_LLM_TIMEOUT", checklist=[], source_references=[])
    records = [dict(case_id="one",group="briefs",state="completed",input=job.model_dump(),result=result,
                    retrieved_source_ids=[p.source_id for p in r.for_job(job)]),
               dict(case_id="failed",group="briefs",state="completed",input=job.model_dump(),result=failure,
                    retrieved_source_ids=[p.source_id for p in r.for_job(job)])]
    protocol = dict(corpus_version=r.corpus_version,index_version=r.index_version,prompt_version=PROMPT_VERSION,
                    suite=dict(k=3,briefs=[dict(case_id=x["case_id"],job=job.model_dump(),
                                              expected_status=x["result"]["status"]) for x in records]))
    (run / "protocol.json").write_text(json.dumps(protocol),encoding="utf-8")
    (run / "cases.json").write_text(json.dumps(records,ensure_ascii=False),encoding="utf-8")
    return run


def test_judge_counts_failed_generation_and_never_fills_human_scores(corpus_bundle,tmp_path):
    class Fake:
        model_version="test-judge-not-provider"
        def generate(self,payload):
            source=json.loads(payload)["sources"][0]
            return json.dumps(judgment(source["source_id"],source["text"][:20]))
    run=make_run(tmp_path,corpus_bundle)
    result=judge_run(run,corpus_bundle[0],tmp_path/"judge",generator=Fake(),max_requests=1)
    assert result["scheduled"]==2 and result["scored"]==1 and result["not_scored"]==1
    assert result["provider_attempts"]==1 and result["human_reviewed_cases"]==0
    assert result["criteria"]["evidence"]["scheduled"]==2
    result=judge_run(run,corpus_bundle[0],tmp_path/"no-budget",generator=Fake(),max_requests=0)
    assert result["provider_attempts"]==0 and result["errors"]==0 and result["scored"]==0
    assert result["not_scored"]==2


def test_interrupt_preserves_judge_denominators(corpus_bundle,tmp_path):
    class Interrupt:
        model_version="test-interrupt"
        def generate(self,payload):raise KeyboardInterrupt
    run=make_run(tmp_path,corpus_bundle)
    with pytest.raises(KeyboardInterrupt):
        judge_run(run,corpus_bundle[0],tmp_path/"interrupted",generator=Interrupt(),max_requests=1)
    summary=json.loads((tmp_path/"interrupted/summary.json").read_text())
    assert summary["scheduled"]==summary["not_scored"]==2


def test_pdf_line_wrap_restored_without_changing_words():
    from types import SimpleNamespace
    p = SimpleNamespace(source_id="source", text="Keep  evidence\nfor 12 days; do not delete.")
    data = judgment("source", "Keep evidence for 12 days; do not delete.")
    valid = validate_judgment(json.dumps(data), dict(summary="Quan sát"), [p])
    assert valid.criteria[0].source_quote == p.text
    for bad in ["Keep evidence for 13 days; do not delete.",
                "Keep evidence for 12 days; do delete.",
                "Keep evidence ... do not delete.", "   ",
                "Keep evidence for 12 days, do not delete."]:
        data["criteria"][0]["source_quote"] = bad
        with pytest.raises(ValueError, match="source support"):
            validate_judgment(json.dumps(data), dict(summary="Quan sát"), [p])
    data = judgment("wrong-source", "Keep evidence")
    with pytest.raises(ValueError, match="source support"):
        validate_judgment(json.dumps(data), dict(summary="Quan sát"), [p])


def test_recorded_judge_keeps_missing_cases_and_makes_zero_provider_calls(corpus_bundle,tmp_path):
    run = make_run(tmp_path,corpus_bundle)
    record = json.loads((run / "cases.json").read_text(encoding="utf-8"))[0]
    passages = Retriever(corpus_bundle[0]).for_job(load_job("tests/llm/fixtures/brief_job.dev.json"))
    raw = json.dumps(judgment(passages[0].source_id, passages[0].text[:20]))
    result = judge_run(run,corpus_bundle[0],tmp_path/"replay",recorded_responses={record["case_id"]:raw})
    assert result["mode"] == "recorded" and result["provider_attempts"] == 0
    assert result["scored"] == 1 and result["not_scored"] == 1
    assert result["status"] == "complete" and result["eligible_briefs"] == 1
    result = judge_run(run,corpus_bundle[0],tmp_path/"missing",recorded_responses={})
    assert result["scheduled"] == result["not_scored"] == 2
    assert result["status"] == "incomplete" and result["unscored_eligible"] == 1
    with pytest.raises(ValueError, match="must not"):
        judge_run(run,corpus_bundle[0],tmp_path/"invalid",recorded_responses={},max_requests=1)
