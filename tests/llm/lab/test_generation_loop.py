"""Biến thể prompt và mã câu cho vòng lặp sinh brief (llm/lab/generation-loop.v1.json); không network."""
import json
from pathlib import Path

import pytest

from llm.lab import generation as gen

FIXTURES = Path(__file__).parent / "fixtures"


def test_prompt_files_exist_and_differ():
    texts = {v: gen.load_system_prompt(gen.prompt_path(v)) for v in gen.PROMPT_VARIANTS}
    assert len(set(texts.values())) == len(gen.PROMPT_VARIANTS)
    for v, name in gen.PROMPT_VARIANTS.items():
        assert name in texts[v] and "\u2014" not in texts[v]
    assert "MÃ CÂU" in texts["v3"] and "single_packet_probe" in texts["v2"]
    with pytest.raises(ValueError):
        gen.prompt_path("v9")


def test_card_sentences_are_substrings_and_long_enough():
    text = "Short title. Adversaries may scan IP blocks to gather victim network information.  Ok. " \
           "Network DoS can be performed by exhausting the network bandwidth services rely on."
    sents = gen.card_sentences(text)
    assert all(gen.norm_ws(s) in gen.norm_ws(text) for s in sents) and sents[0][0] == "S"
    assert all(len(s.split()) >= gen.MIN_QUOTE_WORDS for s in sents)
    assert gen.card_sentences("tiny card") == ["tiny card"]


def _ctx(text):
    return {"blocks": [{"ref": "C1", "card_id": "technique:T1595", "slot": "technique", "title": "T", "text": text}],
            "ref_map": {"C1": "technique:T1595"}}


def test_resolve_sentence_quotes_and_verify():
    text = "Adversaries may scan IP blocks to gather victim network information. Scans may involve many ports."
    ctx = _ctx(text)
    data = {"summary": "S.", "observations": [], "recommended_checks": [], "limitations": [],
            "hypotheses": [{"text": "Có thể là quét mạng.", "citations": [{"ref": "c1", "quote": "S1"}]},
                           {"text": "Có thể quét nhiều cổng.", "citations": [{"ref": "C1", "quote": "[S9]"}]}]}
    resolved = gen.resolve_sentence_quotes(data, ctx)
    assert resolved["hypotheses"][0]["citations"][0]["quote"] == gen.card_sentences(text)[0]
    assert resolved["hypotheses"][1]["citations"][0]["quote"] == "[S9]"
    assert data["hypotheses"][0]["citations"][0]["quote"] == "S1"  # không sửa input
    ev = gen.EventInput(features={}, prediction={"binary_prediction": 1, "priority": "Medium"})
    r = gen.verify_output(resolved, ctx, ev, "v2")
    assert r["claims_kept"] == 1 and r["dropped_by_reason"] == {"quote_not_substring": 1}


def test_build_prompt_v3_sends_sentences_not_text():
    ctx = _ctx("Adversaries may scan IP blocks to gather victim network information.")
    ev = gen.EventInput(features={"dur": 1.0}, prediction={"binary_prediction": 1, "priority": "Medium"})
    p3 = gen.build_prompt(ev, {}, ctx, {"binary_prediction": 1}, "v3")
    block = json.loads(p3["user"])["context"][0]
    assert "text" not in block and block["sentences"] == {"S1": ctx["blocks"][0]["text"]}
    assert p3["version"] == "brief-lab-v3" and "MÃ CÂU" in p3["system"]
    p1 = gen.build_prompt(ev, {}, ctx, {"binary_prediction": 1})
    assert p1["version"] == "brief-lab-v1" and "text" in json.loads(p1["user"])["context"][0]


def test_fake_llm_cli_records_prompt(tmp_path):
    out = tmp_path / "o"
    gen.main(["--retrieval-report", str(FIXTURES / "gen-retrieval-report.json"), "--kb", str(FIXTURES / "gen-kb.json"),
              "--output-dir", str(out), "--fake-llm", "--max-calls", "1", "--prompt", "v2"])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["prompt_version"] == "brief-lab-v2"
    first = json.loads((out / "prompts.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert first["system_version"] == "brief-lab-v2"
