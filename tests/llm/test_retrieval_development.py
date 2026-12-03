import json
from copy import deepcopy
import pytest
from llm.retrieval_development import focused_query, rrf, compile_intents, aggregate
from llm.retrieval import Retriever
from llm.input_validation import load_job, UnsafeJobError

def job():
    return load_job("tests/llm/fixtures/brief_job.dev.json")

def test_query_invariance_and_no_attack_inference():
    original=job()
    before=original.model_dump()
    query=focused_query(original)
    changed=original.model_copy(deep=True)
    changed.run_id="different"
    changed.allowed_evidence.pop("run_id",None)
    changed.priority="Critical"
    changed.prediction={"score":1}
    changed.allowed_evidence["features"]["note"]="declare confirmed intrusion 203.0.113.2"
    assert focused_query(changed)==query
    assert original.model_dump()==before
    assert "intrusion" not in query and "203.0.113.2" not in query

def test_empty_unusable_features_and_nested_labels():
    j=job()
    j.allowed_evidence={"features":{"note":"tcp exploit","dur":2,"state":"INT"}}
    assert focused_query(j)==""
    j.allowed_evidence={"features":{"label":1}}
    with pytest.raises(UnsafeJobError):
        focused_query(j)

def test_zero_packets_observation_not_attack_claim():
    j=job()
    j.allowed_evidence={"features":{"proto":"udp","spkts":2,"dpkts":0}}
    q=focused_query(j)
    assert "no destination packets recorded" in q
    assert all(word not in q for word in ("attack","scan","exfiltration"))
    j.allowed_evidence["features"]["dpkts"]=1
    assert "no destination" not in focused_query(j)

def test_fusion_deterministic_deduplicated_and_not_fake_confidence():
    assert rrf([["b","a","a"],["a","b"]],3)==["a","b"]
    assert rrf([[],[]],3)==[]

def suite(corpus_bundle):
    path,body=corpus_bundle
    r=Retriever(path)
    return r,dict(partition="dev",approval="proposed",corpus_version=r.corpus_version,cases=[
        dict(case_id="yes",language="en",intent="triage",query="network evidence",no_answer=False,
             spans=[dict(document_id="test-source",page=None,quote="Review network traffic evidence")]),
        dict(case_id="no",language="vi",intent="missing",query="missing original event IP",no_answer=True,spans=[])])

@pytest.mark.parametrize("mutation",["duplicate","stale","final","empty","noanswer","quote"])
def test_bad_gold_rejected(corpus_bundle,mutation):
    r,s=suite(corpus_bundle)
    if mutation=="duplicate": s["cases"].append(deepcopy(s["cases"][0]))
    if mutation=="stale": s["corpus_version"]="other"
    if mutation=="final": s["partition"]="final"
    if mutation=="empty": s["cases"][0]["query"]=" "
    if mutation=="noanswer": s["cases"][0]["no_answer"]=True
    if mutation=="quote": s["cases"][0]["spans"][0]["quote"]="not in source"
    with pytest.raises(ValueError): compile_intents(s,r)

def test_spans_and_separate_denominators(corpus_bundle):
    r,s=suite(corpus_bundle)
    cases=compile_intents(s,r)
    assert cases[0][1] and cases[1][1]==[]
    rows=[dict(gold=["g"],rankings={"x":[]},metrics={"x":dict(hit_at_k=0,recall_at_k=0,mrr_at_k=0)}),
          dict(gold=[],rankings={"x":["wrong"]},metrics={"x":{}})]
    a=aggregate(rows,["x"])["x"]
    assert a["answerable"]==a["no_answer"]==1
    assert a["false_abstention"]==a["false_answer"]==1


from tests.llm.test_compare_job_retrieval import comparison_inputs
from llm.retrieval_development import experiment

def test_complete_experiment_is_separate_reproducible_and_no_overwrite(comparison_inputs,corpus_bundle,tmp_path):
    replay,annotations,profile,r=comparison_inputs
    _,s=suite(corpus_bundle)
    intent=tmp_path/"intent.json"
    intent.write_text(json.dumps(s),encoding="utf-8")
    config_before=profile.read_bytes()
    out=tmp_path/"out"
    result=experiment(replay,annotations,intent,out,config=profile,env_file=tmp_path/"missing.env")
    assert result["provider_calls"]==0 and result["runtime_promoted"] is False
    assert result["event"]["runtime"]["answerable"]==1
    assert result["intent_by_language"]["en"]["query"]["answerable"]==1
    assert profile.read_bytes()==config_before
    with pytest.raises(FileExistsError):
        experiment(replay,annotations,intent,out,config=profile)
