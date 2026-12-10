"""Policy Engine mapping ML Predictions to SOC Priority Levels (FR-03).

Enforces critical policy invariants:
- Invalid or Unscored predictions MUST NEVER be returned as valid Normal.
- Hai mode development, đều CHƯA phải policy validation đã khóa (shared/policy.v1.yaml
  còn để thresholds unresolved):
  * ``mock-score-bands``: ngưỡng mock Critical/High/Medium/Low cho luồng mock v0.1.
  * ``binary-review``: dùng binary_prediction của bundle B; 0 -> Not flagged (không alert),
    1 -> Medium (Review Required). High/Critical chưa bật.
"""
from __future__ import annotations

from typing import Optional

from app.backend.core.config import settings
from app.backend.models.contracts import PredictionResult, PriorityLevel

POLICY_MODES = {
    "mock-score-bands": "mock-score-bands-v0.1-dev",
    "binary-review": "binary-review-v1-dev",
    "calibrated-bands": "calibrated-bands-v1-dev",
}

NOT_FLAGGED = "Not flagged"


class PolicyEngine:
    def __init__(self, mode: Optional[str] = None, policy_version: Optional[str] = None):
        self.mode = (mode or settings.policy_mode).strip().lower()
        if self.mode not in POLICY_MODES:
            raise ValueError(f"Unsupported SOC_POLICY_MODE: {self.mode}")
        self.policy_version = policy_version or settings.policy_version or POLICY_MODES[self.mode]

    def evaluate(self, prediction: Optional[PredictionResult]) -> Optional[PriorityLevel]:
        """Map prediction to an alert priority level.

        Returns ``None`` only for an explicit, successful binary 0 in ``binary-review`` mode
        (Not flagged). ML error/missing output is always ``Unscored``, never Normal.
        """
        if (
            prediction is None
            or prediction.status != "success"
            or prediction.score is None
            or prediction.binary_prediction is None
        ):
            return PriorityLevel.UNSCORED

        if self.mode == "binary-review":
            return PriorityLevel.MEDIUM if prediction.binary_prediction == 1 else None

        if self.mode == "calibrated-bands" and prediction.binary_prediction == 0:
            return None

        score = prediction.score
        if score >= settings.threshold_critical:
            return PriorityLevel.CRITICAL
        if score >= settings.threshold_high:
            return PriorityLevel.HIGH
        if score >= settings.threshold_medium:
            return PriorityLevel.MEDIUM
        return PriorityLevel.LOW
