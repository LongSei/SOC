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
    (run / "protocol.json").write_text(json.dumps(dict(corpus_version=r.corpus_version,index_version=r.index_version,suite={})))
    job = load_job("tests/llm/fixtures/brief_job.dev.json").model_dump()
    records = [dict(case_id="one",group="briefs",input=job,result=dict(status="success",summary="Quan sát",checklist=[],uncertainty="Thiếu ngữ cảnh",source_references=[])),
               dict(case_id="failed",group="briefs",input=job,result=dict(status="failure"))]
    (run / "cases.json").write_bytes(json.dumps(records,ensure_ascii=False).encode())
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
    assert result["provider_attempts"]==0 and result["errors"]==1 and result["scored"]==0


def test_interrupt_preserves_judge_denominators(corpus_bundle,tmp_path):
    class Interrupt:
        model_version="test-interrupt"
        def generate(self,payload):raise KeyboardInterrupt
    run=make_run(tmp_path,corpus_bundle)
    with pytest.raises(KeyboardInterrupt):
        judge_run(run,corpus_bundle[0],tmp_path/"interrupted",generator=Interrupt(),max_requests=1)
    summary=json.loads((tmp_path/"interrupted/summary.json").read_text())
    assert summary["scheduled"]==summary["not_scored"]==2
