"""Metrics validation; AP và PR-AUC hình thang là hai phép tính riêng."""
import math

import numpy as np
from sklearn.metrics import auc, average_precision_score, confusion_matrix, precision_recall_curve


def binary_metrics(labels, scores, threshold):
    y, score = np.asarray(labels), np.asarray(scores, dtype=float)
    if y.ndim != 1 or score.ndim != 1 or len(y) != len(score) or not len(y):
        raise ValueError("Expected nonempty aligned one-dimensional labels/scores")
    if not np.isin(y, [0, 1]).all() or not np.isfinite(score).all() or ((score < 0) | (score > 1)).any():
        raise ValueError("Expected binary labels and finite scores in [0,1]")
    if isinstance(threshold, bool) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("Invalid threshold")
    pred = score >= threshold
    tn, fp, fn, tp = map(int, confusion_matrix(y, pred, labels=[0, 1]).ravel())
    positive, negative = tp + fn, tn + fp
    pr_auc, ap = None, None
    if positive:
        precision, recall, _ = precision_recall_curve(y, score)
        ap = float(average_precision_score(y, score))
        pr_auc = float(auc(recall[::-1], precision[::-1]))
    return {
        "samples": len(y), "positive_samples": positive, "negative_samples": negative,
        "positive_prevalence": positive / len(y), "threshold": float(threshold),
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / positive if positive else None,
        "fpr": fp / negative if negative else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
        "f2": 5 * tp / (5 * tp + fp + 4 * fn) if 5 * tp + fp + 4 * fn else None,
        "average_precision": ap, "pr_auc_trapezoid": pr_auc,
        "confusion_matrix": {"TP": tp, "FP": fp, "TN": tn, "FN": fn},
    }


def attack_recall_slices(labels, predictions, categories):
    """attack_cat chỉ được dùng ở evaluator, không đưa vào inference."""
    y, pred, cat = np.asarray(labels), np.asarray(predictions), np.asarray(categories, dtype=str)
    if not (y.ndim == pred.ndim == cat.ndim == 1 and len(y) == len(pred) == len(cat)):
        raise ValueError("Slice inputs do not align")
    result = []
    for category in sorted(set(cat[y == 1])):
        mask = (y == 1) & (cat == category)
        n, hit = int(mask.sum()), int((pred[mask] == 1).sum())
        rate, z = hit / n, 1.959963984540054
        denominator = 1 + z * z / n
        centre = (rate + z * z / (2 * n)) / denominator
        half = z * math.sqrt(rate * (1 - rate) / n + z * z / (4 * n * n)) / denominator
        result.append({"attack_cat": category, "samples": n, "TP": hit, "FN": n - hit,
                       "recall": rate, "recall_wilson_95": [max(0.0, centre - half), min(1.0, centre + half)]})
    return result
