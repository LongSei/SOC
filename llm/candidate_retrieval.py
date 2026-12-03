"""Adapter Golden Set candidate -> retrieval mới; không sửa query/BM25 hoặc nhãn."""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import inspect
import json
import os
import sys
from pathlib import Path
import subprocess

from llm.input_validation import validate_job
from llm.prompt import PROMPT_VERSION
from llm.relevance_feedback import LABELS, read_packet, strict_json, text
from llm.retrieval import Retriever, query_for_features, bm25_tokens
from llm.retrieval_development import focused_query, GENERIC
from llm.runtime_config import RetrievalProfile, DEFAULT_PROFILE

VERSION = "candidate-retrieval-evaluation-v1"
CORPUS_V1 = "source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2"
INDEX_V1 = "bm25-v1:bdde7901b6efcc3e"
METRICS = ("precision_at_k", "recall_at_k", "hit_at_k", "mrr_at_k",
           "core_recall_at_k", "event_specific_hit_at_k", "precision_returned")
SYSTEMS = ("runtime", "generic", "focused")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def ids(value, known, name):
    if (not isinstance(value, list) or any(not text(x) for x in value)
            or len(set(value)) != len(value) or not set(value) <= known):
        raise ValueError("Invalid/duplicate/unknown source IDs: " + name)
    return set(value)


def load_reference(profile_path):
    """Explicit profile only; no .env or ambient retrieval overrides."""
    path = Path(profile_path).resolve()
    profile = RetrievalProfile.model_validate(strict_json(path.read_bytes()))
    if (profile.mode != "source" or profile.k != 3 or profile.min_query_coverage != .75
            or profile.corpus_versions != [CORPUS_V1] or profile.index_version != INDEX_V1
            or profile.prompt_version != PROMPT_VERSION):
        raise ValueError("Candidate run requires unchanged Corpus V1 profile, coverage=.75, K=3")
    corpus_path = (path.parent / profile.corpus_path).resolve()
    retriever = Retriever(corpus_path, min_query_coverage=profile.min_query_coverage)
    if (retriever.corpus_version != CORPUS_V1 or retriever.index_version != INDEX_V1
            or len(retriever.passages) != 122 or len(retriever._documents) != 3
            or set(retriever._documents) != {"cisa-ir-2021", "nist-ir-2025", "zeek-conn-9-0-1"}):
        raise ValueError("Corpus V1 must retain exact 3 documents/122 chunks and pins")
    retriever.k = 3
    return retriever, corpus_path


def validate_candidate(candidate, original_path, retriever):
    """Structural/provenance checks only, never semantic approval or relabeling."""
    original, originals, pairs, original_sha = read_packet(original_path)
    if (not isinstance(candidate, dict) or type(candidate.get("format_version")) is not int
            or candidate["format_version"] != 1 or candidate.get("partition") != "dev"
            or candidate.get("approval") is not False
            or not text(candidate.get("status")) or "candidate" not in candidate["status"]
            or type(candidate.get("k")) is not int or candidate["k"] != 3):
        raise ValueError("Candidate must remain version1/dev/candidate/approval=false/K=3")
    for key in ("corpus_version", "index_version"):
        expected = getattr(retriever, key)
        if candidate.get(key) != expected or original[key] != expected:
            raise ValueError("Candidate/original/corpus version mismatch")
    if (original["k"] != 3 or candidate.get("packet_sha256_claimed_by_original_review") != original_sha):
        raise ValueError("Candidate original packet SHA256/K mismatch")
    cases = candidate.get("cases")
    if (not isinstance(cases, list) or len(cases) != len(originals)
            or any(not isinstance(c, dict) or not text(c.get("case_id")) for c in cases)
            or len({c["case_id"] for c in cases}) != len(cases)
            or {c["case_id"] for c in cases} != set(originals)):
        raise ValueError("Candidate must retain full unique original case roster")
    known = set(retriever._chunks)
    positions = {p.source_id: i for i, p in enumerate(retriever.passages)}
    # Check original pooled text against actual corpus, not just candidate references.
    for (_, sid), (_, source) in pairs.items():
        if sid not in known or source["text"] != retriever._chunks[sid]["text"]:
            raise ValueError("Original pooled source differs from current corpus")
    compiled, warnings = [], []
    for case in cases:
        cid = case["case_id"]
        source = originals[cid]
        if (case.get("event_id") != source["event_id"]
                or ("run_id" in case and case["run_id"] != source["run_id"])
                or type(case.get("projection")) is not bool or case["projection"] != source["projection"]
                or json.dumps(case.get("features"), sort_keys=True, allow_nan=False) !=
                   json.dumps(source["features"], sort_keys=True, allow_nan=False)):
            raise ValueError("Candidate identity/projection/features differ from original")
        original_gold = ids(case.get("original_proposed_gold"), known, "original_proposed_gold")
        if original_gold != set(source["proposed_gold"]):
            raise ValueError("Candidate original proposed gold mismatch")
        if case.get("queries") != source["queries"]:
            warnings.append(dict(case_id=cid, issue="stored_queries_differ_ignored_rebuilt_from_features"))
        no_answer = source["no_answer"]
        expected_scope = "proposed_abstain_for_event_specific_query" if no_answer else "proposed_answerable"
        if case.get("answerability") != expected_scope:
            raise ValueError("Candidate answerability differs from original eligibility")
        names = ("core", "supporting", "broad", "event_specific")
        sets = {name: ids(case.get(name + "_gold_candidate", []), known, name) for name in names}
        if sets["core"] & sets["supporting"] or sets["core"] | sets["supporting"] != sets["broad"]:
            raise ValueError("Core/supporting must partition broad candidate gold")
        reviews = case.get("reviews")
        if not isinstance(reviews, list):
            raise ValueError("Candidate reviews must be a list")
        if no_answer:
            if reviews or any(sets.values()):
                raise ValueError("No-answer scope cases have no semantic per-chunk qrels")
            judgments = {}
        else:
            judgments = {}
            for review in reviews:
                if not isinstance(review, dict):
                    raise ValueError("Invalid candidate qrel")
                sid = review.get("source_id")
                if not isinstance(sid, str) or sid not in known or sid in judgments:
                    raise ValueError("Duplicate or unknown qrel source")
                chunk = retriever._chunks[sid]
                if (review.get("case_id") != cid or review.get("document_id") != chunk["document_id"]
                        or type(review.get("page")) is not type(chunk["page"]) or review.get("page") != chunk["page"]
                        or type(review.get("corpus_index")) is not int or review["corpus_index"] != positions[sid]
                        or review.get("text_sha256") != digest(chunk["text"].encode("utf-8"))
                        or not text(review.get("source_quote")) or review["source_quote"] not in chunk["text"]
                        or not text(review.get("rationale"))):
                    raise ValueError("Qrel source identity/hash/quote/rationale mismatch")
                label = review.get("proposed_relevance")
                if label not in LABELS:
                    raise ValueError("Unknown candidate relevance label")
                features = review.get("supporting_feature_keys")
                missing = review.get("missing_context")
                for values in (features, missing):
                    if (not isinstance(values, list) or any(not text(v) for v in values)
                            or len(set(values)) != len(values)):
                        raise ValueError("Invalid qrel evidence list")
                if not set(features) <= set(case["features"]):
                    raise ValueError("Qrel uses absent feature")
                if label == "event_specific" and not features:
                    raise ValueError("Event-specific qrel needs observed feature")
                if label == "insufficient_context" and not missing:
                    raise ValueError("Insufficient-context qrel needs missing context")
                relevant = label in ("general_triage", "event_specific")
                if review.get("knowledge_priority") not in (("core", "supporting") if relevant else (None,)):
                    raise ValueError("Qrel utility tier conflicts with relevance")
                judgments[sid] = review
            if set(judgments) != known or not sets["broad"] or not sets["core"]:
                raise ValueError("Answerable case needs complete corpus qrels and nonempty broad/core")
            for name, expected in (
                ("broad", {s for s, r in judgments.items() if r["proposed_relevance"] in ("general_triage", "event_specific")}),
                ("event_specific", {s for s, r in judgments.items() if r["proposed_relevance"] == "event_specific"}),
                ("core", {s for s, r in judgments.items() if r.get("knowledge_priority") == "core"}),
                ("supporting", {s for s, r in judgments.items() if r.get("knowledge_priority") == "supporting"}),
            ):
                if sets[name] != expected:
                    raise ValueError("Candidate tier lists differ from qrel labels")
            if case.get("summary") != dict(Counter(r["proposed_relevance"] for r in reviews)):
                raise ValueError("Candidate label summary mismatch")
        job = validate_job(dict(job_id="candidate-" + cid, alert_id="candidate-" + cid,
            run_id=source["run_id"], event_id=source["event_id"],
            allowed_evidence=dict(features=deepcopy(source["features"])), prediction={}, priority="Unscored"))
        compiled.append(dict(case_id=cid, job=job, projection=case["projection"], no_answer=no_answer,
            **sets, unresolved={s for s, r in judgments.items() if r["proposed_relevance"] == "insufficient_context"}))
    expected_counts = dict(case_count=len(compiled), answerable_candidate_count=sum(not c["no_answer"] for c in compiled),
        no_answer_candidate_count=sum(c["no_answer"] for c in compiled),
        review_pair_count=sum(len(c["reviews"]) for c in cases), pooled_pair_count=len(pairs))
    if any(type(candidate.get(k)) is not int or candidate[k] != value for k, value in expected_counts.items()):
        raise ValueError("Candidate declared denominators differ from validated roster")
    return compiled, dict(original_packet_sha256=original_sha, counts=expected_counts,
        qrel_semantics="candidate positives only; insufficient_context remains unresolved",
        warnings=warnings, independent_human_review_verified=False, approval=False)


def score_ranking(case, ranked, k=3):
    if type(k) is not int or not 1 <= k <= 10:
        raise ValueError("K must be integer in [1,10]")
    if (not isinstance(ranked, list) or len(ranked) > k or any(not text(s) for s in ranked)
            or len(set(ranked)) != len(ranked)):
        raise ValueError("Ranking must contain unique sources, at most K")
    base = dict(returned=len(ranked), abstained=not ranked, unresolved_retrieved=0,
                unjudged_retrieved=len(ranked) if case["no_answer"] else 0)
    if case["no_answer"]:
        return dict(base, **{key: None for key in METRICS}, broad_hits=None, core_hits=None,
                    event_specific_hits=None, broad_gold_count=0, core_gold_count=0, event_specific_gold_count=0)
    retrieved = set(ranked)
    broad, core, specific = case["broad"], case["core"], case["event_specific"]
    if not broad or not core:
        raise ValueError("Answerable metrics need broad/core denominators")
    hit_count = len(retrieved & broad)
    first = next((i for i, sid in enumerate(ranked, 1) if sid in broad), None)
    base["unresolved_retrieved"] = len(retrieved & case["unresolved"])
    return dict(base, precision_at_k=hit_count/k,
        precision_returned=hit_count/len(ranked) if ranked else None,
        recall_at_k=hit_count/len(broad), hit_at_k=int(first is not None),
        mrr_at_k=1/first if first else 0.0, core_recall_at_k=len(retrieved & core)/len(core),
        event_specific_hit_at_k=int(bool(retrieved & specific)) if specific else None,
        broad_hits=hit_count, core_hits=len(retrieved & core), event_specific_hits=len(retrieved & specific),
        broad_gold_count=len(broad), core_gold_count=len(core), event_specific_gold_count=len(specific))


def aggregate(rows):
    result = {}
    for system in SYSTEMS:
        metrics, denominators = {}, {}
        for key in METRICS:
            values = [r["metrics"][system][key] for r in rows if r["metrics"][system][key] is not None]
            metrics[key] = sum(values)/len(values) if values else None
            denominators[key] = len(values)
        result[system] = dict(scheduled_cases=len(rows), metrics=metrics, metric_case_denominators=denominators,
            empty_rankings=sum(not r["rankings"][system] for r in rows),
            returned_sources=sum(len(r["rankings"][system]) for r in rows),
            unresolved_retrieved=sum(r["metrics"][system]["unresolved_retrieved"] for r in rows))
    return result


def report_markdown(summary):
    lines = ["# Retrieval Evaluation — Golden Set candidate V1", "",
        "Development/candidate/approval=false; không là nghiệm thu hoặc human review độc lập.", "",
        "BM25 chạy mới; saved rankings/metrics trong input không dùng để tính kết quả.",
        f"Corpus: {summary['corpus_documents']} tài liệu/{summary['corpus_chunks']} chunks; K=3, coverage={summary['min_query_coverage']}. Query giữ nguyên.", "",
        f"## So sánh trên {summary['answerable_cases']} ca answerable (có projections tương quan)", "",
        "| Hệ | Precision@3 (K cố định) | Recall@3 | Hit@3 | MRR@3 | Core Recall@3 | Event-specific Hit@3 |",
        "|---|---:|---:|---:|---:|---:|---:|"]
    def fmt(x):
        return "N/A" if x is None else f"{x:.6f}"
    for system, row in summary["cohorts"]["all_answerable"].items():
        lines.append("| " + system + " | " + " | ".join(fmt(row["metrics"][k]) for k in METRICS[:6]) + " |")
    lines += ["", "Các metrics trên là macro theo ca; mẫu số từng metric nằm trong summary.json.",
        "Event-specific chỉ áp dụng ca có gold; các ca N/A không tự tính như miss.",
        "Precision theo số thực trả về báo riêng; danh sách rỗng có mẫu số0 nên null.",
        "Unresolved giữ riêng; các giá trị chỉ theo positives của candidate, không coi unknown là nhãn irrelevant.", "",
        f"## {summary['no_answer_cases']} ca no-answer — kiểm eligibility/abstention", "",
        "| Ca | Runtime returned | Generic returned | Focused returned |",
        "|---|---:|---:|---:|"]
    for row in summary["no_answer"]["cases"]:
        lines.append("| " + row["case_id"] + " | " + " | ".join(str(row["returned"][s]) for s in SYSTEMS) + " |")
    lines += ["", "No-answer là scope candidate của input, không chứng minh mọi chunk irrelevant.",
        "Query rỗng và generic/focused gate giữ nguyên; abstention ở đây chưa là semantic no-answer benchmark.", "",
        "## Giới hạn", ""] + ["- " + x for x in summary["limitations"]]
    return "\n".join(lines) + "\n"


def evaluate_candidate(candidate_path, original_path, output_dir, *, config=None):
    """Fresh retrieval for every case; input rankings/diagnostics never become output."""
    candidate_path, original_path, output = Path(candidate_path).resolve(), Path(original_path).resolve(), Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError("Use a new output directory")
    for source in (candidate_path, original_path):
        if source.parent.is_relative_to(output) or output.is_relative_to(source.parent):
            raise ValueError("Keep output separate from input directory")
    profile_path = Path(config or DEFAULT_PROFILE).resolve()
    retriever, corpus_path = load_reference(profile_path)
    raw = candidate_path.read_bytes()
    compiled, validation = validate_candidate(strict_json(raw), original_path, retriever)
    inputs = (candidate_path, original_path, profile_path, corpus_path)
    before = {str(p): digest(p.read_bytes()) for p in inputs}
    if before[str(candidate_path)] != digest(raw) or before[str(original_path)] != validation["original_packet_sha256"]:
        raise ValueError("Inputs changed during validation")
    protected = {"llm/retrieval.py": digest(Path("llm/retrieval.py").read_bytes()),
                 "llm/query_scope.py": digest(Path("llm/query_scope.py").read_bytes()),
                 "focused_query": digest(inspect.getsource(focused_query).encode("utf-8")),
                 "query_for_features": digest(inspect.getsource(query_for_features).encode("utf-8")),
                 "bm25_tokens": digest(inspect.getsource(bm25_tokens).encode("utf-8"))}
    protocol = dict(evaluation_version=VERSION, partition="dev", status="candidate", approval=False,
        code_commit_sha=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        tracked_dirty=bool(subprocess.check_output(["git", "diff", "HEAD", "--name-only"], text=True).strip()),
        started_at=datetime.now(timezone.utc).isoformat(), input_sha256=before,
        python_version=sys.version.split()[0], python_hash_seed=os.environ.get("PYTHONHASHSEED","not_pinned"),
        source_sha256=digest(Path(__file__).read_bytes()), protected_implementation_sha256=protected,
        corpus_version=retriever.corpus_version, index_version=retriever.index_version,
        corpus_documents=len(retriever._documents), corpus_chunks=len(retriever.passages),
        k=3, min_query_coverage=retriever.min_query_coverage, generic_query=GENERIC,
        rankings_origin="fresh_retriever_calls", new_retrieval_run=True, candidate_saved_rankings_used=False,
        candidate_saved_metrics_used=False, provider_calls=0,
        metric_policy=dict(positive_labels=["general_triage", "event_specific"], precision_denominator="fixed K=3",
            recall_denominator="broad candidate positives", core_denominator="core candidate tier",
            event_specific_denominator="cases with nonempty event_specific gold",
            no_answer="scope/abstention only; semantic metrics null", unresolved="excluded from positives, separately counted"))
    output.mkdir(parents=True, exist_ok=False)
    (output/"protocol.json").write_bytes(encode(protocol))
    rows = []
    try:
        for case in compiled:
            job = case["job"]
            current = query_for_features(job.allowed_evidence["features"])
            focused = focused_query(job)
            queries = dict(runtime=current, generic=GENERIC if current else "", focused=focused)
            passages = dict(runtime=retriever.for_job(job, k=3),
                generic=retriever.search(GENERIC, k=3) if current else [],
                focused=retriever.search(focused, k=3) if focused else [])
            rankings = {s: [p.source_id for p in hits] for s, hits in passages.items()}
            if any(not set(ids) <= set(retriever._chunks) for ids in rankings.values()):
                raise ValueError("Fresh ranking returned unknown corpus source")
            rows.append(dict(case_id=case["case_id"], run_id=job.run_id, event_id=job.event_id,
                projection=case["projection"], no_answer=case["no_answer"], queries=queries,
                rankings=rankings, retrieval_scores={s:[p.score for p in hits] for s,hits in passages.items()},
                gold={key:sorted(case[key]) for key in ("broad","core","supporting","event_specific","unresolved")},
                metrics={s:score_ranking(case, rank, 3) for s,rank in rankings.items()}))
        assert before == {str(p):digest(p.read_bytes()) for p in inputs}, "Inputs changed during evaluation"
        positives = [r for r in rows if not r["no_answer"]]
        negatives = [r for r in rows if r["no_answer"]]
        summary = dict(evaluation_version=VERSION, partition="dev", status="candidate", approval=False,
            acceptance="not_assessed", provider_calls=0, independent_human_review_verified=False,
            rankings_origin="fresh_retriever_calls", new_retrieval_run=True, k=3, case_count=len(rows),
            corpus_documents=len(retriever._documents), corpus_chunks=len(retriever.passages),
            min_query_coverage=retriever.min_query_coverage,
            event_specific_not_applicable_cases=[r["case_id"] for r in positives if not r["gold"]["event_specific"]],
            answerable_cases=len(positives), no_answer_cases=len(negatives),
            unique_events=len({(r["run_id"],r["event_id"]) for r in rows}),
            validation=validation, input_files_unchanged=True,
            cohorts=dict(all_answerable=aggregate(positives),
                full_events=aggregate([r for r in positives if not r["projection"]]),
                answerable_projections=aggregate([r for r in positives if r["projection"]])),
            no_answer=dict(cases=[dict(case_id=r["case_id"],query_empty={s:not r["queries"][s] for s in SYSTEMS},
                returned={s:len(r["rankings"][s]) for s in SYSTEMS},semantic_metrics=None) for r in negatives],
                systems={s:dict(scheduled=len(negatives),abstained=sum(not r["rankings"][s] for r in negatives),
                    false_retrieval=sum(bool(r["rankings"][s]) for r in negatives)) for s in SYSTEMS}),
            limitations=["Nhãn AI-assisted candidate chưa có human review độc lập hoặc common approval.",
                "10 ca answerable gồm6 event đầy đủ và4 projections tương quan; không là10 event độc lập.",
                "Core là utility tier đề xuất, không là relevance label hoặc severity.",
                "Insufficient_context không tự là irrelevant; metrics chỉ theo positives hiện có.",
                "Counts-only không có event-specific gold; metric này có mẫu số9 thay vì10.",
                "Ba no-answer không có366 negative qrels; chỉ đo scope/eligibility của pipeline hiện hành.",
                "Zeek là field reference, chưa xác nhận mapping UNSW hoặc checklist riêng event.",
                "Không tune query/BM25/gold; không chọn winner, nghiệm thu hoặc promote runtime."])
        protocol.update(completed_at=datetime.now(timezone.utc).isoformat(), execution_status="complete")
        (output/"protocol.json").write_bytes(encode(protocol))
        for name, body in (("cases", rows), ("summary", summary)):
            (output/(name+".json")).write_bytes(encode(body))
        (output/"report.md").write_text(report_markdown(summary),encoding="utf-8",newline="\n")
        return summary
    except BaseException:
        (output/"failure.json").write_bytes(encode(dict(status="incomplete_candidate_run",completed_cases=len(rows),
            scheduled_cases=len(compiled),completed_case_ids=[r["case_id"] for r in rows],
            not_run_case_ids=[c["case_id"] for c in compiled[len(rows):]],approval=False,provider_calls=0)))
        raise
