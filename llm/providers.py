"""Chọn provider LLM qua LLM_PROVIDER và lớp dự phòng Gemini -> OpenRouter.

- ``gemini`` (mặc định): đúng ``GeminiGenerator(Settings.load(...))`` như trước.
- ``openrouter``: chỉ OpenRouter (``llm.openrouter``).
- ``gemini_then_openrouter``: Gemini trước (retry hiện có của Gemini); nếu lỗi khả dụng
  (429/5xx/timeout/mạng/hết deadline riêng của Gemini) thì chờ backoff có jitter rồi thử
  OpenRouter đúng một lần, trong cùng deadline tuyệt đối (tính lại sau backoff; hết hạn thì không
  gọi OpenRouter và trả ERR_LLM_DEADLINE_EXCEEDED). Vẫn lỗi -> GenerationError như cũ, worker trả
  BriefResult failure, alert giữ nguyên. Lỗi chất lượng/schema/citation không kích hoạt dự phòng.
  ``model_version``: provider HTTP cuối có attempt thật (xem ``FallbackGenerator``).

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
    """Primary rồi secondary một lần, trong cùng một deadline tuyệt đối (``time.monotonic``).

    Deadline: ``remaining_seconds`` đổi thành mốc tuyệt đối khi bắt đầu. Trước backoff, nếu phần
    còn lại trừ backoff dự kiến dưới ``MIN_SECONDARY_SECONDS`` thì không chờ và trả lỗi của
    primary (``openrouter:SKIPPED_DEADLINE``). Sau backoff, thời gian còn lại được TÍNH LẠI theo
    đồng hồ thật (sleep có thể dài hơn dự kiến); nếu dưới ``MIN_SECONDARY_SECONDS`` thì không phát
    HTTP tới secondary, trả ``ERR_LLM_DEADLINE_EXCEEDED`` và telemetry ghi
    ``openrouter:SKIPPED_DEADLINE_AFTER_BACKOFF``. Timeout của secondary =
    min(timeout cấu hình, thời gian còn lại thật).

    ``model_version`` (định nghĩa, cần D+C chốt): model của provider HTTP cuối cùng CÓ attempt
    thật trong job này (attempts > 0). Secondary bị skip trước request (budget, deadline, lỗi dựng
    request) thì giữ model của primary; tên provider bị skip ghi ở ``provider_status`` và
    ``skipped_provider`` của metrics. Nếu không provider nào có attempt, giá trị là model của
    primary (provider được cấu hình đầu chuỗi). Trường này không chứng minh model đó đã sinh brief:
    với failure, nó chỉ cho biết request cuối cùng đã gửi tới đâu.

    Usage khi secondary có attempt: ``prompt/completion/total_tokens`` là tổng phần đã biết của
    primary và secondary; ``usage_available`` là AND trên mọi provider có attempt thật (primary lỗi
    503 chưa có usage thì cả chuỗi vẫn unknown). ``secondary_usage_available`` tách riêng usage
    của secondary cho telemetry. Worker truyền ``usage_available`` của cả chuỗi vào
    ``BudgetTracker.record_usage``, nên token/cost cap của ``BudgetPolicy`` thấy đúng completeness.

    Worker D đọc ``model_version`` trước khi gọi provider, nên C gọi ``begin_job()`` trước và
    đọc lại ``model_version`` sau ``process`` để BriefResult ghi đúng định nghĩa trên.
    """

    manages_call_budget = True
    # Thời gian tối thiểu còn lại để đáng gửi một request tới secondary.
    MIN_SECONDARY_SECONDS = 1.0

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

    def _skip_secondary(self, first: dict, first_status: str, first_code: str, reason: str, code: str):
        # Secondary không có request: model_version giữ primary, metrics là của primary.
        self._local.served = self.primary.model_version
        self._local.metrics = {**first, "provider": "gemini",
                               "provider_status": first_status + ">openrouter:" + reason,
                               "fallback_from": first_code, "skipped_provider": "openrouter"}
        raise GenerationError(code)

    def generate_with_context(self, payload, *, budget_tracker=None, remaining_seconds=None):
        start = time.monotonic()
        deadline = None if remaining_seconds is None else start + remaining_seconds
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
        if deadline is not None and deadline - time.monotonic() - delay < self.MIN_SECONDARY_SECONDS:
            log.warning("Gemini lỗi %s; không đủ thời gian cho OpenRouter", first_code)
            self._skip_secondary(first, first_status, first_code, "SKIPPED_DEADLINE", first_code)
        log.warning("Gemini lỗi %s; thử OpenRouter một lần sau backoff", first_code)
        self._sleep(delay)
        # Tính lại sau sleep theo đồng hồ thật: sleep/pause có thể vượt delay dự kiến.
        left = None if deadline is None else deadline - time.monotonic()
        if left is not None and left < self.MIN_SECONDARY_SECONDS:
            log.warning("Hết deadline trong backoff sau Gemini %s; không gọi OpenRouter", first_code)
            self._skip_secondary(first, first_status, first_code, "SKIPPED_DEADLINE_AFTER_BACKOFF",
                                 "ERR_LLM_DEADLINE_EXCEEDED")
        secondary_limit = self.secondary.total_deadline_seconds
        if left is not None:
            secondary_limit = min(secondary_limit, left)
        try:
            text = generate_with_context(self.secondary, payload, budget_tracker=budget_tracker,
                                         remaining_seconds=secondary_limit)
            log.info("OpenRouter dự phòng thành công sau Gemini %s", first_code)
            return text
        except GenerationError as exc:
            log.warning("OpenRouter dự phòng cũng lỗi %s; brief failure, alert giữ nguyên", exc.code)
            raise
        finally:
            second = dict(last_call_metrics(self.secondary) or {})
            second_status = str(second.get("provider_status", "NOT_CALLED"))
            if int(second.get("attempts", 0)) > 0:
                self._local.served = self.secondary.model_version
                # Usage của cả chuỗi: token cộng phần đã biết của mọi provider, nhưng chỉ "available"
                # khi MỌI provider có attempt thật đều báo usage. Primary lỗi chưa có usage (vd 503)
                # giữ unknown, để BudgetTracker vẫn chặn call kế tiếp khi có max_tokens/max_cost.
                attempted = [m for m in (first, second) if int(m.get("attempts", 0)) > 0]
                self._local.metrics = dict(
                    attempts=int(first.get("attempts", 0)) + int(second.get("attempts", 0)),
                    provider_status=first_status + ">openrouter:" + second_status,
                    prompt_tokens=int(first.get("prompt_tokens", 0)) + int(second.get("prompt_tokens", 0)),
                    completion_tokens=int(first.get("completion_tokens", 0)) + int(second.get("completion_tokens", 0)),
                    total_tokens=int(first.get("total_tokens", 0)) + int(second.get("total_tokens", 0)),
                    usage_available=all(bool(m.get("usage_available", False)) for m in attempted),
                    secondary_usage_available=bool(second.get("usage_available", False)),
                    provider_model_version=second.get("provider_model_version"),
                    api_ms=round((time.monotonic() - start) * 1000.0, 3),
                    provider="openrouter", fallback_from=first_code,
                )
            else:
                # Secondary dừng trước request (budget, deadline riêng, lỗi dựng request).
                self._local.served = self.primary.model_version
                self._local.metrics = {**first, "provider": "gemini",
                                       "provider_status": first_status + ">openrouter:" + second_status,
                                       "fallback_from": first_code, "skipped_provider": "openrouter"}
