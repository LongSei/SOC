"""Fault/recovery/provenance regressions; không provider hoặc human grading."""
import csv
import json
from copy import deepcopy
from http.client import IncompleteRead, BadStatusLine, HTTPException, RemoteDisconnected
from pathlib import Path

import pytest

from llm.config import Settings
from llm.evaluate import evaluate
from llm.gemini import GeminiGenerator
from llm.input_validation import load_job
from llm.judge import judge_run
from llm.pilot import run_pilot, CRITERIA
from llm.retrieval import Retriever, DEFAULT_CORPUS
from llm.telemetry import BudgetPolicy, BudgetTracker
from llm.worker import BriefWorker
from tests.llm.test_gemini import FakeOpener
from tests.llm.test_output_hardening import Sources, Generator
from tests.llm.test_evaluation import ChoosingGenerator


def job():
    return load_job("tests/llm/fixtures/brief_job.dev.json")


def write_json(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")


def pilot_cases(tmp_path, count=3):
    value=job()
    cases=[dict(id=f"case-{i}",features=deepcopy(value.allowed_evidence["features"]),
                prediction=deepcopy(value.prediction),priority=value.priority,
                expected_source="audit-a",expected_error=None) for i in range(count)]
    path=tmp_path/"pilot.json"
    write_json(path,dict(suite_id="synthetic-recovery",cases=cases))
    return path


@pytest.mark.parametrize("fault,expected", [
    (IncompleteRead(b"synthetic secret partial"),"ERR_LLM_RESPONSE"),
    (BadStatusLine("synthetic secret status"),"ERR_LLM_RESPONSE"),
    (HTTPException("synthetic secret HTTP"),"ERR_LLM_RESPONSE"),
    (RemoteDisconnected("synthetic secret disconnect"),"ERR_LLM_NETWORK"),
])
def test_http_fault_is_typed_and_retains_attempt_and_budget(monkeypatch,fault,expected):
    opener=FakeOpener([fault])
    monkeypatch.setattr("llm.gemini.request.build_opener",lambda *a:opener)
    tracker=BudgetTracker(BudgetPolicy(max_tokens=100))
    worker=BriefWorker(Sources(),GeminiGenerator(Settings("fake-recovery")),budget_tracker=tracker)
    result=worker.process(job())
    assert (result.status,result.error_code)==("failure",expected)
    assert worker.last_telemetry.attempts==1 and worker.last_telemetry.error_code==expected
    assert tracker.usage_unknown and "synthetic secret" not in result.model_dump_json()
    assert worker.process(job()).error_code=="ERR_LLM_BUDGET_EXCEEDED"
    assert len(opener.calls)==1


def test_c_runner_receives_typed_truncated_body_failure(monkeypatch):
    from app.backend.services.brief_worker import BriefRunner
    from llm.prompt import PROMPT_VERSION
    opener=FakeOpener([IncompleteRead(b"synthetic")])
    monkeypatch.setattr("llm.gemini.request.build_opener",lambda *a:opener)
    runner=object.__new__(BriefRunner)
    runner.mode="gemini"
    runner.prompt_version=PROMPT_VERSION
    runner.retriever=Sources()
    runner.generator_version="gemini-3.1-flash-lite"
    runner.config_error=None
    runner.worker=BriefWorker(runner.retriever,GeminiGenerator(Settings("fake-recovery")))
    value=job()
    result=runner.run(value)
    assert result.error_code=="ERR_LLM_RESPONSE"
    assert all(getattr(result,k)==getattr(value,k) for k in ("job_id","run_id","event_id","alert_id"))


@pytest.mark.parametrize("cap", [-1,True,1.5])
def test_pilot_rejects_invalid_cap_before_output(tmp_path,cap):
    path=pilot_cases(tmp_path)
    with pytest.raises(ValueError,match="budget"):
        run_pilot(path,tmp_path/"run",Generator(),max_requests=cap,retriever=Sources())
    assert not (tmp_path/"run").exists()


def test_pilot_python_entry_rejects_retry_before_transport(tmp_path,monkeypatch):
    path=pilot_cases(tmp_path,1)
    opener=FakeOpener([])
    monkeypatch.setattr("llm.gemini.request.build_opener",lambda *a:opener)
    with pytest.raises(ValueError,match="retries=0"):
        run_pilot(path,tmp_path/"run",GeminiGenerator(Settings("fake-recovery",max_retries=1)),
                  max_requests=1,retriever=Sources())
    assert not opener.calls and not (tmp_path/"run").exists()


def test_pilot_http_cap_and_summary_counts_actual_attempts(tmp_path,monkeypatch):
    path=pilot_cases(tmp_path,1)
    text=Generator().generate(json.dumps(dict(allowed_checklist_items=["Nếu có quyền, lưu bằng chứng. [audit-a]"])))
    response=dict(candidates=[dict(finishReason="STOP",content=dict(parts=[dict(text=text)]))],
                  usageMetadata=dict(promptTokenCount=10,candidatesTokenCount=5,totalTokenCount=15))
    opener=FakeOpener([response])
    monkeypatch.setattr("llm.gemini.request.build_opener",lambda *a:opener)
    summary=run_pilot(path,tmp_path/"run",GeminiGenerator(Settings("fake-recovery")),
                      max_requests=1,retriever=Sources())
    assert summary["provider_attempts"]==summary["reserved_calls"]==len(opener.calls)==1
    assert summary["schema_valid_success_count"]==1 and not summary["interrupted"]


def test_pilot_interrupt_keeps_roster_forms_and_partial_summary(tmp_path):
    path=pilot_cases(tmp_path)
    out=tmp_path/"run"
    class Interrupted(Generator):
        def generate(self,payload):
            # Đây phải tồn tại trước khi consume bất kỳ provider call nào.
            assert len(json.loads((out/"cases.json").read_text(encoding="utf-8")))==3
            assert (out/"human_reviews.csv").is_file() and (out/"protocol.json").is_file()
            if self.calls==1:
                raise KeyboardInterrupt
            return super().generate(payload)
    with pytest.raises(KeyboardInterrupt):
        run_pilot(path,out,Interrupted(),max_requests=3,retriever=Sources())
    ledger=json.loads((out/"cases.json").read_text(encoding="utf-8"))
    summary=json.loads((out/"summary.json").read_text(encoding="utf-8"))
    assert [r["state"] for r in ledger]==["completed","error","not_run"]
    assert ledger[1]["actual_error"]=="ERR_PILOT_INTERRUPTED"
    assert summary["interrupted"] and summary["status"]=="interrupted"
    assert summary["case_count"]==summary["recorded_count"]==3
    assert summary["completed_count"]==summary["not_run_count"]==summary["runner_error_count"]==1
    assert summary["provider_attempts"]==2 and summary["human_reviewed_cases"]==0
    with (out/"human_reviews.csv").open(encoding="utf-8-sig",newline="") as stream:
        rows=list(csv.DictReader(stream))
    assert len(rows)==36 and all(not r["reviewer_name"] and not r["score_0_1_2_or_unresolved"] for r in rows)
    assert not list(out.glob("*.tmp")) and not list(out.glob(".*.tmp"))


def test_pilot_runtime_retrieval_fault_keeps_full_denominator(tmp_path):
    path=pilot_cases(tmp_path)
    class Flaky(Sources):
        fail_next=False
        def for_job(self,value):
            if self.fail_next:
                self.fail_next=False
                raise ValueError("synthetic private retrieval")
            return super().for_job(value)
    retriever=Flaky()
    class Flip(Generator):
        def generate(self,payload):
            result=super().generate(payload)
            if self.calls==1:
                retriever.fail_next=True
            return result
    out=tmp_path/"run"
    summary=run_pilot(path,out,Flip(),max_requests=3,retriever=retriever)
    ledger=json.loads((out/"cases.json").read_text(encoding="utf-8"))
    assert [r["state"] for r in ledger]==["completed","error","completed"]
    assert summary["recorded_count"]==3 and summary["runner_error_count"]==1
    assert summary["status"]=="error" and summary["provider_attempts"]==2
    assert "synthetic private" not in (out/"cases.json").read_text(encoding="utf-8")


@pytest.fixture
def saved_run(tmp_path):
    retriever=Retriever(DEFAULT_CORPUS)
    value=job().model_dump()
    suite=dict(corpus_version=retriever.corpus_version,k=1,
               briefs=[dict(case_id=key,job=deepcopy(value),expected_status="success") for key in ("one","two")])
    path=tmp_path/"suite.json"
    write_json(path,suite)
    run=tmp_path/"run"
    assert evaluate(path,DEFAULT_CORPUS,run,generator=ChoosingGenerator(),max_requests=2,mode="live")["status"]=="pass"
    return run


class Judge:
    model_version="fake-saved-context-judge"
    def __init__(self): self.seen=[]
    def generate(self,payload):
        data=json.loads(payload)
        self.seen.append([p["source_id"] for p in data["sources"]])
        source=data["sources"][0]
        return json.dumps(dict(critical_error=False,criteria=[
            dict(criterion=c,score=1,reason="Synthetic only",brief_quote=data["brief"]["summary"][:20],
                 source_id=source["source_id"],source_quote=source["text"][:20]) for c in CRITERIA]))


@pytest.mark.parametrize("mutation", [
    "duplicate","missing","unknown","protocol_duplicate","wrong_group","wrong_state",
    "changed_input","missing_input","missing_result","wrong_result_id","wrong_result_version","wrong_result_prompt",
    "missing_context","empty_context","duplicate_context","unknown_context","too_many_context",
    "missing_prompt_pin","missing_model_version","wrong_schema","conflicting_status",
])
def test_judge_rejects_inconsistent_ledger_before_scoring(saved_run,tmp_path,mutation):
    cases_path=saved_run/"cases.json"
    protocol_path=saved_run/"protocol.json"
    cases=json.loads(cases_path.read_text(encoding="utf-8"))
    protocol=json.loads(protocol_path.read_text(encoding="utf-8"))
    if mutation=="duplicate": cases.append(deepcopy(cases[0]))
    elif mutation=="missing": cases.pop()
    elif mutation=="unknown": cases[0]["case_id"]="forged-case"
    elif mutation=="protocol_duplicate": protocol["suite"]["briefs"].append(deepcopy(protocol["suite"]["briefs"][0]))
    elif mutation=="wrong_group": cases[0]["group"]="retrieval"
    elif mutation=="wrong_state": cases[0]["state"]="not_run"
    elif mutation=="changed_input": cases[0]["input"]["allowed_evidence"]["features"]["proto"]="udp"
    elif mutation=="missing_input": cases[0].pop("input")
    elif mutation=="missing_result": cases[0].pop("result")
    elif mutation=="wrong_result_id": cases[0]["result"]["job_id"]="forged-job"
    elif mutation=="wrong_result_version": cases[0]["result"]["index_version"]="forged-index"
    elif mutation=="wrong_result_prompt": cases[0]["result"]["prompt_version"]="forged-prompt"
    elif mutation=="missing_prompt_pin": protocol.pop("prompt_version")
    elif mutation=="missing_model_version": cases[0]["result"].pop("model_version")
    elif mutation=="wrong_schema": cases[0]["result"]["schema_version"]="999"
    elif mutation=="conflicting_status": cases[0]["result"]["error_code"]="ERR_INVALID_SUCCESS"
    elif mutation=="missing_context": cases[0].pop("retrieved_source_ids")
    elif mutation=="empty_context": cases[0]["retrieved_source_ids"]=[]
    elif mutation=="duplicate_context": cases[0]["retrieved_source_ids"]*=2
    elif mutation=="unknown_context": cases[0]["retrieved_source_ids"]=["forged-source"]
    else:
        cases[0]["retrieved_source_ids"]=[p.source_id for p in Retriever(DEFAULT_CORPUS).passages][:2]
    write_json(cases_path,cases)
    write_json(protocol_path,protocol)
    judge=Judge()
    out=tmp_path/"rejected"
    with pytest.raises(ValueError):
        judge_run(saved_run,DEFAULT_CORPUS,out,generator=judge,max_requests=2)
    assert not judge.seen and not out.exists()


def test_judge_uses_saved_context_even_if_query_code_changes(saved_run,tmp_path,monkeypatch):
    ledger=json.loads((saved_run/"cases.json").read_text(encoding="utf-8"))
    expected=[r["retrieved_source_ids"] for r in ledger]
    def forbidden_query(*a,**k):
        pytest.fail("Judge không được chạy lại query")
    monkeypatch.setattr("llm.judge.Retriever.for_job",forbidden_query)
    judge=Judge()
    out=tmp_path/"judge"
    summary=judge_run(saved_run,DEFAULT_CORPUS,out,generator=judge,max_requests=2)
    assert summary["status"]=="complete" and summary["scheduled"]==summary["scored"]==2
    assert judge.seen==expected
    provenance=json.loads((out/"protocol.json").read_text(encoding="utf-8"))
    assert provenance["context_origin"]=="saved_retrieved_source_ids_resolved_from_pinned_corpus"
    assert list(provenance["saved_context_ids"].values())==expected
    assert summary["human_reviewed_cases"]==0


def test_judge_keeps_pending_cases_in_full_ledger(saved_run,tmp_path):
    path=saved_run/"cases.json"
    rows=json.loads(path.read_text(encoding="utf-8"))
    rows[1]=dict(case_id="two",group="briefs",state="not_run",passed=False)
    write_json(path,rows)
    judge=Judge()
    summary=judge_run(saved_run,DEFAULT_CORPUS,tmp_path/"judge",generator=judge,max_requests=2)
    assert summary["scheduled"]==2 and summary["scored"]==summary["not_scored"]==1
    assert len(judge.seen)==1
