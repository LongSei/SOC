"""Issue #28 (v0.2.0-C): ma trận quyền API, identity phía server, fail closed, sort ổn định.

Gọi thẳng API (bỏ qua UI). Mode ``keys`` được đặt rõ trong từng test vì process test chọn
``dev-open`` cho tests của component khác (tests/conftest.py).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.backend.application import create_app
from app.backend.models.contracts import CaseStatus, PriorityLevel
from app.backend.repositories.db import SOCRepository

ROOT = Path(__file__).resolve().parents[2]
TOKENS = {
    "reader": "reader-token-0123456789",
    "analyst": "analyst-token-0123456789",
    "ingest": "ingest-token-0123456789",
    "worker": "worker-token-0123456789",
}
SPEC = ",".join(f"{role}:{role}-user:{token}" for role, token in TOKENS.items())


def bearer(role: str) -> dict:
    return {"Authorization": f"Bearer {TOKENS[role]}"}


@pytest.fixture
def keys(override_settings):
    override_settings(auth_mode="keys", auth_tokens=SPEC, api_key="", ingest_api_key="", worker_api_key="",
                      auto_dispatch_brief=False)


@pytest.fixture
def alert_id(client, keys, sample_event):
    response = client.post("/api/v1/events", json=sample_event, headers=bearer("ingest"))
    assert response.status_code == 201
    return response.json()["alert_id"]


def brief_result(alert: dict, job_id: str) -> dict:
    return {"job_id": job_id, "run_id": alert["run_id"], "event_id": alert["event_id"],
            "alert_id": alert["alert_id"], "status": "success", "summary": "s"}


# ------------------------------------------------------------------ fail closed
def test_no_credentials_configured_fails_closed(client, override_settings, sample_event):
    override_settings(auth_mode="keys", auth_tokens="", api_key="", ingest_api_key="", worker_api_key="")
    calls = [
        ("get", "/api/v1/alerts", None),
        ("get", "/api/v1/audit", None),
        ("get", "/api/v1/references/x.md", None),
        ("get", "/api/v1/status", None),
        ("post", "/api/v1/events", sample_event),
        ("post", "/api/v1/alerts/alt-x/actions", {"action": "acknowledge"}),
        ("post", "/api/v1/briefs/results", {"job_id": "j", "run_id": "r", "event_id": "e",
                                           "alert_id": "a", "status": "success", "summary": "s"}),
    ]
    for method, url, body in calls:
        response = getattr(client, method)(url, json=body) if body is not None else getattr(client, method)(url)
        assert response.status_code == 401, url
    health = client.get("/health")
    assert health.status_code == 200
    # /health công khai chỉ còn liveness, không lộ cấu hình auth/đường dẫn (issue #36).
    assert set(health.json()) == {"status", "service", "version", "timestamp_ms"}


def test_unknown_auth_mode_is_treated_as_keys(client, override_settings):
    override_settings(auth_mode="open-please", auth_tokens="", api_key="")
    assert client.get("/api/v1/alerts").status_code == 401


def test_dev_open_must_be_explicit(client, override_settings):
    override_settings(auth_mode="dev-open")
    assert client.get("/api/v1/alerts").status_code == 200
    assert client.get("/api/v1/status").json()["auth"]["fail_closed"] is False


# ------------------------------------------------------------------ role matrix
MATRIX = {
    # role: (read alerts, ingest, analyst action, worker callback)
    "reader": (200, 403, 403, 403),
    "analyst": (200, 403, 200, 403),
    "ingest": (403, 201, 403, 403),
    "worker": (403, 403, 403, None),  # None: được qua auth, kết quả do binding job quyết định
}


@pytest.mark.parametrize("role", sorted(MATRIX))
def test_role_matrix(client, alert_id, sample_event, role):
    read, ingest, action, callback = MATRIX[role]
    headers = bearer(role)
    other_event = {**sample_event, "event_id": f"evt-{role}"}

    assert client.get("/api/v1/alerts", headers=headers).status_code == read
    assert client.get(f"/api/v1/alerts/{alert_id}", headers=headers).status_code == read
    assert client.post("/api/v1/events", json=other_event, headers=headers).status_code == ingest
    act = client.post(f"/api/v1/alerts/{alert_id}/actions", json={"action": "acknowledge"}, headers=headers)
    assert act.status_code == action
    alert = client.get(f"/api/v1/alerts/{alert_id}", headers=bearer("reader")).json()
    cb = client.post("/api/v1/briefs/results", json=brief_result(alert, "job-unknown"), headers=headers)
    if callback is None:
        assert cb.status_code == 404  # qua auth worker, job không tồn tại
    else:
        assert cb.status_code == callback


def test_invalid_token_is_401_not_403(client, keys):
    assert client.get("/api/v1/alerts", headers={"Authorization": "Bearer nope-nope-nope-nope"}).status_code == 401


def test_action_identity_comes_from_credential_not_body(client, alert_id):
    response = client.post(f"/api/v1/alerts/{alert_id}/actions",
                           json={"action": "escalate", "reason": "x", "user_id": "ceo"}, headers=bearer("analyst"))
    assert response.status_code == 200
    audit = client.get(f"/api/v1/audit?entity_id={alert_id}", headers=bearer("reader")).json()
    actions = [row for row in audit if row["event_type"] == "ANALYST_ACTION"]
    assert [row["user_id"] for row in actions] == ["analyst-user"]
    assert "ceo" not in str(audit)


def test_ingest_cannot_mutate_case_or_review_history(client, alert_id, sample_event):
    client.post(f"/api/v1/alerts/{alert_id}/actions", json={"action": "escalate"}, headers=bearer("analyst"))
    retry = client.post("/api/v1/events", json=sample_event, headers=bearer("ingest"))
    assert retry.status_code == 201 and retry.json()["duplicate"] is True
    alert = client.get(f"/api/v1/alerts/{alert_id}", headers=bearer("reader")).json()
    assert alert["case_status"] == CaseStatus.ESCALATED.value


def test_secrets_not_echoed(client, alert_id):
    for role in TOKENS:
        for url in ("/health", "/api/v1/status", "/api/v1/session", f"/api/v1/alerts/{alert_id}", "/api/v1/audit"):
            text = client.get(url, headers=bearer(role)).text
            assert all(token not in text for token in TOKENS.values()), (role, url)


# ------------------------------------------------------------------ browser session
def test_session_cookie_flow(client, keys):
    assert client.post("/api/v1/session", json={"token": "wrong-wrong-wrong-wrong"}).status_code == 401
    assert client.post("/api/v1/session", json={"token": TOKENS["worker"]}).status_code == 403
    assert client.post("/api/v1/session", json={"token": TOKENS["ingest"]}).status_code == 403

    login = client.post("/api/v1/session", json={"token": TOKENS["analyst"]})
    assert login.status_code == 200
    assert login.json()["user_id"] == "analyst-user"
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/v1/alerts").status_code == 200  # cookie
    assert client.get("/api/v1/session").json()["roles"] == ["analyst", "reader"]

    client.delete("/api/v1/session")
    client.cookies.clear()
    assert client.get("/api/v1/alerts").status_code == 401


def test_reference_links_work_with_session_cookie(client, keys):
    assert client.get("/api/v1/references/none.md").status_code == 401
    client.post("/api/v1/session", json={"token": TOKENS["reader"]})
    assert client.get("/api/v1/references/none.md").status_code == 404  # qua auth, tài liệu không có


# ------------------------------------------------------------------ CORS + bundle
def test_cors_default_same_origin_only(override_settings):
    override_settings(auth_mode="dev-open", cors_origins="")
    with TestClient(create_app()) as c:
        r = c.get("/health", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in r.headers
    override_settings(cors_origins="https://soc.example")
    with TestClient(create_app()) as c:
        ok = c.get("/health", headers={"Origin": "https://soc.example"})
        bad = c.get("/health", headers={"Origin": "https://evil.example"})
        assert ok.headers.get("access-control-allow-origin") == "https://soc.example"
        assert "access-control-allow-origin" not in bad.headers


def test_ui_source_has_no_privileged_keys():
    pattern = re.compile(r"VITE_[A-Z_]*(KEY|TOKEN|SECRET)|X-API-Key|X-Worker-Key", re.I)
    sources = [p for p in (ROOT / "app/ui").rglob("*") if p.suffix in {".ts", ".tsx", ".js", ".html"}
               and "node_modules" not in p.parts and "dist" not in p.parts]
    assert sources
    assert [str(p) for p in sources if pattern.search(p.read_text(encoding="utf-8"))] == []


# ------------------------------------------------------------------ sorting
def test_sort_priority_score_null_last_event_id_and_stable_pages(client, keys):
    repo = SOCRepository()
    from app.backend.models.contracts import EventInput

    rows = [("e-5", PriorityLevel.MEDIUM, None), ("e-1", PriorityLevel.MEDIUM, 0.6),
            ("e-3", PriorityLevel.MEDIUM, 0.6), ("e-2", PriorityLevel.HIGH, 0.1),
            ("e-4", PriorityLevel.UNSCORED, None), ("e-0", PriorityLevel.MEDIUM, 0.9)]
    for event_id, priority, score in rows:
        repo.save_event(EventInput(run_id="r", event_id=event_id, features={"x": 1}))
        repo.create_alert_once(f"alt-{event_id}", "r", event_id, priority, score, "p")

    full = [a["event_id"] for a in client.get("/api/v1/alerts", headers=bearer("reader")).json()]
    assert full == ["e-2", "e-0", "e-1", "e-3", "e-5", "e-4"]
    pages = []
    for offset in range(0, 6, 2):
        page = client.get(f"/api/v1/alerts?limit=2&offset={offset}", headers=bearer("reader")).json()
        pages += [a["event_id"] for a in page]
    assert pages == full
    assert client.get("/api/v1/alerts?priority=Normal", headers=bearer("reader")).status_code == 422
