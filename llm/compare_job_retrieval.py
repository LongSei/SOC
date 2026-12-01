"""So retrieval trên Event-derived BriefJob dev; không gọi ML/LLM hoặc ghi state C."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

from llm.corpus_build import read_json
from llm.evaluate import retrieval_metrics
from llm.input_validation import validate_job
from llm.retrieval import tokens, query_for_features
from llm.runtime_config import runtime_retriever


def compile_cases(replay_path, annotations, retriever):
    if annotations.get("partition") != "dev" or annotations.get("corpus_version") != retriever.corpus_version:
        raise ValueError("Cần annotations dev pin đúng corpus")
    events = [json.loads(line) for line in Path(replay_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    by_id = {}
    for event in events:
        # Kiểm toàn bộ input, kể cả field không dùng ở projection.
        validate_job(dict(job_id="preflight", alert_id="preflight", run_id=event["run_id"],
                          event_id=event["event_id"], allowed_evidence=event, prediction={}, priority="Unscored"))
        key = (event["run_id"], event["event_id"])
        if key in by_id:
            raise ValueError("Duplicate Event identity")
        by_id[key] = event
    cases, seen = [], set()
    for case in annotations["cases"]:
        if not case.get("case_id") or case["case_id"] in seen:
            raise ValueError("Duplicate/missing case ID")
        seen.add(case["case_id"])
        event = by_id[(case["run_id"], case["event_id"])]
        features = deepcopy(event["features"])
        if "feature_keys" in case:
            if len(set(case["feature_keys"])) != len(case["feature_keys"]) or not set(case["feature_keys"]) <= features.keys():
                raise ValueError("Invalid projection")
            features = {key: features[key] for key in case["feature_keys"]}
        # Prediction/priority chỉ là fixture chưa chấm, không giả là kết quả B/C.
        job = validate_job(dict(job_id="query-dev-" + case["case_id"], alert_id="query-dev-" + case["case_id"],
                                run_id=event["run_id"], event_id=event["event_id"],
                                allowed_evidence=dict(features=features), prediction={}, priority="Unscored"))
        gold = set()
        for span in case["spans"]:
            if not isinstance(span.get("quote"), str) or not span["quote"].strip():
                raise ValueError("Empty gold quote")
            matches = [c["source_id"] for c in retriever._chunks.values()
                       if c["document_id"] == span["document_id"] and c["page"] == span["page"]
                       and span["quote"] in c["text"]]
            if not matches:
                raise ValueError("Gold span missing: " + case["case_id"])
            gold.update(matches)
        if type(case.get("no_answer")) is not bool or bool(gold) == case["no_answer"]:
            raise ValueError("Gold/no-answer inconsistent")
        cases.append((case, job, sorted(gold)))
    if not cases or not any(gold for _, _, gold in cases) or not any(not gold for _, _, gold in cases):
        raise ValueError("Cần cả answerable và no-answer cases")
    return cases


def compare(replay_path, annotations_path, output_dir, *, env_file=None, config_path=None):
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError("Dùng output directory mới")
    kwargs = dict(config_path=config_path)
    if env_file is not None:
        kwargs["env_file"] = env_file
    runtime = runtime_retriever(**kwargs)
    if not runtime.built:
        raise ValueError("Comparison cần source corpus")
    annotations = read_json(annotations_path)
    ks = annotations["k_candidates"]
    if not ks or any(type(k) is not int or not 1 <= k <= 10 for k in ks) or ks != sorted(set(ks)) or runtime.k not in ks:
        raise ValueError("k candidates phải unique/sorted 1..10 và gồm runtime k")
    targets = annotations["selection_targets"]
    if set(targets) != {"hit_at_k", "recall_at_k", "out_of_scope_abstention"} or any(
        type(v) not in (int, float) or not 0 <= v <= 1 for v in targets.values()
    ):
        raise ValueError("Invalid development selection targets")
    cases = compile_cases(replay_path, annotations, runtime)
    # Cùng passages/BM25 implementation. Baseline tách ảnh hưởng query builder và coverage.
    # Không nạp lại corpus qua path từ config/env: dùng đúng runtime instance đã kiểm.
    from copy import copy
    bm25_baseline = copy(runtime)
    bm25_baseline.min_query_coverage = 0.0
    records = []
    for case, job, gold in cases:
        names = " ".join(sorted(job.allowed_evidence["features"]))
        query = query_for_features(job.allowed_evidence["features"])
        overlap = sorted(((len(tokens(names) & tokens(p.text)), p.source_id) for p in runtime.passages),
                         key=lambda item: (-item[0], item[1]))
        rankings = dict(keyword_feature_names=[sid for score, sid in overlap if score > 0][:max(ks)],
                        bm25_feature_names=[p.source_id for p in bm25_baseline.search(names, max(ks))],
                        bm25_evidence_no_coverage=[p.source_id for p in bm25_baseline.for_job(job, max(ks))],
                        bm25_generic_triage=([p.source_id for p in runtime.search(
                            "incident detection analysis verification evidence triage", max(ks))] if query else []),
                        runtime=[p.source_id for p in runtime.for_job(job, max(ks))])
        assert rankings["runtime"][:runtime.k] == [p.source_id for p in runtime.for_job(job)]
        records.append(dict(case_id=case["case_id"], kind="projection" if "feature_keys" in case else "full-event",
                            query=query, feature_name_query=names, relevant_source_ids=gold,
                            rankings=rankings, metrics={name: {str(k): retrieval_metrics(gold, ranking[:k]) for k in ks}
                                                       for name, ranking in rankings.items()}))
    summary = {}
    for name in records[0]["rankings"]:
        summary[name] = {}
        for k in ks:
            answerable = [r["metrics"][name][str(k)] for r in records if r["relevant_source_ids"]]
            empty = [r["metrics"][name][str(k)] for r in records if not r["relevant_source_ids"]]
            summary[name][str(k)] = {metric: sum(r[metric] for r in answerable) / len(answerable)
                                    for metric in ("hit_at_k", "recall_at_k", "mrr_at_k")}
            summary[name][str(k)]["out_of_scope_abstention"] = sum(r["abstained"] for r in empty) / len(empty)
            summary[name][str(k)]["counts"] = dict(answerable=len(answerable), hit=sum(r["hit_at_k"] for r in answerable),
                no_answer=len(empty), correct_abstention=sum(r["abstained"] for r in empty),
                false_abstention=sum(r["abstained"] for r in answerable))
    qualifying = [k for k in ks if all(summary["runtime"][str(k)][m] >= t for m, t in targets.items())]
    result = dict(status="measured", cases=len(records), answerable=sum(bool(r["relevant_source_ids"]) for r in records),
                  no_answer=sum(not r["relevant_source_ids"] for r in records),
                  unique_runtime_queries=len({r["query"] for r in records}), metrics=summary,
                  recommended_k=min(qualifying) if qualifying else None, current_runtime_k=runtime.k,
                  selection_targets=targets, provider_attempts=0, main_benchmark="blocked: DEC03 chưa chốt",
                  limitations=["Gold do agent soạn trước ranking, chưa review độc lập; chỉ development.",
                               "Events/projections tương quan và có query trùng; không phải independent samples.",
                               "Gold chỉ đánh giá general triage, không xác nhận mapping UNSW/Zeek hoặc nguyên nhân tấn công.",
                               "BriefJob fixture có prediction rỗng/Unscored, không phải inference B hoặc live dispatch C.",
                               "Không đổi runtime k tự động; recommendation cần review, không đổi target để đạt."])
    protocol = dict(annotations=annotations, runtime_profile_id=runtime.runtime_profile_id,
                    runtime_config=dict(k=runtime.k, min_query_coverage=runtime.min_query_coverage),
                    corpus_version=runtime.corpus_version, index_version=runtime.index_version,
                    code_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                    dirty=bool(subprocess.check_output(["git", "status", "--porcelain"], text=True).strip()),
                    input_hashes={str(p): hashlib.sha256(Path(p).read_bytes()).hexdigest()
                                  for p in (replay_path, annotations_path)},
                    source_hashes={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(__file__).parent.glob("*.py")},
                    systems={"keyword_feature_names": "token overlap trên source chunks, tên feature, coverage0",
                             "bm25_feature_names": "BM25 cùng corpus, tên feature, coverage0",
                             "bm25_evidence_no_coverage": "query builder hiện tại + BM25, coverage0",
                             "bm25_generic_triage": "query triage cố định, coverage runtime; bỏ query khi evidence không được hỗ trợ",
                             "runtime": "for_job thực, coverage và k từ profile đã pin"})
    output.mkdir(parents=True)
    for name, body in (("protocol", protocol), ("cases", records), ("summary", result)):
        (output / (name + ".json")).write_bytes((json.dumps(body, ensure_ascii=False, indent=2) + "\n").encode())
    return result


def main():
    parser = argparse.ArgumentParser(description="So retrieval trên Event-derived BriefJob development, zero API")
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--retrieval-config", type=Path)
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    result = compare(args.replay, args.annotations, args.output_dir, config_path=args.retrieval_config, env_file=args.env_file)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
