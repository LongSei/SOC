"""Protocol v5: chỉ mục theo bảng cạnh, tỷ lệ kích hoạt không nhãn, verdict v5 và chạy end-to-end trên fixture tổng hợp."""
import copy
import json

import pytest

from llm.lab import evaluate, protocol_v5, retrievers, variants
from llm.lab.profiler import profile as profile_v1
from tests.llm.lab.test_evaluate import FakeAdapter, make_fixture
from tests.llm.lab.test_profiler import BASE, QUANTILES

PROTOCOL_V5_PATH = evaluate.DEFAULT_PROTOCOL.with_name("protocol.v5.json")
PROTOCOL_V5 = json.loads(PROTOCOL_V5_PATH.read_text(encoding="utf-8"))
RULE_V5 = PROTOCOL_V5["adoption_rule"]


def kb_with_v2(kb):
    out = copy.deepcopy(kb)
    card = {"card_id": "technique:T1498.001", "kind": "technique", "title": "T1498.001 Direct Network Flood",
            "text": "Direct Network Flood (T1498.001), sub-technique of T1498. High volume sent directly to a target.",
            "tags": {"features": [], "observations": ["high_rate_source"], "techniques": ["T1498.001"],
                     "categories": [], "phases": []},
            "source": {"document_id": "mitre", "section": "attack-pattern T1498.001", "page": None, "url": None}}
    out["edges_v2"] = {
        "table": "repo:llm/lab/kb/observation_techniques.v2.json", "sha256": "c" * 64,
        "suggests": [
            {"src": "observation:no_response", "dst": "technique:T1046", "rel": "suggests", "confidence": "moderate"},
            {"src": "observation:high_rate_source", "dst": "technique:T1498.001", "rel": "suggests",
             "confidence": "weak"},
            {"src": "observation:http_activity", "dst": "technique:T1190", "rel": "suggests", "confidence": "weak"},
        ],
        "technique_cards": [card],
        "graph_edges": [{"src": "technique:T1498.001", "dst": "mitigation:M1037", "rel": "mitigated_by"},
                        {"src": "technique:T1498.001", "dst": "technique:T1498", "rel": "subtechnique_of"}],
        "technique_observations": {"technique:T1046": ["no_response"], "technique:T1498.001": ["high_rate_source"],
                                   "technique:T1190": ["http_activity"]},
    }
    return out


def test_protocol_v5_declared():
    assert PROTOCOL_V5["status"] == "declared_before_run"
    assert PROTOCOL_V5["variant_order"] == list(variants.V5_ORDER)
    assert RULE_V5["version"] == 5
    for vid in ("R12", "R13", "R14"):
        cfg = variants.get(vid)
        assert cfg["extends"] == "R9"
        base = {k: v for k, v in variants.get("R9").items()
                if k not in {"id", "extends", "protocol", "technique", "paper", "note"}}
        assert {k: cfg[k] for k in base} == base
    assert variants.get("R12")["profiler_rules"] == "v2" and "edges" not in variants.get("R12")
    assert variants.get("R13")["edges"] == "v2" and "profiler_rules" not in variants.get("R13")
    assert "profiler_rules" not in variants.get("R9") and "edges" not in variants.get("R9")


def test_edge_index_v1_retrieval_identical_to_labindex(kb):
    plain = retrievers.LabIndex(kb)
    v1 = protocol_v5.EdgeTableIndex(kb_with_v2(kb), "v1")
    cfg = variants.get("R9")
    for changes in ({"dbytes": 0, "dpkts": 0, "spkts": 2}, {"sload": 5e6, "dur": 0.5}, {"service": "http"}):
        features = {**BASE, **changes}
        prof = profile_v1(features, QUANTILES)
        a = retrievers.retrieve(features, prof, plain, cfg, index=plain)
        b = retrievers.retrieve(features, prof, v1, cfg, index=v1)
        assert a["slots"] == b["slots"]
    assert v1.extra_ids == ["technique:T1498.001"]
    assert v1.by_id["technique:T1498.001"]["tags"]["observations"] == []
    assert "technique:T1498.001" not in v1.ids  # không vào chỉ mục BM25


def test_edge_index_v2_graph_and_grounding(kb):
    v2 = protocol_v5.EdgeTableIndex(kb_with_v2(kb), "v2")
    v1 = protocol_v5.EdgeTableIndex(kb_with_v2(kb), "v1")
    assert v2.suggests["high_rate_source"] == ["technique:T1498.001"]
    assert "technique:T1498.001" not in v2.ids
    assert v2.mitigations["technique:T1498.001"] == {"mitigation:M1037"}
    assert v2.confidence[("high_rate_source", "technique:T1498.001")] == "weak"
    # BM25 trên đúng card mặc định: điểm giống LabIndex.
    plain = retrievers.LabIndex(kb)
    assert v2.bm25_rank("flood denial of service") == plain.bm25_rank("flood denial of service")
    prof = {"observations": [{"name": "high_rate_source"}]}
    sup_v2 = retrievers.supported_technique_ids(prof, v2)
    sup_v1 = retrievers.supported_technique_ids(prof, v1)
    assert sup_v2 == {"T1498.001"} and sup_v1 == {"T1498"}
    # Cha của sub-technique được gợi ý có căn cứ; sub-technique khi bảng chỉ gợi ý cha thì không.
    assert retrievers.is_supported_card("technique:T1498", sup_v2, v2)
    assert retrievers.is_supported_card("technique:T1498.001", sup_v2, v2)
    assert not retrievers.is_supported_card("technique:T1498.001", sup_v1, v1)
    features = {**BASE, "sload": 5e6, "dur": 0.5, "spkts": 10}
    out = retrievers.retrieve(features, profile_v1(features, QUANTILES), v2, variants.get("R13"), index=v2)
    assert "technique:T1498.001" in out["slots"]["technique"]
    assert "mitigation:M1037" in out["slots"]["response"]


def test_edge_index_v2_requires_block(kb):
    with pytest.raises(ValueError, match="edges_v2"):
        protocol_v5.EdgeTableIndex(kb, "v2")
    with pytest.raises(ValueError):
        protocol_v5.EdgeTableIndex(kb, "v3")


def test_firing_report_checks():
    events = [
        {"event_id": "a", "features": {**BASE, "sload": 1e9, "dur": 0.000001, "spkts": 2, "dbytes": 0}},
        {"event_id": "b", "features": {**BASE, "service": "http", "res_bdy_len": 10}},
        {"event_id": "c", "features": {**BASE, "service": "http", "res_bdy_len": 60000}},
        {"event_id": "d", "features": {**BASE, "proto": "udp", "state": "INT"}},
        {"event_id": "e", "features": {**BASE, "ct_flw_http_mthd": None, "is_ftp_login": None, "ct_ftp_cmd": None}},
    ]
    rep = protocol_v5.firing_report(events, {"dev": ["a", "b"], "held_out": ["c", "d", "e"]}, QUANTILES)
    ch = rep["checks"]
    assert ch["F1"]["v1"] == 1 and ch["F1"]["v2"] == 0 and ch["F1"]["pass"]
    assert ch["F2"]["http_activity"] == {"v1": 2, "v2": 2}
    assert ch["F2"]["http_large_body_with_http"] == {"v1": 2, "v2": 1}
    assert ch["F2"]["share"]["v2"] == 0.5 and not ch["F2"]["pass"]
    assert ch["F3"] == {"observation_v1": 1, "observation_v2": 0, "data_quality_flag_v2": 1, "pass": True}
    assert ch["F4"]["v1"] == 1 and ch["F4"]["v2"] == 0 and ch["F4"]["pass"]
    assert not ch["all_pass"]
    pops = rep["populations"]
    assert pops["all"]["n"] == 5 and pops["flagged_dev"]["n"] == 2 and pops["flagged_held_out"]["n"] == 3
    assert pops["all"]["observations"]["missing_ftp_http_fields"] == {"v1": 1, "v2": 0}
    assert pops["all"]["data_quality_flags_v2"] == {"missing_ftp_http_fields": 1}


def _g(unsup=0.0, recall=1.0, feat=0.6, obs=0.5, resp=0.9):
    return {"unsupported_technique_rate": {"rate": unsup}, "supported_technique_recall": {"rate": recall},
            "feature_coverage": {"rate": feat}, "observation_coverage": {"rate": obs},
            "response_detection_analysis": {"rate": resp}}


def _m(t1=None, t2=None, ftr=0.5, p95=2.0):
    return {"grounding_t1": t1 or _g(), "grounding_t2": t2 or _g(), "false_technique_rate": {"rate": ftr},
            "latency_ms": {"p95": p95}}


@pytest.mark.parametrize("child,checks,expected", [
    (_m(), None, "ứng viên (dev)"),
    (_m(t1=_g(unsup=0.05)), None, "ứng viên (dev)"),
    (_m(t1=_g(unsup=0.0501)), None, "không đề xuất"),
    (_m(t2=_g(recall=0.95)), None, "ứng viên (dev)"),
    (_m(t2=_g(recall=0.9499)), None, "không đề xuất"),
    (_m(t1=_g(obs=0.4499)), None, "không đề xuất"),
    (_m(ftr=0.55), None, "ứng viên (dev)"),
    (_m(ftr=0.5501), None, "không đề xuất"),
    (_m(p95=500.0), None, "ứng viên (dev)"),
    (_m(p95=500.1), None, "không đề xuất"),
    (_m(p95=None), None, "không đề xuất"),
    (_m(), {"all_pass": True, **{k: {"pass": True} for k in ("F1", "F2", "F3", "F4")}}, "ứng viên (dev)"),
    (_m(), {"all_pass": False, **{k: {"pass": k != "F2"} for k in ("F1", "F2", "F3", "F4")}}, "không đề xuất"),
])
def test_verdict_v5(child, checks, expected):
    assert protocol_v5.verdict_v5(child, _m(), RULE_V5, checks)["verdict"] == expected


def test_verdict_v5_not_run():
    assert protocol_v5.verdict_v5(None, _m(), RULE_V5)["verdict"] == RULE_V5["verdict_not_run"]


def test_run_rejects_unsupported_variants(tmp_path, kb):
    fixture = tmp_path / "fixture"
    scores = make_fixture(fixture)
    with pytest.raises(ValueError, match="R5"):
        evaluate.run(kb_with_v2(kb), fixture, tmp_path / "out", ["R9", "R5"], adapter=FakeAdapter(scores),
                     protocol_path=PROTOCOL_V5_PATH)


def test_end_to_end_v5(tmp_path, kb):
    fixture = tmp_path / "fixture"
    scores = make_fixture(fixture)
    out = tmp_path / "out"
    order = PROTOCOL_V5["variant_order"]
    loaded = []

    def labels(path):
        loaded.append(path)
        return evaluate.load_ground_truth(path)

    report = evaluate.run(kb_with_v2(kb), fixture, out, order, adapter=FakeAdapter(scores),
                          protocol_path=PROTOCOL_V5_PATH, label_loader=labels)
    assert loaded == [fixture]
    assert report["report_version"] == "rag-lab-report-v5"
    assert report["kb"]["edges_v2"] and report["kb"]["edges_v2_extra_cards"] == ["technique:T1498.001"]
    assert report["counts"]["flagged"] == sum(report["counts"]["flagged_by_split"].values())
    for vid in order:
        entry = report["variants"][vid]
        assert entry["status"] == "ok"
        for split in evaluate.SPLITS:
            m = entry["metrics"][split]
            assert m["errors"]["count"] == 0
            for block in ("grounding_t1", "grounding_t2", "grounding_ref"):
                assert m[block]["errors"] == 0 and m[block]["response_detection_analysis"]["n"] == m["n_flagged"]
    # R9 theo bảng v1 có căn cứ theo cấu tạo; grounding_t1 của R9 bằng grounding_ref.
    for split in evaluate.SPLITS:
        r9 = report["variants"]["R9"]["metrics"][split]
        assert r9["grounding_t1"] == r9["grounding_ref"]
        assert r9["grounding_t1"]["unsupported_technique_rate"]["count"] == 0
        r13 = report["variants"]["R13"]["metrics"][split]
        assert r13["grounding_t2"]["unsupported_technique_rate"]["count"] == 0
    assert set(report["verdicts"]) == {"R12", "R13", "R14"}
    assert report["verdicts"]["R13"]["firing_checks"] is None
    assert report["verdicts"]["R12"]["firing_checks"] is not None
    assert all(v["verdict"] in {RULE_V5["verdict_yes"], RULE_V5["verdict_no"]} for v in report["verdicts"].values())
    # Event DoS (sload cao, dur 0.0005 <= p10): v1 bật high_rate_source, v2 không.
    hrs = report["firing"]["populations"]["all"]["observations"]["high_rate_source"]
    assert hrs["v1"] > 0 and hrs["v2"] == 0
    rows = [json.loads(line) for line in (out / "retrievals.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {r["variant"] for r in rows} == set(order)
    assert all(r["profiler_rules"] == ("v2" if r["variant"] in ("R12", "R14") else "v1") for r in rows)
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "protocol v5" in summary and "| R14 |" in summary and "F1" in summary and "Giới hạn" in summary
    assert "\u2014" not in summary and str(tmp_path) not in summary
    saved = json.loads((out / "rag-lab-report.json").read_text(encoding="utf-8"))
    assert saved["protocol"]["sha256"] == evaluate.sha256_file(PROTOCOL_V5_PATH)


def test_main_dispatches_v5(tmp_path, kb):
    fixture = tmp_path / "fixture"
    make_fixture(fixture)
    kb_path = tmp_path / "kb.json"
    kb_path.write_text(json.dumps(kb_with_v2(kb)), encoding="utf-8")
    seen = {}
    real = protocol_v5.run

    def fake(*args, **kwargs):
        seen["variants"] = args[3]
        return {"variants": {}}

    protocol_v5.run = fake
    try:
        assert evaluate.main(["--kb", str(kb_path), "--fixture", str(fixture), "--output-dir", str(tmp_path / "o"),
                              "--protocol", str(PROTOCOL_V5_PATH)]) == 0
    finally:
        protocol_v5.run = real
    assert seen["variants"] == list(variants.V5_ORDER)
