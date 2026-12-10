"""Brief Dispatcher and Mock Worker for SOC Copilot (Component D Interface).

Implements contracts:
- BriefJob v1 (Produced by C -> Consumed by D)
- BriefResult v1 (Produced by D -> Consumed by C)

Enforces invariants:
- Ground truth / dataset labels are NEVER included in allowed_evidence.
- Failures in brief worker (timeout, API error) NEVER delete or invalidate the alert.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict

from app.backend.models.contracts import (
    AlertOutput,
    BriefJob,
    BriefResultInput,
    EventInput,
    PredictionResult,
)


class BriefDispatcher:
    def create_job(
        self,
        alert: AlertOutput,
        event: EventInput,
        prediction: PredictionResult,
    ) -> BriefJob:
        """Create a BriefJob with sanitized evidence for LLM analysis."""
        job_id = f"job-{uuid.uuid4().hex[:12]}"

        # Allowed evidence must NEVER contain ground truth
        allowed_evidence = {
            "run_id": event.run_id,
            "event_id": event.event_id,
            "features": {k: v for k, v in event.features.items() if k not in ("label", "attack_cat")},
            "observed_at": event.replay_timestamp,
        }

        return BriefJob(
            job_id=job_id,
            run_id=alert.run_id,
            event_id=alert.event_id,
            alert_id=alert.alert_id,
            allowed_evidence=allowed_evidence,
            prediction={
                "binary_prediction": prediction.binary_prediction,
                "score": prediction.score,
                "model_version": prediction.model_version,
            },
            priority=alert.priority.value,
        )

    def execute_mock_worker(self, job: BriefJob) -> BriefResultInput:
        """Simulate LLM Incident Brief generation for v0.1.0 mock integration."""
        features = job.allowed_evidence.get("features", {})

        # Simulated failure test case
        if features.get("__simulate_llm_error__"):
            return BriefResultInput(
                job_id=job.job_id,
                run_id=job.run_id,
                event_id=job.event_id,
                alert_id=job.alert_id,
                status="failure",
                schema_version="1.0.0",
                summary="LLM worker timeout or API failure during playbook retrieval.",
                checklist=[],
                uncertainty="Analysis failed due to upstream LLM service outage.",
                source_references=[],
                error_code="ERR_LLM_TIMEOUT",
                model_version="mock-llm-v1",
                prompt_version="mock-prompt-v1",
                corpus_version="mock-playbook-corpus-v1",
                index_version="mock-rag-index-v1",
            )

        # Standard mock brief output
        # Copy mock không kết luận: score không phải xác suất/mức rủi ro, không xác nhận xâm nhập.
        summary = (
            f"Brief mock (development, không gọi LLM) cho sự kiện {job.event_id}. "
            f"Mức độ ưu tiên: {job.priority}. Score ML: {job.prediction.get('score')} "
            "(score xếp hạng, không phải xác suất hay mức rủi ro)."
        )
        checklist = [
            f"Xác minh địa chỉ IP nguồn/đích trong luồng kết nối {job.event_id}.",
            "Kiểm tra nhật ký tường lửa (Firewall) trong khung thời gian lân cận.",
            "Đối chiếu lưu lượng sbytes và dbytes với ngữ cảnh; không kết luận truyền tải dữ liệu trái phép chỉ từ score.",
            "Đánh dấu True Positive hoặc False Positive trên giao diện SOC Dashboard.",
        ]
        references = [
            "playbooks/network_anomaly_triage.md#L12-L35",
            "playbooks/high_volume_flow_response.md#L40-L58",
        ]

        return BriefResultInput(
            job_id=job.job_id,
            run_id=job.run_id,
            event_id=job.event_id,
            alert_id=job.alert_id,
            status="success",
            schema_version="1.0.0",
            summary=summary,
            checklist=checklist,
            uncertainty="Nội dung mock để kiểm tích hợp; chưa có ngữ cảnh điều tra, không xác nhận xâm nhập.",
            source_references=references,
            error_code=None,
            model_version="mock-llm-v1",
            prompt_version="mock-prompt-v1",
            corpus_version="mock-playbook-corpus-v1",
            index_version="mock-rag-index-v1",
        )
