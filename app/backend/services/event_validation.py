"""Kiểm Event trước khi ghi state hoặc gọi ML (Component C, issue #14).

Hai lớp, đều chạy TRƯỚC ``save_event``/inference:

1. Kiểm cấu trúc luôn bật (không phụ thuộc profile):
   - ``features`` không rỗng, giá trị là số hữu hạn hoặc chuỗi (không bool, object, list,
     NaN/Inf); khóa nhãn (``label``/``attack_cat``/``ground_truth``/``target``) bị cấm ở MỌI
     độ sâu và không phân biệt hoa thường.
   - ``schema_version`` thuộc major được hỗ trợ (1.x.y).
   - ``replay_timestamp`` nếu có phải là RFC 3339 có múi giờ và parse được.
2. Profile JSON Schema của producer A (mặc định: fixture development UNSW v2) kiểm allowlist,
   kiểu và miền giá trị feature. Đây là profile development, CHƯA phải contract đã khóa
   (DEC02 còn open). File cấu hình không đọc được -> fail closed (503), không bỏ qua kiểm.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.backend.core.config import settings

FORBIDDEN_KEYS = frozenset({"label", "attack_cat", "ground_truth", "target"})
SUPPORTED_EVENT_SCHEMA = re.compile(r"1\.[0-9]+\.[0-9]+")
RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
MAX_FEATURES = 256
MAX_FEATURE_KEY = 64
MAX_STRING_VALUE = 256
MAX_ERRORS = 8
REPO_ROOT = Path(__file__).resolve().parents[3]


class InvalidEventError(Exception):
    """Event không hợp lệ; bị từ chối (422) trước khi ghi state hoặc gọi inference."""

    def __init__(self, errors: List[dict]):
        super().__init__("INVALID_EVENT")
        self.errors = errors


class EventSchemaUnavailable(Exception):
    """Profile schema đã cấu hình nhưng không đọc được: từ chối ingest (503), không bỏ qua kiểm."""


def is_rfc3339(value: Any) -> bool:
    if not isinstance(value, str) or not RFC3339.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value.upper().replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def forbidden_paths(value: Any, path: List[str]) -> List[List[str]]:
    found: List[List[str]] = []
    if isinstance(value, dict):
        for key, child in value.items():
            here = path + [str(key)]
            if str(key).lower() in FORBIDDEN_KEYS:
                found.append(here)
            found.extend(forbidden_paths(child, here))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(forbidden_paths(child, path + [str(index)]))
    return found


def structural_errors(payload: Dict[str, Any]) -> List[dict]:
    errors: List[dict] = []
    for path in forbidden_paths(payload, []):
        errors.append({"path": path, "rule": "forbidden_label_key"})

    version = payload.get("schema_version")
    if not isinstance(version, str) or not SUPPORTED_EVENT_SCHEMA.fullmatch(version):
        errors.append({"path": ["schema_version"], "rule": "unsupported_schema_version"})

    timestamp = payload.get("replay_timestamp")
    if timestamp is not None and not is_rfc3339(timestamp):
        errors.append({"path": ["replay_timestamp"], "rule": "format"})

    features = payload.get("features")
    if not isinstance(features, dict) or not features:
        errors.append({"path": ["features"], "rule": "non_empty_object"})
        return errors
    if len(features) > MAX_FEATURES:
        errors.append({"path": ["features"], "rule": "max_properties"})
    for key, value in features.items():
        where = ["features", str(key)]
        if not key or len(key) > MAX_FEATURE_KEY:
            errors.append({"path": where, "rule": "feature_name"})
        if value is None:
            continue  # nullability theo profile schema (DEC02 chưa chốt)
        if isinstance(value, bool) or isinstance(value, (dict, list)):
            errors.append({"path": where, "rule": "scalar_type"})
        elif isinstance(value, float) and not math.isfinite(value):
            errors.append({"path": where, "rule": "finite_number"})
        elif isinstance(value, str) and len(value) > MAX_STRING_VALUE:
            errors.append({"path": where, "rule": "max_length"})
        elif not isinstance(value, (int, float, str)):
            errors.append({"path": where, "rule": "scalar_type"})
    return errors


def resolve_schema_path(raw: str) -> Optional[Path]:
    """Đường dẫn tương đối: thử thư mục làm việc rồi root repo. Rỗng -> profile tắt."""
    if not raw:
        return None
    path = Path(raw)
    if path.is_absolute():
        return path
    for base in (Path.cwd(), REPO_ROOT):
        if (base / path).is_file():
            return base / path
    return REPO_ROOT / path


@lru_cache(maxsize=4)
def _load_validator(path: str):
    from jsonschema import Draft202012Validator, FormatChecker

    formats = FormatChecker()

    @formats.checks("date-time", raises=ValueError)
    def _datetime(value):  # noqa: ANN001 - chữ ký do jsonschema quy định
        return not isinstance(value, str) or is_rfc3339(value)

    schema = json.loads(Path(path).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=formats)


def profile_status() -> Dict[str, Any]:
    path = resolve_schema_path(settings.event_schema_path)
    if path is None:
        return {"profile": "structural-only", "schema_path": None, "available": True}
    try:
        _load_validator(str(path))
        available = True
    except Exception:
        available = False
    return {"profile": "json-schema", "schema_path": settings.event_schema_path, "available": available}


def validate_event_payload(payload: Dict[str, Any]) -> None:
    """Ném InvalidEventError/EventSchemaUnavailable; không ghi state, không gọi ML."""
    errors = structural_errors(payload)
    path = resolve_schema_path(settings.event_schema_path)
    if path is not None:
        try:
            validator = _load_validator(str(path))
        except Exception as exc:
            raise EventSchemaUnavailable(type(exc).__name__) from None
        schema_errors = sorted(validator.iter_errors(payload), key=lambda e: str(list(e.absolute_path)))
        seen = {(tuple(e["path"]), e["rule"]) for e in errors}
        for err in schema_errors:
            item = {"path": [str(p) for p in err.absolute_path], "rule": err.validator}
            if (tuple(item["path"]), item["rule"]) not in seen:
                errors.append(item)
    if errors:
        raise InvalidEventError(errors[:MAX_ERRORS])
