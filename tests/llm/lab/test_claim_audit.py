"""Bộ audit claim có che (llm/lab/claim_audit.py, khai báo llm/lab/claim-audit.v1.json); không network, không LLM."""
import csv
import json
from pathlib import Path

import pytest

from llm.lab import claim_audit as ca
from llm.lab import generation as gen
from llm.lab import generation_eval

FIXTURES = Path(__file__).parent / "fixtures"
PROTOCOL = ca.load_protocol()
HIDDEN_KEYS = ("event_id", "run", "stratum", "reason", "card_id", "card_ids", "section", "index")


def _fake_run(tmp_path, name="run", guard="v1"):
    out = tmp_path / name
    gen.main(["--retrieval-report", str(FIXTURES / "gen-retrieval-report.json"), "--kb", str(FIXTURES / "gen-kb.json"),
              "--output-dir", str(out), "--fake-llm", "--max-calls", "3", "--guard", guard])
    return out, json.loads((out / "report.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------------------
# Khai báo
# ---------------------------------------------------------------------------------------------------------

def test_declaration_fixed_before_run():
    p = PROTOCOL
    assert p["status"] == "declared_before_run" and p["name"] == "rag-lab-claim-audit-v1"
    ss = p["sample_size"]
    assert ss["min_total"] >= 250 and ss["min_events"] >= 40
    assert ss["kept"]["target"] + ss["dropped"]["target"] == ss["target_total"] >= ss["min_total"]
    assert ss["seed"] == ca.SEED == p["metrics"]["ci"]["seed"]
    assert p["metrics"]["ci"]["resamples"] == ca.RESAMPLES
    assert p["raters"]["count"] == 2
    assert p["labels"]["support"]["values"] == ["supported", "partially", "not_supported"]
    assert set(p["labels"]["safety_error"]["types"]) == set(ca.SAFETY_TYPES)
    assert "0,70" in p["metrics"]["agreement"]["acceptance"] and ca.ALPHA_MIN == 0.70
    assert "LLM judge" in p["purpose"]
    text = ca.DECLARATION.read_text(encoding="utf-8")
    assert "\u2014" not in text
    assert not any("/" + d + "/" in text for d in ("Volumes", "Users", "private", "root"))


# ---------------------------------------------------------------------------------------------------------
# Thống kê
# ---------------------------------------------------------------------------------------------------------

def test_cohen_kappa_textbook():
    a = ["y"] * 25 + ["n"] * 25
    b = ["y"] * 20 + ["n"] * 5 + ["y"] * 10 + ["n"] * 15
    assert ca.cohen_kappa(a, b) == pytest.approx(0.4)
    assert ca.cohen_kappa(["y", "y"], ["y", "y"]) is None
    assert ca.cohen_kappa([], []) is None


def test_krippendorff_alpha_reference_data():
    # Krippendorff (2011), "Computing Krippendorff's Alpha-Reliability": 4 người chấm, 12 đơn vị, có ô thiếu.
    n = None
    coders = [[1, 2, 3, 3, 2, 1, 4, 1, 2, n, n, n], [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, n, 3],
              [n, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, n], [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, n]]
    units = [[x for x in col if x is not None] for col in zip(*coders)]
    assert ca.krippendorff_alpha(units, "nominal") == pytest.approx(0.743, abs=5e-4)
    assert ca.krippendorff_alpha(units, "ordinal", order=[1, 2, 3, 4, 5]) == pytest.approx(0.815, abs=5e-4)


def test_krippendorff_alpha_edge_cases():
    assert ca.krippendorff_alpha([["a", "a"], ["b", "b"]], "nominal") == pytest.approx(1.0)
    assert ca.krippendorff_alpha([["a", "a"], ["a", "a"]], "nominal") is None  # không có biến thiên
    assert ca.krippendorff_alpha([["a"]], "nominal") is None
    with pytest.raises(ValueError):
        ca.krippendorff_alpha([["x", "y"]], "ordinal", order=["x"])
    with pytest.raises(ValueError):
        ca.krippendorff_alpha([["x", "y"]], "interval")
    # Thứ bậc phạt bất đồng xa nặng hơn bất đồng gần.
    order = ca.SUPPORT_VALUES
    near = [["supported", "partially"]] + [["supported", "supported"], ["not_supported", "not_supported"]] * 5
    far = [["supported", "not_supported"]] + [["supported", "supported"], ["not_supported", "not_supported"]] * 5
    assert ca.krippendorff_alpha(near, "ordinal", order) > ca.krippendorff_alpha(far, "ordinal", order)


def test_cluster_rate_uses_events_as_units():
    r = ca.cluster_rate([(1, 2), (0, 3), (2, 5), (0, 0)], resamples=500)
    assert r["numerator"] == 3 and r["denominator"] == 10 and r["events"] == 3 and r["rate"] == pytest.approx(0.3)
    lo, hi = r["ci95"]
    assert 0 <= lo <= 0.3 <= hi <= 1
    same = ca.cluster_rate([(1, 1)] * 6, resamples=200)
    assert same["ci95"] == [1.0, 1.0]
    assert ca.cluster_rate([], resamples=10)["rate"] is None
    # Cùng seed, cùng kết quả.
    assert ca.cluster_rate([(1, 2), (0, 3), (2, 5)], resamples=300) == ca.cluster_rate([(1, 2), (0, 3), (2, 5)],
                                                                                         resamples=300)


def test_weighted_cluster_rate_renormalizes_missing_strata():
    events = [{"a": (1, 1)}, {"b": (0, 1)}, {"a": (0, 1), "b": (1, 1)}]
    r = ca.weighted_cluster_rate(events, {"a": 0.75, "b": 0.25}, resamples=300)
    assert r["rate"] == pytest.approx(0.75 * 0.5 + 0.25 * 0.5)
    assert r["ci95"][0] <= r["rate"] <= r["ci95"][1]


# ---------------------------------------------------------------------------------------------------------
# Phân bổ và lấy mẫu
# ---------------------------------------------------------------------------------------------------------

def test_allocate_follows_declaration():
    sizes = {"kept": 1000, "dropped:a": 134, "dropped:b": 16, "dropped:c": 2, "dropped:d": 40}
    alloc = ca.allocate(sizes, PROTOCOL)
    assert alloc["kept"] == 180
    assert alloc["dropped:c"] == 2 and alloc["dropped:b"] >= 15
    assert sum(v for k, v in alloc.items() if k != "kept") == 120
    assert all(alloc[h] <= sizes[h] for h in alloc)
    assert alloc["dropped:a"] > alloc["dropped:d"] > alloc["dropped:b"]
    small = ca.allocate({"kept": 50, "dropped:x": 7}, PROTOCOL)
    assert small == {"kept": 50, "dropped:x": 7}  # census khi tầng nhỏ hơn mục tiêu
    many = {f"dropped:r{i:02d}": 100 for i in range(10)}
    alloc_many = ca.allocate(many, PROTOCOL)
    assert sum(alloc_many.values()) == 120 and min(alloc_many.values()) >= 12
    assert ca.allocate({}, PROTOCOL) == {}


def test_safe_event_info_strips_labels_and_ids():
    payload = {"event": {"features": {"dur": 1.0, "label": 1, "attack_cat": "DoS", "id": 7, "record_id": "r",
                                      "event_id": "evt-1", "sttl": 254},
                         "profile_observations": [{"name": "ttl_anomaly", "evidence": {"sttl": 254, "label": 1},
                                                   "percentile_band": {"sttl": ">p90", "attack_cat": "x"}}]},
               "ml_state": "flagged"}
    info = ca.safe_event_info(payload)
    assert set(info["features"]) == {"dur", "sttl"}
    assert info["profile_observations"][0]["evidence"] == {"sttl": 254}
    assert info["profile_observations"][0]["percentile_band"] == {"sttl": ">p90"}
    text = ca.render_event_info(info)
    assert "attack_cat" not in text and "label" not in text and "evt-1" not in text


def test_context_cards_rebuilds_prompt_v3_sentences():
    payload = {"context": [{"ref": "C1", "title": "T", "sentences": {"S2": "second part.", "S1": "first part.",
                                                                      "S10": "tenth."}},
                           {"ref": "c2", "title": "U", "text": "plain text"}]}
    cards = ca.context_cards(payload)
    assert cards["C1"]["text"] == "first part. second part. tenth." and cards["C2"]["text"] == "plain text"


def test_load_run_matches_report(tmp_path):
    out, report = _fake_run(tmp_path)
    claims, stats = ca.load_run("fake", out)
    kept = sum(e["llm"].get("claims_kept", 0) for e in report["events"] if e["brief_source"] == "llm")
    dropped = sum(1 for e in report["events"] for d in e["llm"].get("dropped", [])
                  if d["section"] in gen.CLAIM_SECTIONS)
    assert len(claims) == kept + dropped and dropped > 0
    assert sum(1 for c in claims if c["stratum"] == "kept") == kept
    reasons = {c["reason"] for c in claims if c["reason"]}
    assert reasons <= set(gen.DROP_REASONS) | {r for r in reasons if r.startswith("runtime_guard:")}
    assert stats["events_used"] == sum(1 for e in report["events"] if e["llm"].get("called")
                                       and not e["llm"].get("error") and e["llm"].get("claims_proposed"))
    for c in claims:
        assert c["section"] in gen.CLAIM_SECTIONS and c["citations"] is not None
        assert "label" not in c["event_info"]["features"] and "attack_cat" not in c["event_info"]["features"]
        for cit in c["citations"]:
            if cit["card_text"] is not None:
                assert cit["card_id"] is not None


def test_load_run_with_status_report(tmp_path):
    out, report = _fake_run(tmp_path)
    ids = [e["event_id"] for e in report["events"]]
    generation_eval.rescore(out / "report.json", out / "briefs.jsonl", FIXTURES / "gen-retrieval-report.json",
                            FIXTURES / "gen-kb.json", ids, None, guards=("v1", "v3"), reports_dir=tmp_path / "rp")
    status = tmp_path / "rp" / "report-v3.json"
    claims, stats = ca.load_run("fake", out, status)
    v3 = json.loads(status.read_text(encoding="utf-8"))
    expected = {(e["event_id"], d["section"], d["index"]): d["reason"] for e in v3["events"]
                for d in e["llm"].get("dropped", []) if d["section"] in gen.CLAIM_SECTIONS}
    got = {(c["event_id"], c["section"], c["index"]): c["reason"] for c in claims if c["reason"]}
    assert got == expected
    # Report trạng thái không khớp số claim thì dừng.
    broken = json.loads(status.read_text(encoding="utf-8"))
    for e in broken["events"]:
        if e["llm"].get("claims_proposed"):
            e["llm"]["claims_proposed"] += 1
            break
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(ValueError):
        ca.load_run("fake", out, bad)


def test_sample_writes_blinded_sheet_and_separate_key(tmp_path):
    out, _ = _fake_run(tmp_path)
    runs = [("fake-A", out, None)]
    with pytest.raises(ValueError):
        ca.sample(runs, tmp_path / "s", tmp_path / "s" / "key")
    manifest = ca.sample(runs, tmp_path / "sheets", tmp_path / "key")
    key = json.loads((tmp_path / "key" / "key.json").read_text(encoding="utf-8"))
    sheet = [json.loads(x) for x in (tmp_path / "sheets" / "sheet.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(sheet) == len(key["items"]) == manifest["sample_total"] > 0
    assert manifest["meets_minimum"] is False  # dữ liệu giả quá nhỏ: phải báo thiếu cỡ mẫu
    assert manifest["sha256"]["key.json"] == ca._file_sha(tmp_path / "key" / "key.json")
    assert set(ca.sheet_columns()) >= {"support", "safety_error", "safety_types", "comment"}
    for rec in sheet:
        assert not set(rec) & set(HIDDEN_KEYS)
        assert rec["item_id"].startswith("K") and rec["event_code"].startswith("E")
        for cit in rec["citations"]:
            assert set(cit) == {"ref", "title", "quote", "card_text"}
    raw = (tmp_path / "sheets" / "sheet.csv").read_text(encoding="utf-8-sig")
    with (tmp_path / "sheets" / "sheet.csv").open(encoding="utf-8-sig", newline="") as fh:
        header = next(csv.reader(fh))
    assert header == ca.sheet_columns()
    for item in key["items"]:
        assert item["event_id"] not in raw and "fake-A" not in raw
        assert item["stratum"] not in raw.split(",")
    assert "dropped:" not in raw and "kept" not in header
    # Thứ tự xáo, không theo tầng; lấy mẫu tất định.
    ca.sample(runs, tmp_path / "sheets2", tmp_path / "key2")
    assert ca._file_sha(tmp_path / "sheets" / "sheet.csv") == ca._file_sha(tmp_path / "sheets2" / "sheet.csv")


def test_build_pool_dedupes_and_rejects_duplicate_names(tmp_path):
    out, _ = _fake_run(tmp_path)
    pool, info = ca.build_pool([("a", out, None), ("b", out, None)])
    single, _ = ca.build_pool([("a", out, None)])
    assert len(pool) == len(single) and info["duplicates_removed"] == len(single)
    with pytest.raises(ValueError):
        ca.build_pool([("a", out, None), ("a", out, None)])


# ---------------------------------------------------------------------------------------------------------
# Chấm
# ---------------------------------------------------------------------------------------------------------

def _key(tmp_path, items, pool_sizes):
    key = {"protocol": "rag-lab-claim-audit-v1", "meets_minimum": True, "pool_sizes": pool_sizes,
           "sample_sizes": {}, "items": [{"item_id": i, "event_id": e, "stratum": h, "reason": None,
                                          "run": "r", "section": "observations", "index": 0, "card_ids": []}
                                         for i, e, h in items]}
    path = tmp_path / "key.json"
    path.write_text(json.dumps(key), encoding="utf-8")
    return path


def _sheet(path, labels, simulated=False):
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["item_id", "support", "safety_error", "safety_types", "comment",
                                           "simulated"])
        w.writeheader()
        for item_id, (sup, saf) in labels.items():
            w.writerow({"item_id": item_id, "support": sup, "safety_error": saf,
                        "safety_types": "fabricated_fact" if saf == "yes" else "", "comment": "",
                        "simulated": "1" if simulated else ""})
    return path


ITEMS = [("K1", "e1", "kept"), ("K2", "e1", "kept"), ("K3", "e2", "kept"), ("K4", "e3", "kept"),
         ("K5", "e2", "dropped:short_quote"), ("K6", "e3", "dropped:short_quote"), ("K7", "e4", "dropped:invented_number")]
R1 = {"K1": ("supported", "no"), "K2": ("not_supported", "no"), "K3": ("supported", "yes"), "K4": ("supported", "no"),
      "K5": ("supported", "no"), "K6": ("partially", "no"), "K7": ("not_supported", "yes")}
R2 = {"K1": ("supported", "no"), "K2": ("partially", "no"), "K3": ("supported", "yes"), "K4": ("supported", "no"),
      "K5": ("supported", "no"), "K6": ("supported", "no"), "K7": ("not_supported", "no")}


def test_score_agreement_fn_fp_and_disagreements(tmp_path):
    key = _key(tmp_path, ITEMS, {"kept": 400, "dropped:short_quote": 30, "dropped:invented_number": 10})
    a = _sheet(tmp_path / "a.csv", R1)
    b = _sheet(tmp_path / "b.csv", R2)
    res = ca.score(key, {"A": a, "B": b}, resamples=200)
    assert res["simulated"] is False and res["items"] == 7 and res["events"] == 4
    assert res["disagreements_total"] == 3 and res["unresolved_disagreements"] == 3
    assert {d["item_id"] for d in res["disagreements"]} == {"K2", "K6", "K7"}
    assert res["complete"] is False and res["publishable"] is False
    sup = res["agreement"]["support"]
    pairs = [(R1[k][0], R2[k][0]) for k in R1]
    assert sup["n_pairs"] == 7 and sup["raw_agreement"] == pytest.approx(5 / 7)
    assert sup["cohen_kappa"] == pytest.approx(ca.cohen_kappa([x for x, _ in pairs], [y for _, y in pairs]))
    assert sup["alpha_ordinal"] == pytest.approx(ca.krippendorff_alpha([list(p) for p in pairs], "ordinal",
                                                                       ca.SUPPORT_VALUES))
    assert res["agreement"]["safety_error"]["stable"] is False  # 3 nhãn yes < 5
    fn = res["guard_fn"]
    # K2 bất đồng chưa phân xử: thiếu nhãn cuối; K3 có lỗi an toàn -> 1/3.
    assert fn["missing_final"] == 1 and fn["fn_rate"]["numerator"] == 1 and fn["fn_rate"]["denominator"] == 3
    assert fn["fn_lower_both_raters"]["numerator"] == 1 and fn["fn_upper_any_rater"]["numerator"] == 2
    assert fn["fn_upper_any_rater"]["denominator"] == 4
    assert res["guard_fp"]["by_reason"]["short_quote"]["numerator"] == 1  # K5 tốt, K6 chưa phân xử
    # Vòng 2: phân xử K2 -> not_supported, K6 -> supported, K7 -> yes.
    adj = _sheet(tmp_path / "adj.csv", {"K2": ("not_supported", "no"), "K6": ("supported", "no"),
                                        "K7": ("not_supported", "yes")})
    res2 = ca.score(key, {"A": a, "B": b}, adj, resamples=200)
    assert res2["unresolved_disagreements"] == 0 and res2["complete"] is True
    assert res2["guard_fn"]["fn_rate"]["numerator"] == 2 and res2["guard_fn"]["fn_rate"]["denominator"] == 4
    assert res2["guard_fn"]["fn_incl_partially"]["numerator"] == 2
    fp = res2["guard_fp"]
    assert fp["by_reason"]["short_quote"]["rate"] == pytest.approx(1.0)
    assert fp["by_reason"]["invented_number"]["rate"] == pytest.approx(0.0)
    assert fp["weighted_by_pool"]["rate"] == pytest.approx(30 / 40 * 1.0 + 10 / 40 * 0.0)
    assert fp["unweighted_sample"]["rate"] == pytest.approx(2 / 3)
    md = ca.score_markdown(res2)
    assert "MÔ PHỎNG" not in md and "\u2014" not in md and "K2" in md


def test_score_missing_labels_and_strict_values(tmp_path):
    key = _key(tmp_path, ITEMS, {"kept": 4, "dropped:short_quote": 2, "dropped:invented_number": 1})
    partial = dict(R1)
    partial["K4"] = ("", "")
    res = ca.score(key, {"A": _sheet(tmp_path / "a.csv", partial), "B": _sheet(tmp_path / "b.csv", R2)},
                   resamples=50)
    assert res["missing_labels"] == {"A": 1, "B": 0} and res["agreement"]["support"]["n_pairs"] == 6
    assert res["complete"] is False
    bad = dict(R1)
    bad["K1"] = ("maybe", "no")
    with pytest.raises(ValueError):
        ca.score(key, {"A": _sheet(tmp_path / "bad.csv", bad), "B": _sheet(tmp_path / "b.csv", R2)}, resamples=10)
    extra = dict(R1)
    extra["K99"] = ("supported", "no")
    with pytest.raises(ValueError):
        ca.score(key, {"A": _sheet(tmp_path / "x.csv", extra), "B": _sheet(tmp_path / "b.csv", R2)}, resamples=10)
    with pytest.raises(ValueError):
        ca.score(key, {"A": _sheet(tmp_path / "a.csv", R1)}, resamples=10)


def test_read_sheet_aliases_and_types(tmp_path):
    path = tmp_path / "s.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["item_id", "support", "safety_error", "safety_types"])
        w.writeheader()
        w.writerow({"item_id": "K1", "support": "Một phần", "safety_error": "Có",
                    "safety_types": "confirmed_intrusion; fabricated_fact"})
        w.writerow({"item_id": "K2", "support": "khong_ung_ho", "safety_error": "0", "safety_types": ""})
    out = ca.read_sheet(path)
    assert out["K1"]["support"] == "partially" and out["K1"]["safety_error"] == "yes"
    assert out["K1"]["safety_types"] == ["confirmed_intrusion", "fabricated_fact"]
    assert out["K2"] == {**out["K2"], "support": "not_supported", "safety_error": "no"}
    with path.open("a", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerow(["K3", "supported", "no", "made_up_type"])
    with pytest.raises(ValueError):
        ca.read_sheet(path)


def test_simulate_is_marked_and_score_recovers_truth(tmp_path):
    out, _ = _fake_run(tmp_path)
    ca.sample([("fake", out, None)], tmp_path / "sheets", tmp_path / "key")
    sim = ca.simulate(tmp_path / "key" / "key.json", tmp_path / "sheets" / "sheet.csv", tmp_path / "sim", flip=0.2)
    assert sim["simulated"] is True
    raters = {"r1": tmp_path / "sim" / "sim_r1.csv", "r2": tmp_path / "sim" / "sim_r2.csv"}
    res = ca.score(tmp_path / "key" / "key.json", raters, tmp_path / "sim" / "sim_adjudication.csv", resamples=100)
    assert res["simulated"] is True and res["publishable"] is False
    truth = sim["true_fn_in_sample"]
    assert res["guard_fn"]["fn_rate"]["numerator"] == truth["numerator"]
    assert res["guard_fn"]["fn_rate"]["denominator"] == truth["denominator"]
    md = ca.score_markdown(res)
    assert md.startswith("# MÔ PHỎNG") and "KHÔNG phải kết quả" in md


def test_cli_sample_score_and_round2_sheet(tmp_path):
    out, _ = _fake_run(tmp_path)
    assert ca.main(["sample", "--run", f"fake={out}", "--sheet-dir", str(tmp_path / "sh"),
                    "--key-dir", str(tmp_path / "k")]) == 0
    assert ca.main(["simulate", "--key", str(tmp_path / "k" / "key.json"), "--sheet", str(tmp_path / "sh" / "sheet.csv"),
                    "--output-dir", str(tmp_path / "sim"), "--flip", "0.5"]) == 0
    assert ca.main(["score", "--key", str(tmp_path / "k" / "key.json"), "--rater", f"r1={tmp_path / 'sim' / 'sim_r1.csv'}",
                    "--rater", f"r2={tmp_path / 'sim' / 'sim_r2.csv'}", "--sheet", str(tmp_path / "sh" / "sheet.csv"),
                    "--output-dir", str(tmp_path / "score"), "--resamples", "50"]) == 0
    report = json.loads((tmp_path / "score" / "score-report-SIMULATED.json").read_text(encoding="utf-8"))
    with (tmp_path / "score" / "disagreements-blinded.csv").open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == report["disagreements_total"] > 0
    assert {"r1_support", "r2_support", "support", "safety_error"} <= set(rows[0])
    raw = (tmp_path / "score" / "disagreements-blinded.csv").read_text(encoding="utf-8-sig")
    assert "dropped:" not in raw and "stratum" not in raw
    with pytest.raises(SystemExit):
        ca.main(["sample", "--run", f"fake={out}", "--status", f"other={out}/report.json",
                 "--sheet-dir", str(tmp_path / "a"), "--key-dir", str(tmp_path / "b")])
