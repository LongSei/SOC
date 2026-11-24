"""Strict validation and application of a DEC04-approved three-level policy.

A proposed policy cannot be used for runtime classification. Threshold values,
score direction and boundary operators must be explicitly approved and pinned
back to a validation report.
"""
from __future__ import annotations

import math
from typing import Any

POLICY_STATES = ("Not flagged", "Review Required", "High Priority")
OPERATORS = {">", ">=", "<", "<="}


class PolicyValidationError(ValueError):
    """Policy is incomplete, inconsistent, or not approved for runtime use."""


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PolicyValidationError(f"{field} must be a finite number")
    value = float(value)
    if not math.isfinite(value):
        raise PolicyValidationError(f"{field} must be a finite number")
    return value


def validate_policy(policy: dict[str, Any], *, require_approved: bool = True) -> None:
    if not isinstance(policy, dict):
        raise PolicyValidationError("Policy must be an object")
    if require_approved and policy.get("status") != "approved":
        raise PolicyValidationError("Policy is not approved; DEC04 must be confirmed before use")
    if not isinstance(policy.get("policy_version"), str) or not policy["policy_version"].strip():
        raise PolicyValidationError("policy_version is required")
    if policy.get("score_direction") not in {"higher_is_riskier", "lower_is_riskier"}:
        raise PolicyValidationError("score_direction must be explicitly approved")
    source = policy.get("threshold_source")
    if not isinstance(source, dict) or source.get("split") != "validation":
        raise PolicyValidationError("Threshold source must be a validation report")
    report_hash = source.get("report_sha256")
    if not source.get("report_id") or not isinstance(report_hash, str) or len(report_hash) != 64 or any(c not in "0123456789abcdef" for c in report_hash):
        raise PolicyValidationError("Validation report ID and SHA-256 are required")
    boundaries = policy.get("boundaries")
    if not isinstance(boundaries, dict):
        raise PolicyValidationError("boundaries are required")
    review = boundaries.get("review_required")
    high = boundaries.get("high_priority")
    for name, boundary in (("review_required", review), ("high_priority", high)):
        if not isinstance(boundary, dict):
            raise PolicyValidationError(f"{name} boundary is required")
        _number(boundary.get("value"), f"{name}.value")
        if boundary.get("operator") not in OPERATORS:
            raise PolicyValidationError(f"{name}.operator must declare boundary inclusivity")
    review_value = float(review["value"])
    high_value = float(high["value"])
    if not 0.0 <= review_value <= 1.0 or not 0.0 <= high_value <= 1.0:
        raise PolicyValidationError("Policy thresholds must be in [0,1]")
    if policy["score_direction"] == "higher_is_riskier":
        if review_value > high_value:
            raise PolicyValidationError("review_required threshold must be <= high_priority threshold")
        if review["operator"] not in {">", ">="} or high["operator"] not in {">", ">="}:
            raise PolicyValidationError("Higher-risk score boundaries must use > or >=")
    else:
        if review_value < high_value:
            raise PolicyValidationError("review_required threshold must be >= high_priority threshold")
        if review["operator"] not in {"<", "<="} or high["operator"] not in {"<", "<="}:
            raise PolicyValidationError("Lower-risk score boundaries must use < or <=")
    compatibility = policy.get("compatibility")
    if not isinstance(compatibility, dict):
        raise PolicyValidationError("compatibility manifest is required")
    required_compatibility_fields = (
        "prediction_contract_version", "model_version", "preprocessing_version",
        "model_feature_schema_sha256", "bundle_manifest_sha256",
    )
    if any(not compatibility.get(field) for field in required_compatibility_fields):
        raise PolicyValidationError("compatibility manifest is incomplete")
    for field in ("model_feature_schema_sha256", "bundle_manifest_sha256"):
        digest = compatibility[field]
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise PolicyValidationError(f"compatibility.{field} must be a SHA-256")


def _passes(value: float, boundary: dict[str, Any]) -> bool:
    threshold = float(boundary["value"])
    operator = boundary["operator"]
    if operator == ">=":
        return value >= threshold
    if operator == ">":
        return value > threshold
    if operator == "<=":
        return value <= threshold
    if operator == "<":
        return value < threshold
    raise PolicyValidationError(f"Unsupported boundary operator: {operator}")


def classify_score(score: Any, policy: dict[str, Any]) -> dict[str, Any]:
    """Return an explicit policy result; invalid/unscored never becomes Normal."""
    validate_policy(policy, require_approved=True)
    if score is None or isinstance(score, bool) or not isinstance(score, (int, float)):
        return {"status": "error", "state": "Unscored", "classification": None,
                "error_code": "INVALID_OR_UNSCORED_SCORE"}
    value = float(score)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        return {"status": "error", "state": "Unscored", "classification": None,
                "error_code": "INVALID_OR_UNSCORED_SCORE"}
    boundaries = policy["boundaries"]
    if _passes(value, boundaries["high_priority"]):
        state = "High Priority"
    elif _passes(value, boundaries["review_required"]):
        state = "Review Required"
    else:
        state = "Not flagged"
    return {"status": "success", "state": state, "classification": state, "error_code": None,
            "policy_version": policy["policy_version"]}
