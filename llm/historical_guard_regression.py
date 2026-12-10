"""Replay raw history into saved contexts; no query, API, or replacement Brief."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from llm.input_validation import validate_job
from llm.prompt import GeneratedBrief
from llm.retrieval import RetrievedPassage
from llm.worker import BriefWorker, summary_context

ROOT = Path(__file__).resolve().parents[1]
BASE = "a5a776f"
RUN = ROOT / "artifacts/issue33-flash-lite-20261130"
AUDIT = ROOT / "artifacts/role-d-validator-audit-20261203"
DISCLAIMER = "Corpus nguồn đã pin phiên bản; chưa thay playbook chung hoặc review ngữ nghĩa. "

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def historical_worker():
    namespaces = {}
    for name in ("factuality", "quality", "worker"):
        blob = subprocess.check_output(["git", "show", BASE+":llm/"+name+".py"], cwd=ROOT)
        ns = {"__name__": "historical_"+name}
        exec(compile(blob.decode(), "git:"+BASE+":llm/"+name+".py", "exec"), ns)
        namespaces[name] = ns
    namespaces["quality"]["validate_explicit_facts"] = namespaces["factuality"]["validate_explicit_facts"]
    namespaces["worker"]["validate_quality"] = namespaces["quality"]["validate_quality"]
    namespaces["worker"]["PROMPT_VERSION"] = "source-brief-v7"
    return namespaces["worker"]["BriefWorker"]

def evaluate():
    material = read(RUN/"combined-human-review/review-material.json")
    ledger = {r["case_id"]:r for r in read(RUN/"combined/cases.json")}
    corpus_path = ROOT/"artifacts/corpus/builds/public-pdfs-reviewed-v1/corpus.json"
    corpus = read(corpus_path)
    chunks = {r["source_id"]:r for r in corpus["chunks"]}
    assert len(material) == 12 and len(chunks) == 122 and len(corpus["documents"]) == 3
    paths = [RUN/"combined-human-review/review-material.json", RUN/"combined/cases.json",
             RUN/"combined/protocol.json", corpus_path, AUDIT/"verification-final.json",
             ROOT/"artifacts/issue33-model-retry-20261130/responses/0001.json"]
    paths += sorted((RUN/"responses").glob("*.json"))
    protected = {p.relative_to(ROOT).as_posix():sha(p) for p in paths}
    # Preserve all previous audit/baseline artifacts; changed runtime source is versioned separately.
    for path,digest in read(AUDIT/"verification.json")["protected_hashes"].items():
        if path.startswith("artifacts/"):
            assert sha(ROOT/path) == digest,path
    for path,digest in read(AUDIT/"verification-final.json")["files_sha256"].items():
        assert sha(AUDIT/path) == digest,path
    mapping = dict(zip(
        ["flow-2","flow-3","flow-4","partial-evidence","replay-time-not-original",
         "untrusted-note","not-flagged-context","unscored-context"],
        sorted((RUN/"responses").glob("*.json"))))
    assert len(mapping) == 8
    mapping["flow-1"] = ROOT/"artifacts/issue33-model-retry-20261130/responses/0001.json"
    Before = historical_worker()
    class SavedGenerator:
        model_version = "gemini-3.5-flash-lite"
        def __init__(self, raw):
            self.raw,self.calls=raw,0
        def generate(self, payload):
            self.calls+=1
            assert self.raw is not None
            return self.raw
    class SavedContext:
        disclaimer=DISCLAIMER
        def __init__(self, old, passages):
            self.corpus_version,self.index_version=old["corpus_version"],old["index_version"]
            self.passages=passages
        def for_job(self, job):
            return self.passages

    results=[]
    for c in material:
        cid,old=c["case_id"],c["result"]
        assert c["input"]==ledger[cid]["input"] and old==ledger[cid].get("result")
        job=validate_job(c["input"])
        row=dict(case_id=cid,approval=False)
        raw=None
        if cid in mapping:
            raw=read(mapping[cid])["raw_response"]
            brief=GeneratedBrief.model_validate_json(raw)
            assert old["summary"]==summary_context(job, legacy=True)+" "+brief.summary.strip()
            assert old["uncertainty"]==DISCLAIMER+brief.uncertainty
            assert old["checklist"]==brief.checklist and old["source_references"]==brief.source_references
            row["raw_path"]=mapping[cid].relative_to(ROOT).as_posix()
        if cid in ("flow-1","flow-5"):
            row.update(before="unresolved",after="unresolved",
                reason="missing historical context" if cid=="flow-1" else "not_run; no raw")
            results.append(row)
            continue
        ids=ledger[cid]["retrieved_source_ids"]
        passages=[]
        for sid in ids:
            chunk=chunks[sid]
            assert hashlib.sha256(chunk["text"].encode()).hexdigest()==chunk["text_sha256"]
            passages.append(RetrievedPassage(sid,chunk["text"],0.0,
                dict(document_id=chunk["document_id"]),tuple(chunk["guidance"])))
        for label,Worker in (("before",Before),("after",BriefWorker)):
            generator=SavedGenerator(raw)
            result=Worker(SavedContext(old,passages),generator).process(job)
            assert generator.calls == (1 if ids else 0)
            row[label]=result.status
            row[label+"_error"]=result.error_code
            row[label+"_prompt"]=result.prompt_version
        row["expected_after_error"]={"flow-2":"ERR_LLM_DUPLICATE_STEP",
            "flow-3":"ERR_LLM_PROTOCOL_ASSERTION",
            "unscored-context":"ERR_LLM_PREDICTION_STATE_ASSERTION",
            "no-query-evidence":"ERR_RETRIEVAL_NO_EVIDENCE",
            "note-only-no-evidence":"ERR_RETRIEVAL_NO_EVIDENCE"}.get(cid)
        assert row["after_error"]==row["expected_after_error"],row
        results.append(row)
    assert all(sha(ROOT/path)==digest for path,digest in protected.items())
    return dict(status="development_provisional",assessment_kind="AI-assisted",approval=False,
        baseline_commit=BASE,code_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
        provider_calls=0,retrieval_search_calls=0,protected_hashes=protected,cases=results,
        limitations=["Replay existing v7 raw outputs; does not measure v8 generation quality",
                     "Context uses saved IDs and pinned text; transport score0 is placeholder, not reconstructed ranking",
                     "No full historical request bytes; flow1 unresolved; flow5 not_run",
                     "Before: pinned worker/quality/factuality with current identical GeneratedBrief schema and shared dependencies"])

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():
        raise ValueError("Output must be new")
    report=evaluate()
    with args.output.open("x",encoding="utf8",newline="\n") as f:
        json.dump(report,f,ensure_ascii=False,indent=2);f.write("\n")
    print(json.dumps(report["cases"],ensure_ascii=False))

if __name__=="__main__":
    main()
