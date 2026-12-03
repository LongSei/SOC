import copy
import json
import pytest

from llm.blind_relevance import prepare, compare, main, inspect_workspace
from llm.event_relevance_review import event_review
from tests.llm.test_event_relevance_review import inputs
from tests.llm.test_compare_job_retrieval import comparison_inputs


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def workspace(comparison_inputs, tmp_path):
    events, rows, retriever = inputs(comparison_inputs)
    # Two pairs, including a source returned for a proposed no-answer case.
    rows[1]["rankings"]["runtime"] = list(events[0][2])
    packet = event_review(events, rows, retriever)
    extra = copy.deepcopy(packet["cases"][1])
    extra.update(case_id="source-empty-case", event_id="other-event",
                 sources=[], rankings={n: [] for n in ("runtime", "generic", "focused")})
    packet["cases"].append(extra)
    original = tmp_path / "original" / "packet.json"
    original.parent.mkdir()
    save(original, packet)
    dest = tmp_path / "artifacts" / "review"
    prepare(original, dest, root=tmp_path)
    return original, dest


def submission(workspace, slot):
    return workspace[1] / slot / "submission.json"


def grade(workspace, slot, label="general_triage", index=0):
    path = submission(workspace, slot)
    value = read(path)
    material = read(workspace[1] / slot / "material.json")
    uid = sorted(u["unit_id"] for u in material["units"] if "proto" in u["features"])[index]
    unit = next(u for u in material["units"] if u["unit_id"] == uid)
    row = next(r for r in value["reviews"] if r["unit_id"] == uid)
    name = "Synthetic " + slot
    value["receipt"] = dict(reviewer_name=name, saw_ai_draft=False, saw_unblinded_packet=False)
    row.update(reviewer=name, relevance=label, rationale="Synthetic test only",
               source_quote=unit["source_text"][:30],
               supporting_feature_keys=["proto"] if label == "event_specific" else [],
               missing_context=["logs"] if label == "insufficient_context" else [])
    save(path, value)


def result(workspace):
    return compare(workspace[0], workspace[1], submission(workspace, "R1"), submission(workspace, "R2"))


def test_allowlist_blinding_full_roster_and_original_unchanged(workspace):
    packet, folder = workspace
    before = packet.read_bytes()
    raw = read(packet)
    for slot in ("R1", "R2"):
        material = read(folder / slot / "material.json")
        assert len(material["units"]) == 2
        assert len(material["contexts_without_sources"]) == 1
        assert set(material) == {"format_version", "workspace_id", "reviewer_slot", "partition",
                                 "units", "contexts_without_sources"}
        for unit in material["units"]:
            assert set(unit) == {"unit_id", "features", "source_text", "source_metadata"}
            assert set(unit["source_metadata"]) == {"document_id", "page", "section", "source_sha256"}
        serialized = json.dumps(material)
        for forbidden in ("rankings", "proposed_gold", "proposed_rationale", "no_answer", "queries",
                          '"runtime"', '"generic"', '"focused"', '"case_id"', '"source_id"'):
            assert forbidden not in serialized
        assert {u["unit_id"] for u in material["units"]} == set(read(folder / "organizer/mapping.json")["unit_map"])
    assert len(raw["cases"]) == 3
    assert packet.read_bytes() == before


def test_blank_forms_preserve_denominator_and_null_agreement(workspace):
    r = result(workspace)
    assert r["totals"] == dict(total_pairs=2, r1_submitted=0, r2_submitted=0,
        paired_submitted=0, paired_resolved=0, label_agreements=0,
        label_agreement_rate=None, missing_either=2, insufficient_either=0)
    assert r["unique_events"] == 2 and len(r["by_event"]) == 2
    assert r["cases_without_source_pairs"] == ["source-empty-case"]
    assert r["retrieval_quality_metrics"] is None and r["approval"] is False


def test_matching_unresolved_is_label_agreement_not_resolved(workspace):
    grade(workspace, "R1", "insufficient_context")
    grade(workspace, "R2", "insufficient_context")
    r = result(workspace)
    assert r["totals"]["label_agreement_rate"] == 1
    assert r["totals"]["paired_resolved"] == 0
    assert r["totals"]["insufficient_either"] == 1
    assert r["totals"]["missing_either"] == 1


def test_disagreement_preserved_without_automatic_adjudication(workspace):
    grade(workspace, "R1", "general_triage")
    grade(workspace, "R2", "event_specific")
    r = result(workspace)
    assert r["totals"]["paired_resolved"] == 1
    assert r["totals"]["label_agreements"] == 0
    assert len(r["disagreements"]) == 1
    assert r["disagreements"][0]["adjudicated_relevance"] is None
    assert r["by_event"][0]["total_pairs"] == 2
    assert r["independence_verified"] is False


@pytest.mark.parametrize("mutation", ["duplicate", "missing", "unknown", "quote", "feature",
    "partial", "wrong-slot", "hash", "version", "receipt", "wrong-name", "extra-field"])
def test_bad_submission_rejected(workspace, mutation):
    grade(workspace, "R1")
    path = submission(workspace, "R1")
    value = read(path)
    row = next(r for r in value["reviews"] if r["relevance"] is not None)
    if mutation == "duplicate": value["reviews"].append(copy.deepcopy(row))
    if mutation == "missing": value["reviews"].pop()
    if mutation == "unknown": row["unit_id"] = "unknown"
    if mutation == "quote": row["source_quote"] = "invented quote"
    if mutation == "feature": row["supporting_feature_keys"] = ["label"]
    if mutation == "partial": row["rationale"] = None
    if mutation == "wrong-slot": value["reviewer_slot"] = "R2"
    if mutation == "hash": value["material_sha256"] = "0" * 64
    if mutation == "version": value["format_version"] = True
    if mutation == "receipt": value["receipt"]["saw_ai_draft"] = None
    if mutation == "wrong-name": value["receipt"]["reviewer_name"] = "someone else"
    if mutation == "extra-field": row["gold"] = True
    save(path, value)
    with pytest.raises(ValueError):
        result(workspace)


def test_same_declared_reviewer_in_two_slots_rejected(workspace):
    grade(workspace, "R1")
    grade(workspace, "R2")
    value = read(submission(workspace, "R2"))
    value["receipt"]["reviewer_name"] = "Synthetic R1"
    for row in value["reviews"]:
        if row["reviewer"] is not None:
            row["reviewer"] = "Synthetic R1"
    save(submission(workspace, "R2"), value)
    with pytest.raises(ValueError):
        result(workspace)


@pytest.mark.parametrize("target", ["packet", "material", "map"])
def test_tampering_rejected(workspace, target):
    packet, folder = workspace
    if target == "packet":
        value = read(packet)
        value["cases"][0]["features"]["proto"] = "udp"
        save(packet, value)
    if target == "material":
        path = folder / "R1/material.json"
        value = read(path)
        value["units"][0]["source_text"] = "replacement"
        save(path, value)
    if target == "map":
        path = folder / "organizer/mapping.json"
        value = read(path)
        first = next(iter(value["unit_map"]))
        value["unit_map"][first] = ["unknown", "source"]
        save(path, value)
    with pytest.raises(ValueError):
        result(workspace)


def test_rehashed_material_still_checked_against_packet(workspace):
    from llm.blind_relevance import sha
    _, folder = workspace
    path = folder / "R1/material.json"
    value = read(path)
    value["units"][0]["features"] = {"proto": "invented"}
    save(path, value)
    private_path = folder / "organizer/mapping.json"
    private = read(private_path)
    private["material_sha256"]["R1"] = sha(path.read_bytes())
    save(private_path, private)
    with pytest.raises(ValueError):
        inspect_workspace(workspace[0], folder)


def test_exposure_is_disclosed_not_silently_cleared(workspace):
    grade(workspace, "R1")
    path = submission(workspace, "R1")
    value = read(path)
    value["receipt"]["saw_ai_draft"] = True
    save(path, value)
    assert result(workspace)["receipts"]["R1"]["saw_ai_draft"] is True
    assert result(workspace)["independence_verified"] is False


def test_prepare_no_overwrite_or_outside_artifacts(workspace, tmp_path):
    packet, folder = workspace
    before = packet.read_bytes()
    with pytest.raises(FileExistsError):
        prepare(packet, folder, root=tmp_path)
    for path in (tmp_path / "outside", tmp_path / "artifacts"):
        with pytest.raises(ValueError):
            prepare(packet, path, root=tmp_path)
    assert packet.read_bytes() == before


def test_cli_compare_new_file_only(workspace, tmp_path):
    out = tmp_path / "comparison.json"
    args = ["compare", "--packet", str(workspace[0]), "--workspace", str(workspace[1]),
            "--r1", str(submission(workspace, "R1")), "--r2", str(submission(workspace, "R2")),
            "--output", str(out)]
    assert main(args) == 0
    before = out.read_bytes()
    assert main(args) == 1
    assert out.read_bytes() == before


@pytest.mark.parametrize("syntax", ["duplicate-key", "nan"])
def test_strict_json_for_blind_submissions(workspace, syntax):
    path = submission(workspace, "R1")
    raw = path.read_text()
    raw = raw.replace('"format_version": 1', '"format_version": 1, "format_version": 1'
                      if syntax == "duplicate-key" else '"format_version": NaN')
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError):
        result(workspace)

def test_all_source_empty_cases_retained_without_inventing_reviews(workspace, tmp_path):
    packet = read(workspace[0])
    packet["reviews"] = []
    for case in packet["cases"]:
        case.update(sources=[], proposed_gold=[], no_answer=True,
                    rankings={s: [] for s in ("runtime", "generic", "focused")})
    path = tmp_path / "empty-original" / "packet.json"
    path.parent.mkdir()
    save(path, packet)
    folder = tmp_path / "artifacts/empty-review"
    prepare(path, folder, root=tmp_path)
    r = compare(path, folder, folder / "R1/submission.json", folder / "R2/submission.json")
    assert r["case_count"] == 3 and r["unique_events"] == 2
    assert len(r["by_event"]) == 2 and r["totals"]["total_pairs"] == 0
    assert len(r["cases_without_source_pairs"]) == 3
    assert r["totals"]["label_agreement_rate"] is None
