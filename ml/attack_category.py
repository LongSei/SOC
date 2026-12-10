"""Second-stage UNSW-NB15 attack-category classifier for SOC Component B.

The binary tier-1 model remains the sole gate. This module never changes its
threshold and never treats the tier-2 score as a calibrated probability.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from ml.features import transform_for_model
from ml.category_conformal import (
    CONFORMAL_ARTIFACT, prediction_sets, validate_conformal_config,
)

SCORE_TYPE = "uncalibrated_predict_proba"
EXPECTED_FEATURE_COUNT = 43
FORBIDDEN_FEATURES = {"srcip", "dstip", "stime", "ltime", "label", "attack_cat"}
REQUIRED_CHECKSUMMED_ARTIFACTS = ("model.joblib", "metadata.json")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validation_cohort(record_id: str) -> str:
    """Return the frozen A protocol cohort: even SHA256 -> V_A, odd -> V_B."""
    if not isinstance(record_id, str) or not record_id:
        raise ValueError("record_id must be a non-empty string")
    value = int(hashlib.sha256(record_id.encode("utf-8")).hexdigest(), 16)
    return "V_A" if value % 2 == 0 else "V_B"


def build_category_model(seed: int = 42, *, max_iter: int = 100):
    """Build the agreed first experiment: HGB, balanced classes, 43f inputs."""
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    if isinstance(max_iter, bool) or not isinstance(max_iter, int) or max_iter < 1:
        raise ValueError("max_iter must be a positive integer")
    from sklearn.ensemble import HistGradientBoostingClassifier

    return HistGradientBoostingClassifier(
        max_iter=max_iter,
        learning_rate=0.1,
        max_leaf_nodes=31,
        l2_regularization=0.0,
        random_state=seed,
        class_weight="balanced",
        categorical_features="from_dtype",
    )


def top1_predictions(model: Any, matrix: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Return top-1 labels and raw max predict_proba scores."""
    probabilities = np.asarray(model.predict_proba(matrix), dtype=float)
    classes = np.asarray(model.classes_)
    if probabilities.ndim != 2 or probabilities.shape != (len(matrix), len(classes)):
        raise ValueError("predict_proba returned an unexpected shape")
    if len(classes) < 2 or not np.isfinite(probabilities).all():
        raise ValueError("Category model returned invalid probabilities/classes")
    if ((probabilities < 0) | (probabilities > 1)).any():
        raise ValueError("Category scores must lie in [0, 1]")
    winners = np.argmax(probabilities, axis=1)
    return classes[winners].astype(str), probabilities[np.arange(len(winners)), winners]


def _wilson(successes: int, total: int, z: float = 1.959963984540054):
    if total <= 0:
        return None
    rate = successes / total
    denominator = 1 + z * z / total
    centre = (rate + z * z / (2 * total)) / denominator
    half = z * np.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, float(centre - half)), min(1.0, float(centre + half))]


def classification_metrics(y_true, y_pred, class_names: list[str]) -> dict[str, Any]:
    """Metrics for attack rows only; classes without support retain null recall."""
    from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support

    truth = np.asarray(y_true, dtype=str)
    pred = np.asarray(y_pred, dtype=str)
    labels = list(class_names)
    if truth.ndim != 1 or pred.ndim != 1 or len(truth) != len(pred):
        raise ValueError("Category truth/prediction arrays must align")
    if len(truth) == 0:
        return {
            "samples": 0, "accuracy": None, "macro_f1": None,
            "per_category": [], "confusion_matrix": {"labels": labels, "matrix": []},
        }
    unknown = sorted((set(truth) | set(pred)) - set(labels))
    if unknown:
        raise ValueError("Unknown category labels: " + ", ".join(unknown))
    precision, recall, f1, support = precision_recall_fscore_support(
        truth, pred, labels=labels, zero_division=0
    )
    matrix = confusion_matrix(truth, pred, labels=labels)
    per_category = []
    for i, label in enumerate(labels):
        n = int(support[i])
        tp = int(matrix[i, i])
        per_category.append({
            "attack_category": label,
            "support": n,
            "correct": tp,
            "incorrect": n - tp,
            "precision": float(precision[i]) if n or matrix[:, i].sum() else None,
            "recall": float(recall[i]) if n else None,
            "recall_wilson_95": _wilson(tp, n),
            "f1": float(f1[i]) if n or matrix[:, i].sum() else None,
        })
    return {
        "samples": int(len(truth)),
        "accuracy": float(accuracy_score(truth, pred)),
        "macro_f1": float(f1_score(truth, pred, labels=labels, average="macro", zero_division=0)),
        "per_category": per_category,
        "confusion_matrix": {"labels": labels, "matrix": matrix.astype(int).tolist()},
    }


def _bundle_query_threshold(metadata: dict[str, Any], manifest: dict[str, Any]) -> float | None:
    """Return the reviewed category query threshold frozen in the bundle, or None.

    metadata.json and manifest.json must agree when both carry the key.
    """
    values = [doc["category_query_threshold"] for doc in (metadata, manifest)
              if "category_query_threshold" in doc]
    if not values or all(value is None for value in values):
        return None
    if any(value is None for value in values) or len({json.dumps(v) for v in values}) != 1:
        raise ValueError("Tier-2 metadata and manifest disagree on category_query_threshold")
    value = values[0]
    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not np.isfinite(float(value)) or not 0 <= float(value) <= 1
    ):
        raise ValueError("category_query_threshold must be null or a finite number in [0, 1]")
    return float(value)


class AttackCategoryAdapter:
    """Tier-2 adapter that can only run when tier-1 has flagged an event.

    ``stage1_adapter`` must be the already configured frozen binary adapter.
    The category query threshold is read only from the bundle
    (``category_query_threshold`` in metadata/manifest). It stays ``null`` until
    V_A selection and V_B confirmation are reviewed; while it is ``null``,
    predictions are returned for inspection but are never marked eligible for
    RAG query augmentation. Callers cannot supply their own threshold.
    """

    def __init__(self, bundle_dir: str | Path, stage1_adapter: Any):
        self.bundle_dir = Path(bundle_dir)
        manifest_path = self.bundle_dir / "manifest.json"
        metadata_path = self.bundle_dir / "metadata.json"
        model_path = self.bundle_dir / "model.joblib"
        for path in (manifest_path, metadata_path, model_path):
            if not path.is_file():
                raise FileNotFoundError(f"Missing tier-2 artifact: {path.name}")

        self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        artifacts = self.manifest.get("artifacts")
        if not isinstance(artifacts, dict):
            raise ValueError("Tier-2 manifest must list artifacts with sha256")
        for required in REQUIRED_CHECKSUMMED_ARTIFACTS:
            details = artifacts.get(required)
            if not isinstance(details, dict) or not details.get("sha256"):
                raise ValueError(f"Tier-2 manifest has no sha256 for {required}")
        # Verify every listed artifact before metadata is parsed or the pickle is loaded.
        for name, details in artifacts.items():
            artifact = self.bundle_dir / name
            if not artifact.is_file():
                raise FileNotFoundError(f"Missing tier-2 artifact: {name}")
            expected = details.get("sha256") if isinstance(details, dict) else None
            if not expected or sha256_file(artifact) != expected:
                raise ValueError(f"Tier-2 bundle checksum mismatch: {name}")
        self.metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        self.category_query_threshold = _bundle_query_threshold(self.metadata, self.manifest)

        dependency = self.manifest.get("tier1_dependency", {})
        stage1_bundle = Path(stage1_adapter.bundle_dir)
        stage1_manifest = stage1_bundle / "manifest.json"
        stage1_preprocessor = stage1_bundle / "preprocessor.joblib"
        if not stage1_manifest.is_file() or not stage1_preprocessor.is_file():
            raise FileNotFoundError("Tier-1 manifest/preprocessor is missing")
        actual_stage1_manifest_sha = sha256_file(stage1_manifest)
        actual_preprocessor_sha = sha256_file(stage1_preprocessor)
        if dependency.get("model_version") != getattr(stage1_adapter, "model_version", None):
            raise ValueError("Tier-2 bundle expects a different tier-1 model version")
        if dependency.get("manifest_sha256") != actual_stage1_manifest_sha:
            raise ValueError("Tier-2 bundle expects a different tier-1 manifest")
        if dependency.get("preprocessor_sha256") != actual_preprocessor_sha:
            raise ValueError("Tier-2 bundle expects a different tier-1 preprocessor")

        self.model = joblib.load(model_path)
        self.stage1_adapter = stage1_adapter
        self.model_version = self.metadata["model_version"]
        self.score_type = self.metadata.get("score_type", SCORE_TYPE)
        self.model_feature_columns = list(self.manifest["model_feature_columns"])
        self.event_feature_columns = list(self.manifest["event_feature_columns"])
        if len(self.event_feature_columns) != EXPECTED_FEATURE_COUNT:
            raise ValueError("Tier-2 expects exactly 43 event features")
        if self.event_feature_columns != list(getattr(stage1_adapter, "event_feature_columns", [])):
            raise ValueError("Tier-1 and tier-2 event feature schemas differ")
        if set(self.event_feature_columns) & FORBIDDEN_FEATURES:
            raise ValueError("Forbidden target/identity fields found in tier-2 event schema")
        if set(self.model_feature_columns) & FORBIDDEN_FEATURES:
            raise ValueError("Forbidden target/identity fields found in tier-2 model features")
        if list(getattr(self.model, "feature_names_in_", [])) != self.model_feature_columns:
            raise ValueError("Tier-2 estimator features do not match manifest")
        if list(getattr(stage1_adapter, "model_feature_columns", [])) != self.model_feature_columns:
            raise ValueError("Tier-1 and tier-2 feature schemas differ")
        if getattr(stage1_adapter, "feature_schema_version", None) != self.metadata.get("feature_schema_version"):
            raise ValueError("Tier-1 and tier-2 feature schema versions differ")
        self.classes = [str(value) for value in self.model.classes_]
        if self.classes != list(self.metadata.get("categories", [])):
            raise ValueError("Tier-2 classes do not match metadata")

        # Opt-in conformal sets: only when the manifest lists a checksummed conformal.json.
        self.conformal = None
        self.conformal_selected = None
        if CONFORMAL_ARTIFACT in artifacts:
            self.conformal = json.loads((self.bundle_dir / CONFORMAL_ARTIFACT).read_text(encoding="utf-8"))
            self.conformal_selected = validate_conformal_config(
                self.conformal, classes=self.classes,
                model_sha256=artifacts["model.joblib"]["sha256"],
                tier1_dependency=dependency,
            )

    def _model_matrix(self, features: dict[str, Any]) -> pd.DataFrame:
        if not isinstance(features, dict):
            raise TypeError("features must be a dictionary")
        frame = pd.DataFrame([features])
        missing = sorted(set(self.event_feature_columns) - set(frame.columns))
        extra = sorted(set(frame.columns) - set(self.event_feature_columns))
        if missing or extra:
            raise ValueError(f"Tier-2 event schema mismatch; missing={missing}, extra={extra}")
        return transform_for_model(
            self.stage1_adapter.preprocessor, frame, self.model_feature_columns
        )

    def predict(
        self,
        features: dict[str, Any],
        *,
        tier1_binary_prediction: int | None,
    ) -> dict[str, Any]:
        """Top-1 attack category for a Tier-1 flagged event (secondary hypothesis only).

        The category is a secondary hypothesis, never the primary conclusion; the
        Tier-1 binary decision and priority stay primary. It is highly ambiguous: on
        the dev split 174/206 Tier-1 flagged attacks (84%) have a feature vector
        (ports included) identical to a flagged flow of another category (PR #131,
        ``llm/lab/reports/v2-run-48348201937/README.md``). It is a model prediction,
        not ground truth. ``attack_category_score`` is raw, uncalibrated
        ``predict_proba``: do not display it as a percentage, probability or
        "confidence". v1.0.0 review decision: Tier-2 output stays offline/report only
        and is not shown on the UI.
        """
        if isinstance(tier1_binary_prediction, bool) or tier1_binary_prediction not in (None, 0, 1):
            raise ValueError("tier1_binary_prediction must be 0, 1 or null")
        if tier1_binary_prediction != 1:
            return {
                "status": "not_run",
                "attack_category": None,
                "attack_category_score": None,
                "score_type": self.score_type,
                "model_version": self.model_version,
                "query_eligible": False,
                "query_status": "not_run",
                "reason": "tier1_not_flagged" if tier1_binary_prediction == 0 else "tier1_unscored",
            }
        matrix = self._model_matrix(features)
        category, score = top1_predictions(self.model, matrix)
        min_score = self.category_query_threshold
        eligible = min_score is not None and float(score[0]) >= min_score
        return {
            "status": "predicted",
            "attack_category": str(category[0]),
            "attack_category_score": float(score[0]),
            "score_type": self.score_type,
            "model_version": self.model_version,
            "query_eligible": bool(eligible),
            "query_status": "eligible" if eligible else "abstained",
            "reason": None if eligible else (
                "score_below_v_a_selected_threshold" if min_score is not None
                else "category_score_threshold_not_selected"
            ),
        }

    def predict_set(
        self,
        features: dict[str, Any],
        *,
        tier1_binary_prediction: int | None,
    ) -> dict[str, Any]:
        """Opt-in conformal category set; ``predict()`` is unchanged.

        Method and alpha come only from the bundle's ``conformal.json``
        ``selected`` entry. Coverage is marginal over Tier-1 flagged true
        attacks in the calibration cohort; it is not per category and not a
        statement about benign rows routed by a Tier-1 false positive.

        Display limits (UI safety audit v1.0.0-A, P3/P4):

        - The set is a secondary, highly ambiguous hypothesis, not a conclusion
          (dev split: 174/206 flagged attacks, 84%, share an identical feature
          vector with a flagged flow of another category).
        - Coverage is marginal only: on V_B, LAC alpha=0.1 covers DoS 85% and
          Reconnaissance 86%, below the 90% target.
        - About 96% of benign flows wrongly flagged by Tier-1 still get a
          single-category set, so a set (of any size) does not show the flow is
          an attack.
        - Never display ``target_coverage`` (or any category score) as a
          percentage or as per-event "confidence"; it is a marginal property of
          the calibration cohort, not of this event.
        - v1.0.0 review decision: conformal sets are offline/report only and are
          not wired to the UI.
        """
        if isinstance(tier1_binary_prediction, bool) or tier1_binary_prediction not in (None, 0, 1):
            raise ValueError("tier1_binary_prediction must be 0, 1 or null")
        selected = self.conformal_selected
        base = {
            "category_set": None,
            "set_size": None,
            "conformal_config": selected["key"] if selected else None,
            "target_coverage": (1 - selected["alpha"]) if selected else None,
            "coverage_scope": "marginal over Tier-1 flagged true attacks (calibration cohort V_A); not per category",
            "model_version": self.model_version,
            "query_eligible": False,
        }
        if tier1_binary_prediction != 1:
            return {**base, "status": "not_run",
                    "reason": "tier1_not_flagged" if tier1_binary_prediction == 0 else "tier1_unscored"}
        if selected is None:
            return {**base, "status": "not_configured",
                    "reason": "no_conformal_artifact" if self.conformal is None else "conformal_config_not_selected"}
        matrix = self._model_matrix(features)
        probabilities = np.asarray(self.model.predict_proba(matrix), dtype=float)
        if probabilities.shape != (1, len(self.classes)):
            raise ValueError("predict_proba returned an unexpected shape")
        membership = prediction_sets(probabilities, selected["method"], selected["q_hat"])[0]
        # Most likely first so consumers can show the set in a stable order.
        order = np.argsort(-probabilities[0], kind="stable")
        category_set = [self.classes[j] for j in order if membership[j]]
        size = len(category_set)
        max_size = selected["max_answer_set_size"]
        if size == 0:
            status, reason = "abstained", "empty_set"
        elif size > max_size:
            status, reason = "abstained", "set_too_large"
        else:
            status, reason = "predicted_set", None
        return {**base, "status": status, "reason": reason,
                "category_set": category_set, "set_size": size}
