"""Pytest configuration and fixtures for SOC Copilot Application (tests/app)."""
import os
import pytest
from fastapi.testclient import TestClient

# Force in-memory database for tests
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
# Event mock của tests/app chỉ có vài feature: chỉ kiểm cấu trúc (luôn bật). Test cần profile
# JSON Schema của A tự bật qua override_settings(event_schema_path=...).
os.environ["SOC_EVENT_SCHEMA_PATH"] = ""

from app.backend.application import create_app
from app.backend.core.database import init_db, reset_memory_db


@pytest.fixture(scope="function")
def client():
    """Create a clean TestClient with fresh in-memory SQLite schema."""
    reset_memory_db()
    init_db(":memory:")
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    reset_memory_db()


@pytest.fixture
def sample_event():
    return {
        "run_id": "run-test-01",
        "event_id": "evt-001",
        "schema_version": "1.0.0",
        "replay_timestamp": "2026-10-22T01:00:00Z",
        "features": {
            "dur": 0.000011,
            "proto": "udp",
            "service": "-",
            "state": "INT",
            "spkts": 2,
            "dpkts": 0,
            "sbytes": 496,
            "dbytes": 0,
            "sttl": 254,
            "ct_dst_src_ltm": 35,
        },
    }


@pytest.fixture
def override_settings():
    """Ghi đè tạm thời `settings` (frozen dataclass đọc lúc import) và khôi phục sau test."""
    from app.backend.core.config import settings

    saved = {}

    def apply(**values):
        for name, value in values.items():
            saved.setdefault(name, getattr(settings, name))
            object.__setattr__(settings, name, value)

    yield apply
    for name, value in saved.items():
        object.__setattr__(settings, name, value)


@pytest.fixture(autouse=True)
def explicit_development_retrieval(monkeypatch):
    """App integration tests use an explicit, versioned offline corpus, never fallback."""
    from pathlib import Path
    monkeypatch.setenv("D_RETRIEVAL_CONFIG", str(
        Path(__file__).resolve().parents[2] / "llm/runtime/legacy-development.v1.json"))
