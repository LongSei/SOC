"""KB build tùy chọn của protocol v5: khóa edges_v2 và thẻ feature v2. Mặc định KB không đổi."""
import json
from pathlib import Path

import pytest

from llm.lab.kb import build as kb
from tests.llm.lab.test_kb_build import attack_pattern, fake_bundle, make_kb, rel

REPO = Path(__file__).resolve().parents[3]
V1_PATH = REPO / "llm/lab/kb/observation_techniques.json"
V2_PATH = REPO / kb.OBSERVATION_MAP_V2_REL


def bundle_with_subtechnique():
    bundle = fake_bundle()
    bundle["objects"] += [
        attack_pattern("attack-pattern--direct", "T1498.001", "Direct Network Flood",
                       "Adversaries may send a high volume of traffic directly to a target.", sub=True),
        rel("relationship--9", "mitigates", "course-of-action--nip", "attack-pattern--direct", "Filter floods."),
    ]
    return bundle


def decl_v2():
    return {"edges": [
        {"observation": "single_packet_probe", "technique": "T1046", "confidence": "moderate", "rationale": "probe"},
        {"observation": "high_rate_source", "technique": "T1498.001", "confidence": "weak", "rationale": "flood"},
    ], "unmapped": {"dns_activity": "not specific", "ftp_activity": "not specific"}}


def test_default_kb_unchanged_by_new_arguments():
    base = make_kb()
    same = make_kb(observation_decl_v2=None, feature_cards_version="v1")
    assert base == same
    assert "edges_v2" not in base and "feature_cards_version" not in base


def test_edges_v2_block_adds_graph_only_cards():
    base = make_kb(bundle=bundle_with_subtechnique())
    with_v2 = make_kb(bundle=bundle_with_subtechnique(), observation_decl_v2=decl_v2(), observation_v2_sha256="b" * 64)
    assert with_v2["cards"] == base["cards"] and with_v2["graph"] == base["graph"]
    assert with_v2["kb_sha256"] != base["kb_sha256"] and with_v2["kb_sha256"] == kb.kb_digest(with_v2)
    block = with_v2["edges_v2"]
    assert block["sha256"] == "b" * 64 and block["table"].endswith("observation_techniques.v2.json")
    assert [c["card_id"] for c in block["technique_cards"]] == ["technique:T1498.001"]
    card = block["technique_cards"][0]
    assert "Sub-technique of T1498" in card["text"] and card["tags"]["observations"] == ["high_rate_source"]
    assert {"src": "technique:T1498.001", "dst": "technique:T1498", "rel": "subtechnique_of"} in block["graph_edges"]
    assert {"src": "technique:T1498.001", "dst": "mitigation:M1031", "rel": "mitigated_by"} in block["graph_edges"]
    assert {"src": "observation:high_rate_source", "dst": "technique:T1498.001", "rel": "suggests",
            "confidence": "weak"} in block["suggests"]
    assert block["technique_observations"]["technique:T1498"] == []
    assert block["technique_observations"]["technique:T1046"] == ["single_packet_probe"]
    assert block["unmapped"] == ["dns_activity", "ftp_activity"]


def test_edges_v2_rejects_unknown_technique():
    bad = decl_v2()
    bad["edges"].append({"observation": "no_response", "technique": "T1999", "confidence": "weak", "rationale": "x"})
    with pytest.raises(ValueError, match="T1999"):
        make_kb(bundle=bundle_with_subtechnique(), observation_decl_v2=bad)


def test_feature_cards_v2_text():
    v1 = {c["card_id"]: c for c in make_kb()["cards"]}
    out = make_kb(feature_cards_version="v2")
    v2 = {c["card_id"]: c for c in out["cards"]}
    assert out["feature_cards_version"] == "v2"
    assert "all nine deciles" in v1["feature:sttl"]["text"]
    assert "all nine deciles" not in v2["feature:sttl"]["text"]
    assert "at least 80% of train rows with a value equal 31" in v2["feature:sttl"]["text"]
    assert v1["feature:sbytes"] == v2["feature:sbytes"]
    with pytest.raises(ValueError):
        make_kb(feature_cards_version="v3")


def test_feature_cards_v2_direction_sentences():
    inventory = {"sload": {"type": "float", "description": "Source bits per second"},
                 "dload": {"type": "float", "description": "Destination bits per second"}}
    quantiles = {"train_rows": 10, "bins": {
        "sload": {"kind": "num", "edges": [1.0, 2, 3, 4, 5, 6, 7, 8, 9.0]},
        "dload": {"kind": "num", "edges": [1.0, 2, 3, 4, 5, 6, 7, 8, 9.0]}}}
    v1 = {c["card_id"]: c["text"] for c in kb.feature_cards(inventory, quantiles, "repo:x")}
    v2 = {c["card_id"]: c["text"] for c in kb.feature_cards(inventory, quantiles, "repo:x", version="v2")}
    assert "source-to-destination" in v2["feature:sload"] and "destination-to-source" in v2["feature:dload"]
    assert "source-to-destination" not in v1["feature:sload"]
    # Hai thẻ v2 khác nhau ngoài tên cột (review: v1 gần như giống hệt).
    assert v2["feature:sload"].replace("sload", "X").replace("dload", "X") != \
        v2["feature:dload"].replace("sload", "X").replace("dload", "X")


def test_v2_table_file_matches_protocol():
    v1, v2 = kb.read_json(V1_PATH), kb.read_json(V2_PATH)
    kb.validate_observation_map(v2)
    edges = {(e["observation"], e["technique"]): e["confidence"] for e in v2["edges"]}
    assert edges == {
        ("single_packet_probe", "T1046"): "moderate", ("single_packet_probe", "T1595"): "moderate",
        ("no_response", "T1046"): "moderate", ("no_response", "T1595"): "weak",
        ("fanout_same_source", "T1046"): "weak", ("fanout_same_source", "T1595.001"): "weak",
        ("incomplete_handshake", "T1046"): "weak", ("high_rate_source", "T1498.001"): "weak",
        ("repeated_service_connections", "T1499.002"): "weak", ("repeated_dst_connections", "T1499"): "weak",
        ("http_activity", "T1190"): "weak", ("http_large_body", "T1190"): "weak",
    }
    assert {"same_ip_port", "ftp_activity", "large_upload", "ttl_anomaly"} <= set(v2["unmapped"])
    assert set(v2["unmapped"]) | {e["observation"] for e in v2["edges"]} == set(kb.OBSERVATION_FEATURES)
    for tid in {e["technique"] for e in v2["edges"]} | {"T1210", "T1570"}:
        url = v2["sources"][tid]["url"]
        assert url == "https://attack.mitre.org/techniques/" + tid.replace(".", "/") + "/"
    assert v1["edges"] and len(v1["edges"]) == 17  # bảng v1 giữ nguyên


def test_cli_flags(monkeypatch, tmp_path):
    seen = {}

    def fake_build(cache_dir, output, **kwargs):
        seen.update(kwargs)
        return {"kb_sha256": "x", "cards": [], "graph": {"edges": []}}

    monkeypatch.setattr(kb, "build", fake_build)
    assert kb.main(["--cache-dir", str(tmp_path), "--output", str(tmp_path / "kb.json")]) == 0
    assert seen["edges_v2"] is False and seen["feature_cards_version"] == "v1"
    kb.main(["--cache-dir", str(tmp_path), "--output", str(tmp_path / "kb.json"), "--edges-v2",
             "--feature-cards", "v2"])
    assert seen["edges_v2"] is True and seen["feature_cards_version"] == "v2"
