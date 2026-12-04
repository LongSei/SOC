import json
from copy import deepcopy
import pytest

from llm.compare_job_retrieval import compare, compile_cases
from llm.input_validation import UnsafeJobError
from llm.prompt import PROMPT_VERSION
from llm.retrieval import Retriever, query_for_features


@pytest.fixture
def comparison_inputs(corpus_bundle, tmp_path, monkeypatch):
    for key in ("D_RETRIEVAL_CONFIG", "D_CORPUS_PATH", "D_RETRIEVAL_MIN_COVERAGE"):
        monkeypatch.delenv(key, raising=False)
    path, _ = corpus_bundle
    retriever = Retriever(path, min_query_coverage=0)
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps(dict(version=1, profile_id="synthetic-comparison", mode="source",
        corpus_path=str(path), corpus_versions=[retriever.corpus_version], index_version=retriever.index_version,
        prompt_version=PROMPT_VERSION, min_query_coverage=0.0, k=3)))
    replay = tmp_path / "replay.jsonl"
    replay.write_text(json.dumps(dict(run_id="dev", event_id="one", features=dict(sbytes=20, proto="tcp"))) + "\n")
    span = dict(document_id="test-source", page=None,
                quote="Review network traffic evidence and compare service logs before drawing conclusions.")
    annotations = dict(partition="dev", corpus_version=retriever.corpus_version, k_candidates=[1,3],
                       selection_targets=dict(hit_at_k=.8, recall_at_k=.5, out_of_scope_abstention=1.0),
                       cases=[dict(case_id="positive", run_id="dev", event_id="one", spans=[span], no_answer=False),
                              dict(case_id="empty", run_id="dev", event_id="one", feature_keys=[], spans=[], no_answer=True)])
    gold = tmp_path / "annotations.json"
    gold.write_text(json.dumps(annotations))
    return replay, gold, profile, retriever


def test_comparison_uses_real_job_query_and_separate_denominators(comparison_inputs, tmp_path):
    replay, gold, profile, _ = comparison_inputs
    result = compare(replay, gold, tmp_path / "out", env_file=tmp_path / "absent.env", config_path=profile)
    assert result["answerable"] == result["no_answer"] == 1
    assert result["provider_attempts"] == 0
    assert result["recommended_k"] == 1
    assert result["metrics"]["runtime"]["1"]["hit_at_k"] == 1
    assert result["metrics"]["runtime"]["3"]["counts"] == dict(answerable=1, hit=1, no_answer=1, correct_abstention=1, false_abstention=0)
    protocol = json.loads((tmp_path / "out/protocol.json").read_text(encoding="utf-8"))
    assert protocol["runtime_config"] == dict(k=3, min_query_coverage=0.0)
    assert result["metrics"]["bm25_feature_names"]["1"]["hit_at_k"] == 0
    records = json.loads((tmp_path / "out/cases.json").read_text())
    assert records[0]["query"] == query_for_features(dict(sbytes=20, proto="tcp"))
    assert records[1]["rankings"]["runtime"] == []
    with pytest.raises(FileExistsError):
        compare(replay, gold, tmp_path / "out", config_path=profile)


@pytest.mark.parametrize("mutation", ["eval", "stale", "missing-quote", "duplicate-case", "inconsistent-empty", "bad-projection"])
def test_bad_gold_rejected_before_ranking_output(comparison_inputs, tmp_path, mutation):
    replay, gold, profile, _ = comparison_inputs
    body = json.loads(gold.read_text())
    if mutation == "eval": body["partition"] = "eval"
    if mutation == "stale": body["corpus_version"] = "old"
    if mutation == "missing-quote": body["cases"][0]["spans"][0]["quote"] = "not in source"
    if mutation == "duplicate-case": body["cases"].append(deepcopy(body["cases"][0]))
    if mutation == "inconsistent-empty": body["cases"][1]["no_answer"] = False
    if mutation == "bad-projection": body["cases"][1]["feature_keys"] = ["missing"]
    gold.write_text(json.dumps(body))
    with pytest.raises(ValueError):
        compare(replay, gold, tmp_path / "out", env_file=tmp_path / "absent.env", config_path=profile)
    assert not (tmp_path / "out").exists()


def test_unused_labels_in_event_rejected_before_projection(comparison_inputs):
    replay, gold, _, retriever = comparison_inputs
    event = json.loads(replay.read_text())
    event["attack_cat"] = "must not enter any query"
    replay.write_text(json.dumps(event))
    with pytest.raises(UnsafeJobError):
        compile_cases(replay, json.loads(gold.read_text()), retriever)


def test_unchanged_inputs_have_identical_rankings(comparison_inputs, tmp_path):
    replay, gold, profile, _ = comparison_inputs
    kwargs = dict(env_file=tmp_path / "absent.env", config_path=profile)
    first = compare(replay, gold, tmp_path / "first", **kwargs)
    second = compare(replay, gold, tmp_path / "second", **kwargs)
    assert first == second
    assert (tmp_path / "first/cases.json").read_bytes() == (tmp_path / "second/cases.json").read_bytes()


def test_no_candidate_passes_is_not_silently_accepted(comparison_inputs, tmp_path, monkeypatch):
    replay, gold, profile, retriever = comparison_inputs
    retriever.for_job = lambda job, k=None: []  # Mô phỏng retriever miss toàn bộ nguồn.
    monkeypatch.setattr("llm.compare_job_retrieval.runtime_retriever", lambda **kwargs: retriever)
    result = compare(replay, gold, tmp_path / "out", env_file=tmp_path / "absent.env", config_path=profile)
    assert result["recommended_k"] is None
    assert result["metrics"]["runtime"]["3"]["counts"] == dict(answerable=1, hit=0, no_answer=1, correct_abstention=1, false_abstention=1)


def test_development_audit_verifies_resolution_and_metadata_independence(comparison_inputs, tmp_path):
    from llm.audit_retrieval_development import audit
    replay, gold, profile, _ = comparison_inputs
    result = audit(replay, gold, profile, tmp_path / "absent.env")
    assert result["status"] == "PASS"
    assert result["provider_attempts"] == 0
    assert len(result["cases"]) == 2
    assert result["cases"][0]["resolved_source_checks"]
    assert result["cases"][1]["hit_count"] == 0


def test_development_audit_exposes_corrupt_source_resolution(comparison_inputs, tmp_path, monkeypatch):
    from llm.audit_retrieval_development import audit
    replay, gold, profile, retriever = comparison_inputs
    resolve = retriever.resolve
    def corrupt(source_id):
        source = resolve(source_id)
        source["text"] += " corruption"
        return source
    monkeypatch.setattr(retriever, "resolve", corrupt)
    monkeypatch.setattr("llm.audit_retrieval_development.runtime_retriever", lambda *args: retriever)
    result = audit(replay, gold, profile, tmp_path / "absent.env")
    assert result["status"] == "FAIL"
    assert not all(result["cases"][0]["resolved_source_checks"])


@pytest.mark.parametrize("dependency", ["prediction", "priority", "identity"])
def test_audit_detects_metadata_driven_retrieval(comparison_inputs, tmp_path, monkeypatch, dependency):
    from llm.audit_retrieval_development import audit
    replay, gold, profile, retriever = comparison_inputs
    original = retriever.for_job
    def dependent(job, k=None):
        changed = {"prediction": bool(job.prediction), "priority": job.priority == "High",
                   "identity": job.job_id == "audit-other-job"}[dependency]
        return [] if changed else original(job, k)
    monkeypatch.setattr(retriever, "for_job", dependent)
    monkeypatch.setattr("llm.audit_retrieval_development.runtime_retriever", lambda *args: retriever)
    report = audit(replay, gold, profile, tmp_path / "absent.env")
    assert report["status"] == "FAIL"
    assert report["cases"][0]["metadata_independent"] is False


def test_audit_rejects_non_gold_hits(comparison_inputs, tmp_path, monkeypatch):
    from llm.audit_retrieval_development import audit
    replay, gold, profile, retriever = comparison_inputs
    original = retriever.for_job
    def irrelevant(job, k=None):
        hits = original(job, k)
        from dataclasses import replace
        return [replace(hit, source_id="irrelevant-source") for hit in hits]
    original_resolve = retriever.resolve
    first_source = next(iter(retriever._chunks))
    monkeypatch.setattr(retriever, "for_job", irrelevant)
    monkeypatch.setattr(retriever, "resolve", lambda sid: original_resolve(first_source))
    monkeypatch.setattr("llm.audit_retrieval_development.runtime_retriever", lambda *args: retriever)
    report = audit(replay, gold, profile, tmp_path / "absent.env")
    assert report["status"] == "FAIL"
    assert report["cases"][0]["gold_hit"] is False
    assert report["cases"][0]["routing_valid"] is False
