"""Copy hiển thị an toàn (audit v1.0.0-A-ui-safety-audit, M1-M8): brief mock và nhãn binary-review."""
from pathlib import Path

from app.backend.models.contracts import BriefJob
from app.backend.services.brief_dispatcher import BriefDispatcher

ROOT = Path(__file__).resolve().parents[2]


def _job():
    return BriefJob(job_id="job-1", run_id="run-1", event_id="evt-1", alert_id="alt-1",
                    allowed_evidence={"run_id": "run-1", "event_id": "evt-1", "features": {}},
                    prediction={"binary_prediction": 1, "score": 0.81, "model_version": "m"},
                    priority="Medium")


def test_mock_brief_does_not_frame_score_as_risk_or_confirm_intrusion():
    result = BriefDispatcher().execute_mock_worker(_job())
    text = " ".join([result.summary, result.uncertainty or "", *result.checklist]).casefold()
    assert result.status == "success"
    assert "điểm rủi ro" not in text and "phát hiện lưu lượng mạng bất thường" not in text
    assert "không phải xác suất" in text
    assert "không xác nhận xâm nhập" in text


def test_priority_tier_components_handle_binary_review():
    for rel in ("app/ui/alerts/PriorityBadge.tsx", "app/ui/alerts/AlertTable.tsx",
                "app/ui/shell/StatCards.tsx", "app/ui/alerts/AlertRow.tsx"):
        assert "isBinaryReview" in (ROOT / rel).read_text(encoding="utf-8"), rel
    helper = (ROOT / "app/ui/alerts/policyDisplay.ts").read_text(encoding="utf-8")
    assert "không phải xác suất" in helper


def test_failed_brief_is_openable_and_points_to_flow_data():
    row = (ROOT / "app/ui/alerts/AlertRow.tsx").read_text(encoding="utf-8")
    failed = row.split('alert.brief_status === "failed"', 1)[1].split('alert.brief_status === "pending"', 1)[0]
    assert "onViewBrief(alert)" in failed and "<button" in failed
    brief = (ROOT / "app/ui/brief/IncidentBrief.tsx").read_text(encoding="utf-8")
    notice = (ROOT / "app/ui/alerts/BriefFailedNotice.tsx").read_text(encoding="utf-8")
    for text in (brief, notice):
        assert "Alert vẫn được giữ" in text and "dữ liệu flow" in text
    assert "BriefFailedNotice" in (ROOT / "app/ui/App.tsx").read_text(encoding="utf-8")


def test_brief_failure_toast_is_polite_status_and_read_only():
    toast = (ROOT / "app/ui/shell/BriefFailureToasts.tsx").read_text(encoding="utf-8")
    assert 'role="status"' in toast and 'aria-live="polite"' in toast
    model = (ROOT / "app/ui/shell/briefToastModel.ts").read_text(encoding="utf-8")
    assert "Alert vẫn được lưu; xem trực tiếp dữ liệu flow." in model
    assert "%" not in model.split("export function toastMessage", 1)[1]
    app = (ROOT / "app/ui/App.tsx").read_text(encoding="utf-8")
    assert "<BriefFailureToasts" in app and "detectFailedTransitions" in app
    # Toast chỉ đọc: không gọi action/retry từ luồng thông báo.
    notify = app.split("const notifyBriefFailures", 1)[1].split("const loadData", 1)[0]
    assert "submitAnalystAction" not in notify and "retry" not in notify.casefold()
