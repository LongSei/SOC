"""Central configuration for SOC Copilot Application (Component C).

Inherited from the production-tested OtelTrace pattern:
- Parameterized settings via environment variables
- Fallback defaults for seamless development and testing
- Separation of ingest keys, analyst session keys, and database paths
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# Load from .env if present
_env_file = Path(__file__).resolve().parent.parent.parent.parent / ".env"
if _env_file.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_file)
    except ImportError:
        pass


@dataclass(frozen=True)
class Settings:
    # Server network settings
    host: str = os.getenv("SOC_HOST", "0.0.0.0")
    port: int = int(os.getenv("SOC_PORT", "30100"))

    # Database
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./soc_app.db")
    # DEPRECATED (F7, báo cáo kiến trúc v1.0.0): không code runtime nào đọc giá trị này. Giữ thuộc
    # tính để env/import cũ không lỗi; đặt SOC_DATA_DIR không đổi hành vi, chỉ sinh cảnh báo khi
    # khởi động (application.lifespan). Database cấu hình bằng DATABASE_URL.
    data_dir: Path = Path(os.getenv("SOC_DATA_DIR", "./data"))

    # Security & Access Keys (FR-10)
    api_key: str = os.getenv("SOC_API_KEY", "")
    ingest_api_key: str = os.getenv("SOC_INGEST_API_KEY", "")
    # Key riêng cho callback BriefResult của worker D (không dùng chung key analyst).
    worker_api_key: str = os.getenv("SOC_WORKER_API_KEY", "")
    # "keys" (mặc định, fail closed: thiếu credential -> 401) hoặc "dev-open" (chỉ phát triển
    # cục bộ, phải đặt rõ). Xem app/backend/core/security.py.
    auth_mode: str = os.getenv("SOC_AUTH_MODE", "keys")
    # "role:user_id:token,..." với role thuộc reader|analyst|ingest|worker.
    auth_tokens: str = os.getenv("SOC_AUTH_TOKENS", "")
    # Origin được gọi API từ trình duyệt khác origin (phân tách bằng dấu phẩy). Rỗng: chỉ same-origin.
    cors_origins: str = os.getenv("SOC_CORS_ORIGINS", "")
    # /docs, /redoc, /openapi.json (F1): "auto" (mặc định) chỉ bật khi SOC_AUTH_MODE=dev-open
    # (môi trường phát triển cục bộ); "true" bật, "false" tắt tường minh. Giá trị khác -> tắt.
    # RUNBOOK mục 6: ngoài dev chỉ /health, /ready, / và /api/v1/session công khai.
    expose_api_docs: str = os.getenv("SOC_EXPOSE_API_DOCS", "auto").strip().lower()

    # Versions & Contracts
    schema_version: str = "1.0.0"
    model_version: str = os.getenv("SOC_MODEL_VERSION", "v0.1.0-baseline-mock")
    preprocessing_version: str = os.getenv("SOC_PREPROCESSING_VERSION", "v0.1.0-unsw-mock")
    # Rỗng -> PolicyEngine dùng version mặc định của mode (đều là development, chưa nghiệm thu).
    policy_version: str = os.getenv("SOC_POLICY_VERSION", "")

    # Adapter ML: "mock" (mặc định, xác định cho tests) hoặc "bundle" (ml.adapter.PredictionAdapter của B).
    ml_adapter: str = os.getenv("SOC_ML_ADAPTER", "mock").strip().lower()
    ml_bundle_dir: str = os.getenv("SOC_ML_BUNDLE_DIR", "ml/bundle").strip()
    ml_threshold_override: str = os.getenv("SOC_ML_THRESHOLD_OVERRIDE", "").strip()
    # Registry model của B (chỉ đọc). Có SOC_ML_THRESHOLD_OVERRIDE thì bundle đang nạp phải khớp mục
    # registry mà ngưỡng đó thuộc về, lệch thì /ready 503 và event Unscored (services/ml_serving_guard.py).
    ml_registry_path: str = os.getenv("SOC_ML_REGISTRY_PATH", "ml/registry/models.v1.json").strip()
    # Policy: "mock-score-bands" (ngưỡng mock bên dưới) hoặc "binary-review"
    # (binary=0 -> Not flagged, binary=1 -> Review Required/Medium; High chưa bật).
    policy_mode: str = os.getenv("SOC_POLICY_MODE", "mock-score-bands").strip().lower()
    # JSON Schema Event của A, kiểm trước khi ghi state/inference. Mặc định: profile development
    # UNSW v2 của A (chưa phải contract đã khóa, DEC02 open). Đặt rỗng chỉ còn kiểm cấu trúc
    # (tests mock); file đã cấu hình mà không đọc được -> ingest bị từ chối 503 (fail closed).
    event_schema_path: str = os.getenv(
        "SOC_EVENT_SCHEMA_PATH", "data/fixtures/unsw-v2-development/runtime/event.schema.json"
    )

    # Priority thresholds (FR-03): CHỈ cho mode mock-score-bands.
    # Không phải ngưỡng validation: shared/policy.v1.yaml còn để unresolved.
    threshold_critical: float = float(os.getenv("SOC_THRESHOLD_CRITICAL", "0.90"))
    threshold_high: float = float(os.getenv("SOC_THRESHOLD_HIGH", "0.75"))
    threshold_medium: float = float(os.getenv("SOC_THRESHOLD_MEDIUM", "0.45"))
    threshold_low: float = float(os.getenv("SOC_THRESHOLD_LOW", "0.20"))

    # Mock latency & flags
    auto_dispatch_brief: bool = os.getenv("SOC_AUTO_DISPATCH_BRIEF", "true").lower() in ("1", "true", "yes")
    # Worker brief: "mock" (mặc định, tests v0.1), "stub" (BriefWorker D + retrieval thật, generator
    # xác định), "gemini" (BriefWorker D + LLM thật; provider theo LLM_PROVIDER của D: gemini mặc định,
    # openrouter, gemini_then_openrouter; thiếu key -> failure ERR_LLM_CONFIG, không fallback stub), "disabled".
    brief_worker: str = os.getenv("SOC_BRIEF_WORKER", "mock").strip().lower()
    # Chạy worker stub/gemini nền để request ingest không chờ LLM; tắt (false) chỉ cho tests.
    brief_async: bool = os.getenv("SOC_BRIEF_ASYNC", "true").lower() in ("1", "true", "yes")
    # Hàng đợi brief bền trong SQLite (issue #32). Giá trị development; DEC05
    # (timeout/retry/API budget) còn open nên CHƯA phải cấu hình đã khóa.
    brief_workers: int = int(os.getenv("SOC_BRIEF_WORKERS", "2"))
    brief_max_attempts: int = int(os.getenv("SOC_BRIEF_MAX_ATTEMPTS", "2"))
    # Lease phải lớn hơn thời gian tối đa một lần generate: GeminiGenerator của D giới hạn mọi lần
    # thử + backoff trong D_LLM_TOTAL_DEADLINE_SECONDS (mặc định 60 s, llm/config.py chặn tối đa
    # 120 s); 240 s chừa biên cho retrieval/ghi kết quả. Lease ngắn hơn làm worker khác nhận lại job
    # và gọi LLM lần nữa.
    # LLM_PROVIDER=gemini_then_openrouter: deadline Gemini (<= 120 s) + backoff (<= 1,5 s)
    # + một lần OpenRouter (<= 60 s) <= 182 s, vẫn dưới lease mặc định.
    brief_lease_s: float = float(os.getenv("SOC_BRIEF_LEASE_S", "240"))
    brief_deadline_s: float = float(os.getenv("SOC_BRIEF_DEADLINE_S", "900"))
    brief_retry_backoff_s: float = float(os.getenv("SOC_BRIEF_RETRY_BACKOFF_S", "5"))
    # Backpressure: >= số job queued/leased này thì alert mới vẫn được ghi, brief failed
    # ERR_QUEUE_FULL (không từ chối ingest). 0 = không giới hạn.
    brief_queue_max: int = int(os.getenv("SOC_BRIEF_QUEUE_MAX", "1000"))
    # Wiring D BudgetTracker & JsonlTelemetrySink (C_INTEGRATION_CHECKLIST.md).
    # Rỗng = không giới hạn/không ghi file (giữ hành vi mặc định cho tests cũ).
    brief_max_calls: Optional[int] = (
        int(os.getenv("SOC_LLM_MAX_CALLS", "").strip())
        if os.getenv("SOC_LLM_MAX_CALLS", "").strip()
        else None
    )
    brief_telemetry_path: str = os.getenv("SOC_LLM_TELEMETRY_PATH", "").strip()

    # Giới hạn request ingest (issue #36). Body lớn hơn -> 413; batch dài hơn -> 413.
    max_body_bytes: int = int(os.getenv("SOC_MAX_BODY_BYTES", str(1024 * 1024)))
    max_batch_events: int = int(os.getenv("SOC_MAX_BATCH_EVENTS", "500"))
    # Giới hạn tốc độ theo principal cho POST /api/v1/events (event/giây, cửa sổ 1 s, trong
    # process). 0 = tắt. Mặc định 0: simulator A chạy 200 event/s; bật khi đã chốt DEC05.
    ingest_rate_per_s: int = int(os.getenv("SOC_INGEST_RATE_PER_S", "0"))

    # File trạng thái monitor theo lô (monitor-status.v1, producer A). Rỗng = chưa cấu hình: /metrics chỉ có
    # soc_monitor_status_available 0. Chỉ đọc; backend không chạy monitor.
    monitor_status_path: str = os.getenv("SOC_MONITOR_STATUS_PATH", "").strip()
    # Tuổi lần chạy monitor (giây) mà quá thì detector_health.stale = true (banner "số liệu đã cũ"). Mặc định
    # 93600 (26 giờ) cho monitor theo lô hằng ngày; compose đặt 900 (3 x SOC_MONITOR_EVERY_S mặc định của service
    # monitor), khớp SocMonitorStale trong deployment/monitoring/alerts.yml.
    monitor_stale_after_s: int = int(os.getenv("SOC_MONITOR_STALE_AFTER_S", "93600"))
    # Link runbook chế độ suy giảm hiện trên banner UI khi monitor báo degraded (F13). Mặc định trỏ mục
    # "Sức khỏe model" của deployment/RUNBOOK.md trên GitHub; đặt URL nội bộ nếu demo không có mạng.
    degraded_runbook_url: str = os.getenv(
        "SOC_DEGRADED_RUNBOOK_URL",
        "https://github.com/LongSei/SOC/blob/main/deployment/RUNBOOK.md#sức-khỏe-model-monitor-drift-theo-lô",
    ).strip()


_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off")
API_DOCS_VALUES = _TRUE + _FALSE + ("auto", "")


def api_docs_enabled(cfg: "Settings") -> bool:
    """Có mount /docs, /redoc, /openapi.json không (xem ``expose_api_docs``).

    "auto"/rỗng: chỉ khi SOC_AUTH_MODE=dev-open. Giá trị không nhận ra -> False (fail closed).
    """
    value = (cfg.expose_api_docs or "auto").strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    if value == "auto":
        return cfg.auth_mode.strip().lower() == "dev-open"
    return False


settings = Settings()
