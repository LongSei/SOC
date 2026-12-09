"""Fixture chung cho tests RAG lab: KB tổng hợp nhỏ, embedder/reranker giả tất định (không fastembed, không mạng)."""
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pytest

KB_MINI = Path(__file__).parent / "fixtures" / "kb-mini.json"


def _tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


class FakeEmbedder:
    """Bag-of-words băm vào 64 chiều; tất định giữa các lần chạy."""
    model_name = "fake-hash-embedder"

    def __init__(self):
        self.calls = 0

    def _embed(self, texts):
        self.calls += 1
        out = np.zeros((len(texts), 64), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in _tokens(text):
                out[row, int(hashlib.md5(token.encode()).hexdigest(), 16) % 64] += 1.0
        return out

    def embed_queries(self, texts):
        return self._embed(list(texts))

    def embed_passages(self, texts):
        return self._embed(list(texts))


class FakeReranker:
    """Điểm = số token chung giữa query và card."""
    model_name = "fake-overlap-reranker"

    def score(self, query, documents):
        q = set(_tokens(query))
        return [float(len(q & set(_tokens(d)))) for d in documents]


@pytest.fixture
def kb():
    return json.loads(KB_MINI.read_text(encoding="utf-8"))


@pytest.fixture
def fake_embedder():
    return FakeEmbedder()


@pytest.fixture
def fake_reranker():
    return FakeReranker()
