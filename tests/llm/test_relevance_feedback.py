import copy
import json
import pytest

from llm.relevance_feedback import template, summarize, main
from llm.event_relevance_review import event_review
from tests.llm.test_event_relevance_review import inputs
from tests.llm.test_compare_job_retrieval import comparison_inputs


@pytest.fixture
def packet_files(comparison_inputs, tmp_path):
    events, rows, retriever = inputs(comparison_inputs)
    packet = event_review(events, rows, retriever)
    path = tmp_path / "packet.json"
    path.write_text(json.dumps(packet), encoding="utf-8")
    submission = tmp_path / "submission.json"
    submission.write_text(json.dumps(template(path)), encoding="utf-8")
    return path, submission


def edit(path, function):
    value = json.loads(path.read_text(encoding="utf-8"))
    function(value)
    path.write_text(json.dumps(value), encoding="utf-8")


def fill(packet, submission, label="event_specific"):
    source = json.loads(packet.read_text())["cases"][0]["sources"][0]
    def apply(value):
        value["reviews"][0].update(reviewer="Synthetic test reviewer", relevance=label,
            rationale="Synthetic fixture only", source_quote=source["text"][:30],
            supporting_feature_keys=["proto"],
            missing_context=["original logs"] if label == "insufficient_context" else [])
    edit(submission, apply)


def test_blank_does_not_claim_scoring_or_drop_denominator(packet_files):
    packet, submission = packet_files
    before = packet.read_bytes()
    result = summarize(packet, submission)
    assert result["totals"]["submitted_pairs"] == 0
    assert result["totals"]["missing_pairs"] == result["totals"]["total_pairs"] > 0
    assert result["cases_without_source_pairs"] == ["empty"]
    assert result["reviewer_identity_verified"] is False
    assert result["approval"] is False and result["acceptance"] == "not_assessed"
    assert packet.read_bytes() == before


@pytest.mark.parametrize("label", ["irrelevant", "general_triage", "event_specific", "insufficient_context"])
def test_separate_labels_and_full_system_denominators(packet_files, label):
    packet, submission = packet_files
    fill(packet, submission, label)
    result = summarize(packet, submission)
    c = result["totals"]
    assert c["submitted_pairs"] == 1 and c["labels"][label] == 1
    assert c["unresolved_pairs"] == c["missing_pairs"] + (label == "insufficient_context")
    for system in result["by_system"].values():
        assert system["total_pairs"] == c["total_pairs"]
        assert system["submitted_pairs"] == 1


@pytest.mark.parametrize("mutation", ["hash", "version", "duplicate", "missing", "unknown", "partial",
    "label", "quote", "feature", "no-feature", "missing-context", "extra-field", "wrong-list",
    "duplicate-feature", "bool-version", "nonstring-label"])
def test_invalid_reviews_fail_before_output(packet_files, tmp_path, mutation):
    packet, submission = packet_files
    fill(packet, submission)
    def change(value):
        row = value["reviews"][0]
        if mutation == "hash": value["packet_sha256"] = "0" * 64
        if mutation == "version": value["format_version"] = 2
        if mutation == "bool-version": value["format_version"] = True
        if mutation == "duplicate": value["reviews"].append(copy.deepcopy(row))
        if mutation == "missing": value["reviews"].pop()
        if mutation == "unknown": row["case_id"] = "other"
        if mutation == "partial": row["reviewer"] = None
        if mutation == "label": row["relevance"] = "pass"
        if mutation == "nonstring-label": row["relevance"] = []
        if mutation == "quote": row["source_quote"] = "invented quotation"
        if mutation == "feature": row["supporting_feature_keys"] = ["label"]
        if mutation == "no-feature": row["supporting_feature_keys"] = []
        if mutation == "missing-context": row["relevance"] = "insufficient_context"
        if mutation == "extra-field": row["approved"] = True
        if mutation == "wrong-list": row["missing_context"] = None
        if mutation == "duplicate-feature": row["supporting_feature_keys"] = ["proto", "proto"]
    edit(submission, change)
    out = tmp_path / "out.json"
    assert main(["summarize", "--packet", str(packet), "--submission", str(submission),
                 "--output", str(out)]) == 1
    assert not out.exists()


def test_altered_original_packet_detected(packet_files):
    packet, submission = packet_files
    edit(packet, lambda p: p["cases"][0]["features"].update(proto="udp"))
    with pytest.raises(ValueError):
        summarize(packet, submission)


@pytest.mark.parametrize("mutation", ["source-union", "duplicate-case", "prefilled", "final", "k"])
def test_corrupt_packets_rejected(packet_files, mutation):
    packet, _ = packet_files
    def change(p):
        if mutation == "source-union": p["cases"][0]["sources"] = []
        if mutation == "duplicate-case": p["cases"].append(copy.deepcopy(p["cases"][0]))
        if mutation == "prefilled": p["reviews"][0]["reviewer"] = "someone"
        if mutation == "final": p["partition"] = "final"
        if mutation == "k": p["k"] = True
    edit(packet, change)
    with pytest.raises(ValueError):
        template(packet)


def test_cli_no_overwrite_and_no_input_mutation(packet_files, tmp_path):
    packet, submission = packet_files
    before = (packet.read_bytes(), submission.read_bytes())
    out = tmp_path / "report.json"
    args = ["summarize", "--packet", str(packet), "--submission", str(submission), "--output", str(out)]
    assert main(args) == 0
    saved = out.read_bytes()
    assert main(args) == 1
    assert out.read_bytes() == saved
    assert (packet.read_bytes(), submission.read_bytes()) == before


@pytest.mark.parametrize("target", ["packet", "submission"])
@pytest.mark.parametrize("syntax", ["duplicate-key", "nonfinite", "root-list"])
def test_ambiguous_or_nonstandard_json_rejected(packet_files, tmp_path, target, syntax):
    packet, submission = packet_files
    path = packet if target == "packet" else submission
    if syntax == "duplicate-key":
        raw = path.read_text(encoding="utf-8")
        path.write_text(raw.replace('"format_version": 1', '"format_version": 2, "format_version": 1', 1), encoding="utf-8")
    if syntax == "nonfinite":
        raw = path.read_text(encoding="utf-8")
        path.write_text(raw.replace('"format_version": 1', '"format_version": NaN', 1), encoding="utf-8")
    if syntax == "root-list":
        path.write_text("[]", encoding="utf-8")
    out = tmp_path / "invalid-output.json"
    assert main(["summarize", "--packet", str(packet), "--submission", str(submission),
                 "--output", str(out)]) == 1
    assert not out.exists()
