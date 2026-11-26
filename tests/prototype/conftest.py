"""Prototype tests chọn rõ profile legacy; không cần PDF/API key ngoài repo."""
from pathlib import Path
import pytest


@pytest.fixture(autouse=True)
def explicit_test_retrieval(monkeypatch):
    monkeypatch.setenv("D_RETRIEVAL_CONFIG", str(
        Path(__file__).resolve().parents[2] / "llm/runtime/legacy-development.v1.json"))
    for name in ("D_CORPUS_PATH", "D_RETRIEVAL_MIN_COVERAGE"):
        monkeypatch.delenv(name, raising=False)
