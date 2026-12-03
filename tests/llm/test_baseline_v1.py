"""Tests denominator, scope and artifact integrity; no runtime/provider imports."""
import csv
import json
import hashlib
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from llm.baseline_v1 import ROOT, matrix, rate, rubric_verdict, sha, main

OUTPUT = ROOT / "artifacts/role-d-evaluation-baseline-v1-20261203-final"
# artifacts/ bị .gitignore: kết quả baseline chỉ có trên máy chạy; CI chỉ kiểm phần logic.
needs_artifacts = pytest.mark.skipif(not (OUTPUT / "verification.json").exists(),
                                     reason="baseline artifacts không được commit (artifacts/ bị ignore)")

def data(name):
    return json.loads((OUTPUT / name).read_text(encoding="utf8"))

def sheet(name):
    with (OUTPUT / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def test_unresolved_kept_in_denominator():
    m = rate(Counter(supported=2, contradicted=1, unresolved=1, pending=1), "supported")
    assert m["denominator"] == 5 and m["value"] == .4 and m["upper_bound"] == .8

def test_applicability_and_empty():
    assert rate(Counter(correct=2, missing=1, not_applicable=4), "correct", ("not_applicable",))["denominator"] == 3
    assert rate(Counter(), "supported")["value"] is None

@pytest.mark.parametrize("scores,expected", [
    (dict(evidence=2, completeness=0, citation_support=2, playbook_adherence=2, uncertainty=2, readability=2), "fail"),
    (dict(evidence=2, completeness=2, citation_support="unresolved", playbook_adherence=2, uncertainty=2, readability=2), "pending"),
    (dict(evidence=2, completeness=2, citation_support=2, playbook_adherence=2, uncertainty=2, readability=1), "pass"),
])
def test_no_average_compensation(scores, expected):
    assert rubric_verdict(scores) == expected
    assert rubric_verdict(scores, delivered=False) == "fail"

def test_matrix_score_core():
    m = {f["field_id"]: f for f in matrix()}
    assert m["ml_score"]["core_field"]
    assert m["ml_score"]["applicability"] == "valid_ml"
    assert m["score_type"]["applicability"] == "score_present"
    assert all(f["approval_status"] == "proposed" for f in m.values())

@needs_artifacts
def test_final_hashes_and_originals():
    v = data("verification.json")
    assert not v["approval"] and not v["human_review"]
    for path, digest in v["protected_source_hashes"].items():
        if path in {"llm/prompt.py", "llm/runtime/public-pdfs-reviewed.v1.json"}:
            blob = subprocess.check_output(["git", "show", v["source_commit"]+":"+path], cwd=ROOT)
            assert digest in {hashlib.sha256(blob).hexdigest(),
                              hashlib.sha256(blob.replace(b"\n", b"\r\n")).hexdigest()}
        else:
            assert sha(ROOT / path) == digest
    for path, digest in v["outputs_sha256"].items():
        assert sha(OUTPUT / path) == digest

@needs_artifacts
def test_full_roster_and_refusals():
    m = data("metrics.json")
    assert m["generation_delivery"]["numerator"] == 9
    assert m["generation_delivery"]["denominator"] == 12
    assert m["generation_delivery"]["expected_success"]["denominator"] == 10
    assert m["expected_refusal"] == dict(numerator=2, denominator=2)
    c = {c["case_id"]: c for c in data("case-results.json")["cases"]}
    assert len(c) == 12 and not c["flow-5"]["generation_delivery"]
    assert c["flow-1"]["saved_retrieved_source_ids"] is None
    assert m["L06"]["official_value"] is None

@needs_artifacts
def test_field_score_gap():
    r = sheet("fields-reviewed-draft.csv")
    score = [x for x in r if x["field_id"] == "ml_score"]
    assert Counter(x["verdict"] for x in score) == dict(missing=8, not_applicable=1)
    assert len(r) == 90
    assert data("metrics.json")["L02"]["denominator"] == 79

@needs_artifacts
def test_claim_lineage_and_changes():
    r = sheet("claims-reviewed-draft.csv")
    assert len(r) == 133
    assert len({x["claim_id"] for x in r}) == len(r)
    assert sum(x["included_in_primary"] == "True" for x in r) == 124
    by_id = {x["claim_id"]: x for x in r}
    assert by_id["flow-3-3"]["verdict"] == "contradicted"
    assert by_id["unscored-context-15"]["verdict"] == "contradicted"
    assert by_id["not-flagged-context-9"]["verdict"] == "unresolved"

@needs_artifacts
def test_citation_support_not_context():
    r = sheet("citations-reviewed-draft.csv")
    assert len(r) == 19
    assert all(x["supports"] == "supported" for x in r)
    assert sum(x["strict_verdict"] == "unresolved" for x in r) == 2
    steps = sheet("steps-reviewed-draft.csv")
    assert len(steps) == 28
    assert sum(x["scope"] == "summary" for x in steps) == 9
    assert sum(x.get("duplicate_action") == "True" for x in steps) == 1

def test_no_escape():
    with pytest.raises(ValueError):
        main(Path("llm"))

@needs_artifacts
def test_no_overwrite():
    with pytest.raises(ValueError):
        main(OUTPUT)

@needs_artifacts
def test_separate_populations_and_zero_calls():
    m = data("metrics.json")
    assert m["counts"]["generation_cases"] == 12
    assert m["retrieval"]["case_count"] == 13
    assert m["provider_calls"] == 0
    assert m["retrieval"]["rankings_origin"] == "fresh_retriever_calls"
