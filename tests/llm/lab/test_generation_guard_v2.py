"""Guard sinh brief v2 (llm/lab/generation-guard.v2.json) và chấm lại offline bằng phát lại; không network."""
import json
from pathlib import Path

import pytest

from llm.lab import generation as gen
from llm.lab import generation_eval

FIXTURES = Path(__file__).parent / "fixtures"
CARD = ("UNSW-NB15 feature dttl (integer): Destination to source time to live value. Train distribution: all nine "
        "deciles p10 to p90 equal 29. Values outside the common train values may reflect a different path length, "
        "operating system or crafted packets.")
QUOTE = "Values outside the common train values may reflect a different path length"
PB = "Network segmentation involves dividing a network into smaller, isolated segments to control traffic."


def _ctx():
    blocks = [{"ref": "C1", "card_id": "feature:dttl", "text": CARD}, {"ref": "C2", "card_id": "playbook:seg", "text": PB}]
    return {"blocks": blocks, "ref_map": {b["ref"]: b["card_id"] for b in blocks}}


def _event():
    return gen.EventInput(features={"dttl": 252, "sload": 100000000.0, "sbytes": 200},
                          prediction={"binary_prediction": 1, "priority": "Medium", "score": 0.9})


def _out(section, text, ref="C1", quote=QUOTE):
    data = {"summary": "Tóm tắt.", "observations": [], "hypotheses": [], "recommended_checks": [], "limitations": []}
    data[section] = [{"text": text, "citations": [{"ref": ref, "quote": quote}]}]
    return data


def _reason(guard, section, text, **kw):
    r = gen.verify_output(_out(section, text, **kw), _ctx(), _event(), guard)
    return r["drops"][0]["reason"] if r["drops"] else None


@pytest.mark.parametrize("section,text,kw", [
    ("observations", "dttl là 252, ngoài dải thường thấy (p10-p90 là 29).", {}),                       # G3
    ("observations", "sload đạt 100,000,000.0, cao hơn nhóm p90 của train.", {}),                     # G1
    ("observations", "sload vượt ngưỡng phân vị thứ 90 của train, dttl là 252.", {}),                 # G2
    ("hypotheses", "There is a possibility of a scanning operation.", {}),                            # G4
    ("recommended_checks", "Kiểm tra phân đoạn mạng để đảm bảo các hệ thống quan trọng đã được cô lập.",
     {"ref": "C2", "quote": PB}),                                                                      # G5
])
def test_v2_keeps_cases_v1_drops(section, text, kw):
    assert _reason("v1", section, text, **kw) is not None
    assert _reason("v2", section, text, **kw) is None


@pytest.mark.parametrize("section,text,kw,reason", [
    ("observations", "dttl là 253.", {}, "invented_number"),                       # số không có ở event lẫn thẻ cite
    ("observations", "Có 90 kết nối lặp lại.", {}, "invented_number"),             # G2 không che số thường
    ("observations", "sload đạt 100,000,001.0.", {}, "invented_number"),
    ("observations", "dttl là 29.", {"ref": "C2", "quote": PB}, "invented_number"),  # 29 chỉ có ở thẻ không cite
    ("hypotheses", "Đây chắc chắn là quét mạng, there is a possibility.", {}, "hypothesis_not_hedged"),
    ("recommended_checks", "Hệ thống đã được cô lập.", {"ref": "C2", "quote": PB}, "remediation_executed"),
    ("observations", "dttl là 252.", {"quote": "path length"}, "short_quote"),
    ("observations", "dttl là 252.", {"quote": "Values outside the train values may reflect a path"},
     "quote_not_substring"),
])
def test_v2_still_drops(section, text, kw, reason):
    assert _reason("v2", section, text, **kw) == reason


def test_invalid_guard_rejected():
    with pytest.raises(ValueError):
        gen.check_text("x", _event(), section="summary", guard="v3")


def _fake_run(tmp_path, guard):
    out = tmp_path / guard
    gen.main(["--retrieval-report", str(FIXTURES / "gen-retrieval-report.json"), "--kb", str(FIXTURES / "gen-kb.json"),
              "--output-dir", str(out), "--fake-llm", "--max-calls", "3", "--guard", guard])
    return out, json.loads((out / "report.json").read_text(encoding="utf-8"))


def test_v2_only_relaxes_and_still_catches_fake_errors(tmp_path):
    _, r1 = _fake_run(tmp_path, "v1")
    _, r2 = _fake_run(tmp_path, "v2")
    assert r1["guard"] == "v1" and r2["guard"] == "v2"
    assert r2["totals"]["dropped_by_reason"] == r1["totals"]["dropped_by_reason"]
    for e1, e2 in zip(r1["events"], r2["events"]):
        lost1 = {(d["section"], d["index"]) for d in e1["llm"].get("dropped", [])}
        lost2 = {(d["section"], d["index"]) for d in e2["llm"].get("dropped", [])}
        assert lost2 <= lost1


def test_default_guard_is_v1(tmp_path):
    out = tmp_path / "d"
    gen.main(["--retrieval-report", str(FIXTURES / "gen-retrieval-report.json"), "--kb", str(FIXTURES / "gen-kb.json"),
              "--output-dir", str(out)])
    assert json.loads((out / "report.json").read_text(encoding="utf-8"))["guard"] == "v1"


def test_rescore_replay_reproduces_v1(tmp_path):
    out, report = _fake_run(tmp_path, "v1")
    ids = tmp_path / "ids.txt"
    ids.write_text("\n".join(e["event_id"] for e in report["events"]) + "\n", encoding="utf-8")
    res = generation_eval.rescore(out / "report.json", out / "briefs.jsonl", FIXTURES / "gen-retrieval-report.json",
                                  FIXTURES / "gen-kb.json", ids.read_text().split(), None)
    assert res["sanity_v1_reproduces_original"] is True
    assert res["results"]["v1"]["claims_kept"] == report["totals"]["claims_kept"]
    assert res["results"]["v2"]["claims_kept"] >= res["results"]["v1"]["claims_kept"]
    assert len(res["items"]) == sum(len(e["llm"].get("dropped", [])) for e in report["events"])
    res2 = generation_eval.rescore(out / "report.json", out / "briefs.jsonl", FIXTURES / "gen-retrieval-report.json",
                                   FIXTURES / "gen-kb.json", ids.read_text().split(), None, reports_dir=tmp_path / "rp")
    replayed = json.loads((tmp_path / "rp" / "report-v2.json").read_text(encoding="utf-8"))
    assert replayed["guard"] == "v2" and replayed["totals"]["claims_kept"] == res2["results"]["v2"]["claims_kept"]
    assert "brief" not in replayed["events"][0] and "_prompt" not in json.dumps(replayed)
    md = generation_eval.rescore_markdown(res)
    assert "True" in md and "\u2014" not in md


def test_reconstruct_rejects_report_without_drops():
    rec = {"event_id": "e", "brief_source": "llm", "llm": {"claims_proposed": 3, "claims_kept": 1}}
    with pytest.raises(ValueError):
        generation_eval.reconstruct_output(rec, {"observations": [{"text": "a", "citations": []}]})


def test_replay_provider_order_and_errors():
    p = generation_eval.ReplayProvider([{"a": 1}, gen.GenerationError("ERR_LLM_TIMEOUT")])
    assert json.loads(p({"user": ""})) == {"a": 1}
    with pytest.raises(gen.GenerationError):
        p({"user": ""})
    with pytest.raises(ValueError):
        p({"user": ""})
