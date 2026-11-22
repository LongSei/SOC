from copy import deepcopy
import json

import pytest

from llm.prepare_pilot import prepare_pilot
from llm.input_validation import UnsafeJobError


class TestAdapter:
    __test__ = False
    def predict(self, event):
        flagged = int(event["event_id"].split("-")[-1]) < 5
        return dict(run_id=event["run_id"], event_id=event["event_id"], status="success", binary_prediction=int(flagged),
                    score=.9 if flagged else .1, score_type="test-only", model_version="test-adapter-not-B",
                    preprocessing_version="test-preprocess")


def replay(tmp_path):
    events = [dict(run_id="synthetic-tests", event_id=f"event-{i}", replay_timestamp="2026-11-05T00:00:00Z",
                   features=dict(proto="tcp", service="http", sbytes=100, dbytes=50)) for i in range(6)]
    path = tmp_path / "replay.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events))
    return path


def test_component_pilot_keeps_input_and_marks_synthetic_cases(corpus_bundle, tmp_path):
    source = replay(tmp_path)
    original = source.read_bytes()
    output = tmp_path / "pilot.json"
    suite = prepare_pilot(source, corpus_bundle[0], output, run_id="test-pilot", min_query_coverage=0, adapter=TestAdapter())
    assert source.read_bytes() == original
    assert suite["preparation"]["scanned_events"] == 6
    assert suite["preparation"]["model_flagged"] == 5
    assert suite["preparation"]["scheduled_cases"] == 12 and suite["preparation"]["planned_live_calls"] == 10
    assert suite["preparation"]["provider_calls_during_preparation"] == 0
    error_case = next(c for c in suite["briefs"] if c["case_id"] == "unscored-context")
    assert error_case["job"]["prediction"]["score"] is None
    assert error_case["provenance"]["prediction_origin"].startswith("synthetic ML-error")
    assert all(c["provenance"]["prediction_origin"] == "injected test adapter" for c in suite["briefs"] if c["case_id"].startswith("flow-"))
    assert suite["briefs"][-1]["expected_error"] == "ERR_RETRIEVAL_NO_EVIDENCE"
    with pytest.raises(FileExistsError):
        prepare_pilot(source, corpus_bundle[0], output, run_id="test-pilot", adapter=TestAdapter())


def test_model_error_aborts_preparation_without_hiding_cohort(corpus_bundle, tmp_path):
    class Failed(TestAdapter):
        def predict(self, event):
            return dict(status="error", score=None)
    source = replay(tmp_path)
    with pytest.raises(ValueError, match="full replay"):
        prepare_pilot(source, corpus_bundle[0], tmp_path / "failed.json", run_id="test", adapter=Failed())
    assert not (tmp_path / "failed.json").exists()


def test_labels_rejected_before_any_model_inference(corpus_bundle, tmp_path):
    class Forbidden(TestAdapter):
        def predict(self, event):
            raise AssertionError("Inference must not run")
    source = replay(tmp_path)
    events = [json.loads(line) for line in source.read_text().splitlines()]
    events[-1]["features"]["nested"] = {"label": 1}
    source.write_text("\n".join(json.dumps(event) for event in events))
    with pytest.raises(UnsafeJobError):
        prepare_pilot(source, corpus_bundle[0], tmp_path / "bad-label.json", run_id="test", adapter=Forbidden())
