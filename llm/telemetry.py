"""Telemetry, token/cost estimation và budget guardrail cho worker D.

Không lưu API key, raw payload, prompt text hoặc features trong telemetry/logs.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import threading
import time
from typing import Any


# Cấu hình ước tính lịch sử, chưa xác nhận billing; không suy giá cho model mới.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.1-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-1.5-flash": (0.075, 0.30),
}
_SYNTHETIC_PREFIXES = ("fake", "test", "mock", "stub", "dev")


def estimate_cost_usd(
    model_version: str,
    prompt_tokens: int,
    completion_tokens: int,
    *,
    rates: tuple[float, float] | None = None,
) -> float | None:
    """Ước tính chi phí USD từ token counts; model test/stub trả 0.0 trừ khi truyền rates."""
    prompt_tokens = max(0, int(prompt_tokens))
    completion_tokens = max(0, int(completion_tokens))
    if rates is None:
        lower = model_version.strip().lower()
        if lower.startswith(_SYNTHETIC_PREFIXES):
            return 0.0
        rates = MODEL_PRICING_PER_1M.get(lower)
    if rates is None:
        return None
    in_rate, out_rate = rates
    if any(not math.isfinite(r) or r < 0 for r in rates):
        raise ValueError("Đơn giá phải hữu hạn và không âm")
    cost = (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0
    return round(cost, 8)


@dataclass(frozen=True)
class TelemetryRecord:
    """Bản ghi đo lường đã lọc bí mật cho một lần xử lý BriefJob."""

    job_id: str
    run_id: str
    event_id: str
    alert_id: str
    status: str
    error_code: str | None
    model_version: str
    prompt_version: str
    corpus_version: str
    index_version: str
    retrieval_ms: float
    api_ms: float
    validation_ms: float
    total_ms: float
    attempts: int
    provider_status: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_cost_usd: float | None
    timestamp_epoch: float
    usage_available: bool = False
    provider_model_version: str | None = None
    cost_status: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, allow_nan=False)


@dataclass(frozen=True)
class BudgetPolicy:
    """Giới hạn calls, tokens và chi phí cho một run/worker để tránh retry storm."""

    max_calls: int | None = None
    max_tokens: int | None = None
    max_cost_usd: float | None = None

    def __post_init__(self):
        if self.max_calls is not None and (type(self.max_calls) is not int or self.max_calls < 0):
            raise ValueError("max_calls phải >= 0")
        if self.max_tokens is not None and (type(self.max_tokens) is not int or self.max_tokens < 0):
            raise ValueError("max_tokens phải >= 0")
        if self.max_cost_usd is not None and (not math.isfinite(self.max_cost_usd) or self.max_cost_usd < 0):
            raise ValueError("max_cost_usd phải >= 0")


class BudgetTracker:
    """Bộ đếm thread-safe kiểm soát ngân sách run; từ chối trước khi gọi provider nếu vượt ngưỡng."""

    def __init__(self, policy: BudgetPolicy):
        self.policy = policy
        self._lock = threading.Lock()
        self.calls_used = 0
        self.tokens_used = 0
        self.cost_used_usd = 0.0
        self.rejected_calls = 0
        self.usage_unknown = False

    def reserve_call(self, *, cost_rate_available: bool = True) -> bool:
        """Kiểm tra và giữ 1 lượt gọi; trả False nếu đã hết ngân sách."""
        with self._lock:
            if ((self.policy.max_cost_usd is not None and not cost_rate_available)
                    or (self.usage_unknown and (self.policy.max_tokens is not None or self.policy.max_cost_usd is not None))):
                self.rejected_calls += 1
                return False
            if self.policy.max_calls is not None and self.calls_used >= self.policy.max_calls:
                self.rejected_calls += 1
                return False
            if self.policy.max_tokens is not None and self.tokens_used >= self.policy.max_tokens:
                self.rejected_calls += 1
                return False
            if self.policy.max_cost_usd is not None and self.cost_used_usd >= self.policy.max_cost_usd:
                self.rejected_calls += 1
                return False
            self.calls_used += 1
            return True

    def record_usage(self, total_tokens: int, cost_usd: float | None, *, usage_available: bool = True) -> None:
        with self._lock:
            self.tokens_used += max(0, int(total_tokens))
            self.usage_unknown |= not usage_available
            if cost_usd is not None:
                self.cost_used_usd = round(self.cost_used_usd + max(0.0, float(cost_usd)), 8)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "calls_used": self.calls_used,
                "tokens_used": self.tokens_used,
                "cost_used_usd": self.cost_used_usd,
                "rejected_calls": self.rejected_calls,
                "usage_unknown": self.usage_unknown,
                "policy": asdict(self.policy),
            }


class JsonlTelemetrySink:
    """Ghi telemetry đã sanitize vào file JSONL trong thư mục artifacts/ local."""

    def __init__(self, path: str | Path):
        resolved = Path(path).resolve()
        artifacts = (Path(__file__).resolve().parents[1] / "artifacts").resolve()
        if not resolved.is_relative_to(artifacts):
            raise ValueError("Telemetry logs phải nằm trong thư mục artifacts/ local đã gitignore.")
        resolved.parent.mkdir(parents=True, exist_ok=True)
        self.path = resolved
        self._lock = threading.Lock()

    def __call__(self, record: TelemetryRecord) -> None:
        line = record.to_json() + "\n"
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line)
