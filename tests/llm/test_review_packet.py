import csv
import json

import pytest

from llm.evaluate import evaluate
from llm.input_validation import load_job
from llm.review_packet import export_packet
from llm.retrieval import Retriever


def make_run(corpus_bundle, tmp_path):
    corpus, _ = corpus_bundle
    job = load_job("tests/llm/fixtures/brief_job.dev.json")
    suite = dict(corpus_version=Retriever(corpus).corpus_version, retrieval=[], briefs=[
        dict(case_id="missing-output", job=job.model_dump(), expected_status="success")])
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite))
    evaluate(path, corpus, tmp_path / "run")
    return tmp_path / "run"


def test_review_packet_keeps_not_run_and_blank_human_scores(corpus_bundle, tmp_path):
    run = make_run(corpus_bundle, tmp_path)
    out = tmp_path / "review"
    manifest = export_packet(run, corpus_bundle[0], out)
    assert manifest["case_count"] == 1 and manifest["human_reviewed_cases"] == 0
    data = json.loads((out / "review-material.json").read_text(encoding="utf-8"))
    assert data[0]["state"] == "not_run" and data[0]["result"] is None
    assert data[0]["input"]["job_id"]
    with (out / "human-reviews.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 12 and {row["reviewer_slot"] for row in rows} == {"R1", "R2"}
    assert all(not row["reviewer_name"] and not row["score_0_1_2_or_unresolved"] for row in rows)
    with pytest.raises(FileExistsError):
        export_packet(run, corpus_bundle[0], out)


def test_review_rejects_wrong_index_before_output(corpus_bundle, tmp_path):
    run = make_run(corpus_bundle, tmp_path)
    path = run / "protocol.json"
    protocol = json.loads(path.read_text(encoding="utf-8"))
    protocol["index_version"] = "wrong-index"
    path.write_text(json.dumps(protocol))
    with pytest.raises(ValueError, match="actual run"):
        export_packet(run, corpus_bundle[0], tmp_path / "wrong")
    assert not (tmp_path / "wrong").exists()
