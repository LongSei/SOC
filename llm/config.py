"""Cấu hình D; không log secret, không thay môi trường toàn tiến trình."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    model: str = "gemini-3.1-flash-lite"
    timeout_seconds: float = 30
    max_retries: int = 0
    max_output_tokens: int = 2048
    total_deadline_seconds: float = 60.0

    def __post_init__(self):
        if not self.api_key.strip():
            raise ValueError("Thiếu GEMINI_API_KEY hoặc GEMINI_KEY trong môi trường hoặc .env local.")
        if not re.fullmatch(r"[a-zA-Z0-9.-]+", self.model):
            raise ValueError("GEMINI_MODEL không hợp lệ.")
        if not 1 <= self.timeout_seconds <= 60:
            raise ValueError("Timeout phải từ 1 đến 60 giây.")
        if not 0 <= self.max_retries <= 2:
            raise ValueError("Retries phải từ 0 đến 2.")
        if not 128 <= self.max_output_tokens <= 4096:
            raise ValueError("Output token budget phải từ 128 đến 4096.")
        if not 1 <= self.total_deadline_seconds <= 120:
            raise ValueError("Total deadline phải từ 1 đến 120 giây.")

    @classmethod
    def load(cls, env_path: Path = ROOT / ".env"):
        file_values = dotenv_values(env_path, interpolate=False)
        values = {**file_values, **os.environ}
        api_key = next((value.strip() for value in (
            os.environ.get("GEMINI_API_KEY"), os.environ.get("GEMINI_KEY"),
            file_values.get("GEMINI_API_KEY"), file_values.get("GEMINI_KEY"),
        ) if value and value.strip()), "")
        return cls(
            # C có thể load root .env với key rỗng vào os.environ.
            # Key môi trường rỗng không che key trong file D được chọn rõ ràng.
            api_key=api_key,
            model=values.get("GEMINI_MODEL") or "gemini-3.1-flash-lite",
            timeout_seconds=float(values.get("D_LLM_TIMEOUT_SECONDS", "30")),
            max_retries=int(values.get("D_LLM_MAX_RETRIES", "0")),
            max_output_tokens=int(values.get("D_LLM_MAX_OUTPUT_TOKENS", "2048")),
            total_deadline_seconds=float(values.get("D_LLM_TOTAL_DEADLINE_SECONDS", "60")),
        )
