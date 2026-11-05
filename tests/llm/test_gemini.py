import io
import json
from urllib import error

import pytest

from llm.config import Settings
from llm.gemini import GenerationError, GeminiGenerator


def test_config_local_file_env_precedence_and_secret_repr(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text("GEMINI_API_KEY=local-secret\nGEMINI_MODEL=gemini-3.1-flash-lite", encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", "env-secret")
    settings = Settings.load(path)
    assert settings.api_key == "env-secret"
    assert "env-secret" not in repr(settings)


def test_empty_environment_key_does_not_hide_selected_local_file(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_KEY", raising=False)
    path = tmp_path / ".env"
    path.write_text("GEMINI_API_KEY=file-secret", encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    assert Settings.load(path).api_key == "file-secret"


@pytest.mark.parametrize("kwargs", [
    {"api_key": ""}, {"api_key": "fake", "timeout_seconds": 0},
    {"api_key": "fake", "max_retries": 3},
    {"api_key": "fake", "model": "../other-host"},
])
def test_config_bounds(kwargs):
    with pytest.raises(ValueError):
        Settings(**kwargs)


class FakeOpener:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = []

    def open(self, req, timeout):
        self.calls.append((req, timeout))
        value = next(self.outcomes)
        if isinstance(value, Exception):
            raise value
        return io.BytesIO(json.dumps(value).encode())


def response(finish="STOP"):
    return {"candidates": [{"finishReason": finish, "content": {"parts": [{"text": "{}"}]}}]}


def test_request_schema_and_header_key_not_url(monkeypatch):
    opener = FakeOpener([response()])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    assert GeminiGenerator(Settings("fake-secret")).generate("{}") == "{}"
    req, timeout = opener.calls[0]
    assert "fake-secret" not in req.full_url
    assert req.get_header("X-goog-api-key") == "fake-secret"
    body = json.loads(req.data)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "systemInstruction" in body
    assert timeout == 30


@pytest.mark.parametrize("outcome,code", [
    (TimeoutError("secret"), "ERR_LLM_TIMEOUT"),
    (error.URLError("secret"), "ERR_LLM_NETWORK"),
    (response("MAX_TOKENS"), "ERR_LLM_INCOMPLETE"),
    ({"candidates": []}, "ERR_LLM_RESPONSE"),
])
def test_transport_errors_sanitized(monkeypatch, outcome, code):
    opener = FakeOpener([outcome])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    with pytest.raises(GenerationError) as exc:
        GeminiGenerator(Settings("fake-secret")).generate("{}")
    assert str(exc.value) == code
    assert len(opener.calls) == 1


def test_transient_http_retry_is_bounded(monkeypatch):
    def http_failure():
        return error.HTTPError("https://example.test", 429, "secret", {}, None)
    opener = FakeOpener([http_failure(), http_failure()])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    monkeypatch.setattr("llm.gemini.time.sleep", lambda seconds: None)
    with pytest.raises(GenerationError, match="ERR_LLM_HTTP_429"):
        GeminiGenerator(Settings("fake", max_retries=1)).generate("{}")
    assert len(opener.calls) == 2


def test_brief_schema_is_constrained_per_request_without_leaking_between_jobs(monkeypatch):
    opener = FakeOpener([response(), response()])
    monkeypatch.setattr("llm.gemini.request.build_opener", lambda *args: opener)
    generator = GeminiGenerator(Settings("fake"))
    for source in ["source-one", "source-two"]:
        generator.generate(json.dumps(dict(allowed_checklist_items=[f"Keep evidence [{source}]"],passages=[dict(source_id=source)])))
    for (req,_),source in zip(opener.calls,["source-one","source-two"]):
        props=json.loads(req.data)["generationConfig"]["responseJsonSchema"]["properties"]
        assert props["source_references"]["items"]["enum"] == [source]
        assert props["checklist"]["items"]["enum"] == [f"Keep evidence [{source}]"]
    assert "enum" not in generator.output_schema["properties"]["checklist"]["items"]
