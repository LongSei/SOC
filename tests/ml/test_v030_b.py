"""Contract/serving tests dùng replay development A; không cần dataset lớn hoặc final test."""
from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml.adapter import PredictionAdapter
from ml.benchmark import measure_inference

ROOT = Path(__file__).resolve().parents[2]


def replay_events():
    path = ROOT / 'data/fixtures/unsw-v2-development/runtime/replay.jsonl'
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_batch_serving_equivalence():
    adapter = PredictionAdapter()
    events = replay_events()
    before = deepcopy(events)
    frame = pd.DataFrame([event['features'] for event in events])
    batch_scores = adapter.predict_proba_df(frame).to_numpy()
    batch_preds = adapter.predict_df(frame).to_numpy()
    for i, event in enumerate(events):
        result = adapter.predict(event)
        assert result['status'] == 'success', result['error_code']
        assert result['error_code'] is None
        assert all(result[name] == event[name] for name in ['run_id', 'event_id'])
        assert abs(batch_scores[i] - result['score']) < 1e-3
        assert batch_preds[i] == result['binary_prediction']
    assert events == before


def test_version_mismatch_handling():
    event = replay_events()[0]
    event['schema_version'] = '999.0.0'
    result = PredictionAdapter().predict(event)
    assert result['status'] == 'error'
    assert result['score'] is result['binary_prediction'] is None
    assert 'VERSION_MISMATCH' in result['error_code']


def test_inference_latency_benchmark():
    report = measure_inference(PredictionAdapter(), replay_events(), repeats=100)
    assert report['successful_events'] == report['measured_events'] == 100
    assert report['failed_events'] == 0
    assert report['distinct_fixture_events'] == 50
    assert 0 <= report['mean_ms'] <= report['max_ms']
    assert np.isfinite(report['p50_ms']) and np.isfinite(report['p95_ms'])
    print(report)  # Không tự coi 50ms là target chung đã được chốt.


def test_latency_rejects_fast_inference_errors():
    class FastErrorAdapter:
        def predict(self, event):
            return {'status': 'error', 'score': None, 'binary_prediction': None,
                    'error_code': 'INFERENCE_FAILED', 'inference_latency_ms': 0,
                    'run_id': event['run_id'], 'event_id': event['event_id']}
    with pytest.raises(RuntimeError, match='Serving failed'):
        measure_inference(FastErrorAdapter(), replay_events(), repeats=10)


def test_latency_rejects_result_for_wrong_event():
    class WrongIdAdapter:
        def predict(self, event):
            return {'status': 'success', 'score': .8, 'binary_prediction': 1,
                    'error_code': None, 'run_id': event['run_id'], 'event_id': 'wrong'}
    with pytest.raises(RuntimeError, match='Serving failed'):
        measure_inference(WrongIdAdapter(), replay_events(), repeats=10)
