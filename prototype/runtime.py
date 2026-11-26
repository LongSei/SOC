"""Wiring prototype: B thật; repository/dispatcher C thật; worker/retrieval D thật.

Generator stub ghi nhãn rõ; không giả rằng đã gọi Gemini. C là writer state.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import hmac
import http.client
import json
from pathlib import Path
import secrets
import threading
import time
import uuid

import httpx
from jsonschema import Draft202012Validator

from app.backend.core.database import init_db
from app.backend.models.contracts import BriefJob, BriefResultInput, BriefStatus, EventInput, PredictionResult, PriorityLevel
from app.backend.repositories.db import SOCRepository
from app.backend.services.brief_dispatcher import BriefDispatcher
from llm.config import Settings as LLMSettings
from llm.gemini import GenerationError, GeminiGenerator
from llm.prompt import PROMPT_VERSION
from llm.runtime_config import runtime_retriever
from llm.worker import BriefWorker
from ml.adapter import PredictionAdapter
from prototype.state import Journal, canonical, digest

ROOT=Path(__file__).resolve().parents[1]
POLICY={'version':'prototype-binary-review-v1','binary_threshold_source':'unchanged B bundle metadata',
        'flagged_outcome':'Review Required','high_priority_threshold':None,
        'status':'development; High Priority disabled pending validated policy; no benchmark acceptance'}


class RuntimeErrorCode(Exception):
    def __init__(self,status,code):
        self.status,self.code=status,code
        super().__init__(code)


class StubGenerator:
    model_version='prototype-deterministic-stub-v1'

    def generate(self,payload):
        data=json.loads(payload)
        items=data['allowed_checklist_items'][:2]
        references=list(dict.fromkeys(item.rsplit('[',1)[1].rstrip(']') for item in items))
        return json.dumps(dict(
            summary='Brief development tạo bằng stub xác định từ evidence và các bước xác minh được retrieve; chưa gọi LLM thật.',
            checklist=items,source_references=references,
            uncertainty='Chưa có ngữ cảnh điều tra đầy đủ; đây là corpus development và generator stub, không xác nhận xâm nhập.'),ensure_ascii=False)


class FaultGenerator:
    model_version='prototype-fault-injection-v1'

    def generate(self,payload):
        raise GenerationError('ERR_LLM_TIMEOUT_INJECTED')


class GuardedGenerator:
    def __init__(self,generator,journal,key,mode):
        self.generator,self.journal,self.key,self.mode=generator,journal,key,mode
        self.model_version=generator.model_version

    def generate(self,payload):
        self.journal.start(self.key,'brief',json.loads(payload),self.mode)
        try:
            return self.generator.generate(payload)
        except http.client.IncompleteRead:
            raise GenerationError('ERR_LLM_TRUNCATED_HTTP') from None


class Runtime:
    def __init__(self,db_path,base_url,*,llm_mode='stub',env_file=None,adapter=None,generator=None,worker_delay=0,fault_event_ids=()):
        if llm_mode not in {'stub','gemini','disabled'}: raise ValueError('Invalid LLM mode')
        retriever=runtime_retriever(Path(env_file or ROOT/'.env'))
        self.path=str(Path(db_path).resolve())
        Path(self.path).parent.mkdir(parents=True,exist_ok=True)
        init_db(self.path)
        self.journal=Journal(self.path);self.repo=SOCRepository(self.path)
        self.adapter=adapter or PredictionAdapter();self.retriever=retriever;self.dispatcher=BriefDispatcher()
        self.llm_mode=llm_mode;self.env_file=Path(env_file or ROOT/'.env');self.base_url=base_url.rstrip('/')
        self.generator_override=generator;self.worker_delay=worker_delay
        self.fault_event_ids=set(fault_event_ids)
        self.callback_key=secrets.token_urlsafe(32);self.lock=threading.RLock();self.executor=ThreadPoolExecutor(max_workers=2)
        self.delivery=None  # Test-only injection; live always uses actual loopback HTTP callback.
        for row in self.journal.unfinished_jobs():
            job=BriefJob.model_validate_json(row['body']);key=(job.run_id,job.event_id)
            self.journal.set_job(job.job_id,'interrupted')
            self.repo.update_alert_brief_status(job.alert_id,BriefStatus.FAILED)
            self.journal.finish(key,'brief',{'error_code':'ERR_WORKER_INTERRUPTED'},'failure','ERR_WORKER_INTERRUPTED')
            self.journal.skip(key,['callback'],'process restart; manual recovery needed, no blind LLM retry')
            self.set_state(key,'interrupted')
        for trace in self.journal.list():
            if trace['state']=='processing':
                self.set_state((trace['run_id'],trace['event_id']),'interrupted',recovery_note='Incomplete ingestion after restart; manual recovery, no fabricated success')

    def set_state(self,key,state,**values):
        self.journal.mutate(key,lambda body:body.update(state=state,**values))

    def receipt(self,key,duplicate=False):
        body=self.journal.get(*key)
        result={k:body.get(k) for k in ['run_id','event_id','state','outcome','payload_sha256']}
        result['duplicate']=duplicate
        if body.get('alert_id'):
            alert=self.repo.get_alert(body['alert_id'])
            result.update(alert_id=alert.alert_id,brief_status=alert.brief_status.value)
        return result

    def ingest(self,raw):
        key=(raw.get('run_id'),raw.get('event_id')) if isinstance(raw,dict) else (None,None)
        key=tuple(value if isinstance(value,str) and 0<len(value)<=120 else 'invalid-'+uuid.uuid4().hex[:12] for value in key)
        try:canonical(raw)
        except (ValueError,TypeError):raise RuntimeErrorCode(422,'NON_FINITE_OR_INVALID_JSON') from None
        with self.lock:
            status=self.journal.begin(raw,key)
            if status=='conflict':raise RuntimeErrorCode(409,'EVENT_PAYLOAD_CONFLICT')
            if status=='duplicate':
                self.journal.mutate(key,lambda body:body.update(receipt_count=body['receipt_count']+1))
                prior=self.journal.get(*key)
                if prior['state']=='rejected':raise RuntimeErrorCode(422,'INVALID_EVENT')
                return self.receipt(key,True)
            self.journal.start(key,'replay',{'transport':'HTTP received by C; sender proof in simulator report'},'real-http')
            self.journal.finish(key,'replay',raw)
            self.journal.start(key,'ingest',raw)
            schema=json.loads((ROOT/'data/fixtures/unsw-v2-development/runtime/event.schema.json').read_text())
            errors=sorted(Draft202012Validator(schema).iter_errors(raw),key=lambda e:str(list(e.absolute_path)))
            if errors:
                self.journal.finish(key,'ingest',{'errors':[{'path':list(e.absolute_path),'rule':e.validator} for e in errors[:8]]},'failure','INVALID_EVENT')
                self.journal.skip(key,['ml','policy','store','retrieval','brief','callback'],'invalid input; no inference')
                self.set_state(key,'rejected',outcome='Invalid')
                raise RuntimeErrorCode(422,'INVALID_EVENT')
            event=EventInput.model_validate(raw)
            self.journal.finish(key,'ingest',event.model_dump())
            self.repo.save_event(event)
            self.journal.start(key,'ml',event.model_dump(),'real-model')
            try:
                output=self.adapter.predict(event.model_dump())
                prediction=PredictionResult.model_validate(output)
                if prediction.run_id!=key[0] or prediction.event_id!=key[1]:raise ValueError('ID mismatch')
                if prediction.status=='success' and (prediction.score is None or prediction.binary_prediction is None):raise ValueError('Missing successful output')
            except Exception:
                output=dict(run_id=key[0],event_id=key[1],status='error',binary_prediction=None,score=None,
                            model_version=getattr(self.adapter,'model_version','unavailable'),preprocessing_version=getattr(self.adapter,'preprocessing_version','unavailable'),
                            feature_schema_version=event.schema_version,error_code='ERR_ML_ADAPTER',score_type='probability')
                prediction=PredictionResult.model_validate(output)
            self.journal.finish(key,'ml',output,'success' if prediction.status=='success' else 'failure',prediction.error_code)
            self.repo.save_prediction(prediction)
            self.journal.start(key,'policy',{'prediction':output,'policy':POLICY},'development-policy')
            if prediction.status!='success':outcome,priority='Unscored',PriorityLevel.UNSCORED
            elif prediction.binary_prediction==0:outcome,priority='Not flagged',None
            else:outcome,priority='Review Required',PriorityLevel.MEDIUM
            decision={'outcome':outcome,'priority':priority.value if priority else None,'policy':POLICY}
            self.journal.finish(key,'policy',decision)
            self.journal.start(key,'store',{'event':event.model_dump(),'prediction':output,'decision':decision})
            if priority is None:
                stored={'event_saved':True,'prediction_saved':True,'outcome':outcome,'alert_created':False}
                self.journal.finish(key,'store',stored)
                self.journal.skip(key,['retrieval','brief','callback'],'Not flagged by binary policy; no BriefJob')
                self.set_state(key,'not_flagged',outcome=outcome,prediction=output)
            else:
                alert=self.repo.save_alert('alt-'+uuid.uuid4().hex[:12],*key,priority,prediction.score,POLICY['version'])
                if outcome=='Unscored':
                    self.journal.finish(key,'store',{'alert':alert.model_dump(mode='json'),'job':None})
                    self.journal.skip(key,['retrieval','brief','callback'],'ML error; Unscored alert retained, no detection claim')
                    self.set_state(key,'unscored',outcome=outcome,prediction=output,alert_id=alert.alert_id)
                else:
                    job=self.dispatcher.create_job(alert,event,prediction)
                    self.repo.save_brief_job(job);self.journal.put_job(job)
                    self.journal.finish(key,'store',{'alert':self.repo.get_alert(alert.alert_id).model_dump(mode='json'),'job':job.model_dump()})
                    self.set_state(key,'brief_pending',outcome=outcome,prediction=output,alert_id=alert.alert_id,job_id=job.job_id)
                    self.executor.submit(self.process_job,job)
            self.repo.record_audit('PROTOTYPE_EVENT_INGESTED',event.event_id,'prototype-runtime',{'run_id':key[0],'event_id':key[1],'outcome':outcome})
            return self.receipt(key)

    def failure(self,job,code,model):
        return BriefResultInput(job_id=job.job_id,run_id=job.run_id,event_id=job.event_id,alert_id=job.alert_id,
            status='failure',summary='Không tạo được brief hợp lệ; alert vẫn tồn tại.',checklist=[],source_references=[],
            uncertainty='Lần xử lý thất bại, không có kết luận điều tra.',error_code=code,model_version=model,
            prompt_version=PROMPT_VERSION,corpus_version=self.retriever.corpus_version,index_version=self.retriever.index_version)

    def process_job(self,job):
        key=(job.run_id,job.event_id)
        with self.lock:
            if self.journal.job(job.job_id)['state']!='pending':return
            self.journal.set_job(job.job_id,'processing')
        self.journal.start(key,'retrieval',job.model_dump(),'real-retrieval')
        try:
            passages=self.retriever.for_job(job)
            self.journal.finish(key,'retrieval',{'passages':[asdict(p) for p in passages],'corpus_version':self.retriever.corpus_version,'index_version':self.retriever.index_version})
            if self.worker_delay:time.sleep(self.worker_delay)
            if self.llm_mode=='disabled':
                self.journal.start(key,'brief',{'job':job.model_dump()},'disabled')
                result=self.failure(job,'ERR_LLM_DISABLED','disabled')
            else:
                try:
                    generator=FaultGenerator() if job.event_id in self.fault_event_ids else (self.generator_override or (StubGenerator() if self.llm_mode=='stub' else GeminiGenerator(LLMSettings.load(self.env_file))))
                except ValueError:
                    self.journal.start(key,'brief',{'job':job.model_dump()},'unconfigured')
                    result=self.failure(job,'ERR_LLM_CONFIG','gemini-not-configured')
                else:
                    guarded=GuardedGenerator(generator,self.journal,key,'fault-injection' if job.event_id in self.fault_event_ids else self.llm_mode)
                    result=BriefWorker(self.retriever,guarded).process(job)
                    # Retrieval/no-guidance failure có thể xảy ra trước khi gọi generator.
                    if next(s for s in self.journal.get(*key)['stages'] if s['id']=='brief')['status']=='not_started':
                        self.journal.start(key,'brief',{'job':job.model_dump()},self.llm_mode)
            self.journal.finish(key,'brief',result.model_dump(),'success' if result.status=='success' else 'failure',result.error_code)
        except Exception:
            result=self.failure(job,'ERR_WORKER_EXCEPTION','prototype-worker-error')
            self.journal.finish(key,'retrieval',{'error_code':result.error_code},'failure',result.error_code)
            self.journal.start(key,'brief',{},self.llm_mode)
            self.journal.finish(key,'brief',result.model_dump(),'failure',result.error_code)
        self.journal.start(key,'callback',result.model_dump(),'real-http' if self.delivery is None else 'test-delivery')
        try:
            if self.delivery is not None:self.delivery(result)
            else:
                with httpx.Client(trust_env=False,timeout=10) as client:
                    response=client.post(self.base_url+'/api/v1/briefs/results',json=result.model_dump(),headers={'X-Worker-Key':self.callback_key})
                    response.raise_for_status()
        except Exception:
            self.journal.set_job(job.job_id,'delivery_failed')
            self.repo.update_alert_brief_status(job.alert_id,BriefStatus.FAILED)
            self.journal.finish(key,'callback',{'error_code':'ERR_CALLBACK_DELIVERY'},'failure','ERR_CALLBACK_DELIVERY')
            self.set_state(key,'callback_failed')

    def accept_result(self,result,supplied_key):
        if not supplied_key or not hmac.compare_digest(supplied_key,self.callback_key):raise RuntimeErrorCode(401,'WORKER_AUTH_REQUIRED')
        with self.lock:
            row=self.journal.job(result.job_id)
            if not row:raise RuntimeErrorCode(404,'UNKNOWN_JOB')
            job=BriefJob.model_validate_json(row['body'])
            if any(getattr(result,k)!=getattr(job,k) for k in ['run_id','event_id','alert_id']):raise RuntimeErrorCode(409,'JOB_BINDING_MISMATCH')
            if result.schema_version!='1.0.0':raise RuntimeErrorCode(422,'BRIEF_VERSION_MISMATCH')
            if (result.status=='success' and result.error_code is not None) or (result.status=='failure' and not result.error_code):raise RuntimeErrorCode(422,'BRIEF_STATUS_MISMATCH')
            hashed=digest(result.model_dump())
            if row['state']=='delivered':
                if row['result_hash']==hashed:return {'status':'duplicate','job_id':result.job_id}
                raise RuntimeErrorCode(409,'BRIEF_RESULT_CONFLICT')
            if row['state']!='processing':raise RuntimeErrorCode(409,'STALE_JOB_RESULT')
            self.repo.save_brief_result(result)
            self.journal.set_job(result.job_id,'delivered',hashed)
            key=(result.run_id,result.event_id)
            alert=self.repo.get_alert(result.alert_id)
            self.journal.finish(key,'callback',{'http_status':200,'alert':alert.model_dump(mode='json'),'brief':self.repo.get_brief_for_alert(result.alert_id)})
            self.set_state(key,'brief_ready' if result.status=='success' else 'brief_failed')
            return {'status':'stored','job_id':result.job_id,'brief_status':alert.brief_status.value}

    def close(self):
        self.executor.shutdown(wait=True,cancel_futures=True)
