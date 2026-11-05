"""`/` phục vụ dashboard C trên cùng database với runtime prototype."""
from copy import deepcopy

from fastapi.testclient import TestClient

from prototype import server
from prototype.server import FIXTURE, create_app
import json


class FlagAdapter:
    model_version = 'test-only'
    preprocessing_version = 'test-only'

    def predict(self, event):
        return dict(run_id=event['run_id'], event_id=event['event_id'], status='success',
                    binary_prediction=1, score=0.95, model_version='test-only', preprocessing_version='test-only')


def test_root_serves_dashboard_and_shares_repository(tmp_path, monkeypatch):
    dist = tmp_path / 'dist'
    (dist / 'assets').mkdir(parents=True)
    (dist / 'index.html').write_text('<!doctype html><title>dashboard C</title>')
    (dist / 'assets' / 'app.js').write_text('console.log(1)')
    monkeypatch.setattr(server, 'DASHBOARD_DIST', dist)
    app = create_app(tmp_path / 'p.sqlite', 'http://127.0.0.1:1', adapter=FlagAdapter(), llm_mode='disabled')
    with TestClient(app) as client:
        assert 'dashboard C' in client.get('/').text
        assert client.get('/assets/app.js').status_code == 200
        assert client.get('/prototype').status_code == 200
        assert 'dashboard C' not in client.get('/prototype').text
        event = deepcopy(json.loads(FIXTURE.read_text().splitlines()[0]))
        event['run_id'] = 'dash-share'
        receipt = client.post('/api/v1/events', json=event).json()
        alerts = client.get('/api/v1/alerts').json()
        assert [a['alert_id'] for a in alerts] == [receipt['alert_id']]
        done = client.post(f"/api/v1/alerts/{receipt['alert_id']}/actions",
                           json={'action': 'acknowledge', 'reason': 'test', 'user_id': 'analyst-test'})
        assert done.status_code == 200
        assert client.get(f"/api/v1/alerts/{receipt['alert_id']}").json()['case_status'] == 'acknowledged'
        health = client.get('/health').json()
        assert health['policy_version'] == 'prototype-binary-review-v1'
        assert health['brief_worker'] == {'mode': 'disabled', 'llm_real': False}


def test_root_falls_back_to_prototype_without_dashboard_build(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'DASHBOARD_DIST', tmp_path / 'missing')
    app = create_app(tmp_path / 'p.sqlite', 'http://127.0.0.1:1', adapter=FlagAdapter())
    with TestClient(app) as client:
        assert client.get('/').status_code == 200
        assert client.get('/').text == client.get('/prototype').text
