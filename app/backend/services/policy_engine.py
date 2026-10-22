"""Policy Engine mapping ML Predictions to SOC Priority Levels (FR-03).

Enforces critical policy invariants:
- Invalid or Unscored predictions MUST NEVER be returned as valid Normal.
- Configurable threshold bands: Critical, High, Medium, Low, Unscored.
"""
from __future__ import annotations

from typing import Optional

from app.backend.core.config import settings
from app.backend.models.contracts import PredictionResult, PriorityLevel


class PolicyEngine:
    def __init__(self, policy_version: str = settings.policy_version):
        self.policy_version = policy_version

    def evaluate(self, prediction: Optional[PredictionResult]) -> PriorityLevel:
        """Map prediction to an alert priority level."""
        if prediction is None or prediction.status != "success" or prediction.score is None:
            return PriorityLevel.UNSCORED

        score = prediction.score
        if score >= settings.threshold_critical:
            return PriorityLevel.CRITICAL
        if score >= settings.threshold_high:
            return PriorityLevel.HIGH
        if score >= settings.threshold_medium:
            return PriorityLevel.MEDIUM
        return PriorityLevel.LOW
