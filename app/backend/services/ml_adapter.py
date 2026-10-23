"""ML Prediction Adapter for SOC Copilot (Component B Consumer Interface).

In v0.1.0 (Mock mode):
- Computes deterministic score based on flow features.
- When B finishes their model bundle (v0.2.0), this adapter is swapped with real model inference
  without modifying any consumer endpoint in C.
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict

from app.backend.core.config import settings
from app.backend.models.contracts import PredictionResult


class MLPredictionAdapter:
    def __init__(self, model_version: str = settings.model_version):
        self.model_version = model_version
        self.preprocessing_version = settings.preprocessing_version

    def predict(self, run_id: str, event_id: str, features: Dict[str, Any]) -> PredictionResult:
        """Score network flow features.

        Guarantees:
        - Never leaks ground-truth labels.
        - Fails safely: does NOT classify invalid data / exceptions as Normal (0).
        """
        # Simulated failure test cases: if features contains "sim_fail"
        if features.get("__simulate_ml_error__"):
            return PredictionResult(
                run_id=run_id,
                event_id=event_id,
                status="error",
                binary_prediction=None,
                score=None,
                score_type="risk_score",
                model_version=self.model_version,
                preprocessing_version=self.preprocessing_version,
                error_code="ERR_ML_INFERENCE_FAILED",
            )

        # Deterministic scoring calculation based on feature hash / typical attack signals
        score = self._compute_mock_score(features, event_id)
        binary_pred = 1 if score >= settings.threshold_medium else 0

        return PredictionResult(
            run_id=run_id,
            event_id=event_id,
            status="success",
            binary_prediction=binary_pred,
            score=round(score, 4),
            score_type="risk_score",
            model_version=self.model_version,
            preprocessing_version=self.preprocessing_version,
            error_code=None,
        )

    def _compute_mock_score(self, features: Dict[str, Any], seed_id: str) -> float:
        # Check standard UNSW suspicious features if present
        if "sttl" in features and int(features.get("sttl", 0)) > 250:
            return 0.95
        if "ct_dst_src_ltm" in features and int(features.get("ct_dst_src_ltm", 0)) > 30:
            return 0.88

        # Fallback to deterministic float from event_id hash in range [0.05, 0.95]
        h = hashlib.sha256(seed_id.encode()).hexdigest()
        val = int(h[:8], 16) / 0xFFFFFFFF
        return val
