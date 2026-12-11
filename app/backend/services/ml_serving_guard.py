"""Kiểm cặp (bundle, ngưỡng) mà backend C đang phục vụ, trước khi coi là sẵn sàng.

Hai lỗi cấu hình đã gặp khi review #165:

- ``SOC_ML_THRESHOLD_OVERRIDE`` tách rời bundle: đặt ``SOC_ML_BUNDLE_DIR=ml/bundle`` mà quên đổi
  override thì bundle cũ chạy ở t_R của DEC04 (0,617) thay vì 0,85 của nó, ``/ready`` vẫn 200.
- Bundle chưa có ngưỡng trong metadata (DEC04) và override rỗng: adapter B nạp được nhưng mọi
  event là Unscored ``THRESHOLD_NOT_CONFIGURED``, ``/ready`` vẫn 200.

Luật (vùng C, chỉ đọc registry của B ``ml/registry/models.v1.json``):

1. Adapter phải có ngưỡng (từ override hoặc metadata bundle). Không có -> ``THRESHOLD_NOT_CONFIGURED``.
2. Có override thì ngưỡng đó phải thuộc một mục registry khớp bundle đang nạp: cùng
   ``model_version``, sha256 của ``manifest.json`` và ``stage == production``. Không khớp bundle/ngưỡng hoặc
   stage không phải production -> từ chối phục vụ; không đọc được registry ->
   ``THRESHOLD_OVERRIDE_REGISTRY_UNAVAILABLE`` (fail closed).
3. Không override: dùng ngưỡng của chính bundle (metadata), không cần registry.

Mã lỗi (không chứa đường dẫn/version) được trả công khai ở ``/ready``; chi tiết ở log và
``/api/v1/status`` (cần quyền reader).
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[3]

THRESHOLD_NOT_CONFIGURED = "THRESHOLD_NOT_CONFIGURED"
OVERRIDE_REGISTRY_MISMATCH = "THRESHOLD_OVERRIDE_REGISTRY_MISMATCH"
OVERRIDE_REGISTRY_UNAVAILABLE = "THRESHOLD_OVERRIDE_REGISTRY_UNAVAILABLE"
MODEL_NOT_PRODUCTION = "MODEL_NOT_PRODUCTION"
ML_ADAPTER_LOAD_FAILED = "ML_ADAPTER_LOAD_FAILED"

# Ngưỡng registry ghi đủ chữ số (0.8500000000000002); người vận hành gõ 0.85 vẫn là cùng ngưỡng.
THRESHOLD_ABS_TOL = 1e-9


@dataclass(frozen=True)
class ServingCheck:
    ok: bool
    code: Optional[str] = None
    detail: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "code": self.code, **self.detail}


def resolve_repo_path(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else REPO_ROOT / path


def _manifest_sha256(bundle_dir: Any) -> Optional[str]:
    if bundle_dir is None:
        return None
    try:
        return hashlib.sha256((Path(bundle_dir) / "manifest.json").read_bytes()).hexdigest()
    except OSError:
        return None


def _load_registry(registry_path: Path) -> List[Dict[str, Any]]:
    data = json.loads(registry_path.read_text(encoding="utf-8"))
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        raise ValueError("registry has no models list")
    return [m for m in models if isinstance(m, dict)]


def _same_threshold(a: Any, b: Any) -> bool:
    try:
        return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=THRESHOLD_ABS_TOL)
    except (TypeError, ValueError):
        return False


def check_serving(adapter: Any, threshold_override: Optional[float], registry_path: Path) -> ServingCheck:
    """Kiểm adapter B đã nạp (``ml.adapter.PredictionAdapter``) theo luật ở đầu module."""
    model_version = getattr(adapter, "model_version", None)
    threshold = getattr(adapter, "threshold", None)
    detail: Dict[str, Any] = {
        "model_version": model_version,
        "threshold": threshold,
        "threshold_source": getattr(adapter, "threshold_source", None),
    }
    if threshold is None:
        return ServingCheck(False, THRESHOLD_NOT_CONFIGURED, detail)
    if threshold_override is None:
        return ServingCheck(True, None, detail)

    try:
        models = _load_registry(registry_path)
    except (OSError, ValueError) as exc:
        return ServingCheck(False, OVERRIDE_REGISTRY_UNAVAILABLE, {**detail, "registry_error": type(exc).__name__})

    manifest_sha = _manifest_sha256(getattr(adapter, "bundle_dir", None))
    owners = [m for m in models if m.get("threshold") is not None
              and _same_threshold(m.get("threshold"), threshold_override)]
    detail = {**detail, "manifest_sha256": manifest_sha,
              "registry_entries_for_threshold": [m.get("model_version") for m in owners]}
    for entry in owners:
        if entry.get("model_version") != model_version:
            continue
        expected_sha = entry.get("manifest_sha256")
        # Registry override chỉ được chấp nhận khi registry ghim một SHA-256 hợp lệ.
        # Thiếu hash, hash rỗng/sai định dạng hoặc bundle không đọc được manifest đều fail closed.
        if (
            not isinstance(expected_sha, str)
            or len(expected_sha) != 64
            or any(char not in "0123456789abcdefABCDEF" for char in expected_sha)
            or expected_sha.lower() != manifest_sha
        ):
            continue
        if entry.get("stage") != "production":
            return ServingCheck(False, MODEL_NOT_PRODUCTION, {**detail, "registry_stage": entry.get("stage")})
        return ServingCheck(True, None, {**detail, "registry_model_version": entry.get("model_version"),
                                         "registry_stage": entry.get("stage")})
    return ServingCheck(False, OVERRIDE_REGISTRY_MISMATCH, detail)
