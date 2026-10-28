import copy
import json
from pathlib import Path

import pytest

from llm.input_validation import UnsafeJobError, load_job, validate_job


FIXTURE = Path(__file__).parent / "fixtures" / "brief_job.dev.json"


def payload():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_accepts_c_contract_without_changing_input():
    data = payload()
    before = copy.deepcopy(data)
    job = validate_job(data)
    assert job.model_dump() == before
    assert data == before
    assert load_job(FIXTURE) == job


@pytest.mark.parametrize("key", ["label", "attack_cat", "ground_truth", "target", " LABEL "])
def test_rejects_nested_labels_before_llm(key):
    data = payload()
    data["allowed_evidence"]["nested"] = [{key: "sensitive-value"}]
    with pytest.raises(UnsafeJobError) as exc:
        validate_job(data)
    assert "sensitive-value" not in str(exc.value)


@pytest.mark.parametrize("field", ["job_id", "run_id", "event_id", "alert_id"])
def test_rejects_blank_identity(field):
    data = payload()
    data[field] = " "
    with pytest.raises(UnsafeJobError):
        validate_job(data)


def test_rejects_mismatched_evidence_identity():
    data = payload()
    data["allowed_evidence"]["event_id"] = "other-event"
    with pytest.raises(UnsafeJobError):
        validate_job(data)


def test_rejects_nonfinite_evidence():
    data = payload()
    data["allowed_evidence"]["features"]["dur"] = float("nan")
    with pytest.raises(UnsafeJobError):
        validate_job(data)


def test_rejects_unknown_priority():
    data = payload()
    data["priority"] = "invented"
    with pytest.raises(UnsafeJobError):
        validate_job(data)
