import json
from pathlib import Path

import pytest

from llm.input_validation import load_job
from llm.retrieval import DEFAULT_CORPUS, Retriever
from llm.worker import BriefWorker


class CandidateGenerator:
    model_version = "fake-quality-test"

    def __init__(self, change=None):
        self.change = change

    def generate(self, payload):
        data = json.loads(payload)
        step = data["allowed_checklist_items"][0]
        source = step.rsplit("[", 1)[1].rstrip("]")
        brief = {"summary": "Quan sát giá trị dur; đơn vị chưa xác nhận.",
                 "checklist": [step], "uncertainty": "Thiếu ngữ cảnh.",
                 "source_references": [source]}
        if self.change == "unsupported":
            brief["checklist"] = [f"Sửa cấu hình ML ngay [{source}]"]
        if self.change == "unit":
            brief["summary"] = "Thời lượng là 0.25 giây."
        if self.change == "ip":
            brief["summary"] = "IP nguồn là 192.0.2.77."
        if self.change == "duplicate":
            brief["checklist"] = [step, step]
        return json.dumps(brief)


@pytest.mark.parametrize("change,code", [
    ("unsupported", "ERR_LLM_UNSUPPORTED_STEP"),
    ("unit", "ERR_LLM_UNCONFIRMED_UNIT"),
    ("ip", "ERR_LLM_INVENTED_IP"),
    ("duplicate", "ERR_LLM_DUPLICATE_STEP"),
])
def test_regressions_are_not_accepted_as_success(change, code):
    job = load_job(Path("tests/llm/fixtures/brief_job.dev.json"))
    result = BriefWorker(Retriever(DEFAULT_CORPUS), CandidateGenerator(change)).process(job)
    assert result.status == "failure"
    assert result.error_code == code


def test_exact_source_step_with_unknown_units_is_accepted():
    job = load_job(Path("tests/llm/fixtures/brief_job.dev.json"))
    result = BriefWorker(Retriever(DEFAULT_CORPUS), CandidateGenerator()).process(job)
    assert result.status == "success"
    assert "đơn vị chưa xác nhận" in result.summary


def test_passage_without_declared_steps_skips_model(tmp_path):
    path = tmp_path / "no-guidance.md"
    path.write_text("## one\nsbytes", encoding="utf-8")
    job = load_job(Path("tests/llm/fixtures/brief_job.dev.json"))
    result = BriefWorker(Retriever(path), CandidateGenerator()).process(job)
    assert result.error_code == "ERR_RETRIEVAL_NO_GUIDANCE"


@pytest.mark.parametrize("proto,summary,expected", [
    ("udp", "Lu\u1ed3ng s\u1eed d\u1ee5ng giao th\u1ee9c TCP.", "failure"),
    ("tcp", "Protocol is UDP.", "failure"),
    ("tcp", "proto=TCP", "success"),
    ("udp", "Kiem tra nhat ky TCP va UDP khi co them du lieu.", "success"),
])
def test_explicit_protocol_claim_offline(proto, summary, expected):
    class ProtocolGenerator(CandidateGenerator):
        def generate(self, payload):
            brief = json.loads(super().generate(payload))
            brief["summary"] = summary
            return json.dumps(brief)

    job = load_job(Path("tests/llm/fixtures/brief_job.dev.json"))
    job.allowed_evidence["features"]["proto"] = proto
    result = BriefWorker(Retriever(DEFAULT_CORPUS), ProtocolGenerator()).process(job)
    assert result.status == expected
    if expected == "failure":
        assert result.error_code == "ERR_LLM_PROTOCOL_ASSERTION"
        assert result.checklist == []


@pytest.mark.parametrize("metadata,expected", [(None, False), ({"version": "pinned"}, True)])
def test_source_characterization_guard(metadata, expected):
    from types import SimpleNamespace
    from llm.quality import validate_quality
    from llm.gemini import GenerationError
    job = load_job(Path("tests/llm/fixtures/brief_job.dev.json"))
    brief = SimpleNamespace(summary="Corpus legacy development.", uncertainty="Thieu ngu canh.", checklist=[])
    passage = SimpleNamespace(metadata=metadata, guidance=[], text="")
    if expected:
        with pytest.raises(GenerationError, match="ERR_LLM_SOURCE_CHARACTERIZATION"):
            validate_quality(job, brief, [passage])
    else:
        validate_quality(job, brief, [passage])
