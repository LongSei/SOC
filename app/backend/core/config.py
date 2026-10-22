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
    data_dir: Path = Path(os.getenv("SOC_DATA_DIR", "./data"))

    # Security & Access Keys (FR-10)
    api_key: str = os.getenv("SOC_API_KEY", "")
    ingest_api_key: str = os.getenv("SOC_INGEST_API_KEY", "")

    # Versions & Contracts
    schema_version: str = "1.0.0"
    model_version: str = os.getenv("SOC_MODEL_VERSION", "v0.1.0-baseline-mock")
    preprocessing_version: str = os.getenv("SOC_PREPROCESSING_VERSION", "v0.1.0-unsw-mock")
    policy_version: str = os.getenv("SOC_POLICY_VERSION", "1.0.0")

    # Priority thresholds (FR-03)
    threshold_critical: float = float(os.getenv("SOC_THRESHOLD_CRITICAL", "0.90"))
    threshold_high: float = float(os.getenv("SOC_THRESHOLD_HIGH", "0.75"))
    threshold_medium: float = float(os.getenv("SOC_THRESHOLD_MEDIUM", "0.45"))
    threshold_low: float = float(os.getenv("SOC_THRESHOLD_LOW", "0.20"))

    # Mock latency & flags
    auto_dispatch_brief: bool = os.getenv("SOC_AUTO_DISPATCH_BRIEF", "true").lower() in ("1", "true", "yes")


settings = Settings()
