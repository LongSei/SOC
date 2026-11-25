"""Server prototype loopback; dùng implementation các component, UI chính chưa đổi."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import asynccontextmanager
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform

from dotenv import dotenv_values
from fastapi import Body, Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.backend.api.alerts import get_repo, router as alerts_router
from app.backend.core.security import require_api_key, require_ingest_key
from app.backend.models.contracts import BriefResultInput
from llm.config import Settings as LLMSettings
from llm.prompt import PROMPT_VERSION
from llm.reference_api import create_reference_router
from prototype.runtime import POLICY, ROOT, Runtime, RuntimeErrorCode

FIXTURE=ROOT/'data/fixtures/unsw-v2-development/runtime/replay.jsonl'
TERMINAL={'not_flagged','brief_ready','brief_failed','unscored','rejected','callback_failed','interrupted','internal_error'}


def summary(trace):
    pred=trace.get('prediction') or {}
    return {k:trace.get(k) for k in ['run_id','event_id','state','outcome','alert_id','job_id','receipt_count','updated_at']} | {
        'score':pred.get('score'),'binary_prediction':pred.get('binary_prediction'),
        'stage_statuses':{stage['id']:stage['status'] for stage in trace['stages']}}


def create_app(db_path,base_url,**kwargs):
    runtime=Runtime(db_path,base_url,**kwargs)
    @asynccontextmanager
    async def lifespan(app):
        yield
        runtime.close()
    app=FastAPI(title='SOC local prototype',version='development',lifespan=lifespan)
    app.state.runtime=runtime
    app.include_router(alerts_router)
    app.include_router(create_reference_router(lambda: runtime.retriever, require_api_key))
    app.dependency_overrides[get_repo]=lambda:runtime.repo
    ui_dist = Path(__file__).with_name('ui') / 'dist'
    if (ui_dist / 'assets').is_dir():
        app.mount('/prototype/assets', StaticFiles(directory=ui_dist / 'assets'), name='prototype-assets')

    @app.get('/prototype/samples')
    def samples():
        # Only tracked, label-free development inputs. Never include evaluator targets.
        return [json.loads(line) for line in FIXTURE.read_text().splitlines()]

    @app.get('/prototype/history')
    def history():
        traces = sorted(runtime.journal.list(), key=lambda t: t.get('updated_at', ''), reverse=True)
        return [summary(trace) for trace in traces[:100]]

    @app.get('/prototype/trace', include_in_schema=False)
    def trace_viewer():
        return FileResponse(Path(__file__).with_name('viewer.html'))

    @app.exception_handler(RuntimeErrorCode)
    async def runtime_error(request,exc):
        return JSONResponse({'error_code':exc.code},status_code=exc.status)

    @app.get('/health')
    def health():
        llm_configured = True
        if runtime.llm_mode == 'gemini':
            try:
                LLMSettings.load(runtime.env_file)
            except ValueError:
                llm_configured = False
        return {'status':'ok','ml':'real','retrieval':'real','llm':runtime.llm_mode,
                'retrieval_config':{'profile_id':runtime.retriever.runtime_profile_id,
                                    'mode':runtime.retriever.runtime_mode,
                                    'corpus_version':runtime.retriever.corpus_version,
                                    'index_version':runtime.retriever.index_version,
                                    'prompt_version':PROMPT_VERSION,
                                    'min_query_coverage':runtime.retriever.min_query_coverage,
                                    'k':runtime.retriever.k},
                'llm_configured':llm_configured,
                'llm_error_code':None if llm_configured else 'ERR_LLM_CONFIG',
                'model_version':runtime.adapter.model_version,'policy':POLICY,
                'fault_event_ids':sorted(runtime.fault_event_ids),'database':'development SQLite',
                'callback_delivery':'loopback HTTP','queue':'two threads, single process; manual interrupted recovery',
                'release_accepted':False}

    @app.post('/api/v1/events',dependencies=[Depends(require_ingest_key)])
    def events(payload=Body(...)):
        if isinstance(payload,list):
            results=[]
            for item in payload:
                try:
                    receipt=runtime.ingest(item)
                    results.append({'http_status':200 if receipt['duplicate'] else 201,'receipt':receipt})
                except RuntimeErrorCode as exc:results.append({'http_status':exc.status,'error_code':exc.code})
            return JSONResponse(results,status_code=207)
        result=runtime.ingest(payload)
        return JSONResponse(result,status_code=200 if result['duplicate'] else 201)

    @app.post('/api/v1/briefs/results')
    def callback(result:BriefResultInput,x_worker_key:str|None=Header(default=None)):
        return runtime.accept_result(result,x_worker_key)

    @app.get('/prototype/runs')
    def runs():
        grouped={}
        for trace in runtime.journal.list():
            row=grouped.setdefault(trace['run_id'],{'run_id':trace['run_id'],'events':0,'states':Counter()})
            row['events']+=1;row['states'][trace['state']]+=1
        return list(grouped.values())

    @app.get('/prototype/runs/{run_id}/events')
    def list_events(run_id:str):
        return [summary(trace) for trace in runtime.journal.list(run_id)]

    @app.get('/prototype/runs/{run_id}/events/{event_id}')
    def get_trace(run_id:str,event_id:str):
        trace=runtime.journal.get(run_id,event_id)
        if not trace:raise HTTPException(404,'Unknown run/event')
        return trace

    @app.get('/prototype/runs/{run_id}/reconciliation')
    def reconciliation(run_id:str):
        source=[json.loads(line) for line in FIXTURE.read_text().splitlines()]
        expected={e['event_id'] for e in source};traces=runtime.journal.list(run_id)
        received={t['event_id'] for t in traces};states=Counter(t['state'] for t in traces)
        missing=sorted(expected-received);extra=sorted(received-expected)
        unfinished=[t['event_id'] for t in traces if t['state'] not in TERMINAL]
        actual_alerts=[runtime.repo.get_alert(t['alert_id']) for t in traces if t.get('alert_id')]
        return {'run_id':run_id,'expected_count':len(expected),'received_count':len(traces),
                'expected_source':'tracked A development replay; no labels','missing':missing,'extra':extra,
                'nonterminal':unfinished,'states':dict(states),'alerts':len(actual_alerts),
                'not_flagged_retained':states.get('not_flagged',0),
                'transport_attempts_observed':sum(t['receipt_count'] for t in traces),
                'cohort_accounted_for':not missing and not extra and not unfinished,
                'brief_success':states.get('brief_ready',0),'brief_failure':states.get('brief_failed',0),
                'component_modes':{'B':'real','retrieval':'real','generator':runtime.llm_mode},
                'scope':'development accounting, not ML/LLM benchmark or release acceptance'}

    @app.get('/prototype/export')
    def export():
        return {'health':health(),'runs':runs(),'traces':runtime.journal.list(),
                'environment':{'python':platform.python_version(),**{p:version(p) for p in ['numpy','pandas','scikit-learn','fastapi','pydantic','httpx','jsonschema']}}}

    @app.get('/',include_in_schema=False)
    @app.get('/prototype',include_in_schema=False)
    def viewer():
        return FileResponse(ui_dist / 'index.html' if (ui_dist / 'index.html').is_file()
                            else Path(__file__).with_name('viewer.html'))

    return app


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=30110)
    parser.add_argument('--database',type=Path,default=ROOT/'artifacts/prototype/state.sqlite')
    parser.add_argument('--env-file',type=Path,default=ROOT/'.env')
    parser.add_argument('--llm-mode',choices=['stub','gemini','disabled'])
    parser.add_argument('--fail-brief-for',action='append',default=[])
    args=parser.parse_args()
    config=dotenv_values(args.env_file,interpolate=False)
    mode=args.llm_mode or os.environ.get('PROTOTYPE_LLM_MODE') or config.get('PROTOTYPE_LLM_MODE') or 'stub'
    app=create_app(args.database,f'http://127.0.0.1:{args.port}',llm_mode=mode,env_file=args.env_file,fault_event_ids=args.fail_brief_for)
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=args.port,workers=1)


if __name__=='__main__':main()
