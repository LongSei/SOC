"""Tests offline cho llm/lab/kb/build.py: input tổng hợp nhỏ, không tải mạng, không đọc nguồn thật."""
import copy
import hashlib
import io
import json
from pathlib import Path
import re

import pytest

from llm.lab.kb import build as kb

REPO = Path(__file__).resolve().parents[3]
README = REPO / "llm/lab/README.md"


def attack_pattern(stix_id, tid, name, description, *, revoked=False, deprecated=False, sub=False):
    return {"type": "attack-pattern", "id": stix_id, "name": name, "description": description,
            "revoked": revoked, "x_mitre_deprecated": deprecated, "x_mitre_is_subtechnique": sub,
            "x_mitre_platforms": ["Linux", "Network Devices"],
            "kill_chain_phases": [{"kill_chain_name": "mitre-attack", "phase_name": "discovery"}],
            "external_references": [{"source_name": "mitre-attack", "external_id": tid,
                                     "url": f"https://attack.mitre.org/techniques/{tid.replace('.', '/')}"}]}


def mitigation(stix_id, mid, name, *, revoked=False):
    return {"type": "course-of-action", "id": stix_id, "name": name, "revoked": revoked,
            "description": f"{name} description.(Citation: Vendor Guide (2020))",
            "external_references": [{"source_name": "mitre-attack", "external_id": mid,
                                     "url": f"https://attack.mitre.org/mitigations/{mid}"}]}


def rel(rel_id, rtype, src, dst, description=""):
    return {"type": "relationship", "id": rel_id, "relationship_type": rtype, "source_ref": src,
            "target_ref": dst, "description": description}


def fake_bundle():
    return {"type": "bundle", "objects": [
        attack_pattern("attack-pattern--scan", "T1046", "Network Service Discovery",
                       "Adversaries may list services.(Citation: Report A) See [Active Scanning]"
                       "(https://attack.mitre.org/techniques/T1595) and <code>nmap</code>."),
        attack_pattern("attack-pattern--old-scan", "T1046", "Old Network Service Discovery", "old", revoked=True),
        attack_pattern("attack-pattern--active", "T1595", "Active Scanning", "Adversaries may scan."),
        attack_pattern("attack-pattern--ipblocks", "T1595.001", "Scanning IP Blocks", "Scan blocks.", sub=True),
        attack_pattern("attack-pattern--dos", "T1498", "Network Denial of Service", "Flood (Citation: X (2019))."),
        attack_pattern("attack-pattern--edos", "T1499", "Endpoint Denial of Service", "Exhaust endpoints."),
        attack_pattern("attack-pattern--gone", "T1999", "Revoked Technique", "gone", revoked=True),
        mitigation("course-of-action--nip", "M1031", "Network Intrusion Prevention"),
        mitigation("course-of-action--old", "M1999", "Revoked Mitigation", revoked=True),
        {"type": "x-mitre-detection-strategy", "id": "x-mitre-detection-strategy--1", "name": "Scan detection",
         "x_mitre_analytic_refs": ["x-mitre-analytic--1", "x-mitre-analytic--2", "x-mitre-analytic--3",
                                   "x-mitre-analytic--4"],
         "external_references": [{"source_name": "mitre-attack", "external_id": "DET0001"}]},
        {"type": "x-mitre-analytic", "id": "x-mitre-analytic--1", "x_mitre_platforms": ["Linux"],
         "description": "Look for rapid connections to many ports.(Citation: Y)",
         "x_mitre_log_source_references": [{"name": "NSM:Flow", "channel": "x"}],
         "external_references": [{"source_name": "mitre-attack", "external_id": "AN0001"}]},
        {"type": "x-mitre-analytic", "id": "x-mitre-analytic--2", "x_mitre_deprecated": True,
         "description": "DEPRECATED ANALYTIC", "external_references": [{"source_name": "mitre-attack",
                                                                         "external_id": "AN0002"}]},
        {"type": "x-mitre-analytic", "id": "x-mitre-analytic--3", "x_mitre_platforms": ["Windows"],
         "description": "HOST ONLY process and registry analytic.",
         "x_mitre_log_source_references": [
             {"name": "WinEventLog:Sysmon", "channel": "EventCode=1", "x_mitre_data_component_ref": "dc--process"},
             {"name": "WinEventLog:Sysmon", "channel": "EventCode=3", "x_mitre_data_component_ref": "dc--netconn"}],
         "external_references": [{"source_name": "mitre-attack", "external_id": "AN0003"}]},
        {"type": "x-mitre-analytic", "id": "x-mitre-analytic--4", "x_mitre_platforms": ["Linux"],
         "description": "Mixed analytic: shell spawn then outbound flow.",
         "x_mitre_log_source_references": [
             {"name": "auditd:SYSCALL", "channel": "execve", "x_mitre_data_component_ref": "dc--process"},
             {"name": "zeek:conn", "channel": "conn.log", "x_mitre_data_component_ref": "dc--flow"}],
         "external_references": [{"source_name": "mitre-attack", "external_id": "AN0004"}]},
        {"type": "x-mitre-data-component", "id": "dc--process", "name": "Process Creation"},
        {"type": "x-mitre-data-component", "id": "dc--netconn", "name": "Network Connection Creation"},
        {"type": "x-mitre-data-component", "id": "dc--flow", "name": "Network Traffic Flow"},
        {"type": "x-mitre-detection-strategy", "id": "x-mitre-detection-strategy--2", "name": "Host-only DoS",
         "x_mitre_analytic_refs": ["x-mitre-analytic--3"],
         "external_references": [{"source_name": "mitre-attack", "external_id": "DET0002"}]},
        rel("relationship--1", "detects", "x-mitre-detection-strategy--1", "attack-pattern--scan"),
        rel("relationship--5", "detects", "x-mitre-detection-strategy--2", "attack-pattern--dos"),
        rel("relationship--2", "mitigates", "course-of-action--nip", "attack-pattern--scan",
            "Block scans at the boundary.(Citation: Z)"),
        rel("relationship--3", "mitigates", "course-of-action--old", "attack-pattern--scan", "old"),
        rel("relationship--4", "subtechnique-of", "attack-pattern--ipblocks", "attack-pattern--active"),
    ]}


def category_decl():
    entry = lambda tid, conf="moderate": {"technique": tid, "confidence": conf, "rationale": f"because {tid}"}
    cats = {name: [] for name in kb.UNSW_CATEGORIES}
    cats["Reconnaissance"] = [entry("T1595"), entry("T1595.001"), entry("T1046")]
    cats["DoS"] = [entry("T1498"), entry("T1499")]
    cats["Analysis"] = [entry("T1046"), entry("T1595", "weak")]
    reasons = {name: "no reliable technique in this fixture" for name, items in cats.items() if not items}
    return {"categories": cats, "unmapped": reasons}


def observation_decl():
    return {"edges": [
        {"observation": "single_packet_probe", "technique": "T1046", "confidence": "moderate", "rationale": "probe"},
        {"observation": "high_rate_source", "technique": "T1498", "confidence": "moderate", "rationale": "flood"},
    ], "unmapped": {"dns_activity": "not specific"}}


ZEEK_HTML = """<html><body>
<dl class="zeek type"><dt id="type-Conn::Info">Conn::Info</dt><dd><dl class="field-list"><dd><dl class="zeek field">
<dt class="sig" id="field-Conn::Info$ts"><span>ts</span>: <code>time</code> <code>&amp;log</code></dt>
<dd><p>This is the time of the first packet.</p></dd></dl>
<dl class="zeek field"><dt class="sig" id="field-Conn::Info$conn_state"><span>conn_state</span>: <code>string</code>
<code>&amp;log</code> <code>&amp;optional</code></dt>
<dd><p>Possible values:</p><table><tr><th>State</th><th>Meaning</th></tr>
<tr><td>S0</td><td>Connection attempt seen, no reply.</td></tr></table></dd></dl>
<dl class="zeek field"><dt class="sig" id="field-Conn::Info$internal"><span>internal</span>: <code>count</code></dt>
<dd><p>Not logged.</p></dd></dl>
</dd></dl></dd></dl></body></html>"""

HEADER = "NIST SP 800-61r3  Incident Response Recommendations and\nApril 2025  Considerations for Cyber Risk Management\n \n{n}\n"


def fake_pages():
    prose = " ".join(f"Organizations should detect and analyze adverse events quickly word{i}." for i in range(30))
    table = ("CSF Element CSF Element Description Priority Recommendations, Considerations, Notes\n"
             "RS.MI (Incident\nMitigation) Activities are performed to prevent expansion High N1: Containment "
             "limits damage.\nRS.MI-01 Incidents are contained High N1: Isolate the affected host.\n"
             "RC.RP-01 Recovery is executed High R1: Restore systems from backups.")
    return [
        (1, "Cover page\nTable of Contents\n1. Introduction ........ 2"),
        (2, HEADER.format(n="1") + "Executive Summary\n" + prose),
        (3, HEADER.format(n="2") + "3.2. Incident Response\n" + table),
        (4, HEADER.format(n="3") + "References\n[CSF2.0] National Institute of Standards and Technology."),
    ]


def fake_quantiles():
    return {"train_rows": 1000, "bins": {
        "sbytes": {"kind": "num", "edges": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0]},
        "sttl": {"kind": "num", "edges": [31.0]},
        "ct_src_ltm": {"kind": "num", "edges": [1.0, 2.0, 5.0]},
        "service": {"kind": "cat", "top": ["-", "dns", "http"]},
        "smeansz": {"kind": "num", "edges": [0.5, 1.25, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8000.5]},
    }, "train_missing_rate": {"sbytes": 0.0, "sttl": 0.0, "ct_src_ltm": 0.0, "service": 0.0, "smeansz": 0.125}}


def fake_inventory():
    return {
        "sbytes": {"type": "integer", "description": "Source to destination transaction bytes"},
        "sttl": {"type": "integer", "description": "Source to destination time to live value"},
        "ct_src_ltm": {"type": "integer", "description": "No. of connections of the same source address"},
        "service": {"type": "nominal", "description": "http, ftp, dns and (-) if not much used service"},
        "smeansz": {"type": "integer", "description": "Mean of the flow packet size transmitted by the src"},
    }


def make_kb(**overrides):
    args = dict(
        sources=[kb.kb_source("nist-ir-2025", "NIST", "https://example.org/nist.pdf", "a" * 64, "public domain")],
        nist_pages=fake_pages(), bundle=fake_bundle(), zeek_html=ZEEK_HTML, inventory=fake_inventory(),
        quantiles=fake_quantiles(), category_decl=category_decl(), observation_decl=observation_decl(),
        urls={kb.NIST_DOC_ID: "https://example.org/nist.pdf", kb.ZEEK_DOC_ID: "https://example.org/conn.html",
              kb.INVENTORY_DOC_ID: "repo:inventory.csv"})
    args.update(overrides)
    return kb.assemble_kb(**args)


def cards_by_id(result):
    return {card["card_id"]: card for card in result["cards"]}


def readme_observations():
    names = re.findall(r"^\| `([a-z_]+)` \|", README.read_text(encoding="utf-8"), flags=re.M)
    assert names, "README observation table not found"
    return names


# ------------------------------------------------------------------------------------------------ schema


def test_schema_keys_and_kinds():
    result = make_kb()
    assert set(result) == {"kb_version", "sources", "cards", "graph", "category_map", "kb_sha256"}
    assert result["kb_version"] == "rag-lab-kb-v1"
    for source in result["sources"]:
        assert {"document_id", "title", "url", "sha256", "license_note"} <= set(source)
    kinds = {"feature", "technique", "mitigation", "playbook", "zeek_field", "category"}
    for card in result["cards"]:
        assert set(card) == {"card_id", "kind", "title", "text", "tags", "source"}
        assert card["kind"] in kinds
        assert set(card["tags"]) == {"features", "observations", "techniques", "categories", "phases"}
        assert set(card["source"]) == {"document_id", "section", "page", "url"}
        assert set(card["tags"]["phases"]) <= set(kb.PHASES)
        assert card["text"].strip() and card["title"].strip()
    assert {card["kind"] for card in result["cards"]} == kinds
    for edge in result["graph"]["edges"]:
        assert {"src", "dst", "rel"} <= set(edge)
    assert result["category_map"]["Generic"] == []
    assert result["category_map"]["Reconnaissance"] == ["T1595", "T1595.001", "T1046"]


def test_card_id_formats():
    ids = set(cards_by_id(make_kb()))
    assert {"technique:T1046", "mitigation:M1031", "zeek:conn#conn_state", "feature:sbytes", "category:DoS"} <= ids
    assert any(re.fullmatch(r"playbook:nist-ir-2025#p\d+-\d+", i) for i in ids)


def test_deterministic_output_and_sha(tmp_path):
    first, second = make_kb(), make_kb(bundle=dict(fake_bundle(), objects=list(reversed(fake_bundle()["objects"]))))
    assert kb.dumps_kb(first) == kb.dumps_kb(second)
    assert first["kb_sha256"] == kb.kb_digest(first)
    assert [c["card_id"] for c in first["cards"]] == sorted(c["card_id"] for c in first["cards"])
    out = tmp_path / "kb.json"
    kb.write_kb(first, out)
    assert json.loads(out.read_text(encoding="utf-8")) == first
    tampered = copy.deepcopy(first)
    tampered["cards"][0]["text"] += " changed"
    assert kb.kb_digest(tampered) != first["kb_sha256"]


# ------------------------------------------------------------------------------------------------ ATT&CK


def test_revoked_and_deprecated_objects_skipped():
    result = make_kb()
    cards = cards_by_id(result)
    text = cards["technique:T1046"]["text"]
    assert "Old Network Service Discovery" not in text
    assert "mitigation:M1999" not in cards
    assert "technique:T1999" not in cards
    assert "DEPRECATED ANALYTIC" not in text
    assert "Analytic AN0001 [Linux]: Look for rapid connections to many ports. Network log sources: NSM:Flow." in text
    edges = result["graph"]["edges"]
    assert {"src": "technique:T1046", "dst": "mitigation:M1031", "rel": "mitigated_by"} in edges
    assert not any(e["dst"] == "mitigation:M1999" for e in edges)
    assert {"src": "technique:T1595.001", "dst": "technique:T1595", "rel": "subtechnique_of"} in edges


def test_citation_stripping_and_markdown_cleanup():
    assert kb.clean_attack_text("A flood.(Citation: X (2019)) More (Citation: Y) text.") == "A flood. More text."
    cards = cards_by_id(make_kb())
    for card in cards.values():
        assert "(Citation:" not in card["text"]
    text = cards["technique:T1046"]["text"]
    assert "See Active Scanning and nmap." in text
    assert "https://attack.mitre.org/techniques/T1595" not in text
    assert "Block scans at the boundary." in cards["mitigation:M1031"]["text"]


@pytest.mark.parametrize("name,component,expected", [
    ("NSM:Flow", None, True),
    ("NSM:Connections", "Network Traffic Flow", True),
    ("Network Traffic", "Network Traffic Content", True),
    ("zeek:conn", None, True),
    ("Firewall logs", None, True),
    ("router:syslog", "Network Traffic Flow", True),
    ("WinEventLog:Sysmon", "Network Connection Creation", False),
    ("WinEventLog:Sysmon", "Process Creation", False),
    ("auditd:SYSCALL", "Network Traffic Flow", False),
    ("macos:unifiedlog", "Network Traffic Content", False),
    ("WinEventLog:Security", "Windows Registry Key Modification", False),
    ("", "Network Traffic Flow", False),
])
def test_network_log_source_rule(name, component, expected):
    assert kb.is_network_log_source(name, component) is expected


def test_technique_cards_keep_only_network_analytics():
    cards = cards_by_id(make_kb())
    text = cards["technique:T1046"]["text"]
    assert "HOST ONLY" not in text and "AN0003" not in text
    assert "Analytic AN0004 [Linux]: Mixed analytic: shell spawn then outbound flow. Network log sources: zeek:conn." in text
    assert "auditd:SYSCALL" not in text and "WinEventLog" not in text
    assert kb.NO_NETWORK_ANALYTIC not in text
    # T1498 chỉ có strategy host-only, T1499 không có strategy: đều ghi câu thay thế, không để trống
    for tid in ("T1498", "T1499"):
        dos = cards[f"technique:{tid}"]["text"]
        assert dos.endswith(kb.NO_NETWORK_ANALYTIC)
        assert "DET0002" not in dos
    assert kb.NO_NETWORK_ANALYTIC == "No network-log analytic in ATT&CK 20.1 for this technique."


@pytest.mark.parametrize("bad", ["T1234", "T1999"])
def test_unknown_or_revoked_technique_in_category_map_rejected(bad):
    decl = category_decl()
    decl["categories"]["Worms"] = [{"technique": bad, "confidence": "weak", "rationale": "test"}]
    decl["unmapped"].pop("Worms", None)
    with pytest.raises(ValueError, match=bad):
        make_kb(category_decl=decl)


def test_category_map_validation():
    decl = category_decl()
    del decl["categories"]["Worms"]
    with pytest.raises(ValueError, match="9 UNSW-NB15"):
        kb.validate_category_map(decl)
    decl = category_decl()
    decl["unmapped"].pop("Generic")
    with pytest.raises(ValueError, match="Generic"):
        kb.validate_category_map(decl)
    decl = category_decl()
    decl["categories"]["DoS"][0]["confidence"] = "certain"
    with pytest.raises(ValueError):
        kb.validate_category_map(decl)


def test_committed_declarations_are_valid():
    category = kb.read_json(kb.CATEGORY_MAP_PATH)
    observation = kb.read_json(kb.OBSERVATION_MAP_PATH)
    kb.validate_category_map(category)
    kb.validate_observation_map(observation)
    assert category["categories"]["Generic"] == []
    assert category["unmapped"]["Generic"].strip()
    lock = kb.read_json(kb.LOCK_PATH)
    assert {e["document_id"] for e in lock["sources"]} == {kb.NIST_DOC_ID, kb.ATTACK_DOC_ID, kb.ZEEK_DOC_ID}
    for entry in lock["sources"]:
        kb.validate_lock_entry(entry)
    attack = next(e for e in lock["sources"] if e["document_id"] == kb.ATTACK_DOC_ID)
    assert "This work is reproduced and distributed with the permission of The MITRE Corporation." in attack["license_note"]
    zeek = next(e for e in lock["sources"] if e["document_id"] == kb.ZEEK_DOC_ID)
    assert "/en/current/" not in zeek["url"]


# ------------------------------------------------------------------------------------------------ observations


def test_observation_names_match_readme_table():
    assert sorted(readme_observations()) == sorted(kb.OBSERVATION_FEATURES)
    observation = kb.read_json(kb.OBSERVATION_MAP_PATH)
    used = {e["observation"] for e in observation["edges"]} | set(observation.get("unmapped", {}))
    assert used <= set(readme_observations())
    result = make_kb()
    names = set(readme_observations())
    for card in result["cards"]:
        assert set(card["tags"]["observations"]) <= names
    for edge in result["graph"]["edges"]:
        for end in (edge["src"], edge["dst"]):
            if end.startswith("observation:"):
                assert end.split(":", 1)[1] in names


def test_unknown_observation_rejected():
    decl = observation_decl()
    decl["edges"].append({"observation": "port_scan", "technique": "T1046", "confidence": "weak", "rationale": "x"})
    with pytest.raises(ValueError, match="port_scan"):
        make_kb(observation_decl=decl)
    decl = observation_decl()
    decl["unmapped"]["single_packet_probe"] = "conflict"
    with pytest.raises(ValueError, match="both mapped and unmapped"):
        kb.validate_observation_map(decl)


def test_feature_observation_edges_follow_readme_rules():
    edges = make_kb()["graph"]["edges"]
    evidence = {(e["src"], e["dst"]) for e in edges if e["rel"] == "evidence_for"}
    assert ("feature:dbytes", "observation:no_response") in evidence
    assert ("feature:ct_src_dport_ltm", "observation:fanout_same_source") in evidence
    assert ("feature:is_ftp_login", "observation:missing_ftp_http_fields") in evidence
    suggests = [e for e in edges if e["rel"] == "suggests"]
    assert {"src": "observation:single_packet_probe", "dst": "technique:T1046", "rel": "suggests",
            "confidence": "moderate"} in suggests


# ------------------------------------------------------------------------------------------------ leakage


def test_no_label_like_leakage_in_cards():
    result = make_kb()
    for card in result["cards"]:
        assert not kb.LEAKAGE_RE.search(card["text"]), card["card_id"]
        assert "attack_cat" not in card["text"] and "record_id" not in card["text"]
    leaky = fake_inventory()
    leaky["sbytes"]["description"] = "Bytes; see attack_cat for the answer"
    with pytest.raises(ValueError, match="label-like"):
        make_kb(inventory=leaky)


def test_feature_cards_only_for_quantile_columns():
    cards = [c for c in make_kb()["cards"] if c["kind"] == "feature"]
    assert sorted(c["tags"]["features"][0] for c in cards) == sorted(fake_quantiles()["bins"])
    missing = fake_inventory()
    del missing["sttl"]
    with pytest.raises(ValueError, match="sttl"):
        make_kb(inventory=missing)


# ------------------------------------------------------------------------------------------------ feature / zeek / nist


def test_feature_card_quantile_rendering():
    cards = cards_by_id(make_kb())
    assert "p10 = 10, p50 = 50, p90 = 90" in cards["feature:sbytes"]["text"]
    assert "all nine deciles p10 to p90 equal 31" in cards["feature:sttl"]["text"]
    ties = cards["feature:ct_src_ltm"]["text"]
    assert "collapse to 3 distinct values (1, 2, 5)" in ties and "p10 = 1" in ties and "p90 = 5" in ties
    assert "Most frequent train values, ranked (3 shown): -, dns, http." in cards["feature:service"]["text"]
    assert "Missing rate in train: 12.50%." in cards["feature:smeansz"]["text"]
    assert "p90 = 8000.5" in cards["feature:smeansz"]["text"]
    assert "Investigation hint" in cards["feature:sbytes"]["text"]
    assert "Investigation hint" not in cards["feature:service"]["text"]
    assert cards["feature:sbytes"]["tags"]["observations"] == ["large_download", "large_upload"]


def test_zeek_fields_from_tiny_html_table():
    cards = cards_by_id(make_kb())
    assert "zeek:conn#internal" not in cards  # không có &log
    state = cards["zeek:conn#conn_state"]
    assert "S0 | Connection attempt seen, no reply." in state["text"]
    assert "type string" in state["text"]
    assert "related_unsw_feature_unconfirmed: state" in state["text"]
    assert state["tags"]["features"] == []  # mapping Zeek -> UNSW chưa được xác nhận nên không gắn tag
    assert "related_unsw_feature_unconfirmed" not in cards["zeek:conn#ts"]["text"]


def test_nist_chunks_headers_skip_and_phases():
    cards = [c for c in make_kb()["cards"] if c["kind"] == "playbook"]
    sections = {c["source"]["section"] for c in cards}
    assert sections == {"Executive Summary", "3.2. Incident Response"}  # bỏ front matter và References
    summary = next(c for c in cards if c["source"]["section"] == "Executive Summary")
    assert summary["text"].startswith("NIST SP 800-61r3 > Executive Summary (PDF page 2): ")
    assert "detection_analysis" in summary["tags"]["phases"]
    table = next(c for c in cards if c["source"]["section"] == "3.2. Incident Response")
    assert "> CSF RS.MI, RS.MI-01, RC.RP-01:" in table["text"]
    assert "CSF Element CSF Element Description" not in table["text"]
    assert {"containment", "eradication_recovery"} <= set(table["tags"]["phases"])
    assert table["source"]["page"] == 3


def test_nist_long_section_split_within_word_bounds():
    prose = " ".join(f"Sentence number {i} explains incident handling steps." for i in range(120))
    cards = kb.nist_cards([(5, HEADER.format(n="5") + "2.2. Incident Response Roles and Responsibilities\n"
                            + prose)], "https://example.org/nist.pdf")
    assert len(cards) >= 2
    assert [c["card_id"] for c in cards][:2] == ["playbook:nist-ir-2025#p5-1", "playbook:nist-ir-2025#p5-2"]
    header = "NIST SP 800-61r3 > 2.2. Incident Response Roles and Responsibilities (PDF page 5): "
    for card in cards:
        assert card["text"].startswith(header)
        assert len(card["text"][len(header):].split()) <= kb.NIST_MERGE_LIMIT


# ------------------------------------------------------------------------------------------------ downloads


class FakeResponse(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


class FakeOpener:
    def __init__(self, data, final_url=None):
        self.data, self.final_url, self.calls = data, final_url, 0

    def open(self, request, timeout):
        self.calls += 1
        assert timeout > 0
        return FakeResponse(self.data, self.final_url or request.full_url)


def lock_entry(data, filename="source.bin"):
    return {"document_id": "test-source", "title": "Test", "url": "https://example.org/source.bin",
            "sha256": hashlib.sha256(data).hexdigest(), "filename": filename, "license_note": "test only"}


def test_download_verifies_sha_and_reuses_cache(tmp_path):
    data = b"pinned bytes"
    opener = FakeOpener(data)
    path = kb.ensure_source(lock_entry(data), tmp_path, opener=opener)
    assert path.read_bytes() == data and opener.calls == 1
    assert kb.ensure_source(lock_entry(data), tmp_path, opener=opener) == path
    assert opener.calls == 1


def test_download_sha_mismatch_refused(tmp_path):
    entry = lock_entry(b"expected bytes")
    with pytest.raises(kb.SourceError, match="refusing"):
        kb.ensure_source(entry, tmp_path, opener=FakeOpener(b"tampered bytes"))
    assert list(tmp_path.iterdir()) == []


def test_cached_file_sha_mismatch_refused_and_kept(tmp_path):
    entry = lock_entry(b"expected bytes")
    cached = tmp_path / entry["filename"]
    cached.write_bytes(b"other bytes")
    opener = FakeOpener(b"expected bytes")
    with pytest.raises(kb.SourceError, match="refusing"):
        kb.ensure_source(entry, tmp_path, opener=opener)
    assert cached.read_bytes() == b"other bytes" and opener.calls == 0


def test_cross_host_redirect_refused(tmp_path):
    data = b"pinned bytes"
    with pytest.raises(kb.SourceError, match="another host"):
        kb.ensure_source(lock_entry(data), tmp_path, opener=FakeOpener(data, "https://mirror.example.net/x"))

    class Req:
        full_url = "https://example.org/a"
    handler = kb.SameHostRedirectHandler()
    with pytest.raises(kb.SourceError, match="Refusing redirect"):
        handler.redirect_request(Req(), None, 302, "Found", {}, "https://evil.example.net/a")
    with pytest.raises(kb.SourceError, match="Refusing redirect"):
        handler.redirect_request(Req(), None, 302, "Found", {}, "http://example.org/a")


@pytest.mark.parametrize("field,value", [("sha256", "abc"), ("url", "http://example.org/x"),
                                         ("filename", "../escape"), ("url", "https://user:pw@example.org/x")])
def test_lock_entry_validation(field, value):
    entry = lock_entry(b"x")
    entry[field] = value
    with pytest.raises(kb.SourceError):
        kb.validate_lock_entry(entry)
