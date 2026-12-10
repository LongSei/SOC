"""Protocol v4 (R10/R11, ô bằng chứng): R0-R9 không đổi, ô explain tất định, tail_rarity, evidence_card_recall, luật v4.

Chỉ dùng KB tổng hợp, adapter giả và embedder/reranker giả; không dùng bundle, fastembed hay fixture validation thật.
"""
import hashlib
import json
import math
from pathlib import Path

import pytest

from llm.lab import evaluate, profiler, retrievers, variants

ROOT = Path(__file__).resolve().parents[3]
KB_MINI = Path(__file__).parent / "fixtures" / "kb-mini.json"
QUANTILES = json.loads((ROOT / "llm" / "lab" / "kb" / "train-quantiles.json").read_text(encoding="utf-8"))
PROTOCOL_V4_PATH = ROOT / "llm" / "lab" / "protocol.v4.json"
PROTOCOL_V4 = json.loads(PROTOCOL_V4_PATH.read_text(encoding="utf-8"))
RULE_V4 = PROTOCOL_V4["adoption_rule"]
R0_R9 = ("R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9")

BASE = {
    "proto": "tcp", "state": "FIN", "service": "-", "dur": 0.5, "sbytes": 1000, "dbytes": 2000, "sttl": 31,
    "dttl": 29, "sloss": 1, "dloss": 1, "sload": 100000.0, "dload": 100000.0, "spkts": 10, "dpkts": 10,
    "swin": 255, "dwin": 255, "stcpb": 1, "dtcpb": 1, "smeansz": 100, "dmeansz": 200, "trans_depth": 0,
    "res_bdy_len": 0, "sjit": 10.0, "djit": 10.0, "sintpkt": 1.0, "dintpkt": 1.0, "tcprtt": 0.0007,
    "synack": 0.0005, "ackdat": 0.00013, "is_sm_ips_ports": 0, "ct_state_ttl": 0, "ct_flw_http_mthd": 0,
    "is_ftp_login": 0, "ct_ftp_cmd": 0, "ct_srv_src": 2, "ct_srv_dst": 2, "ct_dst_ltm": 2, "ct_src_ltm": 2,
    "ct_src_dport_ltm": 1, "ct_dst_sport_ltm": 1, "ct_dst_src_ltm": 2, "sport": 1234, "dsport": 80,
}
KINDS = [
    {},
    {"dbytes": 0, "dpkts": 0, "spkts": 2, "state": "INT", "ct_src_dport_ltm": 5, "dload": 0.0},
    {"sload": 5.1e8, "ct_dst_src_ltm": 9, "dur": 0.000001},
    {"service": "http", "trans_depth": 1, "res_bdy_len": 5000},
    {"service": "dns", "proto": "udp", "sttl": 254, "ct_flw_http_mthd": None, "is_ftp_login": None, "ct_ftp_cmd": None},
    {"ct_srv_src": 40, "sbytes": 90000, "dbytes": 10, "sttl": 62},
]
# sha256 của golden_payload tính bằng code commit f43d09a (trước v4). Đổi giá trị này nghĩa là R0-R9 hoặc profiler
# mặc định đã đổi hành vi.
GOLDEN_R0_R9 = "debf4f324af8cce40b4b3627cc6d5692775773138eea702957981748c23c7c5d"


def golden_payload(retrievers_mod, variants_mod, profile_fn) -> str:
    """Profile mặc định + kết quả R0-R9 (bỏ điểm float và timing) trên kb-mini cho 6 event tổng hợp."""
    from tests.llm.lab.conftest import FakeEmbedder, FakePairReranker
    kb = json.loads(KB_MINI.read_text(encoding="utf-8"))
    index = retrievers_mod.LabIndex(kb, embedder=FakeEmbedder(), reranker=FakePairReranker())
    rows = []
    for kind in KINDS:
        features = {**BASE, **kind}
        prof = profile_fn(features, QUANTILES)
        row = {"profile": prof, "results": {}}
        for vid in R0_R9:
            cfg = variants_mod.get(vid)
            if cfg.get("abstain"):
                cfg["abstain_threshold"] = 2.0
            r = retrievers_mod.retrieve(features, prof, index, cfg, index=index)
            row["results"][vid] = {k: r.get(k) for k in ("queries", "slots", "flat", "abstained", "graph_added",
                                                         "grounding_removed")}
        rows.append(row)
    return json.dumps(rows, sort_keys=True, default=str)


def kb_full():
    """kb-mini + thẻ feature tổng hợp cho mọi cột có bins train (để thử trần, khử trùng)."""
    kb = json.loads(KB_MINI.read_text(encoding="utf-8"))
    have = {c["card_id"] for c in kb["cards"]}
    for name in sorted(QUANTILES["bins"]):
        if "feature:" + name not in have:
            kb["cards"].append({"card_id": "feature:" + name, "kind": "feature", "title": "UNSW-NB15 feature " + name,
                                "text": f"Synthetic test card for column {name}.", "tags": {"features": [name]}})
    return kb


def obs(name, *features):
    return {"name": name, "evidence": {f: 0 for f in features}, "percentile_band": {}}


def dev(feature, band=">p90", rarity=None):
    item = {"feature": feature, "value": 1, "band": band}
    if rarity is not None:
        item["tail_rarity"] = rarity
    return item


FEATURES = {"proto": "tcp", "service": "-", "sbytes": 200, "dbytes": 0, "spkts": 2, "dpkts": 0, "state": "INT"}


# --- R0-R9 không đổi --------------------------------------------------------------------------------------------
def test_r0_r9_unchanged_golden():
    payload = golden_payload(retrievers, variants, profiler.profile)
    assert hashlib.sha256(payload.encode()).hexdigest() == GOLDEN_R0_R9


def test_r0_r9_configs_have_no_v4_keys():
    for vid in R0_R9:
        cfg = variants.VARIANTS[vid]
        assert not {"evidence_slot", "explain_max", "deviation_score", "merge_same_meaning",
                    "evidence_skip_observations"} & set(cfg), vid


def test_profile_tail_flag_only_adds_key():
    for kind in KINDS:
        features = {**BASE, **kind}
        plain = profiler.profile(features, QUANTILES)
        tail = profiler.profile(features, QUANTILES, with_tail_rarity=True)
        assert plain["observations"] == tail["observations"]
        assert [d["feature"] for d in plain["deviating_features"]] == [d["feature"] for d in tail["deviating_features"]]
        assert [{k: v for k, v in d.items() if k != "tail_rarity"} for d in tail["deviating_features"]] == \
            plain["deviating_features"]
        assert all("tail_rarity" in d for d in tail["deviating_features"])


def test_r0_r9_ignore_tail_key(fake_embedder):
    from tests.llm.lab.conftest import FakePairReranker
    kb = json.loads(KB_MINI.read_text(encoding="utf-8"))
    index = retrievers.LabIndex(kb, embedder=fake_embedder, reranker=FakePairReranker())
    for kind in KINDS:
        features = {**BASE, **kind}
        plain = profiler.profile(features, QUANTILES)
        tail = profiler.profile(features, QUANTILES, with_tail_rarity=True)
        for vid in R0_R9:
            a = retrievers.retrieve(features, plain, index, variants.get(vid), index=index)
            b = retrievers.retrieve(features, tail, index, variants.get(vid), index=index)
            assert a["slots"] == b["slots"] and a["flat"] == b["flat"], vid


# --- tail_rarity ------------------------------------------------------------------------------------------------
def test_tail_rarity_formula_and_scale_free():
    bins = QUANTILES["bins"]
    dload = profiler.tail_rarity(0.0, bins["dload"]["edges"], "<=p10")
    sload = profiler.tail_rarity(5.1e8, bins["sload"]["edges"], ">p90")
    assert dload == pytest.approx(2.3306, abs=1e-3)
    assert sload == pytest.approx(450.0, abs=0.5)
    assert sload > dload  # điểm log cũ xếp ngược lại (dload 9,3 > sload 5,4)
    edges = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]
    for scale in (1e-3, 1.0, 1e6):
        assert profiler.tail_rarity(12.0 * scale, [e * scale for e in edges], ">p90") == \
            pytest.approx(math.log(10) + math.log(5) * 3 / 4)
        assert profiler.tail_rarity(0.5 * scale, [e * scale for e in edges], "<=p10") == \
            pytest.approx(math.log(10) + math.log(5) * 0.5 / 4)
    # Bins gộp về một mốc: độ trải = max(|t|, 1).
    assert profiler.tail_rarity(254.0, [31.0], ">max_edge") == pytest.approx(math.log(10) + math.log(5) * 223 / 31)
    assert profiler.tail_rarity(1.0, [0.0], ">max_edge") == pytest.approx(math.log(10) + math.log(5))
    # Đúng bằng mốc: xác suất đuôi 0,1.
    assert profiler.tail_rarity(1.0, edges, "<=p10") == pytest.approx(math.log(10))


# --- R10/R11: ô explain -----------------------------------------------------------------------------------------
def test_r10_evidence_card_for_every_observation():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [obs("no_response", "dbytes", "dpkts"), obs("short_flow", "dur"),
                                obs("high_rate_source", "sload"), obs("ttl_anomaly", "sttl", "dttl"),
                                obs("incomplete_handshake", "state")],
               "deviating_features": [dev("dload", "<=p10"), dev("dbytes", "<=p10")]}
    out = retrievers.retrieve(FEATURES, profile, index, variants.get("R10"))
    explain = out["slots"]["explain"]
    for o in profile["observations"]:
        assert any("feature:" + f in explain for f in o["evidence"]), o["name"]
    assert explain[:5] == ["feature:dbytes", "feature:dur", "feature:sload", "feature:sttl", "feature:state"]
    assert explain[5] == "feature:dload"  # còn chỗ thì lấy feature lệch theo thứ tự profiler
    r9 = retrievers.retrieve(FEATURES, profile, index, variants.get("R9"))
    assert out["slots"]["technique"] == r9["slots"]["technique"]
    assert out["slots"]["response"] == r9["slots"]["response"]
    assert r9["slots"]["explain"] == ["feature:dload", "feature:dbytes"]


def test_r10_cap_and_order():
    index = retrievers.LabIndex(kb_full())
    names = [("no_response", "dbytes"), ("short_flow", "dur"), ("single_packet_probe", "spkts"),
             ("high_rate_source", "sload"), ("repeated_service_connections", "ct_srv_src"),
             ("fanout_same_source", "ct_src_ltm"), ("repeated_dst_connections", "ct_dst_ltm"),
             ("ttl_anomaly", "sttl"), ("packet_loss", "sloss")]
    profile = {"observations": [obs(n, f) for n, f in names], "deviating_features": [dev("dload")]}
    for vid in ("R10", "R11"):
        prof = profile if vid == "R10" else {**profile, "deviating_features": [dev("dload", rarity=3.0)]}
        explain = retrievers.retrieve(FEATURES, prof, index, variants.get(vid))["slots"]["explain"]
        assert len(explain) == 6 == variants.VARIANTS[vid]["explain_max"]
        assert explain == ["feature:" + f for _, f in names[:6]]


def test_r10_dedupe_takes_next_evidence():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [obs("no_response", "dbytes", "dpkts"), obs("single_packet_probe", "spkts", "dbytes"),
                                obs("large_download", "dbytes", "sbytes"), obs("http_activity", "service", "trans_depth"),
                                obs("ftp_activity", "service", "ct_ftp_cmd", "is_ftp_login"),
                                obs("dns_activity", "service")],
               "deviating_features": [dev("dbytes", "<=p10"), dev("spkts", "<=p10")]}
    explain = retrievers.retrieve(FEATURES, profile, index, variants.get("R10"))["slots"]["explain"]
    assert explain == ["feature:dbytes", "feature:spkts", "feature:sbytes", "feature:service", "feature:ct_ftp_cmd"]
    assert len(explain) == len(set(explain))


def test_r10_skips_data_quality_observation_and_missing_cards(kb):
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [obs("missing_ftp_http_fields", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd")],
               "deviating_features": []}
    # Bước 1-2 không lấy thẻ nào (bước 3 BM25 vẫn có thể bổ sung tới per_slot như R9).
    assert retrievers.evidence_slot(profile, index, variants.get("R10")) == []
    profile = {**profile, "deviating_features": [dev("sload"), dev("dur", "<=p10")]}
    explain = retrievers.retrieve(FEATURES, profile, index, variants.get("R10"))["slots"]["explain"]
    assert explain == ["feature:sload", "feature:dur"]
    # KB nhỏ thiếu thẻ dpkts: lấy thẻ evidence kế tiếp có trong KB; quan sát không có thẻ nào thì bỏ qua.
    small = retrievers.LabIndex(kb)
    profile = {"observations": [obs("no_response", "dpkts", "dbytes"), obs("http_activity", "service", "trans_depth")],
               "deviating_features": [dev("sload")]}
    out = retrievers.retrieve(FEATURES, profile, small, variants.get("R10"))
    assert out["slots"]["explain"] == ["feature:dbytes", "feature:sload"]


def test_r10_falls_back_to_retrieval_when_short(kb):
    index = retrievers.LabIndex(kb)
    profile = {"observations": [], "deviating_features": [dev("sload")]}
    out = retrievers.retrieve(FEATURES, profile, index, variants.get("R10"))
    explain = out["slots"]["explain"]
    assert explain[0] == "feature:sload" and len(explain) == 2
    assert index.by_id[explain[1]]["kind"] in retrievers.SLOT_KINDS["explain"]


def test_r11_tail_order_and_merge():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [obs("no_response", "dbytes", "dpkts")],
               "deviating_features": [dev("dload", "<=p10", 2.33), dev("dpkts", "<=p10", 2.4),
                                      dev("dur", "<=p10", 2.37), dev("sload", ">p90", 450.0),
                                      dev("sbytes", ">p90", 5.0), dev("tcprtt", ">p90", 4.0),
                                      dev("synack", ">p90", 3.5), dev("djit", ">p90", 2.31)]}
    r10 = retrievers.retrieve(FEATURES, profile, index, variants.get("R10"))["slots"]["explain"]
    assert r10 == ["feature:dbytes", "feature:dload", "feature:dpkts", "feature:dur", "feature:sload", "feature:sbytes"]
    r11 = retrievers.retrieve(FEATURES, profile, index, variants.get("R11"))["slots"]["explain"]
    # sload trước (đuôi hiếm nhất); sbytes cùng nhóm src_volume với sload bị gộp; synack cùng nhóm tcp_rtt với tcprtt;
    # dload cùng nhóm dst_volume với dbytes; dpkts cùng evidence no_response với dbytes.
    assert r11 == ["feature:dbytes", "feature:sload", "feature:tcprtt", "feature:dur", "feature:djit"]


def test_r11_requires_tail_rarity():
    index = retrievers.LabIndex(kb_full())
    profile = {"observations": [], "deviating_features": [dev("sload")]}
    with pytest.raises(ValueError, match="with_tail_rarity"):
        retrievers.retrieve(FEATURES, profile, index, variants.get("R11"))


def test_r10_r11_on_real_profiles_deterministic(fake_embedder):
    index = retrievers.LabIndex(kb_full())
    for kind in KINDS:
        features = {**BASE, **kind}
        prof = profiler.profile(features, QUANTILES, with_tail_rarity=True)
        for vid in ("R10", "R11"):
            a = retrievers.retrieve(features, prof, index, variants.get(vid))
            b = retrievers.retrieve(features, prof, index, variants.get(vid))
            assert a["slots"] == b["slots"]
            explain = a["slots"]["explain"]
            assert len(explain) <= 6 and len(explain) == len(set(explain))
            for o in prof["observations"]:
                if o["name"] != "missing_ftp_http_fields":
                    assert any("feature:" + f in explain for f in o["evidence"]), (vid, o["name"])


def test_v4_variant_ids():
    assert list(variants.V4_ORDER) == ["R9", "R10", "R11"]
    assert variants.VARIANTS["R10"]["extends"] == "R9" and variants.VARIANTS["R11"]["extends"] == "R10"
    assert variants.NEEDS_TAIL_RARITY == {"R11", "R15"}


# --- evidence_card_recall ---------------------------------------------------------------------------------------
def _res(explain, technique=(), response=()):
    slots = {"explain": list(explain), "technique": list(technique), "response": list(response)}
    return {"slots": slots, "flat": [c for s in slots.values() for c in s], "abstained": False,
            "abstain_score": None, "graph_added": {}, "latency_ms": 1.0}


PROF_A = {"observations": [obs("no_response", "dbytes", "dpkts"), obs("single_packet_probe", "spkts", "dbytes"),
                           obs("high_rate_source", "sload"),
                           obs("missing_ftp_http_fields", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd")],
          "deviating_features": [dev("dbytes", "<=p10", 2.4), dev("sload", ">p90", 450.0), dev("dur", "<=p10", 2.37),
                                 dev("sttl", ">max_edge", 13.9)]}


def test_evidence_event_counts(kb):
    index = retrievers.LabIndex(kb)  # kb-mini: có dbytes, sload, dur, sttl; thiếu dpkts, spkts
    row = evaluate.evidence_event(_res(["feature:dbytes", "feature:dur"], ["technique:T1046"]), PROF_A, index)
    # E = {dbytes, sload} (dpkts, spkts không có thẻ; missing_ftp_http_fields bị bỏ) -> phủ dbytes.
    assert row["evidence_pairs"] == 2 and row["evidence_covered"] == 1 and row["evidence_no_card"] == 2
    assert row["by_observation"] == {"no_response": [1, 1], "single_packet_probe": [1, 1], "high_rate_source": [0, 1]}
    words = evaluate.card_words(index)
    assert row["context_words"] == words["feature:dbytes"] + words["feature:dur"] + words["technique:T1046"]
    assert row["context_cards"] == 3 and row["explain_cards"] == 2
    # Theo đuôi: sload, sttl, dbytes là 3 đầu -> phủ dbytes.
    assert row["tail_facts"] == 3 and row["tail_covered"] == 1
    card = index.by_id["feature:dbytes"]
    assert words["feature:dbytes"] == len((card["title"] + "\n" + card["text"]).split())


def test_evidence_event_skip_override_and_dedupe(kb):
    index = retrievers.LabIndex(kb)
    flat = _res(["feature:dbytes"])
    flat["flat"] = ["feature:dbytes", "feature:dbytes"]
    row = evaluate.evidence_event(flat, PROF_A, index, skip=())
    assert row["evidence_pairs"] == 2 and row["evidence_no_card"] == 5  # thêm 3 cột FTP/HTTP không có thẻ
    assert row["context_cards"] == 1


def test_compute_evidence_rates(kb):
    index = retrievers.LabIndex(kb)
    results = {"a": _res(["feature:dbytes", "feature:sload"]), "b": _res(["feature:dur"]), "c": _res([])}
    prof_none = {"observations": [obs("ttl_anomaly", "sttl")], "deviating_features": []}
    profiles = {"a": PROF_A, "b": PROF_A, "c": prof_none}
    ev = evaluate.compute_evidence(results, list(results), profiles, index)
    assert ev["evidence_card_recall"] == {"count": 2, "n": 5, "rate": 0.4}
    assert ev["evidence_card_recall_by_observation"]["high_rate_source"] == {"count": 1, "n": 2, "rate": 0.5}
    assert ev["evidence_card_recall_by_observation"]["ttl_anomaly"] == {"count": 0, "n": 1, "rate": 0.0}
    assert ev["evidence_no_card"] == 4 and ev["context_words"]["n"] == 3
    assert ev["explain_cards_mean"] == pytest.approx(1.0)
    # a: 3 đầu theo đuôi sload, sttl, dbytes -> phủ sload, dbytes; b: chỉ có dur -> 0.
    assert ev["feature_coverage_tail"] == {"count": 2, "n": 6, "rate": 0.3333}
    # Profile không có tail_rarity (chạy ngoài v4): không báo feature_coverage_tail.
    no_tail = {**PROF_A, "deviating_features": [dev("dbytes", "<=p10")]}
    assert evaluate.compute_evidence({"a": results["a"]}, ["a"], {"a": no_tail}, index)["feature_coverage_tail"] is None


# --- luật v4 ----------------------------------------------------------------------------------------------------
def m4(ecr=0.5, unsup=0.0, recall=1.0, fcov=0.6, ocov=0.6, resp=0.6, ftr=0.5, p95=1.0, words=2000.0):
    return {"grounding": {"unsupported_technique_rate": {"rate": unsup}, "supported_technique_recall": {"rate": recall},
                          "feature_coverage": {"rate": fcov}, "observation_coverage": {"rate": ocov},
                          "response_detection_analysis": {"rate": resp}},
            "evidence": {"evidence_card_recall": {"rate": ecr}, "context_words": {"mean": words}},
            "false_technique_rate": {"rate": ftr}, "latency_ms": {"p95": p95}}


@pytest.mark.parametrize("child,expected", [
    (m4(ecr=0.60), "đạt luật"),
    (m4(ecr=0.5999), "không đạt"),
    (m4(ecr=0.60, unsup=0.001), "không đạt"),
    (m4(ecr=0.60, fcov=0.55), "đạt luật"),
    (m4(ecr=0.60, fcov=0.549), "không đạt"),
    (m4(ecr=0.60, ocov=0.549), "không đạt"),
    (m4(ecr=0.60, recall=0.949), "không đạt"),
    (m4(ecr=0.60, resp=0.549), "không đạt"),
    (m4(ecr=0.60, ftr=0.551), "không đạt"),
    (m4(ecr=0.60, ftr=0.55), "đạt luật"),
    (m4(ecr=0.60, p95=5.0), "đạt luật"),
    (m4(ecr=0.60, p95=5.01), "không đạt"),
    (m4(ecr=0.60, words=2350.0), "đạt luật"),
    (m4(ecr=0.60, words=2350.5), "không đạt"),
])
def test_adoption_rule_v4(child, expected):
    assert evaluate.verdict_v4(child, m4(), RULE_V4)["verdict"] == expected


def test_adoption_rule_v4_details():
    out = evaluate.verdict_v4(m4(ecr=0.9, fcov=0.4, unsup=0.1), m4(), RULE_V4)
    assert out["worse_vs_baseline"] == ["unsupported_technique_rate", "feature_coverage"]
    assert out["unsupported_ok"] is False and out["delta_evidence_card_recall_points"] == 40.0
    assert evaluate.verdict_v4(m4(), None, RULE_V4)["verdict"] == RULE_V4["verdict_not_run"]


def test_protocol_v4_declared_and_older_untouched():
    assert PROTOCOL_V4["status"] == "declared_before_run" and RULE_V4["version"] == 4
    assert PROTOCOL_V4["variant_order"] == list(variants.V4_ORDER)
    assert [v["id"] for v in PROTOCOL_V4["variants"]] == PROTOCOL_V4["variant_order"]
    for v in PROTOCOL_V4["variants"]:
        assert variants.VARIANTS[v["id"]]["extends"] == v["extends"]
    assert RULE_V4["baseline"] == "R9" and RULE_V4["evidence_gain_points"] == 10.0
    assert RULE_V4["max_worsening_points"] == 5.0 and RULE_V4["max_p95_latency_ms"] == 5.0
    assert RULE_V4["max_context_words_increase"] == 350
    assert tuple(RULE_V4["worsening_metrics"]) == evaluate.V4_WORSENING
    slot = PROTOCOL_V4["evidence_slot"]
    assert slot["explain_max"] == variants.VARIANTS["R10"]["explain_max"] == 6
    assert slot["skip_observations"] == variants.VARIANTS["R10"]["evidence_skip_observations"]
    groups = PROTOCOL_V4["merge_same_meaning"]["groups"]
    assert {k: tuple(v) for k, v in groups.items()} == retrievers.SAME_MEANING_GROUPS
    assert "\u2014" not in PROTOCOL_V4_PATH.read_text(encoding="utf-8")
    v3 = json.loads(PROTOCOL_V4_PATH.with_name("protocol.v3.json").read_text(encoding="utf-8"))
    assert v3["protocol_id"] == "rag-lab-retrieval-v3" and v3["adoption_rule"]["version"] == 3


def test_end_to_end_v4(tmp_path, kb, fake_embedder):
    from tests.llm.lab.test_evaluate import FakeAdapter, make_fixture
    fixture = tmp_path / "fixture"
    scores = make_fixture(fixture)
    out = tmp_path / "out"
    full = kb_full()
    report = evaluate.run(full, fixture, out, PROTOCOL_V4["variant_order"], adapter=FakeAdapter(scores),
                          embedder=fake_embedder, protocol_path=PROTOCOL_V4_PATH)
    assert report["report_version"] == "rag-lab-report-v4"
    assert set(report["verdicts"]) == {"R10", "R11"}
    assert all(v["compared_with"] == "R9" for v in report["verdicts"].values())
    assert all(v["verdict"] in {RULE_V4["verdict_yes"], RULE_V4["verdict_no"]} for v in report["verdicts"].values())
    for vid in PROTOCOL_V4["variant_order"]:
        entry = report["variants"][vid]
        assert entry["status"] == "ok", vid
        for split in evaluate.SPLITS:
            ev = entry["metrics"][split]["evidence"]
            assert ev["evidence_card_recall"]["n"] > 0 and ev["feature_coverage_tail"] is not None
            assert entry["metrics"][split]["grounding"]["unsupported_technique_rate"]["count"] == 0
    for split in evaluate.SPLITS:
        r9 = report["variants"]["R9"]["metrics"][split]["evidence"]["evidence_card_recall"]["rate"]
        r10 = report["variants"]["R10"]["metrics"][split]["evidence"]["evidence_card_recall"]["rate"]
        assert r10 >= r9
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "evidence_card_recall" in summary and "| R11 |" in summary and "Giới hạn" in summary
    assert "\u2014" not in summary and str(tmp_path) not in summary
    from llm.lab import generation
    gen_input = json.loads((out / "generation-input.json").read_text(encoding="utf-8"))
    assert all("tail_rarity" in d for e in gen_input["events"] for d in e["profile"]["deviating_features"])
    for vid in ("R10", "R11"):
        events = generation.load_events(out / "generation-input.json", variant=vid)
        assert generation.run(events, full)["totals"]["events"] == report["counts"]["flagged"]
