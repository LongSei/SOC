"""Retriever RAG lab: BM25 như runtime, RRF, MMR, abstention, đồ thị, lọc slot, injection, tất định."""
import math
import sys
from collections import Counter

import pytest

from llm.lab import retrievers, variants
from llm.lab.profiler import ForbiddenFeatureError
from llm.lab.queries import baseline_query, observation_query, slot_queries
from llm.lab.retrievers import LabIndex, apply_abstention, jaccard, mmr, retrieve, rrf

FEATURES = {"proto": "tcp", "service": "-", "sbytes": 200, "dbytes": 0, "spkts": 2, "dpkts": 0, "state": "INT"}
PROFILE = {
    "observations": [
        {"name": "no_response", "evidence": {"dbytes": 0, "dpkts": 0}, "percentile_band": {}},
        {"name": "single_packet_probe", "evidence": {"spkts": 2, "dbytes": 0}, "percentile_band": {}},
    ],
    "deviating_features": [{"feature": "dbytes", "value": 0, "band": "<=p10"},
                           {"feature": "unknown_feature", "value": 1, "band": ">p90"},
                           {"feature": "dur", "value": 0.0001, "band": "<=p10"}],
}


def strip(result):
    return {k: v for k, v in result.items() if k != "timings_ms"}


def test_fastembed_not_imported_by_default():
    assert "fastembed" not in sys.modules


def test_bm25_matches_runtime_formula(kb):
    index = LabIndex(kb)
    query = "network denial of service flood"
    terms = set(retrievers.bm25_tokens(query))
    n = len(kb["cards"])
    docs = [Counter(retrievers.bm25_tokens(c["title"] + "\n" + c["text"])) for c in kb["cards"]]
    avg = sum(sum(d.values()) for d in docs) / n
    df = Counter(t for d in docs for t in d)
    expected = {}
    for card, d in zip(kb["cards"], docs):
        length, score = sum(d.values()), 0.0
        for term in terms:
            f = d.get(term, 0)
            if f:
                idf = math.log(1 + (n - df[term] + .5) / (df[term] + .5))
                score += idf * f * 2.5 / (f + 1.5 * (.25 + .75 * length / max(avg, 1)))
        if score > 0:
            expected[card["card_id"]] = score
    got = dict(index.bm25_rank(query))
    assert got.keys() == expected.keys()
    for key in got:
        assert got[key] == pytest.approx(expected[key], rel=1e-12)
    assert index.bm25_rank(query)[0][0] == "technique:T1498"


def test_rrf_math():
    fused = rrf([["a", "b"], ["b", "c"]], k=60)
    assert [c for c, _ in fused] == ["b", "a", "c"]
    assert dict(fused)["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert dict(fused)["a"] == pytest.approx(1 / 61)
    assert dict(fused)["c"] == pytest.approx(1 / 62)


def test_rrf_tie_broken_by_card_id():
    assert [c for c, _ in rrf([["z"], ["a"]])] == ["a", "z"]


def test_mmr_picks_diverse():
    candidates = [("a", 1.0), ("dup", 0.98), ("c", 0.9), ("d", 0.0)]
    sim = {frozenset({"a", "dup"}): 1.0}

    def similarity(x, y):
        return 1.0 if x == y else sim.get(frozenset({x, y}), 0.0)

    assert mmr(candidates, 2, 0.7, similarity) == ["a", "c"]
    assert mmr(candidates, 2, 1.0, similarity) == ["a", "dup"]
    assert mmr([], 2, 0.7, similarity) == []


def test_jaccard():
    assert jaccard(["a", "b"], ["b", "c"]) == pytest.approx(1 / 3)
    assert jaccard([], []) == 1.0


def test_slot_filtering_by_kind(kb):
    index = LabIndex(kb)
    out = retrieve(FEATURES, PROFILE, index, variants.get("V2"))
    for slot, kinds in retrievers.SLOT_KINDS.items():
        assert out["slots"][slot], slot
        assert len(out["slots"][slot]) <= 2
        assert all(index.by_id[c]["kind"] in kinds for c in out["slots"][slot])
    assert out["flat"] == list(dict.fromkeys(out["slots"]["explain"] + out["slots"]["technique"] + out["slots"]["response"]))


def test_flat_variants_return_top_k(kb):
    index = LabIndex(kb)
    for vid in ("V0", "V1"):
        out = retrieve(FEATURES, PROFILE, index, variants.get(vid))
        assert 1 <= len(out["flat"]) <= 3
        for slot, ids in out["slots"].items():
            assert all(index.by_id[c]["kind"] in retrievers.SLOT_KINDS[slot] for c in ids)
    assert retrieve(FEATURES, PROFILE, index, variants.get("V0"))["queries"]["flat"] == baseline_query(FEATURES)


def test_direct_injection_uses_top_deviating_feature_cards(kb):
    out = retrieve(FEATURES, PROFILE, LabIndex(kb), variants.get("V2d"))
    assert out["slots"]["explain"] == ["feature:dbytes", "feature:dur"]


def test_direct_injection_fills_remaining_with_retrieval(kb):
    profile = {**PROFILE, "deviating_features": [{"feature": "sload", "value": 1e7, "band": ">p90"}]}
    out = retrieve(FEATURES, profile, LabIndex(kb), variants.get("V2d"))
    assert out["slots"]["explain"][0] == "feature:sload"
    assert len(out["slots"]["explain"]) == 2 and out["slots"]["explain"][1] != "feature:sload"


def test_dense_rrf_and_rerank_with_fakes(kb, fake_embedder, fake_reranker):
    index = LabIndex(kb, embedder=fake_embedder, reranker=fake_reranker)
    for vid in ("V3", "V4"):
        out = retrieve(FEATURES, PROFILE, index, variants.get(vid))
        assert all(out["slots"][s] for s in retrievers.SLOTS)
        assert "dense" in out["timings_ms"] and "fusion" in out["timings_ms"]
    assert "rerank" in out["timings_ms"] and "mmr" in out["timings_ms"]
    assert out["slot_top_scores"]["technique"] is not None


def test_dense_variant_without_embedder_fails_clearly(kb):
    with pytest.raises(RuntimeError):
        retrieve(FEATURES, PROFILE, LabIndex(kb), variants.get("V3"))


def test_abstention_gate(kb, fake_embedder, fake_reranker):
    index = LabIndex(kb, embedder=fake_embedder, reranker=fake_reranker)
    ungated = retrieve(FEATURES, PROFILE, index, variants.get("V5"))
    assert ungated["abstained"] is False and ungated["slots"]["technique"]
    score = ungated["abstain_score"]
    assert score == ungated["slot_top_scores"]["technique"]
    high = apply_abstention(ungated, score + 1)
    assert high["abstained"] is True and high["slots"]["technique"] == []
    assert high["slots"]["explain"] == ungated["slots"]["explain"]
    low = apply_abstention(ungated, score)
    assert low["abstained"] is False and low["slots"] == ungated["slots"]
    # Gate trong retrieve giống hệt gate áp sau.
    for threshold in (score, score + 1):
        inline = retrieve(FEATURES, PROFILE, index, {**variants.get("V6"), "abstain_threshold": threshold})
        posthoc = apply_abstention(retrieve(FEATURES, PROFILE, index, variants.get("V6")), threshold)
        assert inline["slots"] == posthoc["slots"] and inline["abstained"] == posthoc["abstained"]


def test_abstention_when_nothing_retrieved():
    result = {"slots": {"explain": [], "technique": [], "response": []}, "abstain_score": None, "graph_added": {}}
    assert apply_abstention(result, 0.0)["abstained"] is True
    assert apply_abstention(result, None)["abstained"] is False


def test_graph_expansion(kb, fake_embedder, fake_reranker):
    index = LabIndex(kb, embedder=fake_embedder, reranker=fake_reranker)
    profile = {"observations": [{"name": "high_rate_source", "evidence": {}, "percentile_band": {}},
                                {"name": "no_response", "evidence": {}, "percentile_band": {}}],
               "deviating_features": []}
    out = retrieve(FEATURES, profile, index, variants.get("V6"))
    technique = out["slots"]["technique"]
    assert "technique:T1046" in technique and "technique:T1498" in technique
    # mitigation nối theo cả hai chiều cạnh (mitigated_by và mitigates)
    assert {"mitigation:M1031", "mitigation:M1037"} <= set(out["slots"]["response"])
    assert set(out["graph_added"]["response"]) <= set(out["slots"]["response"])
    gated = apply_abstention(out, out["abstain_score"] + 1)
    assert gated["slots"]["technique"] == []
    assert not set(out["graph_added"]["response"]) & set(gated["slots"]["response"])


def test_graph_index_edges(kb):
    index = LabIndex(kb)
    assert index.suggests["no_response"] == ["technique:T1046"]
    assert index.mitigations["technique:T1498"] == {"mitigation:M1037"}


def test_retrieve_is_deterministic(kb, fake_embedder, fake_reranker):
    index = LabIndex(kb, embedder=fake_embedder, reranker=fake_reranker)
    for vid in ("V0", "V1", "V2", "V2d", "V3", "V4", "V5", "V6"):
        a = strip(retrieve(FEATURES, PROFILE, index, variants.get(vid)))
        b = strip(retrieve(dict(FEATURES), PROFILE, index, variants.get(vid)))
        assert a == b, vid


@pytest.mark.parametrize("key", ["label", "attack_cat", "record_id", "srcip"])
def test_retrieve_rejects_forbidden_features(kb, key):
    with pytest.raises(ForbiddenFeatureError):
        retrieve({**FEATURES, key: 1}, PROFILE, kb, variants.get("V0"))


def test_queries_are_deterministic_and_label_free():
    q = observation_query(PROFILE)
    assert q == observation_query(PROFILE)
    assert "no response" in q and "dbytes" in q
    slots = slot_queries(PROFILE)
    assert set(slots) == {"explain", "technique", "response"}
    assert "network service discovery" in slots["technique"]
    empty = slot_queries({"observations": [], "deviating_features": []})
    assert all(empty[s] for s in empty)
    for text in [q, *slots.values()]:
        for word in ("Reconnaissance", "Exploits", "Generic", "Fuzzers", "Backdoor"):
            assert word not in text


def test_kb_validation_rejects_bad_cards(kb):
    bad = {**kb, "cards": kb["cards"] + [dict(kb["cards"][0])]}
    with pytest.raises(ValueError):
        LabIndex(bad)
    bad = {**kb, "cards": [{**kb["cards"][0], "kind": "unknown"}]}
    with pytest.raises(ValueError):
        LabIndex(bad)


def test_variant_chain_is_complete():
    ids = list(variants.DEFAULT_ORDER)
    assert ids == ["V0", "V1", "V2", "V2d", "V3", "V4", "V5", "V6", "V7"]
    for vid in ids[1:]:
        assert variants.VARIANTS[vid]["extends"] in ids
        assert variants.VARIANTS[vid]["paper"]
    assert variants.load_tier2_category_hint() is None
