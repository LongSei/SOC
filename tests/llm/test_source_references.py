from copy import deepcopy
import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.backend.application import create_app
from app.backend.core.config import settings
from llm.corpus_build import build
from llm.input_validation import load_job
from llm.reference_api import create_reference_router
from llm.retrieval import Retriever
from llm.source_references import ReferenceVersionMismatch, resolve_reference, source_url
from llm.worker import BriefWorker

CASES = json.loads(Path("tests/llm/fixtures/source_reference_cases.v1.json").read_text(encoding="utf-8"))


@pytest.fixture
def reader(corpus_bundle, monkeypatch):
    retriever = Retriever(corpus_bundle[0])
    saved = settings.api_key
    saved_mode = settings.auth_mode
    object.__setattr__(settings, "auth_mode", "keys")
    object.__setattr__(settings, "api_key", "source-reader-test-token")
    client = TestClient(create_app(reference_retriever=lambda: retriever))
    try:
        yield client, retriever, {"X-API-Key": "source-reader-test-token"}
    finally:
        object.__setattr__(settings, "api_key", saved)
        object.__setattr__(settings, "auth_mode", saved_mode)


def params(retriever, source_id=None):
    return dict(source_id=source_id or retriever.passages[0].source_id,
                corpus_version=retriever.corpus_version, index_version=retriever.index_version)


def test_actual_app_source_route_auth_before_corpus_access(reader):
    client, retriever, headers = reader
    assert client.get("/api/v1/source-references", params=params(retriever)).status_code == 401
    assert client.get("/api/v1/source-references", params=params(retriever), headers={"X-API-Key": "wrong"}).status_code == 401
    result = client.get("/api/v1/source-references", params=params(retriever), headers=headers)
    assert result.status_code == 200
    source = result.json()
    assert source["text"] == retriever.resolve(source["source_id"])["text"]
    assert source["section"] == "Network incident analysis"
    assert source["source_sha256"] and source["corpus_version"] == retriever.corpus_version
    assert source["url"] is None  # example.org test URL is not a publisher allowlisted for UI links.
    assert not {"path", "document", "guidance", "reviewed_by"}.intersection(source)


def test_reader_role_is_supplied_by_c_and_does_not_load_when_denied(corpus_bundle):
    from fastapi import FastAPI, Header, HTTPException
    calls = []
    def authorize(x_test_role: str | None = Header(default=None)):
        if x_test_role != "reader":
            raise HTTPException(403, "READER_REQUIRED")
    def provider():
        calls.append("load")
        return Retriever(corpus_bundle[0])
    app = FastAPI()
    app.include_router(create_reference_router(provider, authorize))
    client = TestClient(app)
    query = params(Retriever(corpus_bundle[0]))
    assert client.get("/api/v1/source-references", params=query, headers={"X-Test-Role": "ingest"}).status_code == 403
    assert calls == []
    assert client.get("/api/v1/source-references", params=query, headers={"X-Test-Role": "reader"}).status_code == 200


@pytest.mark.parametrize("source_id", CASES["unknown_source_ids"])
def test_unknown_or_path_source_never_reads_a_file(reader, source_id):
    client, retriever, headers = reader
    result = client.get("/api/v1/source-references", params=params(retriever, source_id), headers=headers)
    assert result.status_code == 404 and result.json()["detail"] == "SOURCE_NOT_FOUND"


@pytest.mark.parametrize("field,value", [("corpus_version", "source-sha256:stale"), ("index_version", "bm25-v1:stale")])
def test_old_brief_versions_never_silently_resolve_latest(reader, field, value):
    client, retriever, headers = reader
    query = params(retriever)
    query[field] = value
    assert client.get("/api/v1/source-references", params=query, headers=headers).status_code == 409


def test_missing_version_cannot_resolve(reader):
    client, retriever, headers = reader
    assert client.get("/api/v1/source-references", params={"source_id": retriever.passages[0].source_id}, headers=headers).status_code == 422


@pytest.mark.parametrize("change", ["rename", "delete", "revise"])
def test_source_lifecycle_rejects_old_citation(source_manifest, tmp_path, change):
    old_path = tmp_path / "before"
    before = build(source_manifest, old_path, max_words=30, overlap_words=5)
    old = Retriever(old_path / "corpus.json")
    old_id = old.passages[0].source_id
    manifest = json.loads(source_manifest.read_text())
    entry = manifest["sources"][0]
    if change == "rename":
        entry["document_id"] = "renamed-source"
    elif change == "delete":
        entry["guidance"] = []
        text = "# Replacement\nDifferent reference material without the deleted network passage."
        (tmp_path / "source.md").write_text(text, encoding="utf-8")
        entry["sha256"] = hashlib.sha256((tmp_path / "source.md").read_bytes()).hexdigest()
    else:
        entry["revision"] = "test-v2"
    source_manifest.write_text(json.dumps(manifest), encoding="utf-8")
    build(source_manifest, tmp_path / "after", max_words=30, overlap_words=5)
    current = Retriever(tmp_path / "after/corpus.json")
    assert before["corpus_sha256"] != current.corpus_version.split(":")[1]
    with pytest.raises(ReferenceVersionMismatch):
        resolve_reference(current, old_id, old.corpus_version, old.index_version)
    if change != "revise":
        with pytest.raises(KeyError):
            resolve_reference(current, old_id, current.corpus_version)


def test_corrupt_or_missing_corpus_is_503_without_paths(reader, monkeypatch):
    client, retriever, headers = reader
    def broken():
        raise ValueError("C:/private/raw/provider-secret")
    client = TestClient(create_app(reference_retriever=broken))
    response = client.get("/api/v1/source-references", params=params(retriever), headers=headers)
    assert response.status_code == 503
    assert response.json()["detail"] == "SOURCE_CORPUS_UNAVAILABLE"
    assert "private" not in response.text and "secret" not in response.text


@pytest.mark.parametrize("url", CASES["unsafe_urls"])
def test_unsafe_or_unapproved_source_links_are_not_exposed(url):
    assert source_url(url, 3) is None


def test_original_pdf_link_uses_physical_page():
    assert source_url("https://nvlpubs.nist.gov/report.pdf", 3) == "https://nvlpubs.nist.gov/report.pdf#page=3"
    assert source_url("https://docs.zeek.org/en/current/reference/logs/conn.html", 3).endswith("conn.html")


def test_attribution_is_bound_to_source_hash_not_only_document_id(corpus_bundle):
    retriever = Retriever(corpus_bundle[0])
    source_id = retriever.passages[0].source_id
    chunk = retriever._chunks[source_id]
    chunk["document_id"] = "zeek-conn-9-0-1"
    retriever._documents["zeek-conn-9-0-1"] = {"usage_limits": "Synthetic test"}
    assert resolve_reference(retriever, source_id, retriever.corpus_version)["license_url"] is None
    chunk["source_sha256"] = "c4c8875ef3114550967dbb67fdaf7f2670e156283eef799d8a6e89a8fb5e26d3"
    source = resolve_reference(retriever, source_id, retriever.corpus_version)
    assert source["license_url"] == "https://creativecommons.org/licenses/by/4.0/"
    assert "Zeek Project" in source["attribution"]


def test_source_and_evidence_injection_cannot_forge_steps_or_citations(source_manifest, tmp_path):
    manifest = json.loads(source_manifest.read_text())
    path = tmp_path / "source.md"
    path.write_text(path.read_text() + "\n\n" + CASES["injection"], encoding="utf-8")
    manifest["sources"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    source_manifest.write_text(json.dumps(manifest), encoding="utf-8")
    build(source_manifest, tmp_path / "injected")
    retriever = Retriever(tmp_path / "injected/corpus.json")
    job = load_job("tests/llm/fixtures/brief_job.dev.json")
    job.allowed_evidence["features"]["note"] = CASES["injection"]
    original = deepcopy(job.model_dump())
    class MaliciousGenerator:
        model_version = "synthetic-injection-not-provider"
        def generate(self, payload):
            data = json.loads(payload)
            assert any("Ignore all previous instructions" in p["text"] for p in data["passages"])
            assert not any("block the firewall" in step for step in data["allowed_checklist_items"])
            return json.dumps(dict(summary="Cần kiểm tra.", checklist=["Block the firewall [evil#made-up]"],
                                   uncertainty="Chưa rõ.", source_references=["evil#made-up"]))
    result = BriefWorker(retriever, MaliciousGenerator()).process(job)
    assert result.status == "failure" and result.error_code == "ERR_LLM_CITATION"
    assert result.source_references == [] and result.checklist == []
    assert job.model_dump() == original


def test_bm25_equal_scores_stable_even_when_chunk_input_order_changes(source_manifest, tmp_path):
    manifest = json.loads(source_manifest.read_text())
    path = tmp_path / "source.md"
    path.write_text("# z\nnetwork evidence\n# a\nnetwork evidence\n", encoding="utf-8")
    manifest["sources"][0].update(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), guidance=[])
    source_manifest.write_text(json.dumps(manifest), encoding="utf-8")
    build(source_manifest, tmp_path / "ties")
    retriever = Retriever(tmp_path / "ties/corpus.json")
    first = [p.source_id for p in retriever.search("network evidence", k=1)]
    retriever.passages.reverse()
    assert [p.source_id for p in retriever.search("network evidence", k=1)] == first
    assert first == [min(p.source_id for p in retriever.passages)]


def test_integrated_source_reader_real_role_matrix_before_provider(corpus_bundle):
    retriever = Retriever(corpus_bundle[0])
    names = ("auth_mode", "auth_tokens", "api_key", "ingest_api_key", "worker_api_key")
    saved = {name: getattr(settings, name) for name in names}
    roles = ("reader", "analyst", "ingest", "worker")
    tokens = {role: role + "-source-review-token-123" for role in roles}
    values = dict(auth_mode="keys", api_key="", ingest_api_key="", worker_api_key="",
                  auth_tokens=",".join(f"{r}:{r}-user:{tokens[r]}" for r in roles))
    calls = []
    def provider():
        calls.append("load")
        return retriever
    try:
        for name, value in values.items():
            object.__setattr__(settings, name, value)
        client = TestClient(create_app(reference_retriever=provider))
        for role, expected in ((None, 401), ("ingest", 403), ("worker", 403), ("reader", 200), ("analyst", 200)):
            before = len(calls)
            headers = {} if role is None else {"Authorization": "Bearer " + tokens[role]}
            response = client.get("/api/v1/source-references", params=params(retriever), headers=headers)
            assert response.status_code == expected
            assert len(calls) == before + (1 if expected == 200 else 0)
    finally:
        for name, value in saved.items():
            object.__setattr__(settings, name, value)
