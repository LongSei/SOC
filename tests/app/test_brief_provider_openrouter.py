"""BriefRunner của C với LLM_PROVIDER (gemini mặc định, openrouter, gemini_then_openrouter).

HTTP giả hoàn toàn (không mạng, không key thật). Bất biến: alert giữ nguyên khi LLM lỗi,
thiếu key -> ERR_LLM_CONFIG và /ready 503, BriefResult.model_version là model thực tế.
"""
import io
import json
from urllib import error

import pytest
from fastapi.testclient import TestClient

from app.backend.application import create_app
from app.backend.core.database import init_db
from app.backend.services import brief_worker
from app.backend.services.brief_worker import DeterministicStubGenerator, get_brief_runner, reset_brief_runner

ENV_NAMES = ("GEMINI_API_KEY", "GEMINI_KEY", "GEMINI_MODEL", "OPENROUTER_API_KEY", "OPENROUTER_MODEL",
             "OPENROUTER_TIMEOUT_SECONDS", "LLM_PROVIDER")
OR_MODEL = "openrouter:google/gemini-3.1-flash-lite"


def _brief_text(payload):
    # Nội dung hợp lệ theo guard: chọn nguyên văn bước đã retrieve (như stub xác định của C).
    return DeterministicStubGenerator().generate(payload)


class RoutingOpener:
    def __init__(self, gemini=(), openrouter=()):
        self.outcomes = {"generativelanguage.googleapis.com": list(gemini), "openrouter.ai": list(openrouter)}
        self.calls = []

    def open(self, req, timeout):
        self.calls.append(req.host)
        outcome = self.outcomes[req.host].pop(0)
        if isinstance(outcome, int):
            raise error.HTTPError("https://example.test", outcome, "x", {}, io.BytesIO(b""))
        body = json.loads(req.data)
        if req.host == "openrouter.ai":
            text = _brief_text(body["messages"][1]["content"])
            data = {"model": "google/gemini-3.1-flash-lite",
                    "choices": [{"finish_reason": "stop", "message": {"content": text}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
        else:
            text = _brief_text(body["contents"][0]["parts"][0]["text"])
            data = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]}
        return io.BytesIO(json.dumps(data).encode())


@pytest.fixture
def llm_env(monkeypatch, tmp_path, override_settings):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(brief_worker, "ROOT", tmp_path)  # .env mặc định -> file tạm

    def apply(env_text="", **outcomes):
        (tmp_path / ".env").write_text(env_text, encoding="utf-8")
        opener = RoutingOpener(**outcomes)
        monkeypatch.setattr("urllib.request.build_opener", lambda *args: opener)
        override_settings(brief_worker="gemini", brief_async=False)
        reset_brief_runner()
        generator = get_brief_runner().generator
        if hasattr(generator, "_sleep"):
            generator._sleep = lambda seconds: None
        return opener

    yield apply
    from app.backend.services.brief_queue import reset_brief_queue

    reset_brief_queue()
    reset_brief_runner()


def _post(client, sample_event):
    alert = client.post("/api/v1/events", json=sample_event).json()
    stored = client.get(f"/api/v1/alerts/{alert['alert_id']}").json()
    brief = client.get(f"/api/v1/alerts/{alert['alert_id']}/brief").json()
    assert stored["priority"] == alert["priority"] and stored["score"] == alert["score"]
    return stored, brief


def test_default_provider_is_gemini_unchanged(client, sample_event, llm_env):
    opener = llm_env("GEMINI_API_KEY=g-fake\n", gemini=["ok"])
    runner = get_brief_runner()
    assert runner.describe()["provider"] == "gemini" and runner.describe()["llm_real"] is True
    assert type(runner.generator).__name__ == "GeminiGenerator"
    stored, brief = _post(client, sample_event)
    assert brief["status"] == "success" and brief["model_version"] == "gemini-3.1-flash-lite"
    assert opener.calls == ["generativelanguage.googleapis.com"]


def test_openrouter_only_records_openrouter_model(client, sample_event, llm_env):
    opener = llm_env("LLM_PROVIDER=openrouter\nOPENROUTER_API_KEY=o-fake\n", openrouter=["ok"])
    stored, brief = _post(client, sample_event)
    assert brief["status"] == "success" and brief["model_version"] == OR_MODEL
    assert stored["brief_status"] == "ready" and opener.calls == ["openrouter.ai"]


def test_fallback_success_records_openrouter_model(client, sample_event, llm_env):
    opener = llm_env("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\nOPENROUTER_API_KEY=o\n",
                     gemini=[503], openrouter=["ok"])
    assert get_brief_runner().describe()["provider_chain"] == ["gemini-3.1-flash-lite", OR_MODEL]
    stored, brief = _post(client, sample_event)
    assert brief["status"] == "success" and brief["model_version"] == OR_MODEL
    assert opener.calls == ["generativelanguage.googleapis.com", "openrouter.ai"]


def test_fallback_then_gemini_success_on_same_thread_records_gemini(client, sample_event, llm_env):
    llm_env("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\nOPENROUTER_API_KEY=o\n",
            gemini=[429, "ok"], openrouter=["ok"])
    _, first = _post(client, sample_event)
    _, second = _post(client, {**sample_event, "event_id": "evt-002"})
    assert first["model_version"] == OR_MODEL
    assert second["model_version"] == "gemini-3.1-flash-lite"


def test_fallback_failure_keeps_alert(client, sample_event, llm_env):
    llm_env("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\nOPENROUTER_API_KEY=o\n",
            gemini=[503], openrouter=[503])
    stored, brief = _post(client, sample_event)
    assert stored["brief_status"] == "failed"
    assert brief["status"] == "failure" and brief["error_code"] == "ERR_LLM_HTTP_503"
    assert brief["model_version"] == OR_MODEL  # provider cuối cùng đã thử


@pytest.mark.parametrize("env_text,provider", [
    ("LLM_PROVIDER=openrouter\nGEMINI_API_KEY=g\n", "openrouter"),
    ("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\n", "gemini_then_openrouter"),
    ("LLM_PROVIDER=nonsense\nGEMINI_API_KEY=g\n", "invalid"),
])
def test_missing_openrouter_key_or_bad_provider_is_config_error(client, sample_event, llm_env, env_text, provider):
    opener = llm_env(env_text)
    status = get_brief_runner().describe()
    assert status["config_error"] == "ERR_LLM_CONFIG" and status["llm_real"] is False
    assert status["provider"] == provider
    stored, brief = _post(client, sample_event)
    assert brief["status"] == "failure" and brief["error_code"] == "ERR_LLM_CONFIG"
    assert stored["brief_status"] == "failed" and opener.calls == []


# ------------------------------------------------------------------ /ready
TOKENS = {"reader": "reader-token-0123456789", "ingest": "ingest-token-0123456789"}


@pytest.fixture
def ready_app(tmp_path, override_settings):
    db = tmp_path / "ready.sqlite"
    override_settings(database_url=f"sqlite:///{db}", auth_mode="keys", api_key="", ingest_api_key="",
                      worker_api_key="", auth_tokens=",".join(f"{r}:{r}-user:{t}" for r, t in TOKENS.items()))
    init_db(str(db))
    return db


def _ready():
    with TestClient(create_app()) as c:
        return c.get("/ready")


def test_ready_503_when_openrouter_key_missing(ready_app, llm_env):
    llm_env("LLM_PROVIDER=openrouter\n")
    r = _ready()
    assert r.status_code == 503 and r.json()["checks"]["brief_llm_configured"] is False
    assert "openrouter" not in r.text.lower()  # chỉ boolean, không lộ cấu hình


def test_ready_200_when_provider_configured(ready_app, llm_env):
    llm_env("LLM_PROVIDER=gemini_then_openrouter\nGEMINI_API_KEY=g\nOPENROUTER_API_KEY=o\n")
    r = _ready()
    assert r.status_code == 200 and r.json()["checks"]["brief_llm_configured"] is True


def test_ready_ignores_llm_check_for_stub_mode(ready_app, override_settings):
    override_settings(brief_worker="stub", brief_async=False)
    reset_brief_runner()
    try:
        r = _ready()
    finally:
        reset_brief_runner()
    assert r.status_code == 200 and r.json()["checks"]["brief_llm_configured"] is True
