"""Demo inputs/history must preserve actual outcomes, including rejected events."""
from copy import deepcopy
import json

from fastapi.testclient import TestClient

from prototype.server import FIXTURE, create_app


def test_demo_inputs_and_history_include_not_flagged_and_rejections(tmp_path):
    class BenignAdapter:
        model_version = 'test-only'
        preprocessing_version = 'test-only'

        def predict(self, event):
            return dict(run_id=event['run_id'], event_id=event['event_id'],
                        status='success', binary_prediction=0, score=0.1,
                        model_version=self.model_version, preprocessing_version=self.preprocessing_version)

    app = create_app(tmp_path / 'demo.sqlite', 'http://127.0.0.1:1', adapter=BenignAdapter())
    with TestClient(app) as client:
        samples = client.get('/prototype/samples').json()
        assert samples == [json.loads(line) for line in FIXTURE.read_text().splitlines()]
        assert len(samples) == 50
        assert all(not {'label', 'attack_cat', 'target', 'ground_truth'} & set(e['features']) for e in samples)
        assert client.get('/prototype/history').json() == []
        event = deepcopy(samples[0])
        event['run_id'] = 'demo-history'
        assert client.post('/api/v1/events', json=event).status_code == 201
        assert client.post('/api/v1/events', json=event).status_code == 200
        bad = deepcopy(event)
        bad['event_id'] = 'invalid-demo'
        bad['features']['label'] = 1
        assert client.post('/api/v1/events', json=bad).status_code == 422
        history = client.get('/prototype/history').json()
        assert len(history) == 2  # Duplicate submission is not a new run.
        assert {row['state'] for row in history} == {'not_flagged', 'rejected'}
        rejected = next(row for row in history if row['state'] == 'rejected')
        trace = client.get(f"/prototype/runs/{rejected['run_id']}/events/{rejected['event_id']}").json()
        assert 'label' not in trace['input']['features']
        assert client.get('/prototype').status_code == 200
        assert client.get('/prototype/trace').status_code == 200
