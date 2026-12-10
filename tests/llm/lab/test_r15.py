"""Protocol v6 (R15): R0-R11 không đổi, chỗ dành riêng cho feature lệch nhất, khử đồng nghĩa cùng chiều, luật v6.

Chỉ dùng KB tổng hợp, adapter giả và embedder/reranker giả; không dùng bundle, fastembed hay fixture validation thật.
"""
import hashlib
import json
from pathlib import Path

import pytest

from llm.lab import evaluate, profiler, retrievers, variants
from tests.llm.lab.test_evidence_slot import (BASE, FEATURES, GOLDEN_R0_R9, KINDS, QUANTILES, dev, golden_payload,
                                              kb_full, obs)

ROOT = Path(__file__).resolve().parents[3]
PROTOCOL_V6_PATH = ROOT / "llm" / "lab" / "protocol.v6.json"
PROTOCOL_V6 = json.loads(PROTOCOL_V6_PATH.read_text(encoding="utf-8"))
RULE_V6 = PROTOCOL_V6["adoption_rule"]
# sha256 của payload R10/R11 (profile có tail_rarity, kb_full, 6 event tổng hợp) tính bằng code commit 01a8281
# (trước v6). Đổi giá trị này nghĩa là R10/R11 đã đổi hành vi.
GOLDEN_R10_R11 = "c4ea97425e486c68f7ececfd807a31caf11a3e2b00c356924e5c84d6cb28ef57"


def golden_r10_r11() -> str:
    from tests.llm.lab.conftest import FakeEmbedder, FakePairReranker
    index = retrievers.LabIndex(kb_full(), embedder=FakeEmbedder(), reranker=FakePairReranker())
    rows = []
    for kind in KINDS:
        features = {**BASE, **kind}
        prof = profiler.profile(features, QUANTILES, with_tail_rarity=True)
        row = {"profile": prof, "results": {}}
        for vid in ("R10", "R11"):
            r = retrievers.retrieve(features, prof, index, variants.get(vid), index=index)
            row["results"][vid] = {k: r.get(k) for k in ("queries", "slots", "flat", "abstained", "graph_added",
                                                         "grounding_removed")}
        rows.append(row)
    return json.dumps(rows, sort_keys=True, default=str)


def dev_obs(name, bands):
    """Quan sát có percentile_band (để xác định chiều lệch)."""
    return {"name": name, "evidence": {f: 0 for f in bands}, "percentile_band": dict(bands)}


SIX = [("no_response", {"dbytes": "<=p10", "dpkts": "<=p10"}), ("short_flow", {"dur": "<=p10"}),
       ("single_packet_probe", {"spkts": "p10-p50", "dbytes": "<=p10"}), ("high_rate_source", {"sload": ">p90"}),
       ("fanout_same_source", {"ct_src_ltm": ">max_edge"}), ("repeated_dst_connections", {"ct_dst_ltm": ">max_edge"}),
       ("ttl_anomaly", {"sttl": ">max_edge"})]


# --- R0-R11 không đổi -------------------------------------------------------------------------------------------
def test_r0_r9_unchanged_golden():
    payload = golden_payload(retrievers, variants, profiler.profile)
    assert hashlib.sha256(payload.encode()).hexdigest() == GOLDEN_R0_R9


def test_r10_r11_unchanged_golden():
    assert hashlib.sha256(golden_r10_r11().encode()).hexdigest() == GOLDEN_R10_R11


def test_older_configs_have_no_v6_keys():
    for vid, cfg in variants.VARIANTS.items():
        if vid == "R15":
            continue
        assert not {"reserved_deviation_slots", "reserved_deviation_score", "reserved_same_meaning"} & set(cfg), vid


def test_r10_result_has_no_reserved_key():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [dev_obs(n, b) for n, b in SIX], "deviating_features": [dev("dload", "<=p10", 2.33)]}
    assert "reserved_slot" not in retrievers.retrieve(FEATURES, profile, index, variants.get("R10"))
    assert retrievers.evidence_slot_detail(profile, index, variants.get("R10"))[1] is None


def test_r15_config():
    cfg = variants.VARIANTS["R15"]
    r10 = variants.VARIANTS["R10"]
    assert cfg["extends"] == "R10" and cfg["protocol"] == "v6"
    assert cfg["reserved_deviation_slots"] == 1 and cfg["reserved_deviation_score"] == "tail"
    assert cfg["reserved_same_meaning"] is True
    # Khác R10 đúng ở các khóa chỗ dành riêng (và mô tả).
    differ = {k for k in set(cfg) | set(r10) if cfg.get(k) != r10.get(k)}
    assert differ == {"id", "extends", "protocol", "technique", "paper", "note", "reserved_deviation_slots",
                      "reserved_deviation_score", "reserved_same_meaning"}
    assert "deviation_score" not in cfg and "merge_same_meaning" not in cfg
    assert list(variants.V6_ORDER) == ["R9", "R10", "R15"]
    assert "R15" in variants.NEEDS_TAIL_RARITY


# --- đồng nghĩa cùng chiều --------------------------------------------------------------------------------------
def test_same_meaning_requires_group_and_direction():
    bands = {"dbytes": "<=p10", "dload": "<=p10", "dpkts": "<=p10", "sload": ">p90", "sbytes": ">max_edge",
             "spkts": "p10-p50", "dmeansz": "<=p10", "tcprtt": ">max_edge", "synack": ">max_edge"}
    assert retrievers.same_meaning("dload", "dbytes", bands)
    assert retrievers.same_meaning("dpkts", "dload", bands)
    assert retrievers.same_meaning("sload", "sbytes", bands)  # >p90 và >max_edge cùng chiều cao
    assert not retrievers.same_meaning("sload", "spkts", bands)  # spkts không lệch
    assert not retrievers.same_meaning("dload", "dload", bands)
    assert not retrievers.same_meaning("dmeansz", "dbytes", bands)  # dmeansz không thuộc nhóm
    assert not retrievers.same_meaning("tcprtt", "synack", bands)  # nhóm RTT không khai báo ở v6
    assert not retrievers.same_meaning("dload", "sload", bands)  # khác chiều nguồn/đích
    assert not retrievers.same_meaning("dbytes", "dload", {"dbytes": ">p90", "dload": "<=p10"})  # ngược chiều
    assert not retrievers.same_meaning("dbytes", "dload", {"dload": "<=p10"})  # thiếu band
    assert retrievers.V6_SAME_MEANING_GROUPS == {"dst_volume": ("dbytes", "dpkts", "dload"),
                                                 "src_volume": ("sbytes", "spkts", "sload")}


def test_profile_bands_prefers_deviating_then_observation():
    profile = {"observations": [dev_obs("no_response", {"dbytes": "<=p10", "dpkts": "<=p10"}),
                                dev_obs("single_packet_probe", {"spkts": "p10-p50", "dbytes": "<=p10"})],
               "deviating_features": [dev("dload", "<=p10"), dev("dpkts", "<=p10")]}
    assert retrievers.profile_bands(profile) == {"dbytes": "<=p10", "dpkts": "<=p10", "spkts": "p10-p50",
                                                 "dload": "<=p10"}


def test_same_meaning_on_real_profile():
    features = {**BASE, **KINDS[1]}  # dbytes=0, dpkts=0, dload=0
    prof = profiler.profile(features, QUANTILES, with_tail_rarity=True)
    bands = retrievers.profile_bands(prof)
    assert bands["dbytes"] == bands["dload"] == "<=p10"
    assert retrievers.same_meaning("dload", "dbytes", bands)


# --- R15: ô explain ---------------------------------------------------------------------------------------------
def test_r15_reserves_one_slot_and_skips_synonym():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [dev_obs(n, b) for n, b in SIX],
               "deviating_features": [dev("dload", "<=p10", 2.33), dev("dbytes", "<=p10", 2.40),
                                      dev("dpkts", "<=p10", 2.50), dev("sload", ">p90", 450.0),
                                      dev("sttl", ">max_edge", 13.9), dev("ct_dst_ltm", ">max_edge", 11.6)]}
    r10 = retrievers.retrieve(FEATURES, profile, index, variants.get("R10"))["slots"]["explain"]
    assert r10 == ["feature:dbytes", "feature:dur", "feature:spkts", "feature:sload", "feature:ct_src_ltm",
                   "feature:ct_dst_ltm"]
    out = retrievers.retrieve(FEATURES, profile, index, variants.get("R15"))
    explain = out["slots"]["explain"]
    # B1 dừng ở 5 thẻ; B2: sload đã có, sttl là feature lệch nhất còn lại (ct_dst_ltm bị cắt khỏi bằng chứng).
    assert explain == ["feature:dbytes", "feature:dur", "feature:spkts", "feature:sload", "feature:ct_src_ltm",
                       "feature:sttl"]
    assert out["reserved_slot"] == {"picked": ["feature:sttl"], "released": 0}
    r9 = retrievers.retrieve(FEATURES, profile, index, variants.get("R9"))
    assert out["slots"]["technique"] == r9["slots"]["technique"]
    assert out["slots"]["response"] == r9["slots"]["response"]


def test_r15_synonym_same_direction_is_skipped():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [dev_obs(n, b) for n, b in SIX[:5]],
               "deviating_features": [dev("dload", "<=p10", 2.9), dev("dpkts", "<=p10", 2.8),
                                      dev("djit", ">p90", 2.5)]}
    explain = retrievers.retrieve(FEATURES, profile, index, variants.get("R15"))["slots"]["explain"]
    # dload, dpkts đồng nghĩa cùng chiều với dbytes đã có -> chỗ dành riêng cho djit.
    assert explain[:6] == ["feature:dbytes", "feature:dur", "feature:spkts", "feature:sload", "feature:ct_src_ltm",
                           "feature:djit"]


def test_r15_opposite_direction_is_not_synonym():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [dev_obs("large_download", {"dbytes": ">p90", "sbytes": "p10-p50"})]
               + [dev_obs(n, b) for n, b in SIX[1:5]],
               "deviating_features": [dev("dload", "<=p10", 3.0), dev("dbytes", ">p90", 2.5)]}
    explain = retrievers.retrieve(FEATURES, profile, index, variants.get("R15"))["slots"]["explain"]
    assert explain == ["feature:dbytes", "feature:dur", "feature:spkts", "feature:sload", "feature:ct_src_ltm",
                       "feature:dload"]


def test_r15_releases_slot_when_no_candidate_equals_r10():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [dev_obs(n, b) for n, b in SIX],
               "deviating_features": [dev("dload", "<=p10", 2.33), dev("sload", ">p90", 450.0)]}
    r10 = retrievers.retrieve(FEATURES, profile, index, variants.get("R10"))["slots"]["explain"]
    out = retrievers.retrieve(FEATURES, profile, index, variants.get("R15"))
    assert out["slots"]["explain"] == r10
    assert out["reserved_slot"] == {"picked": [], "released": 1}


def test_r15_few_observations_reserved_then_profile_fill():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [dev_obs("no_response", {"dbytes": "<=p10", "dpkts": "<=p10"})],
               "deviating_features": [dev("dload", "<=p10", 2.33), dev("dur", "<=p10", 2.37),
                                      dev("sload", ">p90", 450.0), dev("sttl", ">max_edge", 13.9)]}
    r10 = retrievers.retrieve(FEATURES, profile, index, variants.get("R10"))["slots"]["explain"]
    assert r10 == ["feature:dbytes", "feature:dload", "feature:dur", "feature:sload", "feature:sttl"]
    r15 = retrievers.retrieve(FEATURES, profile, index, variants.get("R15"))["slots"]["explain"]
    # Chỗ dành riêng lấy sload (đuôi xa nhất); lấp chỗ như R10 theo thứ tự profiler, không khử đồng nghĩa.
    assert r15 == ["feature:dbytes", "feature:sload", "feature:dload", "feature:dur", "feature:sttl"]
    assert set(r15) == set(r10)


def test_r15_requires_tail_rarity():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [], "deviating_features": [dev("sload")]}
    with pytest.raises(ValueError, match="with_tail_rarity"):
        retrievers.retrieve(FEATURES, profile, index, variants.get("R15"))


def test_r15_on_real_profiles_deterministic():
    index = retrievers.LabIndex(kb_full())
    for kind in KINDS:
        features = {**BASE, **kind}
        prof = profiler.profile(features, QUANTILES, with_tail_rarity=True)
        a = retrievers.retrieve(features, prof, index, variants.get("R15"))
        b = retrievers.retrieve(features, prof, index, variants.get("R15"))
        assert a["slots"] == b["slots"] and a["reserved_slot"] == b["reserved_slot"]
        explain = a["slots"]["explain"]
        assert len(explain) <= 6 and len(explain) == len(set(explain))
        picked = a["reserved_slot"]["picked"]
        assert len(picked) + a["reserved_slot"]["released"] == 1
        bands = retrievers.profile_bands(prof)
        for card in picked:
            f = card.split(":", 1)[1]
            others = [c.split(":", 1)[1] for c in explain if c != card]
            assert not any(retrievers.same_meaning(f, g, bands) for g in others[:explain.index(card)])


def test_r15_dload_zero_not_reserved_when_dbytes_present():
    index = retrievers.LabIndex(kb_full())
    features = {**BASE, **KINDS[1]}
    prof = profiler.profile(features, QUANTILES, with_tail_rarity=True)
    out = retrievers.retrieve(features, prof, index, variants.get("R15"))
    assert "feature:dbytes" in out["slots"]["explain"]
    assert out["reserved_slot"]["picked"] != ["feature:dload"]


# --- chỉ số phụ theo nhóm đồng nghĩa ----------------------------------------------------------------------------
def _res(explain, reserved=None):
    slots = {"explain": list(explain), "technique": [], "response": []}
    out = {"slots": slots, "flat": list(explain), "abstained": False, "abstain_score": None, "graph_added": {},
           "latency_ms": 1.0}
    if reserved is not None:
        out["reserved_slot"] = reserved
    return out


def test_feature_coverage_same_meaning(kb):
    index = retrievers.LabIndex(kb_full())
    prof = {"observations": [dev_obs("no_response", {"dbytes": "<=p10", "dpkts": "<=p10"})],
            "deviating_features": [dev("dload", "<=p10", 2.33), dev("sload", ">p90", 450.0),
                                   dev("dur", "<=p10", 2.37), dev("sttl", ">max_edge", 13.9)]}
    row = evaluate.evidence_event(_res(["feature:dbytes", "feature:dur"]), prof, index)
    # 3 đầu theo profiler: dload, sload, dur. v3 phủ dur; theo đồng nghĩa phủ thêm dload (dbytes cùng chiều thấp).
    assert row["same_meaning_facts"] == 3 and row["same_meaning_covered"] == 2
    g = evaluate.grounding_event(_res(["feature:dbytes", "feature:dur"]), prof, index)
    assert g["feature_facts"] == 3 and g["feature_covered"] == 1
    ev = evaluate.compute_evidence({"a": _res(["feature:dbytes", "feature:dur"], {"picked": ["feature:dur"],
                                                                                 "released": 0}),
                                    "b": _res(["feature:sload"], {"picked": [], "released": 1})},
                                   ["a", "b"], {"a": prof, "b": prof}, index)
    assert ev["feature_coverage_same_meaning"] == {"count": 3, "n": 6, "rate": 0.5}
    assert ev["reserved_slot"] == {"events": 2, "picked_events": 1, "released_events": 1,
                                   "picked_features": {"dur": 1}}
    assert evaluate.compute_evidence({"a": _res(["feature:dbytes"])}, ["a"], {"a": prof}, index)["reserved_slot"] is None


# --- luật v6 ----------------------------------------------------------------------------------------------------
def m6(ecr=0.7, fcov=0.6667, unsup=0, p95=0.5, words=2300.0):
    return {"grounding": {"feature_coverage": {"rate": fcov}, "unsupported_technique_rate": {"count": unsup}},
            "evidence": {"evidence_card_recall": {"rate": ecr}, "context_words": {"mean": words}},
            "latency_ms": {"p95": p95}}


BASE_M6 = m6(ecr=0.13, fcov=0.6667, words=2000.0)


@pytest.mark.parametrize("child,expected,failed", [
    (m6(), "đạt luật", []),
    (m6(ecr=0.65), "đạt luật", []),
    (m6(ecr=0.6499), "không đạt", ["evidence_card_recall"]),
    (m6(fcov=0.6467), "đạt luật", []),
    (m6(fcov=0.6466), "không đạt", ["feature_coverage"]),
    (m6(unsup=1), "không đạt", ["unsupported_technique_cards"]),
    (m6(p95=1.0), "đạt luật", []),
    (m6(p95=1.001), "không đạt", ["p95_latency"]),
    (m6(words=2350.0), "đạt luật", []),
    (m6(words=2350.5), "không đạt", ["context_words"]),
    (m6(ecr=0.6, fcov=0.47), "không đạt", ["evidence_card_recall", "feature_coverage"]),
])
def test_adoption_rule_v6(child, expected, failed):
    out = evaluate.verdict_v6(child, BASE_M6, RULE_V6)
    assert out["verdict"] == expected and out["failed"] == failed


def test_adoption_rule_v6_not_run():
    assert evaluate.verdict_v6(m6(), None, RULE_V6)["verdict"] == RULE_V6["verdict_not_run"]


def test_protocol_v6_declared_and_older_untouched():
    assert PROTOCOL_V6["status"] == "declared_before_run" and RULE_V6["version"] == 6
    assert PROTOCOL_V6["variant_order"] == list(variants.V6_ORDER)
    assert [v["id"] for v in PROTOCOL_V6["variants"]] == PROTOCOL_V6["variant_order"]
    for v in PROTOCOL_V6["variants"]:
        assert variants.VARIANTS[v["id"]]["extends"] == v["extends"]
    assert RULE_V6["candidate"] == "R15" and RULE_V6["baseline"] == "R9"
    assert RULE_V6["min_evidence_card_recall"] == 0.65 and RULE_V6["max_feature_coverage_drop_points"] == 2.0
    assert RULE_V6["max_unsupported_technique_cards"] == 0 and RULE_V6["max_p95_latency_ms"] == 1.0
    assert RULE_V6["max_context_words_increase"] == 350
    slot = PROTOCOL_V6["evidence_slot"]
    assert slot["explain_max"] == variants.VARIANTS["R15"]["explain_max"] == 6
    assert slot["r15_reserved"] == variants.VARIANTS["R15"]["reserved_deviation_slots"]
    assert slot["skip_observations"] == variants.VARIANTS["R15"]["evidence_skip_observations"]
    groups = PROTOCOL_V6["same_meaning"]["groups"]
    assert {k: tuple(v) for k, v in groups.items()} == retrievers.V6_SAME_MEANING_GROUPS
    assert [f["window"] for f in PROTOCOL_V6["fixtures"]["dev"]] == [197, 142]
    assert PROTOCOL_V6["fixtures"]["confirmation"]["window"] == 7
    text = PROTOCOL_V6_PATH.read_text(encoding="utf-8")
    assert "\u2014" not in text
    v4 = json.loads(PROTOCOL_V6_PATH.with_name("protocol.v4.json").read_text(encoding="utf-8"))
    assert v4["protocol_id"] == "rag-lab-retrieval-v4" and v4["adoption_rule"]["version"] == 4
    assert v4["variant_order"] == ["R9", "R10", "R11"]


def test_workflow_runs_v6_on_dev_windows_only():
    workflow = (ROOT / ".github" / "workflows" / "rag-lab.yml").read_text(encoding="utf-8")
    start = workflow.index("Protocol v6")
    step = workflow[start:workflow.index("- name:", start)]
    assert "llm/lab/protocol.v6.json" in step
    assert "unsw-v2-demo-val" in step or "$FIXTURE" in step
    assert "data/fixtures/unsw-v2-confirm-val" in step
    assert "confirm2" not in step


def test_end_to_end_v6(tmp_path, kb, fake_embedder):
    from tests.llm.lab.test_evaluate import FakeAdapter, make_fixture
    fixture = tmp_path / "fixture"
    scores = make_fixture(fixture)
    out = tmp_path / "out"
    full = kb_full()
    report = evaluate.run(full, fixture, out, PROTOCOL_V6["variant_order"], adapter=FakeAdapter(scores),
                          embedder=fake_embedder, protocol_path=PROTOCOL_V6_PATH)
    assert report["report_version"] == "rag-lab-report-v6"
    assert set(report["verdicts"]) == {"R15"}
    v = report["verdicts"]["R15"]
    assert v["compared_with"] == "R9" and v["verdict"] in {RULE_V6["verdict_yes"], RULE_V6["verdict_no"]}
    for vid in PROTOCOL_V6["variant_order"]:
        entry = report["variants"][vid]
        assert entry["status"] == "ok", vid
        for split in evaluate.SPLITS:
            ev = entry["metrics"][split]["evidence"]
            assert ev["evidence_card_recall"]["n"] > 0 and ev["feature_coverage_same_meaning"]["n"] > 0
            assert (ev["reserved_slot"] is not None) == (vid == "R15")
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "| R15 |" in summary and "Chỗ dành riêng của R15" in summary and "Giới hạn" in summary
    assert "\u2014" not in summary and str(tmp_path) not in summary
    rows = [json.loads(line) for line in (out / "retrievals.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(("reserved_slot" in r) == (r["variant"] == "R15") for r in rows)
    from llm.lab import generation
    events = generation.load_events(out / "generation-input.json", variant="R15")
    assert generation.run(events, full)["totals"]["events"] == report["counts"]["flagged"]
