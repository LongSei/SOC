import math

import pytest

from ml.policy import PolicyValidationError, classify_score, validate_policy


def approved_policy(review_operator=">=", high_operator=">="):
    return {
        "status": "approved",
        "policy_version": "test-policy-1",
        "score_direction": "higher_is_riskier",
        "threshold_source": {
            "split": "validation",
            "report_id": "validation-run-1",
            "report_sha256": "a" * 64,
        },
        "boundaries": {
            "review_required": {"value": 0.4, "operator": review_operator},
            "high_priority": {"value": 0.8, "operator": high_operator},
        },
        "compatibility": {
            "prediction_contract_version": "1.0.0",
            "model_version": "model-1",
            "preprocessing_version": "prep-1",
            "model_feature_schema_sha256": "b" * 64,
            "bundle_manifest_sha256": "c" * 64,
        },
    }


def test_policy_maps_three_states_and_inclusive_boundaries():
    policy = approved_policy(">=", ">=")
    assert classify_score(0.3999, policy)["state"] == "Not flagged"
    assert classify_score(0.4, policy)["state"] == "Review Required"
    assert classify_score(0.7999, policy)["state"] == "Review Required"
    assert classify_score(0.8, policy)["state"] == "High Priority"


def test_exclusive_high_boundary_keeps_exact_boundary_in_review():
    policy = approved_policy(">=", ">")
    assert classify_score(0.8, policy)["state"] == "Review Required"
    assert classify_score(0.8001, policy)["state"] == "High Priority"


@pytest.mark.parametrize("score", [None, float("nan"), float("inf"), -0.1, 1.1, True, "0.5"])
def test_invalid_or_unscored_never_becomes_not_flagged(score):
    result = classify_score(score, approved_policy())
    assert result["status"] == "error"
    assert result["state"] == "Unscored"
    assert result["classification"] is None
    assert result["error_code"] == "INVALID_OR_UNSCORED_SCORE"


def test_proposed_policy_cannot_be_used_at_runtime():
    policy = approved_policy()
    policy["status"] = "proposed"
    with pytest.raises(PolicyValidationError, match="not approved"):
        classify_score(0.1, policy)


def test_missing_threshold_source_or_boundary_is_rejected():
    policy = approved_policy()
    policy["threshold_source"]["report_sha256"] = None
    with pytest.raises(PolicyValidationError, match="SHA-256"):
        validate_policy(policy)

    policy = approved_policy()
    policy["boundaries"]["high_priority"]["operator"] = None
    with pytest.raises(PolicyValidationError, match="operator"):
        validate_policy(policy)


def test_inverted_thresholds_are_rejected():
    policy = approved_policy()
    policy["boundaries"]["review_required"]["value"] = 0.9
    with pytest.raises(PolicyValidationError, match="must be <="):
        validate_policy(policy)


def test_missing_compatibility_fields_are_rejected():
    policy = approved_policy()
    policy["compatibility"]["model_version"] = None
    with pytest.raises(PolicyValidationError, match="compatibility manifest is incomplete"):
        validate_policy(policy)


def test_threshold_outside_score_range_is_rejected():
    policy = approved_policy()
    policy["boundaries"]["high_priority"]["value"] = 1.5
    with pytest.raises(PolicyValidationError, match=r"thresholds must be in \[0,1\]"):
        validate_policy(policy)
