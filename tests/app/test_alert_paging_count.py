"""Phân trang và tổng số alert cho UI (phát hiện từ S12: UI dừng ở 200 khi API có 390).

Kiểm header ``X-Total-Count`` của GET /api/v1/alerts, endpoint GET /api/v1/alerts/count, biên
limit/offset, thứ tự ổn định qua nhiều trang và quyền (reader như cũ, chưa đăng nhập 401).
"""
from __future__ import annotations

import pytest

from app.backend.models.contracts import AlertOutput, EventInput, PriorityLevel
from app.backend.repositories.db import SOCRepository
from tests.app.test_api_auth import bearer, keys  # noqa: F401  (fixture keys dùng lại)

N_ALERTS = 390
PRIORITIES = [PriorityLevel.CRITICAL, PriorityLevel.HIGH, PriorityLevel.MEDIUM, PriorityLevel.LOW,
              PriorityLevel.UNSCORED]


def _seed(n: int = N_ALERTS) -> dict:
    """Tạo n alert trực tiếp qua repository (nhanh hơn ingest), trả số alert theo priority."""
    repo = SOCRepository()
    expected = {p.value: 0 for p in PRIORITIES}
    for i in range(n):
        priority = PRIORITIES[i % len(PRIORITIES)]
        score = None if priority is PriorityLevel.UNSCORED else round((i % 97) / 100, 2)
        event_id = f"e-{i:04d}"
        repo.save_event(EventInput(run_id="r-paging", event_id=event_id, features={"x": i}))
        repo.create_alert_once(f"alt-{event_id}", "r-paging", event_id, priority, score, "p")
        expected[priority.value] += 1
    return expected


@pytest.fixture
def seeded(client, keys):  # noqa: F811
    return _seed()


def _get(client, url: str, role: str = "reader"):
    return client.get(url, headers=bearer(role))


def test_default_limit_unchanged_and_total_header(client, seeded):
    res = _get(client, "/api/v1/alerts")
    assert res.status_code == 200
    assert len(res.json()) == 100  # mặc định cũ giữ nguyên
    assert res.headers["X-Total-Count"] == str(N_ALERTS)
    # Body vẫn là List[AlertOutput], không bọc thêm trường.
    AlertOutput(**res.json()[0])


def test_ui_page_of_200_reports_true_total(client, seeded):
    res = _get(client, "/api/v1/alerts?limit=200")
    assert len(res.json()) == 200
    assert res.headers["X-Total-Count"] == str(N_ALERTS)


def test_pages_concatenate_to_full_sorted_list(client, seeded):
    full = [a["alert_id"] for a in _get(client, "/api/v1/alerts?limit=500").json()]
    assert len(full) == N_ALERTS
    pages = []
    for offset in range(0, N_ALERTS, 200):
        res = _get(client, f"/api/v1/alerts?limit=200&offset={offset}")
        assert res.headers["X-Total-Count"] == str(N_ALERTS)
        pages += [a["alert_id"] for a in res.json()]
    assert pages == full
    assert len(set(pages)) == N_ALERTS
    # Thứ tự nghiệp vụ không đổi: priority không tăng ngược giữa các trang.
    order = {p.value: i for i, p in enumerate(PRIORITIES)}
    ranks = [order[a["priority"]] for a in _get(client, "/api/v1/alerts?limit=500").json()]
    assert ranks == sorted(ranks)


def test_offset_past_end_returns_empty_with_total(client, seeded):
    res = _get(client, f"/api/v1/alerts?limit=200&offset={N_ALERTS}")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers["X-Total-Count"] == str(N_ALERTS)
    last = _get(client, f"/api/v1/alerts?limit=200&offset={N_ALERTS - 1}")
    assert len(last.json()) == 1


@pytest.mark.parametrize("query", ["limit=0", "limit=501", "offset=-1", "limit=abc"])
def test_limit_offset_bounds_rejected(client, seeded, query):
    assert _get(client, f"/api/v1/alerts?{query}").status_code == 422


def test_count_endpoint_matches_seed_and_filters(client, seeded):
    res = _get(client, "/api/v1/alerts/count")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == N_ALERTS
    assert body["by_priority"] == seeded
    assert sum(body["by_case_status"].values()) == N_ALERTS
    assert sum(body["by_brief_status"].values()) == N_ALERTS
    assert body["by_case_status"]["open"] == N_ALERTS

    crit = _get(client, "/api/v1/alerts/count?priority=Critical").json()
    assert crit["total"] == seeded["Critical"]
    listed = _get(client, "/api/v1/alerts?priority=Critical&limit=500")
    assert listed.headers["X-Total-Count"] == str(seeded["Critical"])
    assert len(listed.json()) == seeded["Critical"]
    assert _get(client, "/api/v1/alerts/count?priority=Normal").status_code == 422


def test_count_on_empty_store(client, keys):  # noqa: F811
    body = _get(client, "/api/v1/alerts/count").json()
    assert body["total"] == 0
    assert set(body["by_priority"]) == {p.value for p in PRIORITIES}
    res = _get(client, "/api/v1/alerts")
    assert res.json() == [] and res.headers["X-Total-Count"] == "0"


def test_count_route_does_not_shadow_alert_detail(client, seeded):
    assert _get(client, "/api/v1/alerts/alt-e-0000").json()["alert_id"] == "alt-e-0000"
    assert _get(client, "/api/v1/alerts/missing-alert").status_code == 404


@pytest.mark.parametrize("url", ["/api/v1/alerts?limit=200&offset=200", "/api/v1/alerts/count"])
def test_paging_and_count_require_reader(client, seeded, url):
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"Authorization": "Bearer nope-nope-nope-nope"}).status_code == 401
    assert _get(client, url, "reader").status_code == 200
    assert _get(client, url, "analyst").status_code == 200
    assert _get(client, url, "ingest").status_code == 403
    assert _get(client, url, "worker").status_code == 403
