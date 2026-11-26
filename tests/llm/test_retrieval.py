import json
from pathlib import Path

import pytest

from llm.input_validation import UnsafeJobError, load_job
from llm.retrieval import DEFAULT_CORPUS, Retriever

FIXTURE = Path(__file__).parent / "fixtures" / "brief_job.dev.json"


def test_byte_query_returns_real_source_and_text():
    retriever = Retriever(DEFAULT_CORPUS)
    hit = retriever.search("sbytes dbytes", k=1)[0]
    assert hit.source_id == "development.md#byte-statistics"
    assert hit.text in Path("llm/corpus/development.md").read_text(encoding="utf-8")


def test_no_match_does_not_invent_source():
    assert Retriever(DEFAULT_CORPUS).search("zzznomatch123") == []


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_passages_normalize_newlines_and_keep_raw_corpus_hash(tmp_path, newline):
    import hashlib
    path = tmp_path / "corpus.md"
    raw = newline.join(["# Development", "", "## byte-statistics", "sbytes dbytes", "", "second line", ""]).encode("utf-8")
    path.write_bytes(raw)
    retriever = Retriever(path)
    assert retriever.search("sbytes", k=1)[0].text == "sbytes dbytes\n\nsecond line"
    assert retriever.corpus_version == "dev-sha256:" + hashlib.sha256(raw).hexdigest()


def test_empty_corpus_returns_no_evidence(tmp_path):
    path = tmp_path / "empty.md"
    path.write_text("# Empty development corpus", encoding="utf-8")
    assert Retriever(path).search("sbytes") == []


def test_missing_corpus_is_explicit_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        Retriever(tmp_path / "missing.md")


def test_duplicate_source_rejected(tmp_path):
    path = tmp_path / "duplicate.md"
    path.write_text("## one\nsbytes\n## one\ndbytes", encoding="utf-8")
    with pytest.raises(ValueError, match="ID"):
        Retriever(path)


def test_content_change_changes_corpus_version(tmp_path):
    path = tmp_path / "versioned.md"
    path.write_text("## one\nsbytes", encoding="utf-8")
    old = Retriever(path).corpus_version
    path.write_text("## one\nsbytes dbytes", encoding="utf-8")
    assert old != Retriever(path).corpus_version


def test_job_retrieval_ignores_identity_and_priority_and_preserves_input():
    job = load_job(FIXTURE)
    before = json.dumps(job.model_dump(), sort_keys=True)
    retriever = Retriever(DEFAULT_CORPUS)
    hits = retriever.for_job(job)
    assert hits
    assert json.dumps(job.model_dump(), sort_keys=True) == before
    job.job_id = "other-job"
    job.priority = "Low"
    assert retriever.for_job(job) == hits


def test_mutated_job_is_revalidated_before_retrieval():
    job = load_job(FIXTURE)
    job.allowed_evidence["features"]["label"] = 1
    with pytest.raises(UnsafeJobError):
        Retriever(DEFAULT_CORPUS).for_job(job)


@pytest.mark.parametrize("k", [0, -1, 11, True, 1.5])
def test_invalid_k_rejected(k):
    with pytest.raises(ValueError):
        Retriever(DEFAULT_CORPUS).search("sbytes", k=k)


def test_tie_break_is_stable(tmp_path):
    path = tmp_path / "ties.md"
    path.write_text("## z\nsbytes\n## a\nsbytes", encoding="utf-8")
    assert [hit.source_id for hit in Retriever(path).search("sbytes")] == [
        "ties.md#a", "ties.md#z"
    ]
