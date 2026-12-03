"""Tests boundary cho wiring mới; generator deterministic, không gọi API trả phí."""
from copy import deepcopy
import http.client
import json
from pathlib import Path
import time

from fastapi.testclient import TestClient
import pytest

from app.backend.models.contracts import BriefResultInput
from ml.adapter import PredictionAdapter
from prototype.server import create_app

ROOT=Path(__file__).resolve().parents[2]
EVENTS=[json.loads(line) for line in (ROOT/'data/fixtures/unsw-v2-development/runtime/replay.jsonl').read_text().splitlines()]


@pytest.fixture(scope='module')
def model():return PredictionAdapter()


@pytest.fixture
def app_client(tmp_path,model):
    app=create_app(tmp_path/'nested'/'prototype.sqlite','http://127.0.0.1:1',adapter=model,llm_mode='stub',worker_delay=.05)
    runtime=app.state.runtime
    runtime.delivery=lambda result:runtime.accept_result(result,runtime.callback_key)
    with TestClient(app) as client:yield client,runtime


def wait(runtime,event_id):
    for _ in range(300):
        trace=runtime.journal.get('dev-unsw-v2-50',event_id)
        if trace and trace['state'] not in {'processing','brief_pending'}:return trace
        time.sleep(.01)
    raise AssertionError('Pipeline did not finish')


@pytest.mark.parametrize('key_name', ['GEMINI_API_KEY', 'GEMINI_KEY', None])
def test_gemini_health_reports_configuration_without_secret(tmp_path,model,monkeypatch,key_name):
    for name in ['GEMINI_API_KEY','GEMINI_KEY']:
        monkeypatch.delenv(name,raising=False)
    secret='health-test-secret-only'
    if key_name:
        monkeypatch.setenv(key_name,secret)
    app=create_app(tmp_path/'health.sqlite','http://127.0.0.1:1',adapter=model,
                   llm_mode='gemini',env_file=tmp_path/'absent.env')
    with TestClient(app) as client:
        response=client.get('/health')
    health=response.json()
    assert health['llm']=='gemini'
    assert health['retrieval_config']['profile_id']=='legacy-development-explicit-v1'
    assert health['retrieval_config']['min_query_coverage']==0
    assert health['retrieval_config']['k']==3
    assert health['retrieval_config']['prompt_version']=='source-brief-v8'
    assert health['llm_configured'] is (key_name is not None)
    assert health['llm_error_code']==(None if key_name else 'ERR_LLM_CONFIG')
    assert secret not in response.text


def test_flagged_runs_worker_and_keeps_model_values(app_client):
    client,runtime=app_client
    event=deepcopy(EVENTS[12]);before=deepcopy(event)
    receipt=client.post('/api/v1/events',json=event)
    assert receipt.status_code==201
    trace=wait(runtime,'evt-0013')
    assert trace['state']=='brief_ready'
    assert abs(trace['prediction']['score'] - 0.9306061864248524) < 1e-12
    assert event==before
    stages={stage['id']:stage for stage in trace['stages']}
    assert all(stage['status']=='success' for stage in stages.values())
    assert stages['retrieval']['mode']=='real-retrieval'
    assert stages['brief']['mode']=='stub'
    assert stages['brief']['output']['model_version']=='prototype-deterministic-stub-v1'
    assert stages['store']['output']['alert']['brief_status']=='pending'
    assert stages['store']['ended_at']<=stages['brief']['started_at']
    alert=runtime.repo.get_alert(trace['alert_id'])
    assert alert.score==trace['prediction']['score'] and alert.priority.value=='Medium'
    assert alert.brief_status.value=='ready'


def test_not_flagged_is_retained_without_alert_or_llm(app_client):
    client,runtime=app_client
    assert client.post('/api/v1/events',json=EVENTS[0]).status_code==201
    trace=wait(runtime,'evt-0001')
    assert trace['state']=='not_flagged' and trace['outcome']=='Not flagged'
    assert runtime.repo.get_event(trace['run_id'],trace['event_id'])
    assert runtime.repo.get_alert_by_event(trace['run_id'],trace['event_id']) is None
    assert all(stage['status']=='skipped' for stage in trace['stages'] if stage['id'] in {'retrieval','brief','callback'})
    assert len(client.get('/prototype/runs/dev-unsw-v2-50/events').json())==1


def test_full_payload_retry_and_timestamp_conflict(app_client):
    client,runtime=app_client
    original=EVENTS[12]
    client.post('/api/v1/events',json=original);trace=wait(runtime,'evt-0013')
    again=client.post('/api/v1/events',json=original)
    assert again.status_code==200 and again.json()['duplicate']
    assert again.json()['alert_id']==trace['alert_id']
    changed=deepcopy(original);changed['replay_timestamp']='2026-10-28T00:00:00Z'
    assert client.post('/api/v1/events',json=changed).status_code==409
    assert runtime.journal.get(trace['run_id'],trace['event_id'])['receipt_count']==2


@pytest.mark.parametrize('kind',['schema','missing','numeric','label'])
def test_invalid_rejected_before_model_without_label_evidence(app_client,kind):
    client,runtime=app_client
    event=deepcopy(EVENTS[0])
    if kind=='schema':event['schema_version']='999.0.0'
    elif kind=='missing':del event['features']['sttl']
    elif kind=='numeric':event['features']['sttl']='bad-number'
    else:event['features']['label']=1
    assert client.post('/api/v1/events',json=event).status_code==422
    trace=runtime.journal.get(event['run_id'],event['event_id'])
    assert trace['state']=='rejected'
    assert next(s for s in trace['stages'] if s['id']=='ml')['status']=='skipped'
    assert '"label"' not in json.dumps(trace)
    assert runtime.repo.get_event(event['run_id'],event['event_id']) is None


def test_callback_auth_binding_idempotency_conflict_and_unknown(app_client):
    client,runtime=app_client
    client.post('/api/v1/events',json=EVENTS[12]);trace=wait(runtime,'evt-0013')
    result=next(s for s in trace['stages'] if s['id']=='brief')['output']
    assert client.post('/api/v1/briefs/results',json=result).status_code==401
    headers={'X-Worker-Key':runtime.callback_key}
    assert client.post('/api/v1/briefs/results',json=result,headers=headers).json()['status']=='duplicate'
    wrong=deepcopy(result);wrong['event_id']='foreign-event'
    assert client.post('/api/v1/briefs/results',json=wrong,headers=headers).status_code==409
    wrong=deepcopy(result);wrong['job_id']='unknown'
    assert client.post('/api/v1/briefs/results',json=wrong,headers=headers).status_code==404
    wrong=deepcopy(result);wrong['summary']='Different output'
    assert client.post('/api/v1/briefs/results',json=wrong,headers=headers).status_code==409


def test_truncated_llm_becomes_failed_brief_and_preserves_alert(app_client):
    client,runtime=app_client
    class Truncated:
        model_version='test-truncated-transport'
        def generate(self,payload):raise http.client.IncompleteRead(b'partial',100)
    runtime.generator_override=Truncated()
    client.post('/api/v1/events',json=EVENTS[12]);trace=wait(runtime,'evt-0013')
    assert trace['state']=='brief_failed'
    brief=runtime.repo.get_brief_for_alert(trace['alert_id'])
    assert brief['error_code']=='ERR_LLM_TRUNCATED_HTTP'
    assert runtime.repo.get_alert(trace['alert_id']).brief_status.value=='failed'


def test_ml_error_never_normal_and_keeps_unscored_alert(app_client):
    client,runtime=app_client
    class Broken:
        model_version='test-broken';preprocessing_version='test-broken'
        def predict(self,event):raise ValueError('test failure')
    runtime.adapter=Broken()
    assert client.post('/api/v1/events',json=EVENTS[0]).status_code==201
    trace=wait(runtime,'evt-0001')
    assert trace['state']=='unscored' and trace['outcome']=='Unscored'
    assert trace['prediction']['score'] is None
    assert runtime.repo.get_alert(trace['alert_id']).priority.value=='Unscored'


def test_callback_delivery_failure_has_terminal_state(app_client):
    client,runtime=app_client
    def unavailable(result):raise OSError('callback unavailable')
    runtime.delivery=unavailable
    client.post('/api/v1/events',json=EVENTS[12]);trace=wait(runtime,'evt-0013')
    assert trace['state']=='callback_failed'
    assert runtime.repo.get_alert(trace['alert_id']).brief_status.value=='failed'


def test_injected_fault_explicitly_labeled(app_client):
    client,runtime=app_client;runtime.fault_event_ids={'evt-0013'}
    client.post('/api/v1/events',json=EVENTS[12]);trace=wait(runtime,'evt-0013')
    stage=next(s for s in trace['stages'] if s['id']=='brief')
    assert trace['state']=='brief_failed' and stage['mode']=='fault-injection'
    assert stage['error_code']=='ERR_LLM_TIMEOUT_INJECTED'
