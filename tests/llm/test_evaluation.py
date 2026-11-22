import json

import pytest

from llm.evaluate import evaluate, retrieval_metrics
from llm.gemini import GenerationError
from llm.input_validation import load_job
from llm.retrieval import Retriever


def write_suite(tmp_path, corpus_bundle, briefs=None):
    path, body = corpus_bundle
    source = next(c["source_id"] for c in body["chunks"] if c["guidance"])
    suite = dict(corpus_version=Retriever(path).corpus_version, k=3,
                 targets=dict(hit_at_k=1, out_of_scope_abstention=1),
                 retrieval=[dict(case_id="network", query="network traffic", relevant_source_ids=[source]),
                            dict(case_id="no-source", query="zzznomatch123", relevant_source_ids=[], out_of_scope=True)],
                 briefs=briefs or [])
    suite_path = tmp_path / "suite.json"
    suite_path.write_text(json.dumps(suite))
    return suite_path


def brief_case(case_id="brief", **extra):
    return dict(case_id=case_id, job=load_job("tests/llm/fixtures/brief_job.dev.json").model_dump(),
                expected_status="success", **extra)


def test_offline_retrieval_report_and_old_run_preserved(corpus_bundle, tmp_path):
    suite = write_suite(tmp_path, corpus_bundle)
    out = tmp_path / "evaluation"
    result = evaluate(suite, corpus_bundle[0], out)
    assert result["status"] == "pass" and result["scheduled"] == result["completed"] == 2
    assert result["provider_attempts"] == 0
    assert result["metrics"]["hit_at_k"] == 1
    assert (out / "report.md").exists() and (out / "protocol.json").exists()
    with pytest.raises(FileExistsError):
        evaluate(suite, corpus_bundle[0], out)


def test_offline_missing_brief_is_not_silently_excluded(corpus_bundle, tmp_path):
    suite = write_suite(tmp_path, corpus_bundle, [brief_case()])
    result = evaluate(suite, corpus_bundle[0], tmp_path / "offline")
    assert result["status"] == "fail"
    assert result["scheduled"] == 3 and result["not_run"] == result["brief_denominator"] == 1
    assert result["provider_attempts"] == 0 and result["human_reviewed_cases"] == 0


class ChoosingGenerator:
    model_version = "test-generator-not-provider"
    def generate(self, payload):
        data = json.loads(payload)
        step = data["allowed_checklist_items"][0]
        return json.dumps(dict(summary="Cần xác minh thêm.", checklist=[step], uncertainty="Chưa có kết luận.",
                               source_references=[step.rsplit("[", 1)[1][:-1]]))


def test_live_budget_keeps_failed_case_in_denominator(corpus_bundle, tmp_path):
    suite = write_suite(tmp_path, corpus_bundle, [brief_case("one"), brief_case("two")])
    result = evaluate(suite, corpus_bundle[0], tmp_path / "budget", generator=ChoosingGenerator(), max_requests=1, mode="live")
    assert result["status"] == "fail" and result["brief_denominator"] == 2
    assert result["provider_attempts"] == 1
    cases = json.loads((tmp_path / "budget/cases.json").read_text(encoding="utf-8"))
    assert cases[-1]["result"]["error_code"] == "ERR_EVALUATION_BUDGET"


def test_failed_provider_not_reported_as_success_or_removed(corpus_bundle, tmp_path):
    class Broken:
        model_version = "fake-fault-generator"
        def generate(self, payload):
            raise GenerationError("ERR_LLM_TIMEOUT")
    suite = write_suite(tmp_path, corpus_bundle, [brief_case()])
    result = evaluate(suite, corpus_bundle[0], tmp_path / "timeout", generator=Broken(), max_requests=1, mode="live")
    assert result["status"] == "fail" and result["completed"] == result["scheduled"] == 3
    assert result["provider_attempts"] == 1 and result["case_failed"] == 1


def test_suite_stale_gold_rejected_before_provider(corpus_bundle, tmp_path):
    suite = write_suite(tmp_path, corpus_bundle)
    data = json.loads(suite.read_text())
    data["corpus_version"] = "wrong-version"
    suite.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="exact corpus_version"):
        evaluate(suite, corpus_bundle[0], tmp_path / "wrong")
    assert not (tmp_path / "wrong").exists()


def test_multi_relevant_recall_and_mrr_use_full_gold():
    metrics = retrieval_metrics(["one", "two"], ["unrelated", "two"])
    assert metrics["hit_at_k"] == 1 and metrics["recall_at_k"] == .5 and metrics["mrr_at_k"] == .5


def test_brief_success_and_recorded_identity_tamper(corpus_bundle, tmp_path):
    suite = write_suite(tmp_path, corpus_bundle, [brief_case()])
    out = tmp_path / "success"
    result = evaluate(suite, corpus_bundle[0], out, generator=ChoosingGenerator(), max_requests=1, mode="live")
    assert result["status"] == "pass" and result["provider_attempts"] == 1
    records = json.loads((out / "cases.json").read_text(encoding="utf-8"))
    data = json.loads(suite.read_text())
    recorded = records[-1]["result"]
    recorded["alert_id"] = "different-alert"
    data["briefs"][0]["recorded_result"] = recorded
    suite.write_text(json.dumps(data))
    replay = evaluate(suite, corpus_bundle[0], tmp_path / "recorded")
    assert replay["status"] == "fail" and replay["provider_attempts"] == 0
    record = json.loads((tmp_path / "recorded/cases.json").read_text(encoding="utf-8"))[-1]
    assert record["checks"]["identity"] is False


def test_interruption_flushes_remaining_case_denominators(corpus_bundle, tmp_path):
    class Interrupted:
        model_version = "test-interruption"
        def generate(self, payload):
            raise KeyboardInterrupt
    suite = write_suite(tmp_path, corpus_bundle, [brief_case("one"), brief_case("two")])
    out = tmp_path / "interrupt"
    result = evaluate(suite, corpus_bundle[0], out, generator=Interrupted(), max_requests=2, mode="live")
    assert result["status"] == "fail" and result["interrupted"]
    assert result["scheduled"] == 4 and result["not_run"] == 2 and result["provider_attempts"] == 1
    assert (out / "report.md").exists()
