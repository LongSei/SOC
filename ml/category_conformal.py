"""Split conformal prediction sets for the Tier-2 attack-category model.

Opt-in only. The default Tier-2 top-1 path in ``ml.attack_category`` is not
changed. Protocol: ``ml/experiments/v1.0.0-B-tier2-conformal.prereg.json``.

Two non-conformity scores are supported on the raw (uncalibrated)
``predict_proba`` output:

* LAC: ``s(x, y) = 1 - p_y``; set ``{j : 1 - p_j <= q_hat}``.
* APS (deterministic): ``s(x, y) = sum_{k: p_k > p_y} p_k + p_y``;
  set ``{j : s(x, j) <= q_hat}``.

The guarantee is marginal coverage over the calibration population only
(Tier-1 flagged true attacks); it is not per category and says nothing about
benign rows routed to Tier-2 by a Tier-1 false positive.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

METHODS = ("LAC", "APS")
CONFORMAL_FORMAT_VERSION = 1
CONFORMAL_ARTIFACT = "conformal.json"
Z_95 = 1.959963984540054


def _check_probabilities(probabilities: np.ndarray) -> np.ndarray:
    probs = np.asarray(probabilities, dtype=float)
    if probs.ndim != 2 or probs.shape[1] < 2:
        raise ValueError("probabilities must be a 2-D array with at least two classes")
    if not np.isfinite(probs).all() or ((probs < 0) | (probs > 1)).any():
        raise ValueError("probabilities must be finite and lie in [0, 1]")
    return probs


def _check_method(method: str) -> str:
    if method not in METHODS:
        raise ValueError(f"Unknown conformal method: {method!r}")
    return method


def class_scores(probabilities: np.ndarray, method: str) -> np.ndarray:
    """Non-conformity score of every (row, class) pair."""
    probs = _check_probabilities(probabilities)
    if _check_method(method) == "LAC":
        return 1.0 - probs
    # APS: mass of classes strictly more likely than j, plus p_j. Ties share a score.
    greater = probs[:, None, :] > probs[:, :, None]  # [row, j, k]: p_k > p_j
    return np.einsum("rjk,rk->rj", greater.astype(float), probs) + probs


def true_class_scores(probabilities: np.ndarray, label_index: np.ndarray, method: str) -> np.ndarray:
    scores = class_scores(probabilities, method)
    idx = np.asarray(label_index)
    if idx.ndim != 1 or len(idx) != len(scores) or not np.issubdtype(idx.dtype, np.integer):
        raise ValueError("label_index must be a 1-D integer array aligned with probabilities")
    if ((idx < 0) | (idx >= scores.shape[1])).any():
        raise ValueError("label_index out of range")
    return scores[np.arange(len(idx)), idx]


def conformal_quantile(scores: np.ndarray, alpha: float) -> float:
    """k-th smallest score with k = ceil((n + 1)(1 - alpha)); +inf when k > n."""
    values = np.asarray(scores, dtype=float)
    if values.ndim != 1 or len(values) == 0 or not np.isfinite(values).all():
        raise ValueError("calibration scores must be a non-empty finite 1-D array")
    if isinstance(alpha, bool) or not 0 < float(alpha) < 1:
        raise ValueError("alpha must lie in (0, 1)")
    n = len(values)
    # Round before ceil so that e.g. 0.9 * 10 does not become 9.000000000000002.
    k = math.ceil(round((n + 1) * (1 - float(alpha)), 9))
    if k > n:
        return math.inf
    return float(np.sort(values)[k - 1])


def prediction_sets(probabilities: np.ndarray, method: str, q_hat: float) -> np.ndarray:
    """Boolean membership matrix [row, class]."""
    if isinstance(q_hat, bool) or not isinstance(q_hat, (int, float)) or math.isnan(q_hat):
        raise ValueError("q_hat must be a number")
    return class_scores(probabilities, method) <= float(q_hat)


def wilson_interval(successes: int, total: int, z: float = Z_95) -> list[float] | None:
    if total <= 0:
        return None
    rate = successes / total
    denominator = 1 + z * z / total
    centre = (rate + z * z / (2 * total)) / denominator
    half = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, centre - half), min(1.0, centre + half)]


def _mean_ci(values: np.ndarray) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {"mean": None, "ci95": None}
    mean = float(values.mean())
    sd = float(values.std(ddof=1)) if n > 1 else 0.0
    half = Z_95 * sd / math.sqrt(n)
    return {"mean": mean, "ci95": [mean - half, mean + half]}


def set_statistics(sets: np.ndarray, max_answer_set_size: int) -> dict[str, Any]:
    """Size statistics that do not need ground truth (also for benign rows)."""
    membership = np.asarray(sets, dtype=bool)
    sizes = membership.sum(axis=1)
    n = int(len(sizes))
    empty = int((sizes == 0).sum())
    too_large = int((sizes > max_answer_set_size).sum())
    singleton = int((sizes == 1).sum())
    return {
        "samples": n,
        "mean_set_size": _mean_ci(sizes.astype(float)),
        "set_size_histogram": {str(k): int((sizes == k).sum()) for k in range(membership.shape[1] + 1)},
        "singleton_count": singleton,
        "singleton_rate": singleton / n if n else None,
        "empty_count": empty,
        "empty_rate": empty / n if n else None,
        "too_large_count": too_large,
        "abstained_count": empty + too_large,
        "abstain_rate": (empty + too_large) / n if n else None,
        "answered_count": n - empty - too_large,
    }


def evaluate_sets(
    sets: np.ndarray, label_index: np.ndarray, classes: list[str], *,
    alpha: float, max_answer_set_size: int, top1_index: np.ndarray | None = None,
) -> dict[str, Any]:
    membership = np.asarray(sets, dtype=bool)
    idx = np.asarray(label_index, dtype=int)
    if membership.ndim != 2 or membership.shape != (len(idx), len(classes)):
        raise ValueError("sets/labels/classes do not align")
    rows = np.arange(len(idx))
    covered = membership[rows, idx] if len(idx) else np.zeros(0, dtype=bool)
    sizes = membership.sum(axis=1)
    answered = (sizes >= 1) & (sizes <= max_answer_set_size)
    singleton = sizes == 1
    n = int(len(idx))
    out = set_statistics(membership, max_answer_set_size)
    out.update({
        "target_coverage": 1 - float(alpha),
        "covered": int(covered.sum()),
        "coverage": float(covered.mean()) if n else None,
        "coverage_wilson_95": wilson_interval(int(covered.sum()), n),
        "coverage_among_answered": float(covered[answered].mean()) if answered.any() else None,
        "coverage_among_answered_wilson_95": wilson_interval(int(covered[answered].sum()), int(answered.sum())),
        "singleton_accuracy": float(covered[singleton].mean()) if singleton.any() else None,
        "singleton_accuracy_wilson_95": wilson_interval(int(covered[singleton].sum()), int(singleton.sum())),
    })
    if top1_index is not None:
        top1 = np.asarray(top1_index, dtype=int)
        correct = int((top1 == idx).sum())
        out["top1_accuracy_same_population"] = correct / n if n else None
        out["top1_accuracy_wilson_95"] = wilson_interval(correct, n)
    per_category = []
    for j, name in enumerate(classes):
        mask = idx == j
        support = int(mask.sum())
        hits = int(covered[mask].sum())
        bounds = wilson_interval(hits, support)
        per_category.append({
            "attack_category": name,
            "support": support,
            "covered": hits,
            "coverage": hits / support if support else None,
            "coverage_wilson_95": bounds,
            "mean_set_size": float(sizes[mask].mean()) if support else None,
            "singleton_rate": float(singleton[mask].mean()) if support else None,
            "abstain_rate": float((~answered[mask]).mean()) if support else None,
            "under_covered": bool(bounds is not None and bounds[1] < 1 - float(alpha)),
        })
    out["per_category"] = per_category
    return out


def acceptance(evaluation: dict[str, Any], n_classes: int) -> dict[str, Any]:
    """Pre-declared rule: Wilson upper >= 1 - alpha and mean-size upper CI <= K / 2."""
    target = evaluation["target_coverage"]
    wilson = evaluation["coverage_wilson_95"]
    size_ci = evaluation["mean_set_size"]["ci95"]
    size_limit = n_classes / 2
    a1 = wilson is not None and wilson[1] >= target
    a2 = size_ci is not None and size_ci[1] <= size_limit
    return {
        "A1_coverage": {"passed": bool(a1), "wilson_upper": wilson[1] if wilson else None, "target": target},
        "A2_set_size": {"passed": bool(a2), "mean_set_size_upper95": size_ci[1] if size_ci else None,
                        "limit": size_limit},
        "accepted": bool(a1 and a2),
        "under_covered_categories": [
            row["attack_category"] for row in evaluation["per_category"] if row["under_covered"]
        ],
    }


def config_key(method: str, alpha: float) -> str:
    return f"{_check_method(method)}@alpha={float(alpha):g}"


def validate_conformal_config(
    config: dict[str, Any], *, classes: list[str], model_sha256: str,
    tier1_dependency: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Validate conformal.json against the loaded bundle. Returns the selected entry or None."""
    if not isinstance(config, dict) or config.get("format_version") != CONFORMAL_FORMAT_VERSION:
        raise ValueError("Unsupported conformal.json format")
    if config.get("categories") != list(classes):
        raise ValueError("conformal.json categories differ from the Tier-2 model classes")
    if config.get("model_sha256") != model_sha256:
        raise ValueError("conformal.json was calibrated for a different model.joblib")
    if tier1_dependency is not None and config.get("tier1_dependency") != tier1_dependency:
        raise ValueError("conformal.json was calibrated with a different Tier-1 dependency")
    max_size = config.get("max_answer_set_size")
    if isinstance(max_size, bool) or not isinstance(max_size, int) or not 1 <= max_size <= len(classes):
        raise ValueError("max_answer_set_size must be an integer in [1, number of categories]")
    entries = config.get("configs")
    if not isinstance(entries, dict) or not entries:
        raise ValueError("conformal.json has no configs")
    for key, entry in entries.items():
        if not isinstance(entry, dict):
            raise ValueError(f"Invalid conformal config {key}")
        method, alpha, q_hat = entry.get("method"), entry.get("alpha"), entry.get("q_hat")
        _check_method(method)
        if isinstance(alpha, bool) or not isinstance(alpha, (int, float)) or not 0 < alpha < 1:
            raise ValueError(f"Invalid alpha in conformal config {key}")
        if key != config_key(method, alpha):
            raise ValueError(f"Conformal config key {key} does not match its method/alpha")
        upper = 1.0 if method == "LAC" else 1.0 + 1e-9
        if (
            isinstance(q_hat, bool) or not isinstance(q_hat, (int, float))
            or not math.isfinite(q_hat) or not 0 <= q_hat <= upper
        ):
            raise ValueError(f"q_hat must be finite and in range for conformal config {key}")
    selected = config.get("selected")
    if selected is None:
        return None
    if not isinstance(selected, str) or selected not in entries:
        raise ValueError("conformal.json selected config is not listed")
    return dict(entries[selected], key=selected, max_answer_set_size=max_size)
