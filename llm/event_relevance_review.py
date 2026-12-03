"""Hồ sơ review relevance theo event; chỉ development, không chấm thay người."""
from collections import Counter

from llm.evaluate import retrieval_metrics


def event_review(events, rows, retriever):
    """Dùng ranking đã lưu của lượt hiện tại; không truy vấn hoặc sinh gold mới."""
    systems = ("runtime", "generic", "focused")
    by_id = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("case_id"), str) or row["case_id"] in by_id:
            raise ValueError("Duplicate/invalid event ranking")
        by_id[row["case_id"]] = row
    roster = [case["case_id"] for case, _, _ in events]
    if not roster or len(set(roster)) != len(roster) or set(roster) != set(by_id):
        raise ValueError("Event review must retain full unique roster")
    packet, forms = [], []
    for case, job, gold in events:
        row = by_id[case["case_id"]]
        if row.get("track") != "event" or row.get("gold") != gold:
            raise ValueError("Event track/gold mismatch")
        rankings = row.get("rankings")
        if not isinstance(rankings, dict) or set(rankings) != set(systems):
            raise ValueError("Event ranking systems mismatch")
        for ids in rankings.values():
            if (not isinstance(ids, list) or any(not isinstance(s, str) or not s for s in ids)
                    or len(ids) > retriever.k or len(set(ids)) != len(ids)):
                raise ValueError("Invalid event ranking")
        union = sorted(set(gold).union(*(set(ids) for ids in rankings.values())))
        sources = []
        for source_id in union:
            try:
                source = retriever.resolve(source_id)
            except KeyError:
                raise ValueError("Event review source missing from pinned corpus") from None
            sources.append(dict(source_id=source_id, text=source["text"],
                metadata={key: source.get(key) for key in
                          ("document_id", "page", "section", "char_start", "char_end", "source_sha256")},
                proposed_gold=source_id in gold,
                ranks={name: ids.index(source_id) + 1 if source_id in ids else None
                       for name, ids in rankings.items()}))
            forms.append(dict(case_id=case["case_id"], source_id=source_id,
                reviewer=None, relevance=None, rationale=None,
                supporting_feature_keys=[], missing_context=[], source_quote=None))
        metrics = {name: retrieval_metrics(gold, ids) for name, ids in rankings.items()}
        runtime, generic = set(rankings["runtime"]), set(rankings["generic"])
        packet.append(dict(case_id=case["case_id"], run_id=job.run_id, event_id=job.event_id,
            projection="feature_keys" in case, features=job.allowed_evidence["features"],
            queries=row["queries"], no_answer=case["no_answer"],
            proposed_gold=gold, proposed_rationale=case.get("rationale"),
            gold_spans=case["spans"], rankings=rankings, metrics=metrics, sources=sources,
            comparison=dict(same_order=rankings["runtime"] == rankings["generic"],
                jaccard=len(runtime & generic) / len(runtime | generic) if runtime | generic else None,
                runtime_only=sorted(runtime - generic), generic_only=sorted(generic - runtime),
                hit_delta=metrics["runtime"]["hit_at_k"] - metrics["generic"]["hit_at_k"]
                          if gold else None)))
    positive = [row for row in packet if row["proposed_gold"]]
    deltas = [row["comparison"]["hit_delta"] for row in positive]
    identities = Counter((row["run_id"], row["event_id"]) for row in packet)
    diagnostics = dict(case_count=len(packet), answerable=len(positive),
        no_answer=len(packet) - len(positive), unique_events=len(identities),
        correlated_extra_projections=sum(n - 1 for n in identities.values()),
        distinct_positive_gold_sets=len({tuple(row["proposed_gold"]) for row in positive}),
        same_runtime_generic_order=sum(row["comparison"]["same_order"] for row in packet),
        runtime_hit_wins=sum(delta > 0 for delta in deltas),
        runtime_hit_ties=sum(delta == 0 for delta in deltas),
        runtime_hit_losses=sum(delta < 0 for delta in deltas),
        review_pairs=len(forms), reviewed_pairs=0)
    return dict(format_version=1, status="pending_human_relevance_review",
        partition="dev", approval=False, provider_calls=0,
        corpus_version=retriever.corpus_version, index_version=retriever.index_version,
        k=retriever.k, diagnostics=diagnostics,
        instructions=dict(relevance_values=["irrelevant", "general_triage", "event_specific", "insufficient_context"],
            required_for_review=["reviewer", "relevance", "rationale", "source_quote"],
            note="Nguồn/gold và hệ truy vấn hiển thị; không blind. Quote tồn tại chưa chứng minh relevance. "
                 "Chỉ chọn event_specific khi dẫn được dữ kiện của event và nội dung nguồn; "
                 "thiếu IP/time/context giữ thiếu, không suy loại tấn công. "
                 "No-answer là kỳ vọng đề xuất, cần kiểm tra lại cả gold rỗng. "
                 "Không dùng phiếu trống làm điểm hoặc approval."),
        cases=packet, reviews=forms)
