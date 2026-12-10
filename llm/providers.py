"""Chọn provider LLM qua LLM_PROVIDER và lớp dự phòng Gemini -> OpenRouter.

- ``gemini`` (mặc định): đúng ``GeminiGenerator(Settings.load(...))`` như trước.
- ``openrouter``: chỉ OpenRouter (``llm.openrouter``).
- ``gemini_then_openrouter``: Gemini trước (retry hiện có của Gemini); nếu lỗi khả dụng
  (429/5xx/timeout/mạng/hết deadline riêng của Gemini) thì chờ backoff có jitter rồi thử
  OpenRouter đúng một lần. Vẫn lỗi -> GenerationError như cũ, worker trả BriefResult failure,
  alert giữ nguyên. Lỗi chất lượng/schema/citation không kích hoạt dự phòng.

Thiếu key của provider cần dùng -> ValueError khi dựng generator; C đổi thành ERR_LLM_CONFIG.
Prompt, payload, schema output và guard của worker không đổi theo provider. Đây là thay đổi
vận hành, không phải bằng chứng chất lượng brief tương đương.
"""
import logging
import os
import random
import threading
import time
from pathlib import Path

from dotenv import dotenv_values

from llm.config import ROOT, Settings
from llm.gemini import GenerationError, GeminiGenerator
from llm.generation import generate_with_context, last_call_metrics
from llm.openrouter import OpenRouterGenerator, OpenRouterSettings

log = logging.getLogger("soc-llm-provider")

PROVIDER_MODES = ("gemini", "openrouter", "gemini_then_openrouter")
DEFAULT_PROVIDER = "gemini"
# Lỗi khả dụng của provider chính; không gồm 400/401/403/404, budget, output hỏng hay schema.
FALLBACK_CODES = frozenset({
    "ERR_LLM_HTTP_429", "ERR_LLM_HTTP_500", "ERR_LLM_HTTP_502", "ERR_LLM_HTTP_503", "ERR_LLM_HTTP_504",
    "ERR_LLM_TIMEOUT", "ERR_LLM_NETWORK", "ERR_LLM_DEADLINE_EXCEEDED",
})


def provider_mode(env_path: Path = ROOT / ".env") -> str:
    values = {**dotenv_values(env_path, interpolate=False), **os.environ}
    mode = (values.get("LLM_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    if mode not in PROVIDER_MODES:
        raise ValueError("LLM_PROVIDER không hợp lệ (gemini|openrouter|gemini_then_openrouter).")
    return mode


def build_generator(env_path: Path = ROOT / ".env", mode: str | None = None):
    mode = mode or provider_mode(env_path)
    if mode == "gemini":
        return GeminiGenerator(Settings.load(env_path))
    if mode == "openrouter":
        return OpenRouterGenerator(OpenRouterSettings.load(env_path))
    if mode == "gemini_then_openrouter":
        return FallbackGenerator(GeminiGenerator(Settings.load(env_path)),
                                 OpenRouterGenerator(OpenRouterSettings.load(env_path)))
    raise ValueError("LLM_PROVIDER không hợp lệ (gemini|openrouter|gemini_then_openrouter).")


class FallbackGenerator:
    """Primary rồi secondary một lần; ``model_version`` là model thực tế đã dùng trên thread này.

    Worker D đọc ``model_version`` trước khi gọi provider, nên C gọi ``begin_job()`` trước và
    đọc lại ``model_version`` sau ``process`` để BriefResult ghi đúng model đã sinh brief.
    """

    manages_call_budget = True

    def __init__(self, primary, secondary, *, backoff_seconds: float = 1.0, sleep=time.sleep, jitter=random.uniform):
        if not 0 <= backoff_seconds <= 5:
            raise ValueError("Backoff dự phòng phải từ 0 đến 5 giây.")
        self.primary = primary
        self.secondary = secondary
        self.backoff_seconds = backoff_seconds
        self._sleep = sleep
        self._jitter = jitter
        self._local = threading.local()
        self.chain = (primary.model_version, secondary.model_version)

    @property
    def model_version(self) -> str:
        return getattr(self._local, "served", self.primary.model_version)

    @property
    def total_deadline_seconds(self):
        # Gemini (gồm retry hiện có) + backoff tối đa + một lần OpenRouter.
        return float(self.primary.total_deadline_seconds) + 1.5 * self.backoff_seconds + float(self.secondary.total_deadline_seconds)

    @property
    def max_retries(self):
        return getattr(self.primary, "max_retries", 0)

    def begin_job(self) -> None:
        self._local.served = self.primary.model_version
        self._local.metrics = None

    def get_last_call_metrics(self) -> dict | None:
        return getattr(self._local, "metrics", None)

    def generate(self, payload: str) -> str:
        return self.generate_with_context(payload)

    def generate_with_context(self, payload, *, budget_tracker=None, remaining_seconds=None):
        start = time.monotonic()
        self._local.served = self.primary.model_version
        primary_limit = self.primary.total_deadline_seconds
        if remaining_seconds is not None:
            primary_limit = min(primary_limit, remaining_seconds)
        try:
            text = generate_with_context(self.primary, payload, budget_tracker=budget_tracker,
                                         remaining_seconds=primary_limit)
            self._local.metrics = {**(last_call_metrics(self.primary) or {}), "provider": "gemini"}
            return text
        except GenerationError as exc:
            first = dict(last_call_metrics(self.primary) or {})
            first_code = exc.code
            if first_code not in FALLBACK_CODES:
                self._local.metrics = {**first, "provider": "gemini"}
                raise
        first_status = str(first.get("provider_status", first_code))
        delay = self.backoff_seconds * self._jitter(0.5, 1.5)
        left = None if remaining_seconds is None else remaining_seconds - (time.monotonic() - start)
        if left is not None and left - delay < 1.0:
            self._local.metrics = {**first, "provider": "gemini",
                                   "provider_status": first_status + ">openrouter:SKIPPED_DEADLINE"}
            log.warning("Gemini lỗi %s; không đủ thời gian cho OpenRouter", first_code)
            raise GenerationError(first_code)
        log.warning("Gemini lỗi %s; thử OpenRouter một lần sau backoff", first_code)
        self._sleep(delay)
        self._local.served = self.secondary.model_version
        try:
            text = generate_with_context(self.secondary, payload, budget_tracker=budget_tracker,
                                         remaining_seconds=None if left is None else left - delay)
            log.info("OpenRouter dự phòng thành công sau Gemini %s", first_code)
            return text
        except GenerationError as exc:
            log.warning("OpenRouter dự phòng cũng lỗi %s; brief failure, alert giữ nguyên", exc.code)
            raise
        finally:
            second = dict(last_call_metrics(self.secondary) or {})
            self._local.metrics = dict(
                attempts=int(first.get("attempts", 0)) + int(second.get("attempts", 0)),
                provider_status=first_status + ">openrouter:" + str(second.get("provider_status", "NOT_CALLED")),
                prompt_tokens=int(second.get("prompt_tokens", 0)),
                completion_tokens=int(second.get("completion_tokens", 0)),
                total_tokens=int(second.get("total_tokens", 0)),
                usage_available=bool(second.get("usage_available", False)),
                provider_model_version=second.get("provider_model_version"),
                api_ms=round((time.monotonic() - start) * 1000.0, 3),
                provider="openrouter", fallback_from=first_code,
            )
