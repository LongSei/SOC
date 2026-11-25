"""Corpus nhỏ tổng hợp chỉ cho tests; không phải playbook hoặc benchmark thật."""
import hashlib
import json

import pytest

from llm.corpus_build import build


@pytest.fixture
def source_manifest(tmp_path):
    text = ("# Network incident analysis\n\n"
            "Review network traffic evidence and compare service logs before drawing conclusions. "
            "Preserve observations and record missing context for the incident analyst.\n\n"
            "## Email investigation\n\n"
            "Inspect email headers and sender authentication records. "
            "Email message attachments need separate investigation and evidence preservation.")
    source = tmp_path / "source.md"
    source.write_text(text, encoding="utf-8")
    metadata = dict(document_id="test-source", title="Synthetic test source", publisher="Test fixture only",
                    url="https://example.org/test-playbook", revision="test-v1", retrieved_at="2026-11-05",
                    path="source.md", sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                    document_role="test-reference", usage_limits="Synthetic examples are never Event evidence.",
                    guidance=[dict(step_id="verify-logs", instruction="Đối chiếu nhật ký và bằng chứng mạng.",
                                   conditions="Nếu có quyền và nhật ký phù hợp,", source_quote="Review network traffic evidence and compare service logs before drawing conclusions.",
                                   reviewed=True, reviewed_by="synthetic-test-reviewer-not-human-approval")])
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(dict(sources=[metadata])), encoding="utf-8")
    return path


@pytest.fixture
def corpus_bundle(source_manifest, tmp_path):
    output = tmp_path / "build"
    body = build(source_manifest, output, max_words=30, overlap_words=5)
    return output / "corpus.json", body
