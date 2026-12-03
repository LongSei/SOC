"""Fixture tổng hợp; không dùng API hay packet thật."""
import json
from pathlib import Path
import pytest
from llm.offline_replay import replay

PACKET = Path("tests/llm/fixtures/offline-replay/packet.json")


def test_saved_candidates_rejected_without_mutating_packet():
    before = PACKET.read_bytes()
    report = replay(PACKET)
    cases = {r["case_id"]: r for r in report["cases"]}
    for case, code in [("priority", "ERR_LLM_PRIORITY_ASSERTION"),
                       ("protocol", "ERR_LLM_PROTOCOL_ASSERTION"),
                       ("corpus", "ERR_LLM_SOURCE_CHARACTERIZATION")]:
        assert cases[case]["replay_status"] == "failure"
        assert cases[case]["error_code"] == code
    assert cases["control"]["replay_status"] == "success"
    assert cases["not-run"]["replay_status"] == "not_replayed"
    assert report["provider_calls"] == 0
    assert report["semantic_pass_rate"] is None
    assert PACKET.read_bytes() == before


def test_unknown_core_prefix_fails_instead_of_guessing(tmp_path):
    data = json.loads(PACKET.read_bytes())
    data[0]["result"]["summary"] = "unknown core prefix"
    packet = tmp_path / "packet.json"
    packet.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="prefix"):
        replay(packet)
