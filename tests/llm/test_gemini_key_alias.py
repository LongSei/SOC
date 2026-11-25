"""Tên biến key và độ ưu tiên; chỉ dùng secret giả, không gọi API."""
import pytest

from llm.config import Settings


@pytest.mark.parametrize("environment,file_text,expected", [
    ({"GEMINI_KEY": "alias-test-secret"}, "", "alias-test-secret"),
    ({"GEMINI_API_KEY": "canonical-test-secret", "GEMINI_KEY": "alias-test-secret"},
     "", "canonical-test-secret"),
    ({"GEMINI_API_KEY": "", "GEMINI_KEY": "alias-test-secret"},
     "GEMINI_API_KEY=file-test-secret", "alias-test-secret"),
    ({"GEMINI_API_KEY": "", "GEMINI_KEY": ""},
     "GEMINI_KEY=file-alias-test-secret", "file-alias-test-secret"),
])
def test_gemini_key_alias_precedence(tmp_path, monkeypatch, environment, file_text, expected):
    for name in ("GEMINI_API_KEY", "GEMINI_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    path = tmp_path / ".env"
    path.write_text(file_text)
    settings = Settings.load(path)
    assert settings.api_key == expected
    assert expected not in repr(settings)
