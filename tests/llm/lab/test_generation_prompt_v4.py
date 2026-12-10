"""Prompt v4 (llm/lab/generation-loop.v2.json): trường features, placeholder số, chỉ số gán sai feature; không network."""
import json
from pathlib import Path

from llm.lab import generation as gen
from llm.lab import generation_eval as ge

FIXTURES = Path(__file__).parent / "fixtures"
QUANT = {"bins": {"sttl": {"kind": "num", "edges": [31.0]}, "dttl": {"kind": "num", "edges": [29.0]},
                  "sload": {"kind": "num", "edges": [1.5, 2.0, 3.0, 4.0, 5.5, 6.0, 7.0, 8.0, 123456.789]},
                  "dsport": {"kind": "num", "edges": [53.0, 80.0, 48633.0]},
                  "proto": {"kind": "cat", "top": ["tcp"]}}}
FEATS = {"sttl": 62, "dttl": 252, "sload": 7700.871094, "dsport": 21, "proto": "tcp", "dbytes": None}


def _ctx():
    text = "UNSW-NB15 feature sttl (integer): Source to destination time to live value. Values outside common train values."
    return {"blocks": [{"ref": "C1", "card_id": "feature:sttl", "slot": "explain", "title": "sttl", "text": text},
                       {"ref": "C2", "card_id": "technique:T1595", "slot": "technique", "title": "T",
                        "text": "Adversaries may scan IP blocks to gather victim network information."}],
            "ref_map": {"C1": "feature:sttl", "C2": "technique:T1595"}}


def _event():
    return gen.EventInput(features=dict(FEATS), prediction={"binary_prediction": 1, "priority": "Medium"})


def test_prompt_v4_file_and_schemas():
    text = gen.load_system_prompt(gen.prompt_path("v4"))
    assert "brief-lab-v4" in text and "{X.p90}" in text and "\u2014" not in text
    assert gen.PROMPT_VARIANTS["v4"] == "brief-lab-v4"
    # v1-v3 giữ schema cũ
    assert gen.output_schema("v3") is gen.OUTPUT_SCHEMA
    assert set(gen.OUTPUT_SCHEMA["properties"]["observations"]["items"]["properties"]) == {"text", "citations"}
    item = gen.OUTPUT_SCHEMA_V4["properties"]["hypotheses"]["items"]
    assert item["required"] == ["text", "features", "citations"]
    # Không enum/maxItems: Gemini từ chối schema quá nhiều trạng thái; code kiểm thay
    assert item["properties"]["features"] == {"type": "array", "items": {"type": "string"}}


def test_train_reference_formats_and_p50_only_when_exact():
    ref = gen.train_reference(FEATS, QUANT)
    assert ref["sttl"] == {"p10": "31", "p50": "31", "p90": "31"}
    assert ref["sload"] == {"p10": "1.5", "p50": "5.5", "p90": "123456.8"}
    assert ref["dsport"] == {"p10": "53", "p90": "48633"}  # mốc gộp: p50 không chắc chắn
    assert "proto" not in ref and "dbytes" not in ref


def test_resolve_placeholders_rules():
    ref = gen.train_reference(FEATS, QUANT)
    out, reason, _, vals = gen.resolve_placeholders("sttl là {sttl}, mốc train {sttl.p50} [C1] (T1595, p90).",
                                                    FEATS, ref, ["sttl"])
    assert reason is None and out == "sttl là 62, mốc train 31 [C1] (T1595, p90)." and vals == ["62", "31"]
    assert gen.resolve_placeholders("sttl là 62.", FEATS, ref, ["sttl"])[1:3] == ("invented_number", "literal_number_v4")
    assert gen.resolve_placeholders("x {foo}", FEATS, ref, ["sttl"])[1:3] == ("placeholder_invalid", "unknown_feature")
    assert gen.resolve_placeholders("x {dttl.p50}", FEATS, ref, ["sttl"])[1] == "placeholder_feature_undeclared"
    assert gen.resolve_placeholders("x {dsport.p50}", FEATS, ref, ["dsport"])[2] == "quantile_unavailable"
    assert gen.resolve_placeholders("x {dbytes}", FEATS, ref, ["dbytes"])[2] == "missing_value"
    assert gen.resolve_placeholders("proto {proto}", FEATS, ref, ["proto"])[0] == "proto tcp"
    assert gen.resolve_placeholders("tóm tắt {sload}", FEATS, ref)[0] == "tóm tắt 7700.871094"  # summary: không khai


def test_verify_output_v4_drops_remaps_and_keeps_features():
    ref = gen.train_reference(FEATS, QUANT)
    cite = [{"ref": "C1", "quote": "S1"}]
    data = {"summary": "Luồng cần xác minh.", "limitations": ["Thiếu log trong 3 ngày.", "Chưa có log khác."],
            "observations": [
                {"text": "sttl là 62.", "features": ["sttl"], "citations": cite},
                {"text": "sttl là {sttl}, cao hơn mốc {sttl.p90} của train [C1].", "features": ["sttl"], "citations": cite},
                {"text": "y.", "features": ["label"], "citations": cite},
                {"text": "sttl {sttl} [C1].", "features": ["sttl"], "citations": [{"ref": "C1", "quote": "S9"}]}],
            "hypotheses": [{"text": "Có thể là quét mạng (dttl {dttl}).", "features": ["dttl"],
                            "citations": [{"ref": "C2", "quote": "S1"}]}],
            "recommended_checks": []}
    ctx = _ctx()
    data = gen.resolve_sentence_quotes(data, ctx)
    r = gen.verify_output_v4(data, ctx, _event(), "v3", ref)
    assert r["claims_proposed"] == 5 and r["claims_kept"] == 2
    by = {(d["section"], d["index"]): d["reason"] for d in r["drops"]}
    assert by[("observations", 0)] == "invented_number" and by[("observations", 2)] == "feature_not_in_event"
    assert by[("observations", 3)] == "quote_not_substring"  # index theo output gốc
    assert by[("limitations", 0)] == "invented_number"
    kept = r["brief"]["observations"][0]
    assert kept["text"] == "sttl là 62, cao hơn mốc 31 của train [C1]." and kept["features"] == ["sttl"]
    assert r["brief"]["hypotheses"][0]["features"] == ["dttl"]
    assert r["brief"]["limitations"] == ["Chưa có log khác."]
    assert sum(r["dropped_by_reason"].values()) == len(r["drops"])


def test_parse_output_v4():
    good = {"summary": "a", "observations": [{"text": "t", "features": [], "citations": [{"ref": "C1", "quote": "S1"}]}],
            "hypotheses": [], "recommended_checks": [], "limitations": []}
    assert gen.parse_output_v4(json.dumps(good))[1] is None
    bad = json.loads(json.dumps(good))
    del bad["observations"][0]["features"]
    assert gen.parse_output_v4(json.dumps(bad)) == (None, "schema_invalid")
    bad["observations"][0]["features"] = "sttl"
    assert gen.parse_output_v4(json.dumps(bad)) == (None, "schema_invalid")
    bad["observations"][0]["features"] = ["sttl"] * (gen.MAX_CLAIM_FEATURES + 1)
    assert gen.parse_output_v4(json.dumps(bad)) == (None, "schema_invalid")
    assert gen.parse_output(json.dumps(good)) == (None, "schema_invalid")  # parser v1-v3 không nhận features


def test_number_attribution_metric():
    q = {"bins": {"sttl": {"kind": "num", "edges": [31.0]}, "dttl": {"kind": "num", "edges": [29.0]}}}
    f = {"sttl": 62, "dttl": 252, "dur": 0.5}
    a = gen.number_attribution("sttl là 62 (thường là 29) [C1].", f, q)
    assert a["checked"] == 2 and a["misattributed"] == 1 and a["items"][0]["owners"] == ["dttl"]
    assert gen.number_attribution("sttl và dttl lần lượt là 62 và 252.", f, q)["misattributed"] == 0
    b = gen.number_attribution("sttl là 62, dttl là 252 (thường là 31).", f, q)
    assert b["misattributed"] == 1 and b["items"][0]["attributed"] == ["dttl"]
    assert gen.number_attribution("Có 62 gói, phân vị thứ 90.", f, q)["checked"] == 0
    assert gen.number_attribution("sttl là 77.", f, q) == {"checked": 1, "misattributed": 0, "unmatched": 1, "items": []}


def _v4_response(prompt):
    user = json.loads(prompt["user"])
    assert "train_reference" in user["event"] and "sentences" in user["context"][0]
    ref = user["context"][0]["ref"]
    return {"summary": "Luồng cần xác minh.", "limitations": ["Chưa có log khác."], "recommended_checks": [],
            "observations": [{"text": "dbytes là {dbytes}, spkts là {spkts}.", "features": ["dbytes", "spkts"],
                              "citations": [{"ref": ref, "quote": "S1"}]}],
            "hypotheses": [{"text": "Có thể là quét, spkts 2.", "features": ["spkts"],
                            "citations": [{"ref": ref, "quote": "S1"}]}]}


def test_run_v4_end_to_end_with_fake_provider():
    events = gen.load_events(FIXTURES / "gen-retrieval-report.json")
    kb = json.loads((FIXTURES / "gen-kb.json").read_text(encoding="utf-8"))
    provider = gen.FakeProvider([_v4_response])
    report = gen.run(events, kb, provider=provider, max_calls=5, mode="fake-llm", guard="v3", prompt_variant="v4")
    assert report["prompt_version"] == "brief-lab-v4" and len(report["train_quantiles_sha256"]) == 64
    assert provider.prompts[0]["schema"] is gen.OUTPUT_SCHEMA_V4
    rec = next(r for r in report["events"] if r["llm"].get("called"))
    assert rec["llm"]["dropped_by_reason"].get("invented_number") == 1
    assert rec["brief_source"] == "llm" and rec["brief"]["observations"][0]["features"] == ["dbytes", "spkts"]
    assert "{" not in rec["brief"]["observations"][0]["text"]
    assert rec["llm"]["v4"]["placeholders_filled"] >= 1
    # v3 không đổi: không có train_reference, schema cũ
    p3 = gen.FakeProvider(['{"summary": "a", "observations": [], "hypotheses": [], "recommended_checks": [], '
                           '"limitations": []}'])
    gen.run(events, kb, provider=p3, max_calls=1, guard="v3", prompt_variant="v3")
    assert p3.prompts[0]["schema"] is gen.OUTPUT_SCHEMA
    assert "train_reference" not in json.loads(p3.prompts[0]["user"])["event"]


def _m(mis, drop=0.01, brief=1.0, cpe=7.0, c1=0.2, normal=0):
    return {"misattribution_kept": {"misattributed_claim_rate": mis}, "claim_drop_rate": drop, "llm_brief_rate": brief,
            "claims_per_event": cpe, "feature_miscite_rate": c1, "event_drop_rate": 0.1,
            "normal_fp_intrusion_drops": normal}


def test_loop2_decision_rule():
    ok = ge.loop2_decision({"v3-a": _m(0.03), "v3-b": _m(0.02), "v4-a": _m(0.0), "v4-b": _m(0.01, drop=0.03)})
    assert ok["chosen"] == "v4" and ok["status"] == "v4 đạt" and ok["final_confirmation"] == "chờ"
    noisy = ge.loop2_decision({"v3-a": _m(0.0), "v3-b": _m(0.01), "v4-a": _m(0.0), "v4-b": _m(0.0)})
    assert noisy["chosen"] == "v3" and noisy["status"] == "chưa phân định"
    costly = ge.loop2_decision({"v3-a": _m(0.03), "v3-b": _m(0.02), "v4-a": _m(0.0, drop=0.1), "v4-b": _m(0.0, drop=0.1)})
    assert costly["chosen"] == "v3" and not costly["checks"]["b_claim_drop_rate_within_3pts"]
    few = ge.loop2_decision({"v3-a": _m(0.03), "v3-b": _m(0.02), "v4-a": _m(0.0, cpe=5.0), "v4-b": _m(0.0, cpe=5.0)})
    assert few["chosen"] == "v3" and not few["checks"]["d_claims_per_event_at_least_80pct"]
    assert ge.loop2_decision({"v3-a": _m(0.03), "v4-a": _m(0.0)})["status"] == "thiếu lần chạy"


def test_cli_live_v4_passes_v4_schema(monkeypatch, tmp_path):
    requested = {}

    def factory(**kwargs):
        requested.update(kwargs)
        return gen.FakeProvider([_v4_response])
    monkeypatch.setattr(gen, "gemini_provider", factory)
    gen.main(["--retrieval-report", str(FIXTURES / "gen-retrieval-report.json"), "--kb", str(FIXTURES / "gen-kb.json"),
              "--output-dir", str(tmp_path / "o"), "--live", "--max-calls", "1", "--prompt", "v4", "--guard", "v3"])
    assert requested["schema"] is gen.OUTPUT_SCHEMA_V4
    assert requested["instruction"] == gen.load_system_prompt(gen.prompt_path("v4"))
