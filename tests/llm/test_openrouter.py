"""OpenRouter adapter và lớp chọn provider/dự phòng; HTTP giả hoàn toàn, không gọi mạng."""
import getpass
import io
import json
import socket
from pathlib import Path
from urllib import error

import pytest

from llm.gemini import GenerationError, GeminiGenerator
from llm.config import Settings
from llm.input_validation import UnsafeJobError, load_job
from llm.openrouter import (APP_TITLE, OPENROUTER_URL, OpenRouterGenerator, OpenRouterSettings,
                            default_model)
from llm.providers import FallbackGenerator, build_generator, provider_mode
from llm.retrieval import DEFAULT_CORPUS, Retriever
from llm.telemetry import BudgetPolicy, BudgetTracker
from llm.worker import BriefWorker

FIXTURE = Path(__file__).parent / "fixtures" / "brief_job.dev.json"
SOURCE = "development.md#byte-statistics"
VALID_BRIEF = json.dumps({
    "summary": "Quan sát flow development, chưa xác nhận intrusion.",
    "checklist": [f"Đối chiếu sbytes và dbytes có trong evidence; nếu thiếu thống kê packet hoặc ngữ cảnh dịch vụ, "
                  f"yêu cầu bổ sung trước khi suy luận mục đích lưu lượng. [{SOURCE}]"],
    "uncertainty": "Thiếu ngữ cảnh; corpus development chưa được duyệt.",
    "source_references": [SOURCE],
}, ensure_ascii=False)
ENV_NAMES = ("GEMINI_API_KEY", "GEMINI_KEY", "GEMINI_MODEL", "OPENROUTER_API_KEY", "OPENROUTER_MODEL",
             "OPENROUTER_TIMEOUT_SECONDS", "LLM_PROVIDER", "D_LLM_TIMEOUT_SECONDS", "D_LLM_MAX_OUTPUT_TOKENS")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def env_file(tmp_path, text=""):
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def chat(content=VALID_BRIEF, finish="stop", usage=True, model="google/gemini-3.1-flash-lite"):
    body = {"id": "gen-test", "model": model,
            "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": content}}]}
    if usage:
        body["usage"] = {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160}
    return body


def gemini_ok(text=VALID_BRIEF):
    return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}],
            "modelVersion": "gemini-3.1-flash-lite"}


def http_error(code):
    return error.HTTPError("https://example.test", code, "body-not-logged", {}, io.BytesIO(b"secret body"))


class RoutingOpener:
    """Opener giả cho cả Gemini và OpenRouter: chọn kịch bản theo host của request."""

    def __init__(self, gemini=(), openrouter=()):
        self.outcomes = {"generativelanguage.googleapis.com": list(gemini), "openrouter.ai": list(openrouter)}
        self.calls = []

    def open(self, req, timeout):
        host = req.host
        self.calls.append((host, req, timeout))
        value = self.outcomes[host].pop(0)
        if isinstance(value, BaseException):
            raise value
        if isinstance(value, bytes):
            return io.BytesIO(value)
        return io.BytesIO(json.dumps(value).encode())

    def hosts(self):
        return [host for host, _, _ in self.calls]


@pytest.fixture
def opener(monkeypatch):
    holder = {}

    def install(**outcomes):
        holder["opener"] = RoutingOpener(**outcomes)
        # llm.gemini và llm.openrouter dùng chung urllib.request.
        monkeypatch.setattr("urllib.request.build_opener", lambda *args: holder["opener"])
        return holder["opener"]

    return install


def or_gen(**kwargs):
    return OpenRouterGenerator(OpenRouterSettings("or-fake-secret", **kwargs))


# ---------------------------------------------------------------- settings
def test_settings_require_key_and_hide_it(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        OpenRouterSettings.load(env_file(tmp_path))
    monkeypatch.setenv("OPENROUTER_API_KEY", "")  # rỗng không che key trong file được chọn
    settings = OpenRouterSettings.load(env_file(tmp_path, "OPENROUTER_API_KEY=file-secret\n"))
    assert settings.api_key == "file-secret" and "file-secret" not in repr(settings)


def test_default_model_follows_configured_gemini_family(tmp_path, monkeypatch):
    path = env_file(tmp_path, "OPENROUTER_API_KEY=k\n")
    assert OpenRouterSettings.load(path).model == default_model(None) == "google/gemini-3.1-flash-lite"
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    assert OpenRouterSettings.load(path).model == "google/gemini-3.5-flash-lite"
    monkeypatch.setenv("OPENROUTER_MODEL", "google/gemini-2.5-flash-lite")
    assert OpenRouterSettings.load(path).model == "google/gemini-2.5-flash-lite"


@pytest.mark.parametrize("kwargs", [
    {"model": "../other-host"}, {"model": "no-vendor"}, {"model": "google/x y"},
    {"timeout_seconds": 0}, {"timeout_seconds": 61}, {"max_output_tokens": 10},
])
def test_settings_bounds(kwargs):
    with pytest.raises(ValueError):
        OpenRouterSettings("k", **kwargs)


# ---------------------------------------------------------------- client
def test_success_request_shape_headers_and_model_version(opener):
    fake = opener(openrouter=[chat()])
    gen = or_gen()
    assert gen.generate("{}") == VALID_BRIEF
    host, req, timeout = fake.calls[0]
    assert req.full_url == OPENROUTER_URL and req.get_method() == "POST" and 29 < timeout <= 30
    assert req.get_header("Authorization") == "Bearer or-fake-secret"
    assert "or-fake-secret" not in req.full_url
    body = json.loads(req.data)
    assert body["model"] == "google/gemini-3.1-flash-lite"
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"]["additionalProperties"] is False
    assert body["provider"]["data_collection"] == "deny"
    assert gen.model_version == "openrouter:google/gemini-3.1-flash-lite"
    metrics = gen.get_last_call_metrics()
    assert metrics["attempts"] == 1 and metrics["provider_status"] == "200_STOP"
    assert metrics["usage_available"] and metrics["total_tokens"] == 160
    assert metrics["provider_model_version"] == "google/gemini-3.1-flash-lite"


def test_headers_carry_no_personal_or_machine_information(opener):
    fake = opener(openrouter=[chat()])
    or_gen().generate("{}")
    _, req, _ = fake.calls[0]
    headers = {k.lower(): v for k, v in req.header_items()}
    assert set(headers) <= {"content-type", "authorization", "x-title", "content-length", "user-agent"}
    assert "http-referer" not in headers and "referer" not in headers
    assert headers["x-title"] == APP_TITLE == "SOC Copilot demo"
    visible = " ".join(v for k, v in headers.items() if k != "authorization").lower()
    for needle in ("@", "github", "/users", "/volumes", "/home", "http://", "https://",
                   socket.gethostname().lower(), getpass.getuser().lower()):
        assert needle not in visible


@pytest.mark.parametrize("outcome,code,status", [
    (http_error(429), "ERR_LLM_HTTP_429", "HTTP_429"),
    (http_error(503), "ERR_LLM_HTTP_503", "HTTP_503"),
    (http_error(401), "ERR_LLM_HTTP_401", "HTTP_401"),
    (TimeoutError("secret"), "ERR_LLM_TIMEOUT", "TIMEOUT"),
    (error.URLError(socket.timeout("secret")), "ERR_LLM_TIMEOUT", "ERR_LLM_TIMEOUT"),
    (error.URLError("secret"), "ERR_LLM_NETWORK", "ERR_LLM_NETWORK"),
    (b"{not json", "ERR_LLM_RESPONSE", "ERR_LLM_RESPONSE"),
    ({"choices": []}, "ERR_LLM_RESPONSE", "ERR_LLM_RESPONSE"),
    (chat(finish="length"), "ERR_LLM_INCOMPLETE", "FINISH_MAX_TOKENS"),
    (chat(content=""), "ERR_LLM_EMPTY", "ERR_LLM_EMPTY"),
    ({"error": {"code": 503, "message": "upstream secret"}}, "ERR_LLM_HTTP_503", "HTTP_503"),
    ({"error": {"code": "weird"}}, "ERR_LLM_RESPONSE", "ERR_LLM_RESPONSE"),
])
def test_errors_are_sanitized_codes_with_single_attempt(opener, outcome, code, status):
    fake = opener(openrouter=[outcome])
    gen = or_gen()
    with pytest.raises(GenerationError) as exc:
        gen.generate("{}")
    assert str(exc.value) == code
    assert "secret" not in str(exc.value)
    assert len(fake.calls) == 1  # dự phòng gọi đúng một lần, không retry
    assert gen.get_last_call_metrics()["provider_status"] == status


def test_budget_exceeded_skips_request(opener):
    fake = opener(openrouter=[chat()])
    tracker = BudgetTracker(BudgetPolicy(max_calls=0))
    gen = or_gen()
    with pytest.raises(GenerationError, match="ERR_LLM_BUDGET_EXCEEDED"):
        gen.generate_with_context("{}", budget_tracker=tracker)
    assert fake.calls == [] and gen.get_last_call_metrics()["attempts"] == 0


# ---------------------------------------------------------------- worker + guard
def test_worker_records_openrouter_model_and_prompt_has_no_labels(opener):
    fake = opener(openrouter=[chat()])
    result = BriefWorker(Retriever(DEFAULT_CORPUS), or_gen()).process(load_job(FIXTURE))
    assert result.status == "success"
    assert result.model_version == "openrouter:google/gemini-3.1-flash-lite"
    _, req, _ = fake.calls[0]
    user = json.loads(req.data)["messages"][1]["content"]
    payload = json.loads(user)
    assert "label" not in user and "attack_cat" not in user
    assert "event_id" not in payload["evidence"] and "run_id" not in payload["evidence"]


def test_labelled_job_rejected_before_openrouter(opener):
    fake = opener(openrouter=[chat()])
    job = load_job(FIXTURE)
    job.allowed_evidence["nested"] = {"attack_cat": "Exploits"}
    with pytest.raises(UnsafeJobError):
        BriefWorker(Retriever(DEFAULT_CORPUS), or_gen()).process(job)
    assert fake.calls == []


def test_guard_still_runs_on_openrouter_output(opener):
    bad = json.loads(VALID_BRIEF)
    bad["source_references"] = ["invented.md#x"]
    bad["checklist"] = [bad["checklist"][0].replace(SOURCE, "invented.md#x")]
    opener(openrouter=[chat(content=json.dumps(bad, ensure_ascii=False))])
    result = BriefWorker(Retriever(DEFAULT_CORPUS), or_gen()).process(load_job(FIXTURE))
    assert result.status == "failure" and result.error_code == "ERR_LLM_CITATION"
    assert result.model_version.startswith("openrouter:")


# ---------------------------------------------------------------- provider selection
def test_provider_mode_default_gemini_and_invalid(tmp_path, monkeypatch):
    path = env_file(tmp_path)
    assert provider_mode(path) == "gemini"
    monkeypatch.setenv("LLM_PROVIDER", "OpenRouter")
    assert provider_mode(path) == "openrouter"
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    with pytest.raises(ValueError):
        provider_mode(path)


def test_build_generator_default_is_unchanged_gemini(tmp_path):
    gen = build_generator(env_file(tmp_path, "GEMINI_API_KEY=g\n"))
    assert type(gen) is GeminiGenerator and gen.model_version == "gemini-3.1-flash-lite"


@pytest.mark.parametrize("mode,text", [
    ("openrouter", "GEMINI_API_KEY=g\n"),
    ("gemini_then_openrouter", "GEMINI_API_KEY=g\n"),
    ("gemini_then_openrouter", "OPENROUTER_API_KEY=o\n"),
])
def test_missing_key_for_required_provider_is_config_error(tmp_path, monkeypatch, mode, text):
    monkeypatch.setenv("LLM_PROVIDER", mode)
    with pytest.raises(ValueError):
        build_generator(env_file(tmp_path, text))


# ---------------------------------------------------------------- fallback
def fallback(**kwargs):
    sleeps = []
    gen = FallbackGenerator(GeminiGenerator(Settings("g-fake-secret")), or_gen(), sleep=sleeps.append, **kwargs)
    return gen, sleeps


@pytest.mark.parametrize("first", [http_error(503), http_error(429), TimeoutError("t"), http_error(500)])
def test_fallback_after_gemini_availability_error_succeeds(opener, first):
    fake = opener(gemini=[first], openrouter=[chat()])
    gen, sleeps = fallback()
    gen.begin_job()
    assert gen.model_version == "gemini-3.1-flash-lite"
    assert gen.generate_with_context("{}") == VALID_BRIEF
    assert fake.hosts() == ["generativelanguage.googleapis.com", "openrouter.ai"]
    assert gen.model_version == "openrouter:google/gemini-3.1-flash-lite"
    assert len(sleeps) == 1 and 0.5 <= sleeps[0] <= 1.5  # backoff có jitter
    metrics = gen.get_last_call_metrics()
    assert metrics["attempts"] == 2 and metrics["provider"] == "openrouter"
    assert metrics["provider_status"].endswith(">openrouter:200_STOP")


def test_fallback_failure_raises_last_error_and_records_last_provider(opener):
    fake = opener(gemini=[http_error(503)], openrouter=[http_error(429)])
    gen, _ = fallback()
    with pytest.raises(GenerationError, match="ERR_LLM_HTTP_429"):
        gen.generate_with_context("{}")
    assert len(fake.calls) == 2
    assert gen.model_version.startswith("openrouter:")
    assert gen.get_last_call_metrics()["provider_status"] == "HTTP_503>openrouter:HTTP_429"


@pytest.mark.parametrize("first", [http_error(400), http_error(403), chat(), b"{bad"])
def test_no_fallback_on_non_availability_errors(opener, first):
    # chat() trên endpoint Gemini là envelope sai -> ERR_LLM_RESPONSE, không dự phòng.
    fake = opener(gemini=[first], openrouter=[chat()])
    gen, sleeps = fallback()
    with pytest.raises(GenerationError):
        gen.generate_with_context("{}")
    assert fake.hosts() == ["generativelanguage.googleapis.com"] and sleeps == []
    assert gen.model_version == "gemini-3.1-flash-lite"


def test_gemini_success_never_calls_openrouter(opener):
    fake = opener(gemini=[gemini_ok()], openrouter=[chat()])
    gen, _ = fallback()
    assert gen.generate_with_context("{}") == VALID_BRIEF
    assert fake.hosts() == ["generativelanguage.googleapis.com"]
    assert gen.model_version == "gemini-3.1-flash-lite"


def test_no_fallback_without_remaining_time(opener):
    fake = opener(gemini=[http_error(503)], openrouter=[chat()])
    gen, sleeps = fallback()
    with pytest.raises(GenerationError, match="ERR_LLM_HTTP_503"):
        gen.generate_with_context("{}", remaining_seconds=1.2)
    assert fake.hosts() == ["generativelanguage.googleapis.com"] and sleeps == []


def test_fallback_counts_both_calls_against_budget(opener):
    opener(gemini=[http_error(503)], openrouter=[chat()])
    tracker = BudgetTracker(BudgetPolicy(max_calls=1))
    gen, _ = fallback()
    with pytest.raises(GenerationError, match="ERR_LLM_BUDGET_EXCEEDED"):
        gen.generate_with_context("{}", budget_tracker=tracker)


def test_worker_with_fallback_success_and_failure(opener):
    opener(gemini=[http_error(503)], openrouter=[chat()])
    gen, _ = fallback()
    gen.begin_job()
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), gen)
    result = worker.process(load_job(FIXTURE))
    assert result.status == "success"
    # Worker đọc model_version trước khi gọi; C sửa lại sau process (xem tests/app).
    assert gen.model_version == "openrouter:google/gemini-3.1-flash-lite"
    assert worker.last_telemetry.model_version == gen.model_version
    assert worker.last_telemetry.attempts == 2

    opener(gemini=[http_error(503)], openrouter=[http_error(503)])
    gen.begin_job()
    result = worker.process(load_job(FIXTURE))
    assert result.status == "failure" and result.error_code == "ERR_LLM_HTTP_503"


# ---------------------------------------------------------------- deadline sau backoff (review #166 P1)
class FakeClock:
    """Đồng hồ giả: chỉ tiến khi sleep; dùng cho time.monotonic và time.perf_counter."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class ClockOpener(RoutingOpener):
    """Ghi thêm thời điểm (đồng hồ giả) của mỗi request."""

    def __init__(self, clock, **outcomes):
        super().__init__(**outcomes)
        self.clock = clock
        self.times = []

    def open(self, req, timeout):
        self.times.append(self.clock())
        return super().open(req, timeout)


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr("time.monotonic", fake)
    monkeypatch.setattr("time.perf_counter", fake)
    return fake


def clock_fallback(monkeypatch, clock, *, wake_at=None, **outcomes):
    """Gemini 503 -> backoff đúng 1 s (jitter cố định). wake_at: oversleep tới thời điểm này."""
    fake = ClockOpener(clock, **outcomes)
    monkeypatch.setattr("urllib.request.build_opener", lambda *args: fake)
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        clock.now = wake_at if wake_at is not None else clock.now + seconds

    gen = FallbackGenerator(GeminiGenerator(Settings("g-fake-secret")), or_gen(), sleep=sleep,
                            jitter=lambda low, high: 1.0)
    gen.begin_job()
    return gen, fake, sleeps


def test_deadline_exceeded_during_backoff_skips_secondary(monkeypatch, clock):
    # t0=0, remaining=3 s, Gemini 503, backoff 1 s nhưng tiến trình bị dừng tới t=11.
    gen, fake, sleeps = clock_fallback(monkeypatch, clock, wake_at=11.0,
                                       gemini=[http_error(503)], openrouter=[chat()])
    with pytest.raises(GenerationError, match="ERR_LLM_DEADLINE_EXCEEDED"):
        gen.generate_with_context("{}", remaining_seconds=3.0)
    assert sleeps == [1.0]
    assert fake.hosts() == ["generativelanguage.googleapis.com"]  # không có HTTP phụ sau deadline
    metrics = gen.get_last_call_metrics()
    assert metrics["provider_status"] == "HTTP_503>openrouter:SKIPPED_DEADLINE_AFTER_BACKOFF"
    assert metrics["provider"] == "gemini" and metrics["attempts"] == 1
    assert metrics["fallback_from"] == "ERR_LLM_HTTP_503" and metrics["skipped_provider"] == "openrouter"
    assert gen.model_version == "gemini-3.1-flash-lite"  # provider HTTP cuối có attempt thật


def test_deadline_below_minimum_after_backoff_skips_secondary(monkeypatch, clock):
    # Còn 0,5 s sau khi thức dậy (< mức tối thiểu 1 s cho provider phụ): không gọi.
    gen, fake, _ = clock_fallback(monkeypatch, clock, wake_at=2.5,
                                  gemini=[http_error(503)], openrouter=[chat()])
    with pytest.raises(GenerationError, match="ERR_LLM_DEADLINE_EXCEEDED"):
        gen.generate_with_context("{}", remaining_seconds=3.0)
    assert fake.hosts() == ["generativelanguage.googleapis.com"]


def test_secondary_timeout_uses_real_remaining_time_after_backoff(monkeypatch, clock):
    # Sleep đúng 1 s: HTTP phụ tại t=1, timeout = min(30 s cấu hình, 3 - 1 = 2 s còn lại thật).
    gen, fake, sleeps = clock_fallback(monkeypatch, clock, gemini=[http_error(503)], openrouter=[chat()])
    assert gen.generate_with_context("{}", remaining_seconds=3.0) == VALID_BRIEF
    assert fake.hosts() == ["generativelanguage.googleapis.com", "openrouter.ai"]
    assert fake.times == [0.0, 1.0]
    assert fake.calls[1][2] == pytest.approx(2.0)
    assert gen.model_version == "openrouter:google/gemini-3.1-flash-lite"


def test_secondary_timeout_capped_by_configured_timeout(monkeypatch, clock):
    # Còn nhiều thời gian: timeout phụ là timeout cấu hình của OpenRouter (30 s), không phải phần còn lại.
    gen, fake, _ = clock_fallback(monkeypatch, clock, gemini=[http_error(503)], openrouter=[chat()])
    assert gen.generate_with_context("{}", remaining_seconds=100.0) == VALID_BRIEF
    assert fake.calls[1][2] == pytest.approx(30.0)


# ---------------------------------------------------------------- model_version khi provider phụ bị skip (P2)
def test_budget_blocks_secondary_keeps_primary_model_version(opener):
    # max_calls=1: Gemini dùng hết lượt, OpenRouter bị budget skip (không có request).
    fake = opener(gemini=[http_error(503)], openrouter=[chat()])
    tracker = BudgetTracker(BudgetPolicy(max_calls=1))
    gen, _ = fallback()
    gen.begin_job()
    with pytest.raises(GenerationError, match="ERR_LLM_BUDGET_EXCEEDED"):
        gen.generate_with_context("{}", budget_tracker=tracker)
    assert fake.hosts() == ["generativelanguage.googleapis.com"]
    assert gen.model_version == "gemini-3.1-flash-lite"
    metrics = gen.get_last_call_metrics()
    assert metrics["provider_status"] == "HTTP_503>openrouter:SKIPPED_BUDGET_EXCEEDED"
    assert metrics["provider"] == "gemini" and metrics["attempts"] == 1
    assert metrics["skipped_provider"] == "openrouter"


def test_budget_blocks_secondary_worker_records_primary_model(opener):
    opener(gemini=[http_error(503)], openrouter=[chat()])
    gen, _ = fallback()
    gen.begin_job()
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), gen, budget_tracker=BudgetTracker(BudgetPolicy(max_calls=1)))
    result = worker.process(load_job(FIXTURE))
    assert result.status == "failure" and result.error_code == "ERR_LLM_BUDGET_EXCEEDED"
    record = worker.last_telemetry
    assert record.model_version == "gemini-3.1-flash-lite" and record.attempts == 1
    assert record.provider_status == "HTTP_503>openrouter:SKIPPED_BUDGET_EXCEEDED"


def test_both_providers_attempted_model_version_is_secondary(opener):
    # Cả hai có attempt thật: thành công hoặc thất bại đều ghi provider phụ (HTTP cuối).
    opener(gemini=[http_error(503)], openrouter=[http_error(502)])
    gen, _ = fallback()
    gen.begin_job()
    with pytest.raises(GenerationError, match="ERR_LLM_HTTP_502"):
        gen.generate_with_context("{}")
    assert gen.model_version == "openrouter:google/gemini-3.1-flash-lite"
    assert gen.get_last_call_metrics()["provider"] == "openrouter"
    assert "skipped_provider" not in gen.get_last_call_metrics()


# ---------------------------------------------------------------- usage của cả chuỗi và token budget (review #166 P2)
def _gemini_only():
    return GeminiGenerator(Settings("g-fake-secret", max_retries=0))


def test_chain_usage_unknown_when_primary_attempt_has_no_usage(opener):
    # Gemini 503 (attempts=1, usage_available=False) rồi OpenRouter thành công báo 160 token.
    opener(gemini=[http_error(503)], openrouter=[chat()])
    gen, _ = fallback()
    gen.begin_job()
    assert gen.generate_with_context("{}") == VALID_BRIEF
    metrics = gen.get_last_call_metrics()
    assert metrics["total_tokens"] == 160 and metrics["prompt_tokens"] == 120 and metrics["completion_tokens"] == 40
    assert metrics["usage_available"] is False  # primary chưa có usage -> cả chuỗi unknown
    assert metrics["secondary_usage_available"] is True
    assert gen.model_version == "openrouter:google/gemini-3.1-flash-lite"  # ngữ nghĩa model_version giữ nguyên


def test_chain_primary_unknown_then_secondary_success_blocks_next_call_under_token_cap(opener):
    # Chuỗi Gemini 503 -> OpenRouter thành công 160 token: token còn dưới cap nhưng usage unknown,
    # reserve_call kế tiếp phải bị từ chối như control Gemini đơn.
    opener(gemini=[http_error(503)], openrouter=[chat()])
    tracker = BudgetTracker(BudgetPolicy(max_tokens=1000))
    gen, _ = fallback()
    gen.begin_job()
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), gen, budget_tracker=tracker)
    result = worker.process(load_job(FIXTURE))
    assert result.status == "success"
    record = worker.last_telemetry
    assert record.usage_available is False and record.total_tokens == 160 and record.attempts == 2
    assert record.model_version == "openrouter:google/gemini-3.1-flash-lite"
    snap = tracker.snapshot()
    assert snap["tokens_used"] == 160 < 1000 and snap["calls_used"] == 2
    assert snap["usage_unknown"] is True
    assert tracker.reserve_call() is False


def test_control_gemini_only_503_keeps_usage_unknown_and_blocks_next_call(opener):
    # Control: Gemini đơn với cùng 503 giữ usage_unknown=True và từ chối call tiếp theo.
    opener(gemini=[http_error(503)], openrouter=[])
    tracker = BudgetTracker(BudgetPolicy(max_tokens=1000))
    gen = _gemini_only()
    worker = BriefWorker(Retriever(DEFAULT_CORPUS), gen, budget_tracker=tracker)
    result = worker.process(load_job(FIXTURE))
    assert result.status == "failure" and result.error_code == "ERR_LLM_HTTP_503"
    assert worker.last_telemetry.usage_available is False
    assert tracker.snapshot()["usage_unknown"] is True
    assert tracker.reserve_call() is False


def test_chain_usage_available_only_when_every_attempted_provider_reports_usage(opener):
    # Primary bị skip trước request không làm unknown; secondary thiếu usage thì unknown.
    opener(gemini=[http_error(503)], openrouter=[chat(usage=False)])
    tracker = BudgetTracker(BudgetPolicy(max_tokens=1000))
    gen, _ = fallback()
    gen.begin_job()
    assert gen.generate_with_context("{}", budget_tracker=tracker) == VALID_BRIEF
    metrics = gen.get_last_call_metrics()
    assert metrics["usage_available"] is False and metrics["secondary_usage_available"] is False


def test_max_calls_only_policy_unaffected_by_unknown_usage(opener):
    # Production C chỉ nối max_calls: usage unknown không chặn khi không có token/cost cap.
    opener(gemini=[http_error(503)], openrouter=[chat()])
    tracker = BudgetTracker(BudgetPolicy(max_calls=3))
    gen, _ = fallback()
    gen.begin_job()
    assert gen.generate_with_context("{}", budget_tracker=tracker) == VALID_BRIEF
    tracker.record_usage(160, None, usage_available=False)
    assert tracker.reserve_call() is True  # lượt 3/3
    assert tracker.reserve_call() is False  # hết max_calls
