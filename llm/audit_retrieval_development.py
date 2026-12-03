"""Đối chiếu retrieval/source runtime offline; không gọi provider hoặc ghi state C."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

from llm.compare_job_retrieval import compile_cases
from llm.corpus_build import read_json
from llm.quality import checklist_candidates
from llm.runtime_config import runtime_retriever


def audit(replay_path, annotations_path, config_path, env_file):
    retriever = runtime_retriever(env_file, config_path)
    cases = compile_cases(replay_path, read_json(annotations_path), retriever)
    rows = []
    for case, job, gold in cases:
        hits = retriever.for_job(job)
        ids = [p.source_id for p in hits]
        changed = deepcopy(job)
        changed.job_id = "audit-other-job"
        changed.alert_id = "audit-other-alert"
        changed.run_id = "audit-other-run"
        changed.event_id = "audit-other-event"
        changed.prediction = {"binary_prediction": 0, "score": 0.123,
                              "model_version": "offline-invariance-probe"}
        changed.priority = "High"
        invariant = ids == [p.source_id for p in retriever.for_job(changed)]
        source_checks = []
        for passage in hits:
            source = retriever.resolve(passage.source_id)
            source_checks.append(source["source_id"] == passage.source_id and
                source["text"] == passage.text and
                hashlib.sha256(source["text"].encode()).hexdigest() == source["text_sha256"] and
                source["document_id"] == passage.metadata["document_id"] and
                tuple(source["guidance"]) == passage.guidance)
        stable = ids == [p.source_id for p in retriever.for_job(job)]
        row = dict(case_id=case["case_id"], answerable=bool(gold), hit_count=len(ids),
                   hit_source_ids=ids, resolved_source_checks=source_checks,
                   metadata_independent=invariant, deterministic=stable,
                   gold_hit=bool(set(ids) & set(gold)) if gold else None,
                   has_supported_guidance=bool(checklist_candidates(hits)),
                   routing_valid=(bool(set(ids) & set(gold)) if gold else not hits))
        row["passed"] = invariant and stable and all(source_checks) and row["routing_valid"] and (
            row["has_supported_guidance"] if gold else True)
        rows.append(row)
    return dict(task_id="v0.3.0-D", mode="development-offline", provider_attempts=0,
                source_hashes={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in Path(__file__).parent.glob("*.py")},
                dirty=bool(subprocess.check_output(["git", "status", "--porcelain"], text=True).strip()),
                source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                runtime_profile_id=retriever.runtime_profile_id, corpus_version=retriever.corpus_version,
                index_version=retriever.index_version, k=retriever.k,
                min_query_coverage=retriever.min_query_coverage,
                input_hashes={str(p): hashlib.sha256(Path(p).read_bytes()).hexdigest()
                              for p in (replay_path, annotations_path, config_path)},
                cases=rows, status="PASS" if all(r["passed"] for r in rows) else "FAIL",
                limitation="Chỉ kiểm đường đi/source consistency; gold agent chưa A duyệt; không semantic/acceptance.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--retrieval-config", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.replay, args.annotations, args.retrieval_config, args.env_file)
    with args.output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    if result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
