"""Regression development về priority; synthetic, không gọi provider/chấm thay người."""
import json
from copy import deepcopy
from pathlib import Path

import pytest

from llm.input_validation import load_job
from llm.retrieval import DEFAULT_CORPUS, Retriever
from llm.worker import BriefWorker

FIXTURE = Path("tests/llm/fixtures/brief_job.dev.json")


class ProseGenerator:
    model_version = "fake-priority-regression"

    def __init__(self, field, text):
        self.field, self.text = field, text
        self.calls = 0

    def generate(self, payload):
        self.calls += 1
        step = json.loads(payload)["allowed_checklist_items"][0]
        source = step.rsplit("[", 1)[1].rstrip("]")
        brief = dict(summary="Luồng có thống kê byte cần đối chiếu thêm.",
                     uncertainty="Thiếu ngữ cảnh hoạt động được phép.",
                     checklist=[step], source_references=[source])
        brief[self.field] = self.text
        return json.dumps(brief, ensure_ascii=False)


@pytest.mark.parametrize("field", ["summary", "uncertainty"])
@pytest.mark.parametrize("text", [
    "Mức ưu tiên: Thấp.",
    "**MỨC ƯU TIÊN:** **THẤP**.",
    "Muc uu tien la thap.",
    "Ưu tiên xử lý ở mức cao.",
    "Priority: Low.",
    "Priority is HIGH.",
    "Priority level = Medium.",
    "Mức ưu tiên: Trung bình.",
    "Mức ưu tiên: chưa chấm điểm.",
])
def test_unscored_rejects_priority_assertions_in_free_prose(field, text):
    job = load_job(FIXTURE)
    job.priority = "Unscored"
    job.prediction = dict(status="error", binary_prediction=None, score=None, error_code="ERR_ML_TEST")
    before = deepcopy(job.model_dump())
    gen = ProseGenerator(field, text)
    result = BriefWorker(Retriever(DEFAULT_CORPUS), gen).process(job)
    assert result.status == "failure"
    assert result.error_code == "ERR_LLM_PRIORITY_ASSERTION"
    assert result.checklist == result.source_references == []
    assert job.model_dump() == before
    assert gen.calls == 1
    for name in ("job_id", "run_id", "event_id", "alert_id"):
        assert getattr(result, name) == getattr(job, name)


@pytest.mark.parametrize("priority", ["Critical", "High", "Medium", "Low", "Unscored"])
def test_model_must_not_repeat_even_matching_priority(priority):
    job = load_job(FIXTURE)
    job.priority = priority
    result = BriefWorker(Retriever(DEFAULT_CORPUS), ProseGenerator("summary", "Priority: " + priority)).process(job)
    assert result.error_code == "ERR_LLM_PRIORITY_ASSERTION"


@pytest.mark.parametrize("text", [
    "Chưa có kết quả phân loại đầy đủ để kết luận.",
    "Mức ưu tiên do hệ thống quản lý, cần bổ sung ngữ cảnh.",
    "Không tự thay đổi priority; cần kiểm tra log.",
    "Lượng byte phía nguồn cao hơn phía đích; chưa đủ để kết luận.",
])
def test_observations_and_missing_context_remain_accepted(text):
    job = load_job(FIXTURE)
    job.priority = "Unscored"
    job.prediction = dict(status="error", binary_prediction=None, score=None)
    result = BriefWorker(Retriever(DEFAULT_CORPUS), ProseGenerator("summary", text)).process(job)
    assert result.status == "success"
    assert result.summary.startswith("Luồng này chưa có kết quả phân loại đầy đủ")
    assert "Mô hình gắn cờ" not in result.summary


@pytest.mark.parametrize("priority,status,binary", [
    ("Unscored", "success", 1),
    ("High", "error", 1),
    ("High", "error", 0),
])
def test_core_never_presents_stale_binary_as_valid_on_error(priority, status, binary):
    job = load_job(FIXTURE)
    job.priority = priority
    job.prediction.update(status=status, binary_prediction=binary)
    result = BriefWorker(Retriever(DEFAULT_CORPUS), ProseGenerator("summary", "Cần đối chiếu thêm ngữ cảnh.")).process(job)
    assert result.status == "success"
    assert result.summary.startswith("Luồng này chưa có kết quả phân loại đầy đủ")
    assert "Mô hình gắn cờ" not in result.summary
    assert "Mô hình chưa gắn cờ" not in result.summary
