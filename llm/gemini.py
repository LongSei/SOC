"""Gemini REST adapter; lỗi chỉ chứa code, không body hoặc API key."""
import json
import copy
import math
import socket
import threading
import time
from http.client import HTTPException, RemoteDisconnected
from urllib import error, request

from llm.config import Settings
from llm.prompt import GeneratedBrief, SYSTEM_INSTRUCTION
from llm.telemetry import estimate_cost_usd


class GenerationError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _usage(data):
    """Không ép string/bool thành token count và không tin tổng thấp hơn các phần."""
    usage = data.get("usageMetadata")
    keys = ("promptTokenCount", "candidatesTokenCount", "totalTokenCount")
    if not isinstance(usage, dict) or any(type(usage.get(k)) is not int or usage[k] < 0 for k in keys):
        return 0, 0, 0, False
    try:
        if not all(math.isfinite(float(usage[k])) for k in keys):
            return 0, 0, 0, False
    except OverflowError:
        return 0, 0, 0, False
    p, c, total = (usage[k] for k in keys)
    if total < p + c:
        return 0, 0, 0, False
    return p, c, total, True


class GeminiGenerator:
    manages_call_budget = True

    def __init__(self, settings: Settings, *, instruction=SYSTEM_INSTRUCTION, output_schema=None):
        self.settings = settings
        self.model_version = settings.model
        self.instruction = instruction
        self.output_schema = output_schema or GeneratedBrief.model_json_schema()
        self.brief_schema = output_schema is None
        self._local = threading.local()

    @property
    def total_deadline_seconds(self):
        return self.settings.total_deadline_seconds

    @property
    def max_retries(self):
        return self.settings.max_retries

    def get_last_call_metrics(self) -> dict | None:
        return getattr(self._local, "metrics", None)

    def _set_metrics(self, *, attempts, provider_status, prompt_tokens=0,
                     completion_tokens=0, total_tokens=0, api_ms=0.0,
                     usage_available=False, provider_model_version=None):
        self._local.metrics = dict(attempts=attempts, provider_status=provider_status,
                                   prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
                                   total_tokens=total_tokens, api_ms=round(api_ms, 3),
                                   usage_available=usage_available, provider_model_version=provider_model_version)

    def generate_with_context(self, payload, *, budget_tracker=None, remaining_seconds=None):
        return self.generate(payload, budget_tracker=budget_tracker, remaining_seconds=remaining_seconds)

    def generate(self, payload: str, *, budget_tracker=None, remaining_seconds=None) -> str:
        # State được reset mỗi call trên thread hiện tại, kể cả lỗi trước transport.
        attempts, status = 0, "NOT_CALLED"
        p_tok = c_tok = t_tok = 0
        usage_available = False
        provider_model = None
        start = time.monotonic()
        try:
            schema = copy.deepcopy(self.output_schema)
            if self.brief_schema:
                data = json.loads(payload)
                if not isinstance(data, dict):
                    raise GenerationError("ERR_LLM_INPUT_SCHEMA")
                items = data.get("allowed_checklist_items")
                if isinstance(items, list) and items and all(isinstance(x, str) for x in items):
                    sources = [p["source_id"] for p in data.get("passages", [])
                               if isinstance(p, dict) and isinstance(p.get("source_id"), str)]
                    if sources:
                        schema["properties"]["source_references"]["items"]["enum"] = list(dict.fromkeys(sources))
            body = {
                "systemInstruction": {"parts": [{"text": self.instruction}]},
                "contents": [{"role": "user", "parts": [{"text": payload}]}],
                "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema,
                                     "maxOutputTokens": self.settings.max_output_tokens},
            }
            url = "https://generativelanguage.googleapis.com/v1beta/models/" + self.settings.model + ":generateContent"
            req = request.Request(url, data=json.dumps(body).encode("utf-8"),
                                  headers={"Content-Type": "application/json", "x-goog-api-key": self.settings.api_key},
                                  method="POST")
            deadline = start + min(self.settings.total_deadline_seconds,
                                   remaining_seconds if remaining_seconds is not None else self.settings.total_deadline_seconds)
            for attempt in range(self.settings.max_retries + 1):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED")
                if budget_tracker is not None and not budget_tracker.reserve_call(
                    cost_rate_available=estimate_cost_usd(self.model_version, 0, 0) is not None
                ):
                    status = "SKIPPED_BUDGET_EXCEEDED"
                    raise GenerationError("ERR_LLM_BUDGET_EXCEEDED")
                attempts += 1
                status = "REQUEST_STARTED"
                try:
                    opener = request.build_opener(_NoRedirect())
                    with opener.open(req, timeout=min(self.settings.timeout_seconds, remaining)) as response:
                        raw = response.read(1_000_001)
                    if len(raw) > 1_000_000:
                        raise GenerationError("ERR_LLM_RESPONSE_SIZE")
                    if time.monotonic() >= deadline:
                        raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED")
                    try:
                        data = json.loads(raw)
                        if not isinstance(data, dict):
                            raise ValueError("envelope")
                        p_tok, c_tok, t_tok, usage_available = _usage(data)
                        provider_model = data.get("modelVersion")
                        provider_model = provider_model if isinstance(provider_model, str) else None
                        candidates = data.get("candidates")
                        if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
                            raise ValueError("candidate")
                        candidate = candidates[0]
                        finish = candidate.get("finishReason")
                        if not isinstance(finish, str):
                            raise ValueError("finish")
                        if finish != "STOP":
                            status = "FINISH_" + (finish if finish in {"MAX_TOKENS", "SAFETY", "RECITATION", "OTHER"} else "UNKNOWN")
                            raise GenerationError("ERR_LLM_INCOMPLETE")
                        content = candidate.get("content")
                        if not isinstance(content, dict) or not isinstance(content.get("parts"), list):
                            raise ValueError("content")
                        parts = content["parts"]
                        if any(not isinstance(p, dict) or ("text" in p and not isinstance(p["text"], str))
                               or ("thought" in p and type(p["thought"]) is not bool) for p in parts):
                            raise ValueError("parts")
                        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                        if not text:
                            raise GenerationError("ERR_LLM_EMPTY")
                        status = "200_STOP"
                        return text
                    except (ValueError, KeyError, IndexError, TypeError):
                        raise GenerationError("ERR_LLM_RESPONSE") from None
                except error.HTTPError as exc:
                    code = exc.code
                    exc.close()
                    transient = code in {429, 500, 502, 503, 504}
                    failure = GenerationError(f"ERR_LLM_HTTP_{code}")
                    status = f"HTTP_{code}"
                except (TimeoutError, socket.timeout):
                    transient, failure, status = True, GenerationError("ERR_LLM_TIMEOUT"), "TIMEOUT"
                except error.URLError as exc:
                    code = "ERR_LLM_TIMEOUT" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "ERR_LLM_NETWORK"
                    transient, failure, status = True, GenerationError(code), code
                except RemoteDisconnected:
                    transient, failure, status = True, GenerationError("ERR_LLM_NETWORK"), "ERR_LLM_NETWORK"
                except HTTPException:
                    # Truncated/chunked body hoặc status line sai không phải
                    # URLError/OSError; đã có attempt, không retry output hỏng.
                    raise GenerationError("ERR_LLM_RESPONSE") from None
                except OSError:
                    transient, failure, status = True, GenerationError("ERR_LLM_NETWORK"), "ERR_LLM_NETWORK"
                if not transient or attempt == self.settings.max_retries:
                    raise failure from None
                sleep_for = min(2 ** attempt, 4)
                if time.monotonic() + sleep_for >= deadline:
                    raise GenerationError("ERR_LLM_DEADLINE_EXCEEDED") from None
                time.sleep(sleep_for)
            raise GenerationError("ERR_LLM_NETWORK")
        except GenerationError as exc:
            if status in {"NOT_CALLED", "REQUEST_STARTED"} or exc.code == "ERR_LLM_DEADLINE_EXCEEDED":
                status = exc.code
            raise
        finally:
            self._set_metrics(attempts=attempts, provider_status=status, prompt_tokens=p_tok,
                              completion_tokens=c_tok, total_tokens=t_tok, usage_available=usage_available,
                              provider_model_version=provider_model, api_ms=(time.monotonic()-start)*1000.0)


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
