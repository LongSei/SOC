import json

import pytest

from llm.prepare_evaluation import prepare


def annotations(tmp_path, body):
    chunk = next(c for c in body["chunks"] if c["guidance"])
    data = dict(suite_id="synthetic-test-only", annotation_status="not human-reviewed",
                split_note="test fixture", k=3, targets={"hit_at_k": 1},
                cases=[dict(case_id="dev", partition="dev", query="network evidence",
                            spans=[dict(document_id=chunk["document_id"], page=chunk["page"],
                                        quote=chunk["guidance"][0]["source_quote"])])])
    path = tmp_path / "annotations.json"
    path.write_text(json.dumps(data))
    return path


def test_compile_gold_from_exact_source_not_retriever(corpus_bundle, tmp_path):
    path, body = corpus_bundle
    spans = annotations(tmp_path, body)
    out = tmp_path / "suite.json"
    suite = prepare(spans, path, out, "dev")
    assert suite["retrieval"][0]["relevant_source_ids"]
    assert suite["corpus_version"] == "source-sha256:" + body["corpus_sha256"]
    assert suite["briefs"] == []
    with pytest.raises(FileExistsError):
        prepare(spans, path, out, "dev")


def test_frozen_retrieval_config_survives_compilation(corpus_bundle, tmp_path):
    spans = annotations(tmp_path, corpus_bundle[1])
    data = json.loads(spans.read_text())
    data["retrieval_config"] = {"min_query_coverage": .75}
    spans.write_text(json.dumps(data))
    suite = prepare(spans, corpus_bundle[0], tmp_path / "configured.json", "dev")
    assert suite["retrieval_config"] == {"min_query_coverage": .75}


def test_missing_gold_does_not_create_or_relax_suite(corpus_bundle, tmp_path):
    path, body = corpus_bundle
    spans = annotations(tmp_path, body)
    data = json.loads(spans.read_text())
    data["cases"][0]["spans"][0]["quote"] = "not in document"
    spans.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="missing"):
        prepare(spans, path, tmp_path / "bad.json", "dev")
    assert not (tmp_path / "bad.json").exists()
