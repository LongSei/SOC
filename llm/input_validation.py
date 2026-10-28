"""Kiểm tra đầu vào trước retrieval/LLM; dùng lại contract hiện tại của C."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.backend.models.contracts import BriefJob, PriorityLevel


class UnsafeJobError(ValueError):
    """Job không đáp ứng ràng buộc đầu vào của consumer D."""


FORBIDDEN_KEYS = frozenset({"label", "attack_cat", "ground_truth", "target"})


def _check_keys(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).strip().casefold() in FORBIDDEN_KEYS:
                # Không đưa giá trị evidence vào thông báo lỗi/log.
                raise UnsafeJobError("Job chứa trường nhãn bị cấm; không được gửi LLM.")
            _check_keys(child)
    elif isinstance(value, list):
        for child in value:
            _check_keys(child)


def validate_job(payload: dict[str, Any]) -> BriefJob:
    """Không sửa payload; reject nhãn, ID rỗng và ID evidence không khớp.

    Kiểm tra này không thay feature allowlist chung hoặc bảo vệ backend C.
    """
    _check_keys(payload)
    job = BriefJob.model_validate(payload)
    for name in ("job_id", "run_id", "event_id", "alert_id"):
        if not getattr(job, name).strip():
            raise UnsafeJobError(f"Thiếu ID hợp lệ: {name}.")
    if job.priority not in {item.value for item in PriorityLevel}:
        raise UnsafeJobError("Priority không thuộc enum hiện tại của C.")
    for name in ("run_id", "event_id"):
        if name in job.allowed_evidence and job.allowed_evidence[name] != getattr(job, name):
            raise UnsafeJobError(f"ID evidence không khớp: {name}.")
    # Reject NaN/Infinity và dữ liệu không serialize được trước khi tạo prompt.
    try:
        json.dumps(job.model_dump(), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise UnsafeJobError("Job không phải dữ liệu JSON hữu hạn hợp lệ.") from exc
    return job


def load_job(path: str | Path) -> BriefJob:
    return validate_job(json.loads(Path(path).read_text(encoding="utf-8")))
