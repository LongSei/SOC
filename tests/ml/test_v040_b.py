import numpy as np
import pytest

from ml.analyze_v040_errors import compute_metrics, category_breakdown, error_frame


def test_compute_metrics_counts_and_f_scores():
    result = compute_metrics(
        labels=[0, 0, 1, 1],
        scores=[0.9, 0.1, 0.4, 0.8],
        threshold=0.5,
    )

    assert result["tp"] == 1
    assert result["fp"] == 1
    assert result["tn"] == 1
    assert result["fn"] == 1
    assert result["precision"] == pytest.approx(0.5)
    assert result["recall"] == pytest.approx(0.5)
    assert result["fpr"] == pytest.approx(0.5)
    assert result["f1"] == pytest.approx(0.5)
    assert result["f2"] == pytest.approx(0.5)
    assert 0 <= result["average_precision"] <= 1
    assert 0 <= result["pr_auc_trapezoid"] <= 1


def test_category_breakdown_separates_normal_and_attack_categories():
    result = category_breakdown(
        labels=[0, 0, 1, 1],
        scores=[0.8, 0.1, 0.2, 0.9],
        categories=["", "Normal", "Analysis", "Worms"],
        threshold=0.5,
    )

    by_name = {row["attack_cat"]: row for row in result}

    assert by_name["Normal"]["samples"] == 2
    assert by_name["Normal"]["false_positives"] == 1
    assert by_name["Analysis"]["false_negatives"] == 1
    assert by_name["Analysis"]["recall"] == 0.0
    assert by_name["Worms"]["recall"] == 1.0


def test_category_breakdown_keeps_missing_attack_category_explicit():
    result = category_breakdown(
        labels=[0, 1],
        scores=[0.1, 0.2],
        categories=["", ""],
        threshold=0.5,
    )

    by_name = {row["attack_cat"]: row for row in result}
    assert "Normal" in by_name
    assert "MISSING_ATTACK_CATEGORY" in by_name


def test_error_frame_exports_record_ids_and_error_types():
    frame = error_frame(
        ids=["fp-1", "tn-1", "fn-1", "tp-1"],
        labels=[0, 0, 1, 1],
        scores=[0.9, 0.1, 0.2, 0.8],
        categories=["", "Normal", "Analysis", "Worms"],
        threshold=0.5,
    )

    assert set(frame["record_id"]) == {"fp-1", "fn-1"}
    assert set(frame["error_type"]) == {"false_positive", "false_negative"}


def test_compute_metrics_rejects_invalid_scores():
    with pytest.raises(ValueError, match="finite"):
        compute_metrics([0, 1], [0.2, np.nan], 0.5)


def test_compute_metrics_rejects_one_class_only():
    with pytest.raises(ValueError, match="both binary classes"):
        compute_metrics([0, 0], [0.1, 0.2], 0.5)
