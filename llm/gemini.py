"""Gemini REST adapter; lỗi chỉ chứa code, không body hoặc API key."""
import json
import copy
import socket
import time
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

    def generate(self, payload: str) -> str:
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
        for attempt in range(self.settings.max_retries + 1):
            try:
                # Không chuyển key tới host redirect.
                opener = request.build_opener(_NoRedirect())
                with opener.open(req, timeout=self.settings.timeout_seconds) as response:
                    raw = response.read(1_000_001)
                if len(raw) > 1_000_000:
                    raise GenerationError("ERR_LLM_RESPONSE_SIZE")
                try:
                    data = json.loads(raw)
                    candidate = data["candidates"][0]
                    if candidate.get("finishReason") != "STOP":
                        raise GenerationError("ERR_LLM_INCOMPLETE")
                    parts = candidate["content"]["parts"]
                    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                    if not text:
                        raise GenerationError("ERR_LLM_EMPTY")
                    return text
                except (ValueError, KeyError, IndexError, TypeError):
                    raise GenerationError("ERR_LLM_RESPONSE") from None
            except error.HTTPError as exc:
                code = exc.code
                exc.close()
                transient = code in {429, 500, 502, 503, 504}
                failure = GenerationError(f"ERR_LLM_HTTP_{code}")
            except (TimeoutError, socket.timeout):
                transient, failure = True, GenerationError("ERR_LLM_TIMEOUT")
            except error.URLError as exc:
                code = "ERR_LLM_TIMEOUT" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "ERR_LLM_NETWORK"
                transient, failure = True, GenerationError(code)
            if not transient or attempt == self.settings.max_retries:
                raise failure from None
            time.sleep(min(2 ** attempt, 4))
        raise GenerationError("ERR_LLM_NETWORK")


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
