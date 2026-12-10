"""OpenRouter adapter (OpenAI-compatible chat completions) cho giai đoạn Gemini 429/503.

Thay đổi vận hành, không phải cấu hình RAG đã đánh giá: prompt, payload, schema output và
guard/validation của worker giữ nguyên; chỉ đường gọi provider khác. Lỗi chỉ mang error code
(họ ERR_LLM_*), không chứa body hoặc API key. Header không chứa tên người, email, URL repo
hay thông tin máy.
"""
import copy
import json
import os
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from http.client import HTTPException, RemoteDisconnected
from pathlib import Path
from urllib import error, request

from dotenv import dotenv_values

from llm.config import ROOT
from llm.gemini import GenerationError
from llm.prompt import GeneratedBrief, SYSTEM_INSTRUCTION
from llm.telemetry import estimate_cost_usd

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# Tên ứng dụng chung chung theo tài liệu OpenRouter (X-Title, tùy chọn). Không gửi HTTP-Referer.
APP_TITLE = "SOC Copilot demo"
DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
MODEL_VERSION_PREFIX = "openrouter:"
_MODEL_RE = re.compile(r"[a-z0-9][a-z0-9._-]*/[a-zA-Z0-9][a-zA-Z0-9._-]*(:[a-z0-9-]+)?")
_FINISH = {"length": "FINISH_MAX_TOKENS", "content_filter": "FINISH_SAFETY",
           "tool_calls": "FINISH_OTHER", "error": "FINISH_OTHER"}


def default_model(gemini_model: str | None) -> str:
    """Mặc định cùng họ với model Gemini đang cấu hình: google/<GEMINI_MODEL>.

    ID trên OpenRouter có thể khác (hậu tố preview/ngày); phải đối chiếu danh sách model của
    OpenRouter trước smoke test và đặt OPENROUTER_MODEL nếu khác.
    """
    return "google/" + (gemini_model or DEFAULT_GEMINI_MODEL)


@dataclass(frozen=True)
class OpenRouterSettings:
    api_key: str = field(repr=False)
    model: str = default_model(None)
    timeout_seconds: float = 30
    max_output_tokens: int = 2048
    # Đúng một lần gọi (không retry trong provider dự phòng); deadline = timeout của lần đó.

    def __post_init__(self):
        if not self.api_key.strip():
            raise ValueError("Thiếu OPENROUTER_API_KEY trong môi trường hoặc .env local.")
        if not _MODEL_RE.fullmatch(self.model) or len(self.model) > 120:
            raise ValueError("OPENROUTER_MODEL không hợp lệ (dạng vendor/model).")
        if not 1 <= self.timeout_seconds <= 60:
            raise ValueError("Timeout phải từ 1 đến 60 giây.")
        if not 128 <= self.max_output_tokens <= 4096:
            raise ValueError("Output token budget phải từ 128 đến 4096.")

    @classmethod
    def load(cls, env_path: Path = ROOT / ".env"):
        file_values = dotenv_values(env_path, interpolate=False)
        values = {**file_values, **os.environ}
        # Như llm.config: key môi trường rỗng không che key trong file được chọn rõ ràng.
        api_key = next((value.strip() for value in (
            os.environ.get("OPENROUTER_API_KEY"), file_values.get("OPENROUTER_API_KEY"),
        ) if value and value.strip()), "")
        return cls(
            api_key=api_key,
            model=(values.get("OPENROUTER_MODEL") or "").strip() or default_model(values.get("GEMINI_MODEL")),
            timeout_seconds=float(values.get("OPENROUTER_TIMEOUT_SECONDS")
                                  or values.get("D_LLM_TIMEOUT_SECONDS") or "30"),
            max_output_tokens=int(values.get("D_LLM_MAX_OUTPUT_TOKENS", "2048")),
        )


def _usage(data):
    usage = data.get("usage")
    keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    if not isinstance(usage, dict) or any(type(usage.get(k)) is not int or usage[k] < 0 for k in keys):
        return 0, 0, 0, False
    p, c, total = (usage[k] for k in keys)
    if total < p + c:
        return 0, 0, 0, False
    return p, c, total, True


class OpenRouterGenerator:
    """Cùng giao diện với GeminiGenerator (generate_with_context, metrics, budget)."""

    manages_call_budget = True
    max_retries = 0
    provider = "openrouter"

    def __init__(self, settings: OpenRouterSettings, *, instruction=SYSTEM_INSTRUCTION, output_schema=None):
        self.settings = settings
        # BriefResult.model_version ghi đúng provider + model thực tế (contract không có trường provider).
        self.model_version = MODEL_VERSION_PREFIX + settings.model
        self.instruction = instruction
        self.output_schema = output_schema or GeneratedBrief.model_json_schema()
        self.brief_schema = output_schema is None
        self._local = threading.local()

    @property
    def total_deadline_seconds(self):
        return float(self.settings.timeout_seconds)

    def get_last_call_metrics(self) -> dict | None:
        return getattr(self._local, "metrics", None)

    def _schema(self, payload):
        schema = copy.deepcopy(self.output_schema)
        if self.brief_schema:
            try:
                data = json.loads(payload)
            except ValueError:
                raise GenerationError("ERR_LLM_INPUT_SCHEMA") from None
            if not isinstance(data, dict):
                raise GenerationError("ERR_LLM_INPUT_SCHEMA")
            items = data.get("allowed_checklist_items")
            if isinstance(items, list) and items and all(isinstance(x, str) for x in items):
                sources = [p["source_id"] for p in data.get("passages", [])
                           if isinstance(p, dict) and isinstance(p.get("source_id"), str)]
                if sources:
                    schema["properties"]["source_references"]["items"]["enum"] = list(dict.fromkeys(sources))
        return schema

    def build_request(self, payload: str) -> request.Request:
        body = {
            "model": self.settings.model,
            "messages": [{"role": "system", "content": self.instruction},
                         {"role": "user", "content": payload}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "incident_brief", "strict": True,
                                                "schema": self._schema(payload)}},
            "max_tokens": self.settings.max_output_tokens,
            # Chỉ provider hỗ trợ đủ tham số (structured output) và không thu thập dữ liệu prompt.
            "provider": {"require_parameters": True, "data_collection": "deny"},
        }
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + self.settings.api_key,
                   "X-Title": APP_TITLE}
        return request.Request(OPENROUTER_URL, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")

    def generate_with_context(self, payload, *, budget_tracker=None, remaining_seconds=None):
        return self.generate(payload, budget_tracker=budget_tracker, remaining_seconds=remaining_seconds)

    def generate(self, payload: str, *, budget_tracker=None, remaining_seconds=None) -> str:
        attempts, status = 0, "NOT_CALLED"
        p_tok = c_tok = t_tok = 0
        usage_available = False
        provider_model = None
        start = time.monotonic()
        try:
            req = self.build_request(payload)
            limit = self.total_deadline_seconds if remaining_seconds is None else min(self.total_deadline_seconds, remaining_seconds)
            deadline = start + limit
            if deadline - time.monotonic() <= 0:
                raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED")
            if budget_tracker is not None and not budget_tracker.reserve_call(
                cost_rate_available=estimate_cost_usd(self.model_version, 0, 0) is not None
            ):
                status = "SKIPPED_BUDGET_EXCEEDED"
                raise GenerationError("ERR_LLM_BUDGET_EXCEEDED")
            attempts, status = 1, "REQUEST_STARTED"
            try:
                opener = request.build_opener(_NoRedirect())
                with opener.open(req, timeout=max(0.001, min(self.settings.timeout_seconds, deadline - time.monotonic()))) as response:
                    raw = response.read(1_000_001)
            except error.HTTPError as exc:
                code = exc.code
                exc.close()
                status = f"HTTP_{code}"
                raise GenerationError(f"ERR_LLM_HTTP_{code}") from None
            except (TimeoutError, socket.timeout):
                status = "TIMEOUT"
                raise GenerationError("ERR_LLM_TIMEOUT") from None
            except error.URLError as exc:
                code = "ERR_LLM_TIMEOUT" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "ERR_LLM_NETWORK"
                status = code
                raise GenerationError(code) from None
            except RemoteDisconnected:
                status = "ERR_LLM_NETWORK"
                raise GenerationError("ERR_LLM_NETWORK") from None
            except HTTPException:
                raise GenerationError("ERR_LLM_RESPONSE") from None
            except OSError:
                status = "ERR_LLM_NETWORK"
                raise GenerationError("ERR_LLM_NETWORK") from None
            if len(raw) > 1_000_000:
                raise GenerationError("ERR_LLM_RESPONSE_SIZE")
            if time.monotonic() >= deadline:
                raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED")
            try:
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError("envelope")
                # OpenRouter có thể trả 200 kèm object error (vd provider upstream lỗi giữa chừng).
                err = data.get("error")
                if isinstance(err, dict):
                    code = err.get("code")
                    if type(code) is int and 400 <= code <= 599:
                        status = f"HTTP_{code}"
                        raise GenerationError(f"ERR_LLM_HTTP_{code}")
                    raise ValueError("error")
                p_tok, c_tok, t_tok, usage_available = _usage(data)
                provider_model = data.get("model") if isinstance(data.get("model"), str) else None
                choices = data.get("choices")
                if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                    raise ValueError("choices")
                choice = choices[0]
                finish = choice.get("finish_reason")
                if not isinstance(finish, str):
                    raise ValueError("finish")
                if finish != "stop":
                    status = _FINISH.get(finish, "FINISH_UNKNOWN")
                    raise GenerationError("ERR_LLM_INCOMPLETE")
                message = choice.get("message")
                if not isinstance(message, dict):
                    raise ValueError("message")
                text = message.get("content")
                if text is None or text == "":
                    raise GenerationError("ERR_LLM_EMPTY")
                if not isinstance(text, str):
                    raise ValueError("content")
                status = "200_STOP"
                return text
            except (ValueError, KeyError, IndexError, TypeError):
                raise GenerationError("ERR_LLM_RESPONSE") from None
        except GenerationError as exc:
            if status in {"NOT_CALLED", "REQUEST_STARTED"} or exc.code == "ERR_LLM_DEADLINE_EXCEEDED":
                status = exc.code
            raise
        finally:
            self._local.metrics = dict(
                attempts=attempts, provider_status=status, prompt_tokens=p_tok, completion_tokens=c_tok,
                total_tokens=t_tok, api_ms=round((time.monotonic() - start) * 1000.0, 3),
                usage_available=usage_available, provider_model_version=provider_model, provider=self.provider)


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
