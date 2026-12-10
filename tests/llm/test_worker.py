import json
from pathlib import Path

import pytest

from llm.gemini import GenerationError
from llm.input_validation import load_job, UnsafeJobError
from llm.retrieval import DEFAULT_CORPUS, Retriever
from llm.worker import BriefWorker

FIXTURE = Path(__file__).parent / "fixtures" / "brief_job.dev.json"
SOURCE = "development.md#byte-statistics"


class FakeGenerator:
    model_version = "test-generator-not-gemini"

    def __init__(self, output=None, error=None):
        self.output = output or json.dumps({
            "summary": "Quan sát flow development, chưa xác nhận intrusion.",
            "checklist": [f"Đối chiếu sbytes và dbytes có trong evidence; nếu thiếu thống kê packet hoặc ngữ cảnh dịch vụ, yêu cầu bổ sung trước khi suy luận mục đích lưu lượng. [{SOURCE}]"],
            "uncertainty": "Thiếu ngữ cảnh; corpus development chưa được duyệt.",
            "source_references": [SOURCE],
        })
        self.error = error
        self.calls = []

    def generate(self, payload):
        self.calls.append(payload)
        if self.error:
            raise GenerationError(self.error)
        return self.output


def test_success_preserves_identity_and_does_not_modify_job():
    job = load_job(FIXTURE)
    before = job.model_dump()
    gen = FakeGenerator()
    result = BriefWorker(Retriever(DEFAULT_CORPUS), gen).process(job)
    assert result.status == "success"
    assert result.error_code is None
    assert "Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên cao." in result.summary
    assert "binary_prediction=" not in result.summary
    assert "score=" not in result.summary
    assert "Corpus development chưa được duyệt" in result.uncertainty
    for field in ("job_id", "run_id", "event_id", "alert_id"):
        assert getattr(result, field) == getattr(job, field)
    assert job.model_dump() == before
    sent = json.loads(gen.calls[0])
    assert sent["prediction"] == job.prediction
    assert sent["priority"] == job.priority
    assert "job_id" not in sent


def test_replay_time_and_routing_ids_not_sent_as_event_observations():
    job = load_job(FIXTURE)
    job.allowed_evidence.update(observed_at="2026-10-26T00:00:12Z",
                                replay_timestamp="2026-10-26T00:00:12Z",
                                run_id=job.run_id, event_id=job.event_id)
    before = job.model_dump()
    gen = FakeGenerator()
    assert BriefWorker(Retriever(DEFAULT_CORPUS), gen).process(job).status == "success"
    sent = json.loads(gen.calls[0])
    assert sent["evidence"]["features"] == job.allowed_evidence["features"]
    assert not {"observed_at", "replay_timestamp", "run_id", "event_id"} & sent["evidence"].keys()
    assert sent["time_context"] == {"original_event_time_available": False}
    assert job.model_dump() == before


@pytest.mark.parametrize("binary,expected", [
    (0, "Mô hình chưa gắn cờ"),
    (None, "chưa có kết quả phân loại đầy đủ"),
])
def test_summary_does_not_invent_flagged_result(binary, expected):
    job = load_job(FIXTURE)
    job.prediction["binary_prediction"] = binary
    gen = FakeGenerator()
    result = BriefWorker(Retriever(DEFAULT_CORPUS), gen).process(job)
    assert result.status == "success"
    assert expected in result.summary
    assert "Mô hình gắn cờ luồng này" not in result.summary
    assert json.loads(gen.calls[0])["prediction"] == job.prediction


def test_no_evidence_skips_generation(tmp_path):
    path = tmp_path / "empty.md"
    path.write_text("# Empty", encoding="utf-8")
    gen = FakeGenerator()
    result = BriefWorker(Retriever(path), gen).process(load_job(FIXTURE))
    assert result.status == "failure"
    assert result.error_code == "ERR_RETRIEVAL_NO_EVIDENCE"
    assert not gen.calls


@pytest.mark.parametrize("code", ["ERR_LLM_TIMEOUT", "ERR_LLM_HTTP_429", "ERR_LLM_NETWORK"])
def test_generation_errors_return_explicit_failure(code):
    result = BriefWorker(Retriever(DEFAULT_CORPUS), FakeGenerator(error=code)).process(load_job(FIXTURE))
    assert result.status == "failure"
    assert result.error_code == code
    assert result.checklist == result.source_references == []


@pytest.mark.parametrize("output", ["not-json", "{}", '{"summary":123}'])
def test_invalid_output_schema(output):
    result = BriefWorker(Retriever(DEFAULT_CORPUS), FakeGenerator(output=output)).process(load_job(FIXTURE))
    assert result.error_code == "ERR_LLM_OUTPUT_SCHEMA"


@pytest.mark.parametrize("change", ["fake-source", "uncited-item", "extra-priority", "blank-summary"])
def test_output_rejects_unsupported_citations_or_fields(change):
    data = json.loads(FakeGenerator().output)
    expected = "ERR_LLM_CITATION"
    if change == "fake-source":
        data["source_references"] = ["invented.md#source"]
    elif change == "uncited-item":
        data["checklist"] = ["Làm việc không có nguồn"]
    elif change == "extra-priority":
        data["priority"] = "Critical"
        expected = "ERR_LLM_OUTPUT_SCHEMA"
    else:
        data["summary"] = " "
        expected = "ERR_LLM_OUTPUT_SCHEMA"
    result = BriefWorker(Retriever(DEFAULT_CORPUS), FakeGenerator(output=json.dumps(data))).process(load_job(FIXTURE))
    assert result.error_code == expected


def test_labels_rejected_before_generator():
    job = load_job(FIXTURE)
    job.allowed_evidence["nested"] = {"label": 1}
    gen = FakeGenerator()
    with pytest.raises(UnsafeJobError):
        BriefWorker(Retriever(DEFAULT_CORPUS), gen).process(job)
    assert not gen.calls


def test_input_budget_skips_generation():
    job = load_job(FIXTURE)
    job.allowed_evidence["note"] = "x" * 60_001
    gen = FakeGenerator()
    result = BriefWorker(Retriever(DEFAULT_CORPUS), gen).process(job)
    assert result.error_code == "ERR_LLM_INPUT_SIZE"
    assert not gen.calls


def test_medium_core_statement_is_review_required_not_graded_tier():
    """Audit v1.0.0-A-ui-safety-audit M9: binary-review chỉ sinh Medium khi gắn cờ."""
    from llm.worker import REVIEW_REQUIRED_CORE, summary_context
    job = load_job(FIXTURE).model_copy(update={"priority": "Medium",
                                               "prediction": {"status": "success", "binary_prediction": 1, "score": 0.7}})
    assert summary_context(job) == REVIEW_REQUIRED_CORE
    assert "trung bình" not in summary_context(job)
    assert summary_context(job, legacy=True) == "Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên trung bình."
    high = job.model_copy(update={"priority": "High"})
    assert summary_context(high) == summary_context(high, legacy=True)
