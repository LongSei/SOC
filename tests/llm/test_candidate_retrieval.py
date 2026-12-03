import json
from collections import Counter
from copy import deepcopy

import pytest

from llm.candidate_retrieval import (validate_candidate, score_ranking, aggregate,
                                    evaluate_candidate, load_reference, METRICS, SYSTEMS)
from llm.event_relevance_review import event_review
from llm.retrieval import Retriever
from llm.retrieval_development import main
from tests.llm.test_event_relevance_review import inputs
from tests.llm.test_compare_job_retrieval import comparison_inputs


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def candidate_files(comparison_inputs, tmp_path):
    from llm.candidate_retrieval import digest
    events, rows, retriever = inputs(comparison_inputs)
    original = event_review(events, rows, retriever)
    folder = tmp_path / "inputs"
    folder.mkdir()
    original_path, candidate_path = folder/"event-review.json", folder/"candidate.json"
    write(original_path, original)
    cases = []
    for c in original["cases"]:
        reviews = []
        if not c["no_answer"]:
            for i, passage in enumerate(retriever.passages):
                source = retriever.resolve(passage.source_id)
                label = "event_specific" if i == 0 else "general_triage" if i == 1 else "insufficient_context"
                reviews.append(dict(case_id=c["case_id"], source_id=passage.source_id,
                    document_id=source["document_id"], page=source["page"], corpus_index=i,
                    text_sha256=digest(source["text"].encode()), source_quote=source["text"][:30],
                    rationale="Synthetic test only", proposed_relevance=label,
                    knowledge_priority="core" if i == 0 else "supporting" if i == 1 else None,
                    supporting_feature_keys=["proto"] if i == 0 else [],
                    missing_context=["logs"] if i >= 2 else []))
        core = [r["source_id"] for r in reviews if r["knowledge_priority"] == "core"]
        supporting = [r["source_id"] for r in reviews if r["knowledge_priority"] == "supporting"]
        cases.append(dict(case_id=c["case_id"], event_id=c["event_id"], projection=c["projection"],
            features=deepcopy(c["features"]), queries=deepcopy(c["queries"]),
            original_proposed_gold=c["proposed_gold"],
            answerability="proposed_abstain_for_event_specific_query" if c["no_answer"] else "proposed_answerable",
            core_gold_candidate=core, supporting_gold_candidate=supporting, broad_gold_candidate=core+supporting,
            event_specific_gold_candidate=core, reviews=reviews,
            summary=dict(Counter(r["proposed_relevance"] for r in reviews)),
            saved_rankings={s:["FAKE_SAVED_SOURCE_MUST_NEVER_BE_USED"] for s in SYSTEMS},
            diagnostics={"fake_metrics": 1000000}))
    candidate = dict(format_version=1, status="candidate_pending_review", approval=False, partition="dev", k=3,
        corpus_version=retriever.corpus_version, index_version=retriever.index_version,
        packet_sha256_claimed_by_original_review=digest(original_path.read_bytes()),
        case_count=2,answerable_candidate_count=1,no_answer_candidate_count=1,
        review_pair_count=sum(len(c["reviews"]) for c in cases),pooled_pair_count=len(original["reviews"]),
        macro_metrics_provisional={"runtime":"WRONG_SAVED_METRICS_IGNORED"},cases=cases)
    write(candidate_path, candidate)
    return candidate_path, original_path, retriever, comparison_inputs[2], comparison_inputs[0]


def qrels(no_answer=False):
    return dict(no_answer=no_answer,broad={"a","b","c"},core={"a","b"},
                event_specific={"c"},unresolved={"u"})


def test_metrics_have_independent_hand_calculated_denominators():
    m=score_ranking(qrels(),["u","x","b"],3)
    assert m["precision_at_k"] == pytest.approx(1/3)
    assert m["recall_at_k"] == pytest.approx(1/3)
    assert m["hit_at_k"] == 1 and m["mrr_at_k"] == pytest.approx(1/3)
    assert m["core_recall_at_k"] == .5 and m["event_specific_hit_at_k"] == 0
    assert m["unresolved_retrieved"] == 1


def test_short_and_empty_rankings_fixed_K_versus_returned():
    m=score_ranking(qrels(),["b"],3)
    assert m["precision_at_k"] == pytest.approx(1/3) and m["precision_returned"] == 1
    m=score_ranking(qrels(),[],3)
    assert m["precision_at_k"] == m["recall_at_k"] == m["mrr_at_k"] == 0
    assert m["precision_returned"] is None and m["abstained"] is True
    no_specific=qrels()
    no_specific["event_specific"]=set()
    assert score_ranking(no_specific,["b"],3)["event_specific_hit_at_k"] is None


def test_noanswer_not_treated_as_negative_chunk_qrels():
    m=score_ranking(qrels(True),["x"],3)
    assert all(m[k] is None for k in METRICS)
    assert m["unjudged_retrieved"] == 1 and m["abstained"] is False


@pytest.mark.parametrize("ranked,k", [(["a","a"],3),(["a","b","c","d"],3),([""],3),([],True),([],0),([],11),([],1.5)])
def test_ranking_or_K_corruption_rejected(ranked,k):
    with pytest.raises(ValueError): score_ranking(qrels(),ranked,k)


def test_macro_keeps_empty_rankings_and_specific_not_applicable():
    a,b=qrels(),qrels()
    b["event_specific"]=set()
    rows=[dict(rankings={s:r for s in SYSTEMS},metrics={s:score_ranking(c,r) for s in SYSTEMS})
          for c,r in ((a,["c"]), (b,[]))]
    m=aggregate(rows)["runtime"]
    assert m["metrics"]["precision_at_k"] == pytest.approx(1/6)
    assert m["metric_case_denominators"]["precision_at_k"] == 2
    assert m["metrics"]["event_specific_hit_at_k"] == 1
    assert m["metric_case_denominators"]["event_specific_hit_at_k"] == 1
    assert m["metric_case_denominators"]["precision_returned"] == 1


@pytest.mark.parametrize("mutation", ["approval","partition","version","K","hash","duplicate-case","missing-case",
    "features","event","projection","scope","original-gold","unknown-source","duplicate-review","missing-review",
    "source-hash","quote","qrel-label","qrel-case","feature","tier-overlap","tier-label","summary","counts"])
def test_bad_candidate_fails_validation(candidate_files,mutation):
    path,original,retriever,_,_=candidate_files
    value=json.loads(path.read_bytes())
    c=value["cases"][0]
    r=c["reviews"][0]
    if mutation=="approval": value["approval"]=True
    if mutation=="partition": value["partition"]="final"
    if mutation=="version": value["format_version"]=True
    if mutation=="K": value["k"]=True
    if mutation=="hash": value["packet_sha256_claimed_by_original_review"]="0"*64
    if mutation=="duplicate-case": value["cases"].append(deepcopy(c))
    if mutation=="missing-case": value["cases"].pop()
    if mutation=="features": c["features"]["proto"]="udp"
    if mutation=="event": c["event_id"]="changed"
    if mutation=="projection": c["projection"]=1
    if mutation=="scope": c["answerability"]="confirmed_no_answer"
    if mutation=="original-gold": c["original_proposed_gold"]=[]
    if mutation=="unknown-source": c["broad_gold_candidate"].append("unknown")
    if mutation=="duplicate-review": c["reviews"].append(deepcopy(r))
    if mutation=="missing-review": c["reviews"].pop()
    if mutation=="source-hash": r["text_sha256"]="0"*64
    if mutation=="quote": r["source_quote"]="invented source quotation"
    if mutation=="qrel-label": r["proposed_relevance"]="approved"
    if mutation=="qrel-case": r["case_id"]="other"
    if mutation=="feature": r["supporting_feature_keys"]=["label"]
    if mutation=="tier-overlap": c["supporting_gold_candidate"].append(c["core_gold_candidate"][0])
    if mutation=="tier-label": r["knowledge_priority"]="supporting"
    if mutation=="summary": c["summary"]={}
    if mutation=="counts": value["review_pair_count"]=0
    with pytest.raises(ValueError): validate_candidate(value,original,retriever)


def test_validation_never_relabels_or_mutates_inputs(candidate_files):
    path,original,retriever,_,_=candidate_files
    value=json.loads(path.read_bytes())
    before=deepcopy(value)
    compiled,report=validate_candidate(value,original,retriever)
    assert value==before
    assert len(compiled)==2 and compiled[1]["no_answer"]
    assert report["approval"] is False and report["counts"]["review_pair_count"]==len(retriever.passages)


def test_fresh_real_BM25_calls_saved_values_ignored_no_overwrite(candidate_files,tmp_path,monkeypatch):
    path,original,retriever,profile,replay=candidate_files
    corpus=profile.parent/"build/corpus.json"
    monkeypatch.setattr("llm.candidate_retrieval.load_reference",lambda _: (retriever,corpus))
    calls=[]
    search=retriever.search
    def tracked(query,k=None):
        calls.append((query,k))
        return search(query,k)
    monkeypatch.setattr(retriever,"search",tracked)
    before={p:p.read_bytes() for p in (path,original,profile,corpus)}
    out=tmp_path/"fresh"
    result=evaluate_candidate(path,original,out,config=profile)
    assert len(calls)==4 and all(k==3 for _,k in calls)
    assert result["rankings_origin"]=="fresh_retriever_calls" and result["approval"] is False
    assert result["no_answer"]["systems"]["runtime"]["abstained"]==1
    text=(out/"cases.json").read_text()
    assert "FAKE_SAVED" not in text and "WRONG_SAVED" not in text
    assert result["case_count"]==2 and result["answerable_cases"]==1
    assert all(p.read_bytes()==raw for p,raw in before.items())
    with pytest.raises(FileExistsError):
        evaluate_candidate(path,original,out,config=profile)
    # A second fresh run must reproduce rankings/metrics, not read the first run.
    second=evaluate_candidate(path,original,tmp_path/"fresh2",config=profile)
    assert second["cohorts"]==result["cohorts"]
    assert (tmp_path/"fresh2/cases.json").read_bytes()==(out/"cases.json").read_bytes()


def test_retrieval_failure_reports_full_roster_not_silent_drop(candidate_files,tmp_path,monkeypatch):
    path,original,retriever,profile,_=candidate_files
    monkeypatch.setattr("llm.candidate_retrieval.load_reference",lambda _: (retriever,profile.parent/"build/corpus.json"))
    monkeypatch.setattr(retriever,"for_job",lambda *a,**k: (_ for _ in ()).throw(ValueError("Synthetic retrieval fault")))
    out=tmp_path/"failed"
    with pytest.raises(ValueError): evaluate_candidate(path,original,out,config=profile)
    result=json.loads((out/"failure.json").read_bytes())
    assert result["scheduled_cases"]==2 and result["completed_cases"]==0
    assert len(result["not_run_case_ids"])==2
    assert not (out/"summary.json").exists()


def test_loader_rejects_fixture_as_production_V1(candidate_files):
    with pytest.raises(ValueError): load_reference(candidate_files[3])


def test_legacy_entrypoint_is_preserved(tmp_path,monkeypatch):
    calls=[]
    monkeypatch.setattr("llm.retrieval_development.experiment",lambda *a,**k: calls.append((a,k)) or {})
    assert main(["--replay","replay","--annotations","a","--intents","i","--output",str(tmp_path/"x")])==0
    assert len(calls)==1 and len(calls[0][0])==4


def test_candidate_entrypoint_uses_adapter(candidate_files,tmp_path,monkeypatch):
    path,original,r,profile,_=candidate_files
    monkeypatch.setattr("llm.candidate_retrieval.load_reference",lambda _: (r,profile.parent/"build/corpus.json"))
    assert main(["--candidate-gold",str(path),"--event-review",str(original),
                 "--config",str(profile),"--output",str(tmp_path/"cli")])==0


@pytest.mark.parametrize("bad", ["duplicate-key","nan","root-list"])
def test_candidate_cli_strict_JSON_rejected_before_output(candidate_files,tmp_path,monkeypatch,bad):
    path,original,r,profile,_=candidate_files
    raw=path.read_text(encoding="utf-8")
    if bad=="duplicate-key": raw=raw.replace('"format_version": 1','"format_version": 1, "format_version": 1',1)
    if bad=="nan": raw=raw.replace('"format_version": 1','"format_version": NaN',1)
    if bad=="root-list": raw="[]"
    path.write_text(raw,encoding="utf-8")
    monkeypatch.setattr("llm.candidate_retrieval.load_reference",lambda _: (r,profile.parent/"build/corpus.json"))
    out=tmp_path/"bad"
    assert main(["--candidate-gold",str(path),"--event-review",str(original),"--config",str(profile),"--output",str(out)])==1
    assert not out.exists()
