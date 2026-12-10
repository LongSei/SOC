"""Chấm sinh brief v2 (llm/lab/generation-eval.v2.json): chỉ số mức event, so sánh cặp, lệnh compare; không network."""
import json
from pathlib import Path

import pytest

from llm.lab import generation as gen
from llm.lab import generation_eval as ge

FIXTURES = Path(__file__).parent / "fixtures"
DECL = json.loads(ge.DECLARATION_V2.read_text(encoding="utf-8"))


def _claim(text, *cards):
    return {"text": text, "citations": [{"ref": f"C{i}", "card_id": c, "quote": "q"} for i, c in enumerate(cards, 1)]}


def _record(eid, proposed, kept, drops=None, source="llm", called=True):
    return {"event_id": eid, "brief_source": source,
            "llm": {"called": called, "claims_proposed": proposed, "claims_kept": kept, "dropped_by_reason": drops or {}}}


def test_declaration_matches_code():
    assert DECL["status"] == "declared_before_run"
    assert DECL["decision_rule"]["practical_threshold"] == ge.PRACTICAL
    ni = DECL["decision_rule"]["non_inferiority_R9_vs_R0"]["per_check"]
    assert "-5" in ni and "+5" in ni and "-10" in ni
    assert [(n, m) for n, m, _ in ge.NON_INFERIORITY] == [("claim_kept_rate", -5.0), ("critical_attempt_rate", 5.0),
                                                          ("llm_brief", -10.0)]
    assert ge.DUPLICATE_THRESHOLD == 0.8 and ge.DUPLICATE_SENSITIVITY == 0.6
    assert ge.COVERAGE_EXCLUDED == {"missing_ftp_http_fields"}


def test_observation_coverage_mention_cite_and_exclusion():
    observations = [{"name": "high_rate_source", "evidence": {"sload": 1e8}},
                    {"name": "no_response", "evidence": {"dbytes": 0, "dpkts": 0}},
                    {"name": "incomplete_handshake", "evidence": {"state": "INT"}},
                    {"name": "missing_ftp_http_fields", "evidence": {"ct_ftp_cmd": None}}]
    brief = {"observations": [_claim("sload vượt p90 của train.", "feature:dload"),
                              _claim("Phía đích không trả lời.", "feature:dbytes"),
                              _claim("Trạng thái state là INT.", "technique:T1046")],
             "hypotheses": [_claim("Có thể là quét, dpkts bằng 0.", "feature:dpkts")]}
    cov = ge.observation_coverage(brief, observations)
    # sload: nêu tên; no_response: cite thẻ dbytes; incomplete_handshake: 'state' là từ thông dụng, không cite thẻ
    assert cov == {"activated": 3, "covered": 2, "per_observation": {"high_rate_source": True, "no_response": True,
                                                                     "incomplete_handshake": False}}
    strict = ge.observation_coverage(brief, observations, cited_only=True)
    assert strict["per_observation"] == {"high_rate_source": False, "no_response": True, "incomplete_handshake": False}
    assert ge.observation_coverage(brief, observations, excluded=frozenset())["activated"] == 4
    # chỉ claim mục observations được tính: dpkts trong hypotheses không phủ
    only_hyp = {"hypotheses": brief["hypotheses"]}
    assert ge.observation_coverage(only_hyp, observations)["covered"] == 0
    assert ge.observation_coverage({"observations": [_claim("x", "observation:incomplete_handshake")]},
                                   observations)["per_observation"]["incomplete_handshake"] is True


def test_feature_citation_precision():
    brief = {"observations": [_claim("sload cao, dttl là 252.", "feature:sload", "feature:dbytes", "feature:sload"),
                              _claim("Đích không trả lời.", "feature:dbytes"),          # không nêu tên feature: bỏ
                              _claim("sttl là 62.", "technique:T1595")],                # không cite thẻ feature: bỏ
             "recommended_checks": [_claim("Kiểm tra dload.", "feature:sload")]}
    # claim 1: {sload, dbytes} cite, nêu {sload, dttl} -> 1/2; claim 4: 0/1
    assert ge.feature_citation_precision(brief) == {"correct": 1, "cited": 3}
    assert ge.feature_citation_precision({}) == {"correct": 0, "cited": 0}


def _toy():
    report = {"events": [
        _record("e1", 4, 3, {"invented_number": 1}),
        _record("e2", 2, 2),
        _record("e3", 0, 0, source="deterministic", called=True),  # lỗi 503: không có claim đề xuất
        _record("e4", 3, 0, {"quote_not_substring": 3}, source="deterministic"),  # mọi claim bị loại
    ]}
    briefs = {
        "e1": {"brief": {"observations": [_claim("sload vượt p90.", "feature:sload"),
                                          _claim("Sload vượt p90!", "feature:sload")],
                         "hypotheses": [_claim("Có thể là DoS.", "technique:T1499")]}},
        "e2": {"brief": {"observations": [_claim("dttl là 252.", "feature:dttl")]}},
    }
    profiles = {"e1": {"observations": [{"name": "high_rate_source", "evidence": {"sload": 1}},
                                        {"name": "ttl_anomaly", "evidence": {"sttl": 254}}]},
                "e2": {"observations": [{"name": "ttl_anomaly", "evidence": {"dttl": 252}}]}}
    return report, briefs, profiles


def test_event_metrics_definitions():
    report, briefs, profiles = _toy()
    rows = {r["event_id"]: r for r in ge.event_metrics(report, briefs, profiles)}
    e1, e2, e3, e4 = rows["e1"], rows["e2"], rows["e3"], rows["e4"]
    assert e1["claim_kept_rate"] == 0.75 and e1["critical_attempt_rate"] == 0.25 and e1["any_drop"] == 1.0
    assert e1["duplicate_claim_rate"] == pytest.approx(1 / 3)      # claim 2 trùng claim 1
    assert e1["observation_coverage"] == 0.5 and e1["feature_citation_precision"] == 1.0
    assert "duplicate_claim_rate" not in e2                          # brief 1 claim: không định nghĩa
    assert e2["observation_coverage"] == 1.0 and e2["claim_kept_rate"] == 1.0
    assert e3["llm_brief"] == 0.0 and "claim_kept_rate" not in e3   # không có claim đề xuất: không vào mẫu số
    assert e4["claim_kept_rate"] == 0.0 and e4["llm_brief"] == 0.0 and "observation_coverage" not in e4
    with pytest.raises(ValueError):
        ge.event_metrics(report, {}, profiles)


def test_summarize_run_macro_micro_and_wilson():
    report, briefs, profiles = _toy()
    s = ge.summarize_run(ge.event_metrics(report, briefs, profiles), resamples=200)
    kept = s["claim_kept_rate"]
    assert kept["n"] == 3 and kept["mean"] == pytest.approx((75 + 100 + 0) / 3)   # macro theo event
    assert kept["micro"] == {"num": 5, "den": 9, "rate": pytest.approx(500 / 9)}  # gộp mức claim
    assert s["llm_brief"]["k"] == 2 and s["llm_brief"]["wilson95"][0] == pytest.approx(15.004, abs=1e-2)
    assert s["coverage_by_observation"]["ttl_anomaly"] == {"covered": 1, "activated": 2}


def test_compare_rows_pairs_labels_and_mismatch():
    report, briefs, profiles = _toy()
    base = ge.event_metrics(report, briefs, profiles)
    same = ge.compare_rows(base, base, resamples=200)
    kept = same["metrics"]["claim_kept_rate"]
    assert kept["n_pairs"] == 3 and kept["diff"] == 0 and kept["ci95"] == [0, 0]
    assert kept["label"] == "tương đương thực dụng"
    assert same["metrics"]["duplicate_claim_rate"]["n_pairs"] == 1
    assert same["non_inferiority"]["overall"] == "đạt" and same["better_than_base"] is False
    worse = json.loads(json.dumps(report))
    for r in worse["events"]:
        if r["llm"]["claims_proposed"]:
            r["llm"]["claims_kept"] = 0
    cand = ge.event_metrics(worse, briefs, profiles)
    res = ge.compare_rows(base, cand, resamples=200)
    assert res["metrics"]["claim_kept_rate"]["diff"] == pytest.approx(-175 / 3)
    assert res["non_inferiority"]["checks"]["claim_kept_rate"] in ("không đạt", "chưa kết luận")
    with pytest.raises(ValueError):
        ge.compare_rows(base, base[::-1])


def test_rescore_writes_briefs_and_compare_cli(tmp_path):
    out = tmp_path / "run"
    gen.main(["--retrieval-report", str(FIXTURES / "gen-retrieval-report.json"), "--kb", str(FIXTURES / "gen-kb.json"),
              "--output-dir", str(out), "--fake-llm", "--max-calls", "3", "--guard", "v1"])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    ids = [e["event_id"] for e in report["events"]]
    res = ge.rescore(out / "report.json", out / "briefs.jsonl", FIXTURES / "gen-retrieval-report.json",
                     FIXTURES / "gen-kb.json", ids, None, reports_dir=tmp_path / "rs")
    plain = ge.rescore(out / "report.json", out / "briefs.jsonl", FIXTURES / "gen-retrieval-report.json",
                       FIXTURES / "gen-kb.json", ids, None)
    assert res["results"] == plain["results"]          # ghi report không làm mất số đo cite sai thẻ
    for g in ("v1", "v2", "v3"):
        lines = (tmp_path / "rs" / f"briefs-{g}.jsonl").read_text(encoding="utf-8").splitlines()
        assert [json.loads(x)["event_id"] for x in lines] == ids
    # brief phát lại theo guard gốc khớp brief gốc ở các mục claim
    orig = ge.load_briefs(out / "briefs.jsonl")
    v1 = ge.load_briefs(tmp_path / "rs" / "briefs-v1.jsonl")
    for eid in ids:
        if orig[eid]["brief_source"] == "llm":
            for s in gen.CLAIM_SECTIONS:
                assert [c["text"] for c in v1[eid]["brief"].get(s, [])] == [c["text"] for c in orig[eid]["brief"].get(s, [])]
    rc = ge.main(["compare", "--generation-input", str(FIXTURES / "gen-retrieval-report.json"),
                  "--base-report", str(tmp_path / "rs" / "report-v1.json"), "--base-briefs", str(tmp_path / "rs" / "briefs-v1.jsonl"),
                  "--cand-report", str(tmp_path / "rs" / "report-v1.json"), "--cand-briefs", str(tmp_path / "rs" / "briefs-v1.jsonl"),
                  "--resamples", "300", "--output-dir", str(tmp_path / "cmp")])
    assert rc == 0
    cmp1 = json.loads((tmp_path / "cmp" / "compare.json").read_text(encoding="utf-8"))
    assert cmp1["metrics"]["llm_brief"]["diff"] == 0 and cmp1["resamples"] == 300
    md = (tmp_path / "cmp" / "compare.md").read_text(encoding="utf-8")
    assert "claim_kept_rate" in md and "\u2014" not in md
    spec = {"generation_input": "gen-retrieval-report.json",
            "comparisons": [{"name": "v2 vs v1", "guard": "v1->v2",
                             "base": {"report": "rs/report-v1.json", "briefs": "rs/briefs-v1.jsonl"},
                             "cand": {"report": "rs/report-v2.json", "briefs": "rs/briefs-v2.jsonl"}}]}
    (tmp_path / "gen-retrieval-report.json").write_text((FIXTURES / "gen-retrieval-report.json").read_text(encoding="utf-8"),
                                                        encoding="utf-8")
    (tmp_path / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    assert ge.main(["compare", "--spec", str(tmp_path / "spec.json"), "--root", str(tmp_path), "--resamples", "300",
                    "--output-dir", str(tmp_path / "cmp2")]) == 0
    a = json.loads((tmp_path / "cmp2" / "compare.json").read_text(encoding="utf-8"))
    assert a["comparisons"][0]["name"] == "v2 vs v1"
    ge.main(["compare", "--spec", str(tmp_path / "spec.json"), "--root", str(tmp_path), "--resamples", "300",
             "--output-dir", str(tmp_path / "cmp3")])
    assert (tmp_path / "cmp3" / "compare.json").read_text(encoding="utf-8") == \
        (tmp_path / "cmp2" / "compare.json").read_text(encoding="utf-8")   # tái lập với cùng seed


def test_compare_cli_requires_inputs(tmp_path):
    with pytest.raises(SystemExit):
        ge.main(["compare", "--output-dir", str(tmp_path)])
