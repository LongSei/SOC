"""Trang prototype kích hoạt simulator A replay tới backend C cấu hình sẵn."""
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from prototype import a_trigger
from prototype.a_trigger import AReplayTrigger
from prototype.server import FIXTURE, create_app


class Adapter:
    model_version = 'test-only'
    preprocessing_version = 'test-only'

    def predict(self, event):
        return dict(run_id=event['run_id'], event_id=event['event_id'], status='success',
                    binary_prediction=0, score=0.1, model_version='test-only', preprocessing_version='test-only')


def fake_c(run_alerts):
    def handler(request):
        if request.headers.get('authorization') != 'Bearer test-reader-token':
            return httpx.Response(401, json={'detail': 'AUTH_REQUIRED'})
        if request.url.path == '/api/v1/status':
            return httpx.Response(200, json={'ml_adapter': 'bundle', 'model_version': 'v0.2.0_f2_optimized',
                                             'policy_mode': 'binary-review',
                                             'brief_worker': {'mode': 'stub', 'generator': 'c-deterministic-stub-v1',
                                                              'llm_real': False}})
        if request.url.path == '/api/v1/alerts':
            return httpx.Response(200, json=run_alerts)
        return httpx.Response(404, json={})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_not_configured_returns_503(tmp_path):
    app = create_app(tmp_path / 'p.sqlite', 'http://127.0.0.1:1', adapter=Adapter())
    with TestClient(app) as client:
        assert client.get('/prototype/a-replay').json() == {'state': 'not_configured'}
        assert client.post('/prototype/a-replay').status_code == 503


def test_replay_uses_simulator_against_fixed_c_url(tmp_path, monkeypatch):
    calls = []

    def fake_simulate(replay, url, output_root, **kw):
        calls.append(dict(replay=replay, url=url, output_root=output_root, **kw))
        return {'run_status': 'completed', 'event_count': 50, 'http_accepted': 50, 'alert_returned': 5,
                'ack_only': 45, 'failed': 0, 'unknown': 0, 'elapsed_seconds': 5.1,
                'events': [{'secret': 'not exposed'}]}

    run_alerts = []
    trigger = AReplayTrigger('http://127.0.0.1:30100/', FIXTURE, tmp_path / 'a-replays',
                             _simulate=fake_simulate, _http=fake_c(run_alerts))
    monkeypatch.setenv('SOC_INGEST_API_KEY', 'test-only-key')
    monkeypatch.setenv('SOC_C_READER_TOKEN', 'test-reader-token')
    app = create_app(tmp_path / 'p.sqlite', 'http://127.0.0.1:1', adapter=Adapter(), a_trigger=trigger)
    with TestClient(app) as client:
        started = client.post('/prototype/a-replay', json={'url': 'http://evil.example/'})
        assert started.status_code == 202
        run_id = started.json()['run_id']
        assert re.fullmatch(r'a-replay-\d{8}T\d{6}Z-[0-9a-f]{6}', run_id)
        assert client.post('/prototype/a-replay').status_code == 409  # đang chạy hoặc cooldown
        trigger.wait(5)
        run_alerts[:] = [{'run_id': run_id, 'priority': 'Medium', 'brief_status': 'ready'},
                         {'run_id': run_id, 'priority': 'Medium', 'brief_status': 'pending'},
                         {'run_id': 'other-run', 'priority': 'Critical', 'brief_status': 'ready'}]
        status = client.get('/prototype/a-replay').json()
    call = calls[0]
    assert call['url'] == 'http://127.0.0.1:30100/api/v1/events'  # không lấy URL từ request
    assert call['replay'] == FIXTURE and call['run_id'] == run_id
    assert call['output_root'] == tmp_path / 'a-replays' / run_id
    assert call['api_key'] == 'test-only-key'
    assert status['state'] == 'completed' and status['c_port'] == 30100
    assert status['report']['alert_returned'] == 5 and 'events' not in status['report']
    assert status['c']['alerts'] == 2
    assert status['c']['priorities'] == {'Medium': 2}
    assert status['c']['brief_status'] == {'ready': 1, 'pending': 1}
    assert 'test-only-key' not in str(status)
    assert 'test-reader-token' not in str(status)


def test_c_summary_without_reader_token_reports_auth_required(tmp_path, monkeypatch):
    monkeypatch.delenv('SOC_C_READER_TOKEN', raising=False)
    trigger = AReplayTrigger('http://127.0.0.1:30100', FIXTURE, tmp_path,
                             _simulate=lambda *a, **k: {'run_status': 'completed'}, _http=fake_c([]))
    trigger.start()
    trigger.wait(5)
    c = trigger.status()['c']
    assert c['reachable'] is True and c['auth_required'] is True and 'alerts' not in c


def test_simulator_exception_reports_type_only(tmp_path):
    def broken(*a, **kw):
        raise OSError('connection refused http://user:secret@host')

    trigger = AReplayTrigger('http://127.0.0.1:30100', FIXTURE, tmp_path, _simulate=broken,
                             _http=fake_c([]))
    trigger.start()
    trigger.wait(5)
    status = trigger.status()
    assert status['state'] == 'failed' and status['error'] == 'OSError'
    assert 'secret' not in str(status)


def test_cooldown_blocks_rapid_restart(tmp_path, monkeypatch):
    trigger = AReplayTrigger('http://127.0.0.1:30100', FIXTURE, tmp_path,
                             _simulate=lambda *a, **k: {'run_status': 'completed'}, _http=fake_c([]))
    trigger.start()
    trigger.wait(5)
    with pytest.raises(a_trigger.ReplayBusy):
        trigger.start()
    monkeypatch.setattr(a_trigger, 'COOLDOWN_SECONDS', 0.0)
    assert trigger.start()['state'] == 'running'
    trigger.wait(5)


def test_c_unreachable_is_reported(tmp_path):
    def down(request):
        raise httpx.ConnectError('down')

    trigger = AReplayTrigger('http://127.0.0.1:30100', FIXTURE, tmp_path,
                             _simulate=lambda *a, **k: {'run_status': 'completed'},
                             _http=httpx.Client(transport=httpx.MockTransport(down)))
    trigger.start()
    trigger.wait(5)
    assert trigger.status()['c'] == {'reachable': False, 'error': 'ConnectError'}


@pytest.mark.parametrize('url', ['ftp://host', 'http://user:pw@host:1', 'not a url'])
def test_invalid_c_url_rejected(tmp_path, url):
    with pytest.raises(ValueError):
        AReplayTrigger(url, FIXTURE, tmp_path)
