import csv
import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from llm.brief_units import build_units, encode, audit_worksheets, GRADES
from llm.review_workspace import PINNED_PATHS, inspect_packet, prepare_workspace, audit_workspace
from llm.run_ledger import validate_ledger
from llm.judge import judge_run
from llm.retrieval import Retriever, DEFAULT_CORPUS
from tests.llm.test_review_workspace import packet, pin, write_json
from tests.llm.test_reporting_recovery import saved_run


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames, list(reader)


def change_csv(path, edit):
    fields, rows = csv_rows(path)
    edit(rows)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def remove_context(run, cid="one"):
    rows = read(run / "cases.json")
    next(r for r in rows if r["case_id"] == cid).pop("retrieved_source_ids", None)
    write_json(run / "cases.json", rows)


def test_strict_default_and_explicit_audit_never_reconstruct(saved_run, monkeypatch):
    remove_context(saved_run)
    protocol, rows = read(saved_run / "protocol.json"), read(saved_run / "cases.json")
    original = deepcopy(rows)
    retriever = Retriever(DEFAULT_CORPUS)
    retriever.k = protocol["suite"]["k"]
    monkeypatch.setattr(retriever, "search", lambda *a, **k: pytest.fail("No requery"))
    with pytest.raises(ValueError, match="context"):
        validate_ledger(protocol, rows, retriever)
    derived, contexts = validate_ledger(protocol, rows, retriever, allow_incomplete_context=True)
    assert derived[0]["provenance_incomplete"] is True
    assert derived[0]["provenance_reason"] == "missing_saved_retrieval_context"
    assert "one" not in contexts and "two" in contexts
    assert rows == original


def test_judge_explicit_skip_retains_denominators_and_no_calls(saved_run, tmp_path, monkeypatch):
    remove_context(saved_run)
    original = (saved_run / "cases.json").read_bytes()
    monkeypatch.setattr(Retriever, "for_job", lambda *a, **k: pytest.fail("No requery"))
    strict = tmp_path / "strict"
    with pytest.raises(ValueError):
        judge_run(saved_run, DEFAULT_CORPUS, strict, recorded_responses={})
    assert not strict.exists()
    output = tmp_path / "audit"
    summary = judge_run(saved_run, DEFAULT_CORPUS, output, recorded_responses={},
                        audit_incomplete_context=True)
    assert summary["scheduled"] == 2 and summary["skipped_provenance_incomplete"] == 1
    assert summary["provider_attempts"] == 0 and summary["status"] == "incomplete"
    coverage = summary["score_coverage_sensitivity"]
    assert coverage["including_incomplete"]["scheduled"] == 2
    assert coverage["excluding_incomplete"]["scheduled"] == 1
    result = read(output / "cases.json")
    assert result[0]["provenance_incomplete"] is True
    assert result[0]["state"] == "not_scored" and "PROVENANCE_INCOMPLETE" in result[0]["reason"]
    assert read(output / "protocol.json")["saved_context_ids"].keys() == {"two"}
    assert (saved_run / "cases.json").read_bytes() == original


@pytest.mark.parametrize("ids", [[], ["unknown-source"], ["same", "same"], ["", "x"], "source", [True]])
def test_audit_does_not_waive_corrupt_context(saved_run, tmp_path, ids):
    rows = read(saved_run / "cases.json")
    rows[0]["retrieved_source_ids"] = ids
    write_json(saved_run / "cases.json", rows)
    output = tmp_path / "bad"
    with pytest.raises(ValueError):
        judge_run(saved_run, DEFAULT_CORPUS, output, recorded_responses={},
                  audit_incomplete_context=True)
    assert not output.exists()


def test_audit_option_requires_bool(saved_run):
    protocol, rows = read(saved_run / "protocol.json"), read(saved_run / "cases.json")
    with pytest.raises(ValueError):
        validate_ledger(protocol, rows, Retriever(DEFAULT_CORPUS), allow_incomplete_context="yes")


def test_same_unitization_for_both_reviewers_and_no_AI_verdicts(packet):
    original = {name: (packet / name).read_bytes() for name in PINNED_PATHS.values()}
    out = packet / "artifacts/shared-units"
    report = prepare_workspace(out, root=packet)
    units = read(out / "unit-list.json")
    assert hashlib.sha256((out / "unit-list.json").read_bytes()).hexdigest() == report["unit_list_sha256"]
    assert units["source"] == "deterministic_rules_no_AI_verdicts"
    assert units["semantic_denominators"] is None
    for kind in GRADES:
        a = csv_rows(out / "R1" / (kind + ".csv"))[1]
        b = csv_rows(out / "R2" / (kind + ".csv"))[1]
        assert len(a) == len(units["units"][kind])
        assert {r["case_id"] for r in a} <= {"success"}
        if kind != "citations":
            assert a
        assert [{k: v for k, v in r.items() if k != "reviewer_slot"} for r in a] == [
               {k: v for k, v in r.items() if k != "reviewer_slot"} for r in b]
        assert all(not r[k] for r in a for k in GRADES[kind])
        assert all(not r["reason"] and not r["reference_evidence"] for r in a)
    assert len(units["roster"]) == 3
    assert audit_workspace(out, root=packet)["acceptance"] is False
    for slot in ("R1", "R2"):
        assert read(out / slot / "receipt.json")["saw_ai_draft"] is None
    assert all((packet / name).read_bytes() == data for name, data in original.items())


def test_units_stable_and_sentence_spans_exact(packet):
    report, _ = inspect_packet(packet)
    material = read(packet / PINNED_PATHS["material"])
    # Decimal value and bracketed citation must not be mistaken for sentence boundaries.
    material[0]["result"]["summary"] = "Observed 1.25. Check context. [source]"
    a = build_units(material, report["roster"], report["original_packet_hashes"])
    b = build_units(list(reversed(material)), report["roster"], report["original_packet_hashes"])
    assert encode(a) == encode(b)
    text = material[0]["result"]["summary"]
    claims = [u for u in a["units"]["claims"] if u["field_path"] == "summary"]
    assert [u["brief_quote"] for u in claims] == ["Observed 1.25.", "Check context. [source]"]
    for u in claims:
        assert text[u["char_start"]:u["char_end"]] == u["brief_quote"]
    assert any(u["source_id"] == "source" for u in a["units"]["citations"])


@pytest.mark.parametrize("mutation", ["delete", "duplicate", "quote", "id", "grade", "slot"])
def test_worksheet_tampering_or_unknown_verdict_rejected(packet, mutation):
    out = packet / "artifacts/invalid-units"
    prepare_workspace(out, root=packet)
    path = out / "R1/claims.csv"
    def edit(rows):
        if mutation == "delete": rows.pop()
        if mutation == "duplicate": rows.append(deepcopy(rows[0]))
        if mutation == "quote": rows[0]["brief_quote"] = "changed"
        if mutation == "id": rows[0]["unit_id"] = "changed"
        if mutation == "grade": rows[0]["supported"] = "PASS"
        if mutation == "slot": rows[0]["reviewer_slot"] = "R2"
    change_csv(path, edit)
    with pytest.raises(ValueError):
        audit_workspace(out, root=packet)


@pytest.mark.parametrize("target", ["units", "receipt", "roster"])
def test_workspace_pin_and_provenance_cannot_be_silently_rewritten(packet, target):
    out = packet / "artifacts/tamper"
    prepare_workspace(out, root=packet)
    if target == "units":
        p = out / "unit-list.json"
        value = read(p)
        value["units"]["claims"][0]["brief_quote"] = "replacement"
    elif target == "receipt":
        p = out / "R1/receipt.json"
        value = read(p)
        value["unit_list_sha256"] = "0" * 64
    else:
        p = out / "R1/case-roster.json"
        value = read(p)
        value[0]["provenance_incomplete"] = True
    write_json(p, value)
    with pytest.raises(ValueError):
        audit_workspace(out, root=packet)


def test_missing_unit_proposal_is_not_added_to_denominator(packet):
    out = packet / "artifacts/proposal"
    prepare_workspace(out, root=packet)
    units = read(out / "unit-list.json")
    before = len(units["units"]["claims"])
    def edit(rows):
        rows[0].update(reviewer_name="Synthetic reviewer", proposed_missing_unit="A missing candidate")
    change_csv(out / "R1/claims.csv", edit)
    receipt = read(out / "R1/receipt.json")
    receipt.update(reviewer_name="Synthetic reviewer", saw_ai_draft=False)
    write_json(out / "R1/receipt.json", receipt)
    audit = audit_workspace(out, root=packet)
    counts = audit["worksheet_audits"]["R1"]["worksheet_counts"]["claims"]
    assert counts["total_units"] == before
    assert counts["missing_unit_proposals"] == 1 and counts["draft_rows"] == 1
    assert audit["semantic_pass_rate"] is None


def test_edited_rows_require_exposure_receipt(packet):
    out = packet / "artifacts/no-receipt"
    prepare_workspace(out, root=packet)
    def edit(rows):
        rows[0].update(reviewer_name="Synthetic reviewer", is_factual="yes",
                       supported="unresolved", reason="Insufficient context")
    change_csv(out / "R1/claims.csv", edit)
    with pytest.raises(ValueError, match="receipt"):
        audit_workspace(out, root=packet)

def test_exported_packet_retains_derived_provenance_without_requery(saved_run, tmp_path, monkeypatch):
    from llm.review_packet import export_packet
    remove_context(saved_run)
    original = (saved_run / "cases.json").read_bytes()
    monkeypatch.setattr(Retriever, "for_job", lambda *a, **k: pytest.fail("No requery"))
    output = tmp_path / "packet"
    manifest = export_packet(saved_run, DEFAULT_CORPUS, output)
    rows = read(output / "review-material.json")
    assert rows[0]["provenance_incomplete"] is True
    assert rows[1]["provenance_incomplete"] is False
    assert manifest["provenance"]["including_incomplete"]["scheduled"] == 2
    assert manifest["provenance"]["excluding_incomplete"]["scheduled"] == 1
    assert (saved_run / "cases.json").read_bytes() == original


def test_legacy_packet_without_flag_gets_derived_sidecar_flag(packet):
    ledger_path = packet / PINNED_PATHS["cases"]
    ledger = read(ledger_path)
    ledger[0].pop("retrieved_source_ids")
    write_json(ledger_path, ledger)
    material_path = packet / PINNED_PATHS["material"]
    material = read(material_path)
    for key in ("provenance_incomplete", "provenance_reason", "context_origin"):
        material[0].pop(key)
    write_json(material_path, material)
    manifest_path = packet / PINNED_PATHS["manifest"]
    manifest = read(manifest_path)
    manifest["evaluation_cases_sha256"] = hashlib.sha256(ledger_path.read_bytes()).hexdigest()
    write_json(manifest_path, manifest)
    pin(packet)
    before = {name: (packet / name).read_bytes() for name in PINNED_PATHS.values()}
    out = packet / "artifacts/legacy-derived"
    report = prepare_workspace(out, root=packet)
    assert report["roster"][0]["provenance_incomplete"] is True
    assert read(out / "R1/case-roster.json")[0]["provenance_incomplete"] is True
    assert report["provenance"]["including_incomplete"]["scheduled"] == 3
    assert report["provenance"]["excluding_incomplete"]["scheduled"] == 2
    assert all((packet / name).read_bytes() == data for name, data in before.items())


def test_unitizer_rejects_duplicate_roster(packet):
    report, _ = inspect_packet(packet)
    material = read(packet / PINNED_PATHS["material"])
    with pytest.raises(ValueError):
        build_units([material[0], material[0]], [report["roster"][0], report["roster"][0]],
                    report["original_packet_hashes"])

def test_two_slots_cannot_declare_same_reviewer(packet):
    out = packet / "artifacts/same-reviewer"
    prepare_workspace(out, root=packet)
    for slot in ("R1", "R2"):
        path = out / slot / "receipt.json"
        value = read(path)
        value.update(reviewer_name="Synthetic same person", saw_ai_draft=False)
        write_json(path, value)
    with pytest.raises(ValueError, match="same reviewer"):
        audit_workspace(out, root=packet)


@pytest.mark.parametrize("exposure", ["false", 0, []])
def test_exposure_receipt_type_not_coerced(packet, exposure):
    out = packet / "artifacts/exposure"
    prepare_workspace(out, root=packet)
    path = out / "R1/receipt.json"
    value = read(path)
    value["saw_ai_draft"] = exposure
    write_json(path, value)
    with pytest.raises(ValueError):
        audit_workspace(out, root=packet)
