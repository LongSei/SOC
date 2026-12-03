"""Finite ML-state guard, raw candidate boundary and C compatibility."""
import json
from copy import deepcopy

import pytest

from app.backend.models.contracts import BriefResultInput
from llm.input_validation import load_job
from llm.worker import BriefWorker, summary_context
from tests.llm.test_output_hardening import Sources, Generator

CODE = "ERR_LLM_PREDICTION_STATE_ASSERTION"

def job(state):
    value = load_job("tests/llm/fixtures/brief_job.dev.json")
    value.prediction = (dict(status="error", binary_prediction=None, score=None)
                        if state == "unavailable" else
                        dict(status="success", binary_prediction=int(state == "flagged"), score=.8))
    value.priority = "Unscored" if state == "unavailable" else "Medium"
    return value

CLAIMS = {
    "flagged": ["Mô hình đã gắn cờ luồng này.", "Model has flagged this flow.",
                "Luồng này đã được gắn cờ.", "Kết quả gắn cờ cần được xác minh."],
    "not_flagged": ["Mô hình chưa gắn cờ luồng này.", "Model has not flagged this flow.",
                    "This flow is not flagged."],
    "unavailable": ["Chưa có kết quả phân loại đầy đủ để kết luận.",
                    "ML prediction is unavailable.", "No prediction is available."],
}

@pytest.mark.parametrize("field", ["summary", "uncertainty"])
@pytest.mark.parametrize("actual", list(CLAIMS))
@pytest.mark.parametrize("claimed,text", [(k,t) for k, values in CLAIMS.items() for t in values])
def test_explicit_state_claims(actual, claimed, text, field):
    value = job(actual)
    before = deepcopy(value.model_dump())
    result = BriefWorker(Sources(), Generator(**{field:text})).process(value)
    assert value.model_dump() == before
    if actual == claimed:
        assert result.status == "success"
        assert result.summary.startswith(summary_context(value)+" ")
    else:
        assert result.status == "failure" and result.error_code == CODE
        assert result.checklist == result.source_references == []

@pytest.mark.parametrize("state", list(CLAIMS))
@pytest.mark.parametrize("text", [
    "Nếu mô hình đã gắn cờ, cần xác minh thêm.",
    "Chưa thể xác nhận rằng mô hình đã gắn cờ.",
    "Chưa rõ liệu mô hình đã gắn cờ.",
    "Cần xác minh liệu mô hình đã gắn cờ.",
    "If model has flagged this flow, verify the context.",
    "No evidence to confirm model has flagged this flow.",
    "Không có kết quả gắn cờ trong dữ liệu được cung cấp.",
    "Không thể xác nhận xâm nhập chỉ từ dữ liệu flow.",
    "Mô hình có thể đã gắn cờ, cần xác minh.",
])
def test_cautious_controls(state, text):
    assert BriefWorker(Sources(), Generator(uncertainty=text)).process(job(state)).status == "success"

def test_historical_presupposition_not_exempted_by_incident_negation():
    text = "Không thể xác nhận tấn công chỉ dựa vào kết quả gắn cờ và dữ liệu flow hiện tại."
    assert BriefWorker(Sources(), Generator(uncertainty=text)).process(job("unavailable")).error_code == CODE

def test_negated_clause_does_not_exempt_later_assertion():
    text = "Chưa thể xác nhận rằng mô hình đã gắn cờ; nhưng mô hình đã gắn cờ."
    assert BriefWorker(Sources(), Generator(uncertainty=text)).process(job("unavailable")).error_code == CODE

@pytest.mark.parametrize("text", ["Đã có kết quả phân loại.", "Model has classified this flow.", "Prediction is available."])
@pytest.mark.parametrize("state", list(CLAIMS))
def test_available_prediction_claims(text,state):
    r = BriefWorker(Sources(), Generator(summary=text)).process(job(state))
    assert (r.error_code == CODE) == (state == "unavailable")

@pytest.mark.parametrize("prediction,priority", [
    ({}, "Unscored"),
    (dict(binary_prediction=0, score=.2), "Low"),
    (dict(binary_prediction=1, score=.8), "High"),
    (dict(status="error", binary_prediction=1, score=.8), "High"),
    (dict(status="success", binary_prediction=1, score=.8), "Unscored"),
])
def test_guard_and_core_agree_on_projection_unavailability(prediction,priority):
    value=job("flagged")
    value.prediction, value.priority=prediction,priority
    # A neutral model output must not be rejected due to core's own prefix.
    result=BriefWorker(Sources(),Generator()).process(value)
    assert result.status == "success"
    assert result.summary.startswith(summary_context(value)+" ")

def test_new_error_is_valid_external_failure():
    value=job("unavailable")
    result=BriefWorker(Sources(),Generator(summary="Mô hình đã gắn cờ.")).process(value)
    assert BriefResultInput.model_validate_json(result.model_dump_json()).error_code == CODE
    assert result.error_code == CODE and result.status == "failure"
