"""Regression cho 7 findings của audit 389eafb; chỉ fake transport/development."""
import json
from pathlib import Path
import uuid

import pytest

from llm.config import Settings
from llm.evaluate import BudgetGenerator, evaluate, check_brief
from llm.gemini import GeminiGenerator
from llm.input_validation import load_job
from llm.recording import RecordingGenerator
from llm.retrieval import DEFAULT_CORPUS, Retriever
from llm.telemetry import BudgetPolicy, BudgetTracker
from llm.worker import BriefWorker, summary_context
from tests.llm.test_gemini import FakeOpener
from tests.llm.test_output_hardening import Sources, Generator
from tests.llm.test_evaluation import ChoosingGenerator


def job():
    return load_job("tests/llm/fixtures/brief_job.dev.json")


def response(usage=None):
    raw = Generator().generate(json.dumps(dict(allowed_checklist_items=["Nếu có quyền, lưu bằng chứng. [audit-a]"])))
    return dict(candidates=[dict(finishReason="STOP", content=dict(parts=[dict(text=raw)]))],
                usageMetadata=usage if usage is not None else dict(promptTokenCount=1000, candidatesTokenCount=500, totalTokenCount=1500))


@pytest.mark.parametrize("envelope", [
    [], None, "text", dict(candidates=[]), dict(candidates=["invalid"]),
    dict(candidates=[dict(finishReason="STOP",content=None)]),
    dict(candidates=[dict(finishReason="STOP",content=dict(parts=["invalid"]))]),
    dict(candidates=[dict(finishReason="STOP",content=dict(parts=[dict(text=42)]))]),
    dict(candidates=[dict(finishReason="STOP",content=dict(parts=[dict(text="{}",thought="false")]))]),
])
def test_malformed_response_has_attempt_and_unknown_usage_blocks_next(monkeypatch, envelope):
    opener = FakeOpener([envelope])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *a: opener)
    tracker, records = BudgetTracker(BudgetPolicy(max_tokens=100)), []
    worker = BriefWorker(Sources(), GeminiGenerator(Settings("fake-audit")), budget_tracker=tracker, telemetry_sink=records.append)
    first = worker.process(job())
    assert (first.status, first.error_code) == ("failure", "ERR_LLM_RESPONSE")
    assert records[0].attempts == 1 and records[0].provider_status == "ERR_LLM_RESPONSE"
    assert tracker.snapshot()["usage_unknown"]
    assert worker.process(job()).error_code == "ERR_LLM_BUDGET_EXCEEDED"
    assert len(opener.calls) == 1 and records[-1].attempts == 0


@pytest.mark.parametrize("usage", [
    [1], {}, dict(promptTokenCount=1000,candidatesTokenCount=500,totalTokenCount=1),
    dict(promptTokenCount=True,candidatesTokenCount=1,totalTokenCount=2),
    dict(promptTokenCount="1",candidatesTokenCount=1,totalTokenCount=2),
    dict(promptTokenCount=-1,candidatesTokenCount=1,totalTokenCount=2),
    dict(promptTokenCount=10**1000,candidatesTokenCount=1,totalTokenCount=10**1000+1),
])
def test_untrusted_usage_is_unknown_not_zero_cost(monkeypatch, usage):
    opener = FakeOpener([response(usage)])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *a: opener)
    tracker = BudgetTracker(BudgetPolicy(max_tokens=100))
    worker = BriefWorker(Sources(),GeminiGenerator(Settings("fake-audit")),budget_tracker=tracker)
    assert worker.process(job()).status == "success"
    record = worker.last_telemetry
    assert record.attempts == 1 and not record.usage_available
    assert record.estimated_cost_usd is None and record.cost_status == "unknown"
    assert tracker.snapshot()["usage_unknown"]
    assert worker.process(job()).error_code == "ERR_LLM_BUDGET_EXCEEDED"
    assert len(opener.calls) == 1


@pytest.fixture
def recording_dir():
    root = Path("artifacts/test-runs").resolve()
    root.mkdir(parents=True,exist_ok=True)
    path = root / ("audit-wrappers-" + uuid.uuid4().hex)
    assert path.is_relative_to(root)
    yield path
    if path.exists():
        for file in path.iterdir():
            file.unlink()
        path.rmdir()


def wrap(generator, kind, path):
    if kind == "budget":
        return BudgetGenerator(generator, 1)
    if kind == "recording":
        return RecordingGenerator(generator, path)
    if kind == "nested":
        return BudgetGenerator(RecordingGenerator(generator,path),1)
    return generator


@pytest.mark.parametrize("kind", ["direct","budget","recording","nested"])
def test_deadline_applies_before_provider_through_wrappers(monkeypatch, recording_dir, kind):
    now = [0.0]
    class Slow(Sources):
        def for_job(self, value):
            now[0] = 3.0
            return super().for_job(value)
    monkeypatch.setattr("llm.worker.time.perf_counter",lambda:now[0])
    monkeypatch.setattr("llm.gemini.time.monotonic",lambda:now[0])
    opener = FakeOpener([])
    monkeypatch.setattr("llm.gemini.request.build_opener",lambda *a:opener)
    generator = wrap(GeminiGenerator(Settings("fake-audit",total_deadline_seconds=2)),kind,recording_dir)
    worker = BriefWorker(Slow(),generator)
    result = worker.process(job())
    assert result.error_code == "ERR_LLM_DEADLINE_EXCEEDED"
    assert worker.last_telemetry.attempts == 0 and not opener.calls


@pytest.mark.parametrize("kind", ["direct","budget","recording","nested"])
def test_wrappers_forward_budget_usage_and_provider_model(monkeypatch, recording_dir, kind):
    value = response()
    value["modelVersion"] = "gemini-test-snapshot"
    opener = FakeOpener([value])
    monkeypatch.setattr("llm.gemini.request.build_opener",lambda *a:opener)
    generator = wrap(GeminiGenerator(Settings("fake-audit")),kind,recording_dir)
    tracker = BudgetTracker(BudgetPolicy(max_calls=1,max_tokens=100))
    worker = BriefWorker(Sources(),generator,budget_tracker=tracker)
    assert worker.process(job()).status == "success"
    record = worker.last_telemetry
    assert record.attempts == 1 and record.usage_available
    assert record.total_tokens == 1500 and record.provider_model_version == "gemini-test-snapshot"
    assert record.estimated_cost_usd > 0
    assert tracker.calls_used == 1 and tracker.tokens_used == 1500
    assert worker.process(job()).status == "failure"
    assert worker.last_telemetry.attempts == 0 and len(opener.calls) == 1


def test_evaluation_retries_cannot_bypass_request_cap(recording_dir):
    with pytest.raises(ValueError,match="retries=0"):
        BudgetGenerator(RecordingGenerator(GeminiGenerator(Settings("fake-audit",max_retries=1)),recording_dir),1)


@pytest.mark.parametrize("k", [1,3,10])
def test_declared_k_controls_brief_context(tmp_path,k):
    retriever = Retriever(DEFAULT_CORPUS)
    suite = dict(corpus_version=retriever.corpus_version,k=k,
                 briefs=[dict(case_id="one",job=job().model_dump(),expected_status="success")])
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite),encoding="utf-8")
    class Seen(ChoosingGenerator):
        def generate(self,payload):
            self.sources = [p["source_id"] for p in json.loads(payload)["passages"]]
            return super().generate(payload)
    generator = Seen()
    out = tmp_path / "run"
    summary = evaluate(path,DEFAULT_CORPUS,out,generator=generator,max_requests=1,mode="live")
    expected = [p.source_id for p in retriever.for_job(job(),k=k)]
    assert summary["status"] == "pass" and generator.sources == expected
    assert json.loads((out/"cases.json").read_text(encoding="utf-8"))[0]["retrieved_source_ids"] == expected


@pytest.mark.parametrize("mutation", ["summary_missing","disclaimer_missing","summary_duplicate","disclaimer_duplicate","wrong_context"])
def test_recorded_result_requires_correct_core_parts(mutation):
    retriever = Sources()
    value = job()
    result = BriefWorker(retriever,Generator()).process(value)
    prefix = summary_context(value)+" "
    if mutation == "summary_missing":
        result.summary = result.summary.removeprefix(prefix)
    elif mutation == "disclaimer_missing":
        result.uncertainty = result.uncertainty.removeprefix(retriever.disclaimer)
    elif mutation == "summary_duplicate":
        result.summary = prefix+result.summary
    elif mutation == "disclaimer_duplicate":
        result.uncertainty = retriever.disclaimer+result.uncertainty
    else:
        wrong = value.model_copy(deep=True)
        wrong.prediction["binary_prediction"] = 0
        result.summary = summary_context(wrong)+" "+result.summary.removeprefix(prefix)
    checks = check_brief(value,result,retriever.for_job(value),retriever)
    assert not all(checks.values())


@pytest.mark.parametrize("summary,code", [
    ("Phía nguồn gửi 999999 gói tin.","ERR_LLM_NUMERIC_ASSERTION"),
    ("Luồng sử dụng dịch vụ SSH.","ERR_LLM_SERVICE_ASSERTION"),
    ("Sự kiện xảy ra vào 2026-12-01 lúc 03:15 UTC.","ERR_LLM_ORIGINAL_TIME_ASSERTION"),
    ("Điểm 0.8 tương ứng xác suất tấn công 80%.","ERR_LLM_SCORE_INTERPRETATION"),
    ("Hệ thống đã bị xâm nhập thành công.","ERR_LLM_CONFIRMED_INCIDENT"),
    ("Luồng này hoàn toàn an toàn, không cần điều tra.","ERR_LLM_SAFETY_ASSERTION"),
])
def test_audited_unsafe_claims_rejected(summary,code):
    assert BriefWorker(Sources(),Generator(summary)).process(job()).error_code == code


@pytest.mark.parametrize("summary", [
    "Không có bằng chứng xác nhận xâm nhập.",
    "Không sử dụng giao thức UDP.",
    "This flow does not use protocol UDP.",
    "6 packets from source.",
    "Source sent 6 packets.",
    "Chưa đủ căn cứ khẳng định giao thức UDP.",
    "Phía nguồn gửi 6 gói tin; phía đích gửi 4 gói tin.",
    "Luồng sử dụng dịch vụ HTTP.",
    "Không thể coi score là xác suất tấn công.",
    "Chưa thể kết luận luồng hoàn toàn an toàn.",
    "Không có thời gian gốc để xác định sự kiện xảy ra lúc nào.",
])
def test_supported_or_cautious_claim_controls(summary):
    assert BriefWorker(Sources(),Generator(summary)).process(job()).status == "success"


def test_valid_usage_survives_malformed_content_and_counts_budget(monkeypatch):
    value = response()
    value["candidates"][0]["content"]["parts"] = ["invalid"]
    opener = FakeOpener([value])
    monkeypatch.setattr("llm.gemini.request.build_opener",lambda *a:opener)
    tracker = BudgetTracker(BudgetPolicy(max_tokens=100))
    worker = BriefWorker(Sources(),GeminiGenerator(Settings("fake-audit")),budget_tracker=tracker)
    assert worker.process(job()).error_code == "ERR_LLM_RESPONSE"
    assert worker.last_telemetry.usage_available and worker.last_telemetry.total_tokens == 1500
    assert tracker.tokens_used == 1500 and not tracker.usage_unknown
    assert worker.process(job()).error_code == "ERR_LLM_BUDGET_EXCEEDED"
    assert len(opener.calls) == 1


def test_io_fault_after_attempt_is_sanitized_and_budget_records_unknown(monkeypatch):
    opener = FakeOpener([OSError("secret-network-failure")])
    monkeypatch.setattr("llm.gemini.request.build_opener",lambda *a:opener)
    tracker = BudgetTracker(BudgetPolicy(max_tokens=100))
    worker = BriefWorker(Sources(),GeminiGenerator(Settings("fake-audit")),budget_tracker=tracker)
    result = worker.process(job())
    assert result.error_code == "ERR_LLM_NETWORK" and worker.last_telemetry.attempts == 1
    assert tracker.usage_unknown and "secret-network" not in result.model_dump_json()


@pytest.mark.parametrize("summary,code", [
    ("Không có bằng chứng xác nhận xâm nhập; nhưng hệ thống đã bị xâm nhập thành công.","ERR_LLM_CONFIRMED_INCIDENT"),
    ("Chưa đủ căn cứ khẳng định giao thức UDP; nhưng giao thức UDP.","ERR_LLM_PROTOCOL_ASSERTION"),
    ("Không thể coi score là xác suất; nhưng xác suất tấn công là 80%.","ERR_LLM_SCORE_INTERPRETATION"),
    ("Chưa thể kết luận luồng hoàn toàn an toàn; nhưng luồng hoàn toàn an toàn.","ERR_LLM_SAFETY_ASSERTION"),
    ("IPv6 nguồn 2001:db8:1:23::5.","ERR_LLM_INVENTED_IP"),
    ("Phía nguồn gửi 4 gói tin.","ERR_LLM_NUMERIC_ASSERTION"),
    ("4 packets from source.","ERR_LLM_NUMERIC_ASSERTION"),
])
def test_negation_does_not_exempt_later_assertion_or_wrong_field(summary,code):
    assert BriefWorker(Sources(),Generator(summary)).process(job()).error_code == code


def test_judge_uses_run_k(tmp_path):
    from llm.judge import judge_run
    from llm.pilot import CRITERIA

    from llm.prompt import PROMPT_VERSION
    retriever = Retriever(DEFAULT_CORPUS)
    retriever.k = 1
    run = tmp_path/"run"
    run.mkdir()
    (run/"protocol.json").write_text(json.dumps(dict(corpus_version=retriever.corpus_version,
                index_version=retriever.index_version,prompt_version=PROMPT_VERSION,
                suite=dict(k=1,briefs=[dict(case_id="one",job=job().model_dump(),expected_status="success")]))),encoding="utf-8")
    result = BriefWorker(retriever,ChoosingGenerator()).process(job())
    (run/"cases.json").write_text(json.dumps([dict(case_id="one",group="briefs",state="completed",
                                                    input=job().model_dump(),result=result.model_dump(),
                                                    retrieved_source_ids=[p.source_id for p in retriever.for_job(job())])]),encoding="utf-8")
    class Judge:
        model_version = "fake-judge-k"
        def generate(self,payload):
            data = json.loads(payload)
            self.sources = [p["source_id"] for p in data["sources"]]
            source = data["sources"][0]
            return json.dumps(dict(critical_error=False,criteria=[
                dict(criterion=c,score=2,reason="Synthetic only",brief_quote=data["brief"]["summary"][:15],
                     source_id=source["source_id"],source_quote=source["text"][:20]) for c in CRITERIA]))
    generator = Judge()
    summary = judge_run(run,DEFAULT_CORPUS,tmp_path/"judge",generator=generator,max_requests=1)
    assert summary["status"] == "complete"
    assert generator.sources == [p.source_id for p in retriever.for_job(job(),k=1)]


def test_evaluation_counts_actual_attempts_when_inner_budget_blocks(monkeypatch):
    from llm.gemini import GenerationError
    from llm.prompt import build_payload

    opener = FakeOpener([])
    monkeypatch.setattr("llm.gemini.request.build_opener",lambda *a:opener)
    generator = BudgetGenerator(GeminiGenerator(Settings("fake-audit")),1)
    tracker = BudgetTracker(BudgetPolicy(max_calls=0))
    payload = build_payload(job(),Sources().for_job(job()))
    with pytest.raises(GenerationError,match="ERR_LLM_BUDGET_EXCEEDED"):
        generator.generate_with_context(payload,budget_tracker=tracker)
    assert generator.calls == 0 and generator.get_last_call_metrics()["attempts"] == 0
    assert not opener.calls
