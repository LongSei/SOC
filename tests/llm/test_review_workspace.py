"""Kiểm hồ sơ chấm bằng dữ liệu synthetic; không thay human scoring."""
import csv
import hashlib
import json
from copy import deepcopy

import pytest

from llm.input_validation import load_job
from llm.prompt import PROMPT_VERSION
from llm.review_packet import export_packet
from llm.review_workspace import PINNED_PATHS, DEFAULT_VERIFICATION, inspect_packet, prepare_workspace
from llm.retrieval import Retriever


def write_json(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def pin(root):
    hashes = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in PINNED_PATHS.values()}
    write_json(root / DEFAULT_VERIFICATION, {"packet_hashes_verified": hashes})
    return hashes


@pytest.fixture
def packet(tmp_path, corpus_bundle):
    root = tmp_path / "repo"
    retriever = Retriever(corpus_bundle[0])
    job = load_job("tests/llm/fixtures/brief_job.dev.json").model_dump()
    sources = [retriever.passages[0].source_id]
    versions = dict(corpus_version=retriever.corpus_version, index_version=retriever.index_version,
                    prompt_version=PROMPT_VERSION)
    identity = {key: job[key] for key in ("job_id", "run_id", "event_id", "alert_id")}
    success = dict(**identity, **versions, status="success", summary="Synthetic test output only",
                   uncertainty="Synthetic", checklist=["Synthetic step"], source_references=sources,
                   model_version="test-not-live")
    failure = dict(**identity, **versions, status="failure", summary="Synthetic refusal",
                   error_code="ERR_RETRIEVAL_NO_EVIDENCE", source_references=[], model_version="test-not-live")
    cases = [dict(case_id="success", group="briefs", state="completed", input=job, result=success, retrieved_source_ids=sources),
             dict(case_id="refusal", group="briefs", state="completed", input=job, result=failure),
             dict(case_id="missing", group="briefs", state="not_run")]
    suite = {"briefs": [dict(case_id=row["case_id"], job=deepcopy(job)) for row in cases]}
    write_json(root / PINNED_PATHS["protocol"], dict(suite=suite, **versions))
    write_json(root / PINNED_PATHS["cases"], cases)
    export_packet((root / PINNED_PATHS["cases"]).parent, corpus_bundle[0], (root / PINNED_PATHS["manifest"]).parent)
    pin(root)
    return root


def test_workspace_preserves_packet_denominator_and_blank_independent_forms(packet):
    before = {p: (packet / p).read_bytes() for p in PINNED_PATHS.values()}
    output = packet / "artifacts/review-new"
    report = prepare_workspace(output, root=packet)
    assert report["case_count"] == 3 and report["review_rows"] == 36
    assert report["semantic_pass_rate"] is None and report["acceptance"] is False
    assert report["provider_calls"] == 0
    assert [r["result_status"] for r in report["roster"]] == ["success", "failure", None]
    for slot in ("R1", "R2"):
        with (output / slot / "rubric.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == 18 and {r["reviewer_slot"] for r in rows} == {slot}
        assert all(r["reviewer_name"] == r["score_0_1_2_or_unresolved"] == r["critical_error"] == "" for r in rows)
        receipt = json.loads((output / slot / "receipt.json").read_text(encoding="utf-8"))
        assert receipt["reviewer_name"] is None and receipt["independence_confirmed_by_reviewer"] is None
        for name in ("claims", "fields", "citations", "steps"):
            with (output / slot / f"{name}.csv").open(encoding="utf-8-sig", newline="") as stream:
                worksheet = list(csv.DictReader(stream))
            assert len(worksheet) == report["unit_counts"][name]
            assert all(row["reviewer_name"] == "" for row in worksheet)
    assert all((packet / p).read_bytes() == data for p, data in before.items())
    assert not any("allowed_evidence" in p.read_text(encoding="utf-8-sig") for p in output.rglob("*") if p.is_file())
    for name, expected in report["generated_files"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == expected
    with pytest.raises(FileExistsError):
        prepare_workspace(output, root=packet)


@pytest.mark.parametrize("change", ["tamper", "missing_file", "unsafe_pin", "duplicate_material", "missing_case", "input", "result", "source_missing", "source_duplicate", "version", "form_score", "form_duplicate", "manifest_count"])
def test_packet_corruption_is_rejected_without_output(packet, change):
    if change == "tamper":
        (packet / PINNED_PATHS["material"]).write_bytes(b"changed")
    elif change == "missing_file":
        (packet / PINNED_PATHS["form"]).unlink()
    elif change == "unsafe_pin":
        body = json.loads((packet / DEFAULT_VERIFICATION).read_text(encoding="utf-8"))
        body["packet_hashes_verified"]["../secret"] = "0" * 64
        write_json(packet / DEFAULT_VERIFICATION, body)
    elif change.startswith("form_"):
        path = packet / PINNED_PATHS["form"]
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            fields, rows = reader.fieldnames, list(reader)
        if change == "form_score":
            rows[0]["score_0_1_2_or_unresolved"] = "2"
        else:
            rows[-1] = rows[0]
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        pin(packet)
    elif change == "manifest_count":
        path = packet / PINNED_PATHS["manifest"]
        body = json.loads(path.read_text(encoding="utf-8"))
        body["case_count"] = 1
        write_json(path, body)
        pin(packet)
    else:
        path = packet / PINNED_PATHS["material"]
        body = json.loads(path.read_text(encoding="utf-8"))
        if change == "duplicate_material":
            body.append(body[0])
        elif change == "missing_case":
            body.pop()
        elif change == "input":
            body[0]["input"]["allowed_evidence"]["features"]["proto"] = "udp"
        elif change == "result":
            body[0]["result"]["job_id"] = "wrong-job"
        elif change == "source_missing":
            body[0]["source_chunks"] = []
        elif change == "source_duplicate":
            body[0]["source_chunks"].append(body[0]["source_chunks"][0])
        elif change == "version":
            body[0]["result"]["prompt_version"] = "wrong-version"
        write_json(path, body)
        pin(packet)
    output = packet / "artifacts/rejected"
    with pytest.raises((ValueError, OSError)):
        prepare_workspace(output, root=packet)
    assert not output.exists()


@pytest.mark.parametrize("target", ["outside", "artifacts", "artifacts/issue33-flash-lite-20261130/new", "artifacts/issue33-flash-lite-20261130"])
def test_output_cannot_modify_original_run_or_escape_artifacts(packet, target):
    with pytest.raises(ValueError):
        prepare_workspace(packet / target, root=packet)


def test_audit_does_not_create_outputs(packet):
    before = {p.relative_to(packet) for p in packet.rglob("*")}
    report, _ = inspect_packet(packet)
    assert report["human_review_status"] == "pending"
    assert before == {p.relative_to(packet) for p in packet.rglob("*")}
