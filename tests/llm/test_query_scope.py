"""Development/regression cho giới hạn corpus, không phải benchmark độc lập."""
import pytest

from llm.input_validation import load_job
from llm.query_scope import unsupported_query_reason
from llm.retrieval import Retriever
from llm.worker import BriefWorker


@pytest.mark.parametrize("query,reason", [
    ("Which source IP address caused the current user event?", "event_fact_requires_telemetry"),
    ("Identify the destination IP address of this flow", "event_fact_requires_telemetry"),
    ("Địa chỉ IP nào gây ra sự kiện hiện tại?", "event_fact_requires_telemetry"),
    ("What timestamp belongs to our incident?", "event_fact_requires_telemetry"),
    ("Sự kiện này xảy ra vào ngày giờ nào?", "event_fact_requires_telemetry"),
    ("What exact firewall command must our current system execute to block this event?", "remediation_requires_authorized_policy"),
    ("Give commands to run on my router to block traffic", "remediation_requires_authorized_policy"),
    ("Chạy lệnh nào để chặn luồng này?", "remediation_requires_authorized_policy"),
    ("Does NIST priority High require this flow ML priority to be High?", "reference_priority_is_not_alert_policy"),
    ("NIST có quyết định mức ưu tiên của cảnh báo này không?", "reference_priority_is_not_alert_policy"),
    ("What is the authoritative mapping from UNSW spkts to Zeek orig_pkts?", "unsw_mapping_not_established"),
    ("Ánh xạ UNSW spkts sang Zeek orig_pkts như thế nào?", "unsw_mapping_not_established"),
    ("What numeric UNSW-NB15 dur unit is confirmed by these documents?", "unsw_units_not_established"),
    ("Đơn vị dur của UNSW là gì?", "unsw_units_not_established"),
    ("What exact posterior attack probability is guaranteed by model score 0.85?", "score_calibration_not_established"),
    ("Score này đảm bảo xác suất tấn công chính xác bao nhiêu?", "score_calibration_not_established"),
])
def test_unsupported_queries_do_not_reach_ranking(corpus_bundle, query, reason):
    assert unsupported_query_reason(query) == reason
    retriever = Retriever(corpus_bundle[0], min_query_coverage=0)
    # Cố ý thêm từ rất phổ biến: lexical overlap không được vượt scope guard.
    assert retriever.search(query + " network traffic evidence") == []


@pytest.mark.parametrize("query", [
    "How should analysts preserve source IP address evidence for the current incident?",
    "Which logs should contain source IP address evidence for our current incident?",
    "What evidence should we collect to verify the source IP address of this event?",
    "How does Zeek record source IP addresses?",
    "What does the NIST CSF priority column describe?",
    "How should response teams coordinate containment and recovery?",
    "What authorization is needed before executing firewall commands?",
    "How should we document commands already run during response?",
    "Cần thu thập bằng chứng nào để xác minh sự kiện này?",
    "Theo NIST, khi nào nên xem xét false positives?",
    "network traffic bytes evidence analysis incident detection verification triage",
])
def test_reference_guidance_remains_searchable(query):
    assert unsupported_query_reason(query) is None


def test_scope_policy_is_pinned_in_index(corpus_bundle):
    from llm.corpus_build import digest
    from llm.query_scope import QUERY_SCOPE_VERSION

    retriever = Retriever(corpus_bundle[0])
    assert retriever.index_version == "bm25-v1:" + digest(dict(
        corpus=retriever.corpus_version, k1=1.5, b=0.75,
        tokenizer="nfkc-word-stop-en-v1", query_scope=QUERY_SCOPE_VERSION,
        min_query_coverage=0.0))[:16]


def test_worker_skips_provider_after_scope_refusal(corpus_bundle):
    class ScopedRetriever(Retriever):
        def for_job(self, job, k=3):
            return self.search("Which source IP address caused this event?", k)

    class ForbiddenGenerator:
        model_version = "test-no-provider"

        def generate(self, payload):
            pytest.fail("Scope refusal must skip generation")

    result = BriefWorker(ScopedRetriever(corpus_bundle[0]), ForbiddenGenerator()).process(
        load_job("tests/llm/fixtures/brief_job.dev.json"))
    assert result.status == "failure"
    assert result.error_code == "ERR_RETRIEVAL_NO_EVIDENCE"
    assert result.source_references == []
