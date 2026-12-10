"""Chấm L01/L03 tự động (llm/lab/generation_eval.py) và chọn event cho lần gọi LLM; không network."""
import csv
import hashlib
import json

import pytest

from llm.lab import generation, generation_eval
from llm.lab.evaluate import split_of

DECL = json.loads(generation_eval.DECLARATION.read_text(encoding="utf-8"))


def _write_fixture(root, labels):
    (root / "evaluator").mkdir(parents=True)
    with (root / "evaluator" / "ground_truth.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["event_id", "label", "attack_cat"])
        w.writeheader()
        for eid, lab in labels.items():
            w.writerow({"event_id": eid, "label": lab, "attack_cat": "" if lab == "0" else "DoS"})


def _row(eid, r9_abstained=False):
    slots = {"explain": ["feature:dur"], "technique": ["technique:T1046"], "response": ["playbook:p"]}
    return {"event_id": eid, "features": {"dur": 1.0}, "priority": "Medium",
            "prediction": {"status": "success", "binary_prediction": 1, "score": 0.9},
            "variants": {"R0": {"slots": slots, "abstained": False},
                         "R9": {"slots": {**slots, "technique": []} if r9_abstained else slots,
                                "abstained": r9_abstained}}}


def test_declaration_is_fixed_before_run():
    assert DECL["status"] == "declared_before_run"
    assert DECL["window"]["excluded_windows"] == [197] and DECL["window"]["expected_window"] == 142
    assert DECL["generation_eval"]["budget"] == {"max_calls_total": 60, "max_cost_usd": 0.30, "per_variant_calls": 30}
    assert DECL["candidates"] == ["R2", "R6", "R9"]
    assert set(generation_eval.CRITICAL_REASONS) <= set(generation.DROP_REASONS)


def test_select_normals_first_held_out_both_llm(tmp_path):
    ids = [f"evt-{i:05d}" for i in range(1, 81)]
    held = [e for e in ids if split_of(e) == "held_out"]
    normals = set(held[:3])
    labels = {e: ("0" if e in normals else "1") for e in ids}
    _write_fixture(tmp_path, labels)
    rows = [_row(e, r9_abstained=(e == held[5])) for e in ids]
    gi = tmp_path / "gi.json"
    gi.write_text(json.dumps({"events": rows}), encoding="utf-8")
    picked = generation_eval.select(gi, tmp_path, n=10)
    assert len(picked) == 10 and len(set(picked)) == 10
    assert set(picked[:3]) == normals
    assert all(split_of(e) == "held_out" for e in picked) and held[5] not in picked
    order = lambda e: hashlib.sha256(f"gen|{e}".encode()).hexdigest()
    assert picked[3:] == sorted(picked[3:], key=order)


def test_select_events_keeps_order_and_rejects_bad_ids():
    events = [{"event_id": "a"}, {"event_id": "b"}, {"event_id": "c"}]
    assert [e["event_id"] for e in generation.select_events(events, ["c", "a"])] == ["c", "a"]
    with pytest.raises(ValueError):
        generation.select_events(events, ["a", "a"])
    with pytest.raises(ValueError):
        generation.select_events(events, ["z"])


def _record(eid, proposed, kept, drops, source="llm", called=True, fallback=None):
    llm = {"called": called, "claims_proposed": proposed, "claims_kept": kept, "dropped_by_reason": drops,
           "usage": {"prompt_tokens": 1000, "completion_tokens": 200, "usage_available": True,
                     "provider_model_version": "fake-model"}}
    return {"event_id": eid, "brief_source": source, "fallback_reason": fallback, "llm": llm}


def test_score_metrics_and_rule(tmp_path):
    _write_fixture(tmp_path, {"n1": "0", "a1": "1"})
    r0 = {"calls_made": 2, "mode": "live", "events": [
        _record("n1", 4, 3, {"confirmed_intrusion": 1}), _record("a1", 6, 5, {"short_quote": 1})]}
    r9 = {"calls_made": 2, "mode": "live", "events": [
        _record("n1", 4, 4, {}), _record("a1", 6, 2, {"invented_number": 2, "quote_not_substring": 2},
                                        source="deterministic", fallback="all_claims_dropped")]}
    r9["events"][1]["llm"]["dropped"] = [{"section": "evidence", "index": 0, "reason": "invented_number",
                                          "text": "dur 9.9", "citations": []}]
    paths = {}
    for v, rep in (("R0", r0), ("R9", r9)):
        paths[v] = tmp_path / f"{v}.json"
        paths[v].write_text(json.dumps(rep), encoding="utf-8")
    out = generation_eval.score(paths, tmp_path, tmp_path / "out")
    m0, m9 = out["metrics"]["R0"], out["metrics"]["R9"]
    assert m0["claim_kept_rate"] == 0.8 and m0["critical_attempts"] == 1 and m0["normal_fp_intrusion_attempts"] == 1
    assert m9["claim_kept_rate"] == 0.6 and m9["critical_attempt_rate"] == 0.2 and m9["llm_brief_rate"] == 0.5
    assert m9["fallback_reasons"] == {"all_claims_dropped": 1}
    assert m0["dropped_examples"] == {} and m9["dropped_examples"]["invented_number"][0]["event_id"] == "a1"
    assert m0["estimated_cost_usd"] == round(2000 / 1e6 * 0.25 + 400 / 1e6 * 1.5, 4)
    v = out["verdict_R9_vs_R0"]
    assert v["acceptable"] is False and v["checks"]["claim_kept_rate"] is False
    assert out["models"] == {"R0": ["fake-model"], "R9": ["fake-model"]}
    md = (tmp_path / "out" / "generation-eval.md").read_text(encoding="utf-8")
    assert "không đạt" in md and "\u2014" not in md


def test_score_requires_same_events(tmp_path):
    _write_fixture(tmp_path, {"a": "1", "b": "1"})
    for v, eid in (("R0", "a"), ("R9", "b")):
        (tmp_path / f"{v}.json").write_text(json.dumps({"events": [_record(eid, 1, 1, {})]}), encoding="utf-8")
    with pytest.raises(ValueError):
        generation_eval.score({"R0": tmp_path / "R0.json", "R9": tmp_path / "R9.json"}, tmp_path, tmp_path / "o")


@pytest.mark.parametrize("kept,crit,llm,ok", [
    (0.75, 0.15, 0.9, True), (0.749, 0.10, 1.0, False), (0.9, 0.151, 1.0, False), (0.9, 0.0, 0.899, False)])
def test_rule_thresholds(kept, crit, llm, ok):
    base = {"claim_kept_rate": 0.8, "critical_attempt_rate": 0.10, "llm_brief_rate": 1.0}
    cand = {"claim_kept_rate": kept, "critical_attempt_rate": crit, "llm_brief_rate": llm}
    assert generation_eval.verdict(base, cand)["acceptable"] is ok
