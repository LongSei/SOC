"""Tests for Analyst Oversight Actions and Audit Logging."""
from fastapi import status


def test_analyst_actions_lifecycle(client, sample_event):
    res = client.post("/api/v1/events", json=sample_event)
    alert = res.json()
    alert_id = alert["alert_id"]
    assert alert["case_status"] == "open"

    # 1. Acknowledge
    res_ack = client.post(
        f"/api/v1/alerts/{alert_id}/actions",
        json={"action": "acknowledge", "reason": "Tiếp nhận bởi analyst 01", "user_id": "analyst-01"},
    )
    assert res_ack.status_code == status.HTTP_200_OK
    assert res_ack.json()["case_status"] == "acknowledged"

    # 2. Escalate
    res_esc = client.post(
        f"/api/v1/alerts/{alert_id}/actions",
        json={"action": "escalate", "reason": "Lưu lượng lớn bất thường cần SOC Lead xem xét", "user_id": "analyst-01"},
    )
    assert res_esc.status_code == status.HTTP_200_OK
    assert res_esc.json()["case_status"] == "escalated"

    # 3. Close case
    res_close = client.post(
        f"/api/v1/alerts/{alert_id}/actions",
        json={"action": "close", "reason": "Đã xử lý xong", "user_id": "soc-lead"},
    )
    assert res_close.status_code == status.HTTP_200_OK
    assert res_close.json()["case_status"] == "closed"

    # 4. Verify Audit Logs (FR-08 Traceability)
    res_audit = client.get(f"/api/v1/audit?entity_id={alert_id}")
    assert res_audit.status_code == status.HTTP_200_OK
    logs = res_audit.json()
    # At least EVENT_INGESTED + 3 actions
    assert len(logs) >= 4
    action_types = [l["details"].get("action_type") for l in logs if l["event_type"] == "ANALYST_ACTION"]
    assert "acknowledge" in action_types
    assert "escalate" in action_types
    assert "close" in action_types
