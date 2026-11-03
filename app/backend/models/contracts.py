from __future__ import annotations
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

class PriorityLevel(str, Enum):
    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"
    UNSCORED = "Unscored"

class CaseStatus(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    INVESTIGATING = "investigating"
    FALSE_POSITIVE = "false_positive"
    ESCALATED = "escalated"
    CLOSED = "closed"

class BriefStatus(str, Enum):
    NOT_REQUESTED = "not_requested"
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"

class ActionType(str, Enum):
    ACKNOWLEDGE = "acknowledge"
    FALSE_POSITIVE = "false_positive"
    ESCALATE = "escalate"
    CLOSE = "close"
    REQUEST_EVIDENCE = "request_evidence"

class EventInput(BaseModel):
    run_id: str = Field(min_length=1, max_length=120)
    event_id: str = Field(min_length=1, max_length=120)
    schema_version: str = Field(default="1.0.0")
    replay_timestamp: Optional[str] = None
    features: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("features")
    @classmethod
    def reject_labels_and_attack_categories(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        forbidden = {"label", "attack_cat", "ground_truth", "target"}
        found = forbidden.intersection(v.keys())
        if found:
            raise ValueError(f"Features must NOT contain label or attack_cat fields to prevent data leakage: {found}")
        return v

class PredictionResult(BaseModel):
    run_id: str
    event_id: str
    status: str = Field(pattern="^(success|error)$")
    binary_prediction: Optional[int] = Field(default=None, ge=0, le=1)
    score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    score_type: str = "risk_score"
    model_version: str
    preprocessing_version: str
    feature_schema_version: str = "1.0.0"
    error_code: Optional[str] = None

    @model_validator(mode='after')
    def validate_conditional_invariants(self) -> 'PredictionResult':
        if self.status == "success":
            if self.score is None or self.binary_prediction is None:
                raise ValueError("Invariant violation: 'success' status must include 'score' and 'binary_prediction'.")
            if self.error_code is not None:
                raise ValueError("Invariant violation: 'success' status must not contain an 'error_code'.")
        elif self.status == "error":
            if self.score is not None or self.binary_prediction is not None:
                raise ValueError("Invariant violation: 'error' status must not include 'score' or 'binary_prediction'.")
            if not self.error_code:
                raise ValueError("Invariant violation: 'error' status must include an 'error_code'.")
        return self

# [Các model khác giữ nguyên như gốc...]
class AlertOutput(BaseModel):
    alert_id: str; run_id: str; event_id: str; priority: PriorityLevel; score: Optional[float] = None; policy_version: str; case_status: CaseStatus = CaseStatus.OPEN; brief_status: BriefStatus = BriefStatus.NOT_REQUESTED; created_at_ms: int; updated_at_ms: int; flow_features: Optional[Dict[str, Any]] = None
class BriefJob(BaseModel):
    job_id: str; run_id: str; event_id: str; alert_id: str; allowed_evidence: Dict[str, Any]; prediction: Dict[str, Any]; priority: str
class BriefResultInput(BaseModel):
    job_id: str; run_id: str; event_id: str; alert_id: str; status: str = Field(pattern="^(success|failure)$"); schema_version: str = "1.0.0"; summary: str; checklist: List[str] = Field(default_factory=list); uncertainty: Optional[str] = None; source_references: List[str] = Field(default_factory=list); error_code: Optional[str] = None; model_version: Optional[str] = None; prompt_version: Optional[str] = None; corpus_version: Optional[str] = None; index_version: Optional[str] = None
class AnalystActionRequest(BaseModel):
    action: ActionType; reason: Optional[str] = Field(default="", max_length=500); user_id: Optional[str] = Field(default="analyst-default", max_length=64)
