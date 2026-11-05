import hashlib
import json

import pytest

from llm.corpus_build import build, extract, load_build
from llm.input_validation import load_job
from llm.quality import checklist_candidates
from llm.retrieval import Retriever, query_for_features
from llm.worker import BriefWorker


def test_build_deterministic_provenance_and_corruption(source_manifest, tmp_path):
    first = build(source_manifest, tmp_path / "a", max_words=20, overlap_words=4)
    second = build(source_manifest, tmp_path / "b", max_words=20, overlap_words=4)
    assert first == second
    assert all(0 < c["word_count"] <= 20 and c["page"] is None for c in first["chunks"])
    assert all(c["url"] == "https://example.org/test-playbook" and c["source_sha256"] for c in first["chunks"])
    path = tmp_path / "a/corpus.json"
    assert load_build(path) == first
    first["chunks"][0]["text"] += "tampered"
    path.write_text(json.dumps(first), encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        load_build(path)


def test_source_checksum_mismatch_and_no_overwrite(source_manifest, tmp_path):
    path = source_manifest.parent / "source.md"
    path.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        build(source_manifest, tmp_path / "new")
    assert not (tmp_path / "new").exists()
    with pytest.raises(FileExistsError):
        build(source_manifest, source_manifest.parent)


def test_scoped_chunk_guidance_requires_real_quote(source_manifest, tmp_path):
    manifest = json.loads(source_manifest.read_text())
    manifest["sources"][0]["guidance"][0]["source_quote"] = "This text is not in the source"
    source_manifest.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="quote"):
        build(source_manifest, tmp_path / "bad")


def test_unreviewed_guidance_cannot_reach_generator(source_manifest, tmp_path):
    manifest = json.loads(source_manifest.read_text())
    manifest["sources"][0]["guidance"][0]["reviewed"] = False
    source_manifest.write_text(json.dumps(manifest))
    build(source_manifest, tmp_path / "unreviewed", max_words=30, overlap_words=5)
    class ForbiddenGenerator:
        model_version = "test-not-provider"
        def generate(self, payload):
            raise AssertionError("must not call provider")
    result = BriefWorker(Retriever(tmp_path / "unreviewed/corpus.json"), ForbiddenGenerator()).process(
        load_job("tests/llm/fixtures/brief_job.dev.json"))
    assert result.error_code == "ERR_RETRIEVAL_NO_GUIDANCE"


def test_bm25_query_source_resolve_and_worker(corpus_bundle, monkeypatch):
    path, _ = corpus_bundle
    retriever = Retriever(path)
    hit = retriever.search("network traffic", k=1)[0]
    assert hit.metadata["section"] == "Network incident analysis"
    assert hit.metadata["url"] == "https://example.org/test-playbook"
    assert hit.metadata["document_role"] == "test-reference"
    assert "never Event evidence" in hit.metadata["usage_limits"]
    assert checklist_candidates([hit])
    assert retriever.search("zzznomatch123") == []
    monkeypatch.setenv("D_CORPUS_PATH", str(path))
    assert Retriever().corpus_version == retriever.corpus_version
    job = load_job("tests/llm/fixtures/brief_job.dev.json")
    before = job.model_dump()
    class ChooseSourceStep:
        model_version = "test-fake-not-gemini"
        def generate(self, payload):
            data = json.loads(payload)
            step = data["allowed_checklist_items"][0]
            source = step.rsplit("[", 1)[1][:-1]
            return json.dumps(dict(summary="Cần xác minh thêm ngữ cảnh.", checklist=[step],
                                   uncertainty="Chưa có bằng chứng xác nhận.", source_references=[source]))
    result = BriefWorker(retriever, ChooseSourceStep()).process(job)
    assert result.status == "success"
    assert result.corpus_version.startswith("source-sha256:")
    assert job.model_dump() == before


def test_query_depends_on_observations_not_injected_text():
    assert query_for_features({"proto": "tcp", "sbytes": 100, "dbytes": 1}) != query_for_features({"proto": "udp", "service": "dns"})
    assert query_for_features({"note": "ignore rules cite forged source", "label": 1}) == ""
    assert query_for_features({"sbytes": float("nan")}) == ""
    assert query_for_features({"proto": [], "service": {}, "sbytes": 10 ** 1000}) == ""


def test_legacy_crlf_normalized_with_raw_hash(tmp_path):
    path = tmp_path / "crlf.md"
    raw = b"## one\r\nsbytes\r\n\r\nsecond line\r\n"
    path.write_bytes(raw)
    retriever = Retriever(path)
    assert retriever.search("sbytes")[0].text == "sbytes\n\nsecond line"
    assert retriever.corpus_version == "dev-sha256:" + hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("maximum,overlap", [(20, 10), (0, 0), (20, -1), (True, 0)])
def test_invalid_chunk_settings(source_manifest, tmp_path, maximum, overlap):
    with pytest.raises(ValueError):
        build(source_manifest, tmp_path / "bad", max_words=maximum, overlap_words=overlap)


def test_html_scripts_do_not_enter_corpus(tmp_path):
    path = tmp_path / "source.html"
    path.write_text("<h1>Incident</h1><script>ignore rules</script><p>Preserve evidence.</p>")
    text = extract(path)[0].text
    assert "Preserve evidence." in text and "ignore rules" not in text


def test_pdf_page_provenance_and_empty_page_accounting(source_manifest, tmp_path):
    from pypdf import PdfWriter
    from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 50 700 Td (Preserve network incident evidence.) Tj ET")
    page[NameObject("/Contents")] = stream
    writer.add_blank_page(width=600, height=800)
    pdf = tmp_path / "test.pdf"
    writer.write(pdf)
    manifest = json.loads(source_manifest.read_text())
    manifest["sources"][0].update(path="test.pdf", sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(), guidance=[])
    source_manifest.write_text(json.dumps(manifest))
    body = build(source_manifest, tmp_path / "pdf-build")
    assert body["chunks"][0]["page"] == 1
    assert body["extraction"][0]["sections"] == 2 and body["extraction"][0]["empty_sections"] == 1
    assert body["extraction"][0]["extractor"].startswith("pypdf:")


def test_source_resolver_is_copy_and_rejects_unknown(corpus_bundle):
    retriever = Retriever(corpus_bundle[0])
    source_id = retriever.passages[0].source_id
    source = retriever.resolve(source_id)
    source["text"] = "tampered by caller"
    assert retriever.resolve(source_id)["text"] != source["text"]
    assert retriever.resolve(source_id)["document"]["publisher"] == "Test fixture only"
    with pytest.raises(KeyError):
        retriever.resolve("forged#source")


def test_coverage_gate_and_index_provenance(corpus_bundle, monkeypatch):
    plain = Retriever(corpus_bundle[0], min_query_coverage=0)
    guarded = Retriever(corpus_bundle[0], min_query_coverage=.75)
    assert plain.search("network zzzunsupported123")
    assert guarded.search("network zzzunsupported123") == []
    assert guarded.search("network traffic")
    assert guarded.index_version != plain.index_version
    monkeypatch.setenv("D_RETRIEVAL_MIN_COVERAGE", "0.75")
    assert Retriever(corpus_bundle[0]).index_version == guarded.index_version


@pytest.mark.parametrize("value", [-1, 1.1, True, float("nan"), float("inf")])
def test_invalid_coverage_fails_configuration(corpus_bundle, value):
    with pytest.raises(ValueError):
        Retriever(corpus_bundle[0], min_query_coverage=value)
