"""Runtime phải dùng đúng pins và fail trước provider khi cấu hình sai."""
import json
from pathlib import Path

import pytest

from llm.config import ROOT
from llm.prompt import PROMPT_VERSION
from llm.retrieval import DEFAULT_CORPUS, Retriever
from llm.runtime_config import runtime_retriever


@pytest.fixture
def profile_file(corpus_bundle, tmp_path, monkeypatch):
    for name in ("D_RETRIEVAL_CONFIG", "D_CORPUS_PATH", "D_RETRIEVAL_MIN_COVERAGE"):
        monkeypatch.delenv(name, raising=False)
    corpus, _ = corpus_bundle
    expected = Retriever(corpus, min_query_coverage=.75)
    profile = dict(version=1, profile_id="synthetic-runtime", mode="source",
                   corpus_path=str(corpus.relative_to(tmp_path)),
                   corpus_versions=[expected.corpus_version], index_version=expected.index_version,
                   prompt_version=PROMPT_VERSION, min_query_coverage=.75, k=1)
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps(profile), encoding="utf-8")
    return path


def load(path):
    return runtime_retriever(path.parent / "absent.env", path)


def test_profile_matches_evaluated_index_and_k(profile_file, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path.parent)  # corpus path tương đối với profile, không phải cwd.
    retriever = load(profile_file)
    assert retriever.k == 1
    assert retriever.runtime_profile_id == "synthetic-runtime"
    assert retriever.min_query_coverage == .75
    assert len(retriever.search("network traffic")) == 1
    assert retriever.search("network zzzunsupported123") == []


def test_worker_uses_profile_k(profile_file):
    from llm.input_validation import load_job
    from llm.worker import BriefWorker

    profile = json.loads(profile_file.read_text())
    corpus = profile_file.parent / profile["corpus_path"]
    profile["min_query_coverage"] = 0.0
    profile["index_version"] = Retriever(corpus, min_query_coverage=0).index_version
    profile_file.write_text(json.dumps(profile))
    retriever = load(profile_file)
    seen = []

    class Generator:
        model_version = "test-profile-k"

        def generate(self, payload):
            data = json.loads(payload)
            seen.extend(data["passages"])
            step = data["allowed_checklist_items"][0]
            return json.dumps(dict(summary="Cần xác minh thêm.", checklist=[step],
                                   uncertainty="Chưa đủ ngữ cảnh.",
                                   source_references=[step.rsplit("[", 1)[1][:-1]]))

    result = BriefWorker(retriever, Generator()).process(load_job("tests/llm/fixtures/brief_job.dev.json"))
    assert result.status == "success"
    assert len(seen) == 1
    assert result.index_version == profile["index_version"]


@pytest.mark.parametrize("change", [
    {"corpus_versions": ["source-sha256:" + "0" * 64]},
    {"index_version": "bm25-v1:stale"}, {"prompt_version": "old-prompt"},
    {"min_query_coverage": 0.0}, {"min_query_coverage": True},
    {"min_query_coverage": float("nan")}, {"min_query_coverage": 1.1},
    {"k": 0}, {"k": 11}, {"k": True}, {"version": 2},
    {"mode": "legacy-development"}, {"corpus_path": "missing.json"},
    {"corpus_versions": []}, {"corpus_versions": ["a", "b"]}, {"unknown": "ignored?"},
])
def test_invalid_pins_or_configuration_never_fall_back(profile_file, change):
    profile = json.loads(profile_file.read_text())
    profile.update(change)
    profile_file.write_text(json.dumps(profile))
    with pytest.raises((ValueError, OSError)):
        load(profile_file)


@pytest.mark.parametrize("missing", ["k", "min_query_coverage", "corpus_versions", "index_version", "prompt_version"])
def test_required_fields_have_no_silent_defaults(profile_file, missing):
    profile = json.loads(profile_file.read_text())
    del profile[missing]
    profile_file.write_text(json.dumps(profile))
    with pytest.raises(ValueError):
        load(profile_file)


def test_env_file_and_environment_select_profile(profile_file, monkeypatch):
    env = profile_file.parent / ".env"
    env.write_text(f"D_RETRIEVAL_CONFIG={profile_file.as_posix()}\n")
    assert runtime_retriever(env).k == 1
    monkeypatch.setenv("D_RETRIEVAL_CONFIG", str(profile_file.parent / "missing.json"))
    with pytest.raises(ValueError):
        runtime_retriever(env)


@pytest.mark.parametrize("name", ["D_CORPUS_PATH", "D_RETRIEVAL_MIN_COVERAGE"])
def test_ambient_override_cannot_bypass_profile(profile_file, monkeypatch, name):
    monkeypatch.setenv(name, "unexpected-value")
    with pytest.raises(ValueError, match="D_RETRIEVAL_CONFIG"):
        load(profile_file)


def test_default_constructor_validates_runtime_before_jobs(profile_file, monkeypatch):
    monkeypatch.setattr("llm.runtime_config.DEFAULT_PROFILE", profile_file)
    monkeypatch.setattr("llm.runtime_config.dotenv_values", lambda *a, **kw: {})
    assert Retriever().k == 1
    profile_file.unlink()
    with pytest.raises(ValueError):
        Retriever()


def test_legacy_is_explicit_and_byte_pinned(tmp_path, monkeypatch):
    for name in ("D_RETRIEVAL_CONFIG", "D_CORPUS_PATH", "D_RETRIEVAL_MIN_COVERAGE"):
        monkeypatch.delenv(name, raising=False)
    retriever = runtime_retriever(tmp_path / "absent.env", ROOT / "llm/runtime/legacy-development.v1.json")
    assert retriever.runtime_profile_id == "legacy-development-explicit-v1"
    assert not retriever.built
    assert retriever.search("sbytes") == Retriever(DEFAULT_CORPUS).search("sbytes")


def test_demo_rejects_bad_profile_before_provider_or_app(profile_file, monkeypatch):
    from llm.demo import create_demo_app
    profile_file.unlink()
    monkeypatch.setenv("D_RETRIEVAL_CONFIG", str(profile_file))
    monkeypatch.setattr("llm.demo.GeminiGenerator", lambda *a: pytest.fail("provider constructed"))
    with pytest.raises(ValueError):
        create_demo_app(env_file=profile_file.parent / "absent.env")


def test_prototype_rejects_bad_profile_before_creating_database(profile_file, monkeypatch, tmp_path):
    from prototype.runtime import Runtime
    monkeypatch.setenv("D_RETRIEVAL_CONFIG", str(profile_file.parent / "missing.json"))
    db = tmp_path / "must-not-exist.sqlite"
    with pytest.raises(ValueError):
        Runtime(db, "http://127.0.0.1:1", env_file=tmp_path / "absent.env")
    assert not db.exists()
