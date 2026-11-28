"""A simulator HTTP -> prototype server -> đợi terminal -> xuất evidence không nhãn."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import time

import httpx

from prototype.server import FIXTURE, ROOT, TERMINAL
from simulator.http_replay import simulate


def run(url,output,run_id='dev-unsw-v2-50'):
    output=Path(output)
    output.mkdir(parents=True,exist_ok=False)
    with httpx.Client(base_url=url,trust_env=False,timeout=10) as client:
        health=client.get('/health').raise_for_status().json()
        report=simulate(FIXTURE,url+'/api/v1/events',output/'simulator',rate=10,timeout=10,retries=1,seed=42,run_id=run_id)
        assert report['failed']==0 and report['http_accepted']==50, 'Simulator transport did not accept all 50 Events'
        deadline=time.monotonic()+90
        while True:
            items=client.get(f'/prototype/runs/{run_id}/events').raise_for_status().json()
            if len(items)==50 and all(item['state'] in TERMINAL for item in items):break
            if time.monotonic()>deadline:raise RuntimeError('Prototype did not reach terminal state within 90s')
            time.sleep(.2)
        original=json.loads(FIXTURE.read_text().splitlines()[12]);original['run_id']=run_id
        before=client.get(f'/prototype/runs/{run_id}/events/evt-0013').raise_for_status().json()
        retry=client.post('/api/v1/events',json=original)
        assert retry.status_code==200 and retry.json()['duplicate']
        changed=json.loads(json.dumps(original));changed['replay_timestamp']='2026-10-28T12:00:00Z'
        conflict=client.post('/api/v1/events',json=changed)
        assert conflict.status_code==409
        after=client.get(f'/prototype/runs/{run_id}/events/evt-0013').raise_for_status().json()
        assert before['alert_id']==after['alert_id'] and before['job_id']==after['job_id']
        reconciliation=client.get(f'/prototype/runs/{run_id}/reconciliation').raise_for_status().json()
        export=client.get('/prototype/export').raise_for_status().json()
    expected_inputs={}
    for line in FIXTURE.read_text().splitlines():
        event=json.loads(line);event['run_id']=run_id;expected_inputs[event['event_id']]=event
    traces=[t for t in export['traces'] if t['run_id']==run_id]
    assert len(traces)==50 and reconciliation['cohort_accounted_for']
    for trace in traces:
        assert trace['input']==expected_inputs[trace['event_id']]
        assert trace['prediction']['model_version']==health['model_version']
        assert all(stage['status'] not in {'running','not_started'} for stage in trace['stages'])
    for name,value in [('health.json',health),('reconciliation.json',reconciliation),('component-traces.json',export)]:
        (output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    rows=[]
    for trace in traces:
        (output/(trace['event_id']+'.json')).write_text(json.dumps(trace,ensure_ascii=False,indent=2)+'\n')
        pred=trace['prediction'];rows.append({'event_id':trace['event_id'],'state':trace['state'],'outcome':trace['outcome'],'score':pred['score'],'binary_prediction':pred['binary_prediction'],
            'modes':{s['id']:s['mode'] for s in trace['stages']},'stage_statuses':{s['id']:s['status'] for s in trace['stages']}})
    summary={'run_id':run_id,'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'working_tree':'local uncommitted prototype; not pushed','fixture_sha256':hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        'component_modes':{'A':'real HTTP simulator','B':'real bundle','C':'real HTTP/repository + prototype policy/trace wiring','D retrieval':'real','D generator':health['llm']},
        'states':dict(Counter(t['state'] for t in traces)),'accounting':reconciliation,'retry_same_alert_and_job':True,'changed_timestamp_conflict_http_status':conflict.status_code,
        'fault_event_ids':health['fault_event_ids'],'events':rows,
        'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'prototype').glob('*.py'))},
        'not_release_acceptance':True}
    (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',default='http://127.0.0.1:30110')
    parser.add_argument('--run-id',default='dev-unsw-v2-50')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();result=run(args.url,args.output,args.run_id)
    print(json.dumps({k:result[k] for k in ['run_id','states','component_modes','retry_same_alert_and_job','changed_timestamp_conflict_http_status']},ensure_ascii=False))


if __name__=='__main__':main()
