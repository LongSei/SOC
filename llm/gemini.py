"""Gemini REST adapter; lỗi chỉ chứa code, không body hoặc API key."""
import json
import copy
import socket
import threading
import time
from llm.telemetry import estimate_cost_usd
from urllib import error, request

from llm.config import Settings
from llm.prompt import GeneratedBrief, SYSTEM_INSTRUCTION


class GenerationError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class GeminiGenerator:
    def __init__(self, settings: Settings, *, instruction=SYSTEM_INSTRUCTION, output_schema=None):
        self.settings = settings
        self.model_version = settings.model
        self.instruction = instruction
        self.output_schema = output_schema or GeneratedBrief.model_json_schema()
        self.brief_schema = output_schema is None
        self._local = threading.local()

    def get_last_call_metrics(self) -> dict | None:
        """Trả về số liệu attempt, provider_status và token của lần gọi gần nhất trên thread hiện tại."""
        return getattr(self._local, "metrics", None)

    def _set_metrics(
        self,
        *,
        attempts: int,
        provider_status: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        api_ms: float = 0.0,
        usage_available: bool = False,
        provider_model_version: str | None = None,
    ) -> None:
        self._local.metrics = {
            "attempts": attempts,
            "provider_status": provider_status,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "api_ms": round(api_ms, 3),
            "usage_available": usage_available,
            "provider_model_version": provider_model_version,
        }

    def generate(self, payload: str, *, budget_tracker=None, remaining_seconds=None) -> str:
        self._set_metrics(attempts=0, provider_status="NOT_CALLED")
        schema = copy.deepcopy(self.output_schema)
        if self.brief_schema:
            data = json.loads(payload)
            items = data.get("allowed_checklist_items")
            if isinstance(items, list) and items and all(isinstance(x, str) for x in items):
                # Long Vietnamese checklist enums caused INVALID_ARGUMENT in live
                # Gemini requests. Exact reviewed-step validation remains in worker.
                sources = [p["source_id"] for p in data.get("passages", []) if isinstance(p, dict) and isinstance(p.get("source_id"), str)]
                if sources:
                    schema["properties"]["source_references"]["items"]["enum"] = list(dict.fromkeys(sources))
        body = {
            "systemInstruction": {"parts": [{"text": self.instruction}]},
            "contents": [{"role": "user", "parts": [{"text": payload}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "maxOutputTokens": self.settings.max_output_tokens,
            },
        }
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               + self.settings.model + ":generateContent")
        req = request.Request(url, data=json.dumps(body).encode("utf-8"), headers={
            "Content-Type": "application/json",
            "x-goog-api-key": self.settings.api_key,
        }, method="POST")

        start = time.monotonic()
        deadline = start + min(self.settings.total_deadline_seconds, remaining_seconds if remaining_seconds is not None else self.settings.total_deadline_seconds)
        attempts = 0
        for attempt in range(self.settings.max_retries + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._set_metrics(
                    attempts=attempts,
                    provider_status="ERR_LLM_DEADLINE_EXCEEDED",
                    api_ms=(time.monotonic() - start) * 1000.0,
                )
                raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED")
            if budget_tracker is not None and not budget_tracker.reserve_call(
                cost_rate_available=estimate_cost_usd(self.model_version, 0, 0) is not None
            ):
                self._set_metrics(attempts=attempts, provider_status="SKIPPED_BUDGET_EXCEEDED")
                raise GenerationError("ERR_LLM_BUDGET_EXCEEDED")
            attempts += 1
            call_timeout = min(self.settings.timeout_seconds, remaining)
            try:
                # Không chuyển key tới host redirect.
                opener = request.build_opener(_NoRedirect())
                with opener.open(req, timeout=call_timeout) as response:
                    raw = response.read(1_000_001)
                if len(raw) > 1_000_000:
                    self._set_metrics(
                        attempts=attempts,
                        provider_status="ERR_LLM_RESPONSE_SIZE",
                        api_ms=(time.monotonic() - start) * 1000.0,
                    )
                    raise GenerationError("ERR_LLM_RESPONSE_SIZE")
                if time.monotonic() >= deadline:
                    self._set_metrics(attempts=attempts, provider_status="ERR_LLM_DEADLINE_EXCEEDED")
                    raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED")
                try:
                    data = json.loads(raw)
                    usage = data.get("usageMetadata") or {}
                    p_tok = int(usage.get("promptTokenCount") or 0)
                    c_tok = int(usage.get("candidatesTokenCount") or 0)
                    t_tok = int(usage.get("totalTokenCount") or (p_tok + c_tok))
                    usage_available = all(type(usage.get(k)) is int and usage[k] >= 0 for k in
                                          ("promptTokenCount", "candidatesTokenCount", "totalTokenCount"))
                    provider_model = data.get("modelVersion")
                    provider_model = provider_model if isinstance(provider_model, str) else None
                    candidate = data["candidates"][0]
                    finish_reason = candidate.get("finishReason")
                    if finish_reason != "STOP":
                        self._set_metrics(
                            attempts=attempts,
                            provider_status=f"FINISH_{finish_reason or 'UNKNOWN'}",
                            prompt_tokens=p_tok,
                            completion_tokens=c_tok,
                            total_tokens=t_tok,
                            api_ms=(time.monotonic() - start) * 1000.0,
                            usage_available=usage_available,
                            provider_model_version=provider_model,
                        )
                        raise GenerationError("ERR_LLM_INCOMPLETE")
                    parts = candidate["content"]["parts"]
                    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                    if not text:
                        self._set_metrics(
                            attempts=attempts,
                            provider_status="ERR_LLM_EMPTY",
                            prompt_tokens=p_tok,
                            completion_tokens=c_tok,
                            total_tokens=t_tok,
                            api_ms=(time.monotonic() - start) * 1000.0,
                            usage_available=usage_available,
                            provider_model_version=provider_model,
                        )
                        raise GenerationError("ERR_LLM_EMPTY")
                    self._set_metrics(
                        attempts=attempts,
                        provider_status="200_STOP",
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        total_tokens=t_tok,
                        api_ms=(time.monotonic() - start) * 1000.0,
                        usage_available=usage_available,
                        provider_model_version=provider_model,
                    )
                    return text
                except GenerationError:
                    raise
                except (ValueError, KeyError, IndexError, TypeError):
                    self._set_metrics(
                        attempts=attempts,
                        provider_status="ERR_LLM_RESPONSE",
                        api_ms=(time.monotonic() - start) * 1000.0,
                    )
                    raise GenerationError("ERR_LLM_RESPONSE") from None
            except GenerationError:
                raise
            except error.HTTPError as exc:
                code = exc.code
                exc.close()
                transient = code in {429, 500, 502, 503, 504}
                failure = GenerationError(f"ERR_LLM_HTTP_{code}")
                status_label = f"HTTP_{code}"
            except (TimeoutError, socket.timeout):
                transient, failure, status_label = True, GenerationError("ERR_LLM_TIMEOUT"), "TIMEOUT"
            except error.URLError as exc:
                code = "ERR_LLM_TIMEOUT" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "ERR_LLM_NETWORK"
                transient, failure, status_label = True, GenerationError(code), code

            if not transient or attempt == self.settings.max_retries:
                self._set_metrics(
                    attempts=attempts,
                    provider_status=status_label,
                    api_ms=(time.monotonic() - start) * 1000.0,
                )
                raise failure from None
            sleep_for = min(2 ** attempt, 4)
            if time.monotonic() + sleep_for >= deadline:
                self._set_metrics(
                    attempts=attempts,
                    provider_status="ERR_LLM_DEADLINE_EXCEEDED",
                    api_ms=(time.monotonic() - start) * 1000.0,
                )
                raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED") from None
            time.sleep(sleep_for)
        self._set_metrics(
            attempts=attempts,
            provider_status="ERR_LLM_NETWORK",
            api_ms=(time.monotonic() - start) * 1000.0,
        )
        raise GenerationError("ERR_LLM_NETWORK")


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
