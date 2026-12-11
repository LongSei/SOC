"""F13: banner "Detector suy giảm" trên UI build thật với API fixture (Playwright, không gọi backend thật).

Opt-in sau khi build app/ui: SOC_TEST_DEGRADED_UI=1 (trình duyệt: SOC_TEST_BROWSER_CHANNEL, mặc định chromium
headless của Playwright). Kiểm banner hiện khi degraded, không có nút đóng, có tuổi lần chạy và link runbook,
không hiện khi không degraded, và priority/score trong bảng alert giữ nguyên. Model khác, thiếu trạng thái hoặc
file cũ: dòng trung tính (role status, không màu đỏ), không có banner đỏ.
"""
from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("SOC_TEST_DEGRADED_UI") != "1",
                                reason="Chạy riêng SOC_TEST_DEGRADED_UI=1 sau build app/ui")

ALERT = dict(alert_id="synthetic-degraded-alert", run_id="synthetic-run", event_id="synthetic-event",
             priority="High", score=0.8123, policy_version="synthetic-policy", case_status="open",
             brief_status="not_requested", created_at_ms=1, updated_at_ms=1)
DEGRADED = dict(available=True, degraded=True, model_match=True, run_finished_at="2026-12-10T07:43:43Z", run_age_s=7200,
                stale=False, windows_evaluated=5, title="Detector suy giảm: rủi ro bỏ sót tăng",
                runbook_url="https://runbook.example/degraded")


@pytest.fixture
def ui_url():
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles
    import uvicorn

    dist = Path("app/ui/dist").resolve()
    assert (dist / "index.html").is_file(), "Build app/ui trước khi kiểm browser"
    app = FastAPI()
    app.mount("/", StaticFiles(directory=dist, html=True), name="test-ui")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(.01)
        assert server.started
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(5)
        sock.close()


@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        channel = os.getenv("SOC_TEST_BROWSER_CHANNEL") or None
        browser = playwright.chromium.launch(headless=True, channel=channel)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(5000)
        page.route("**/*", lambda route: route.continue_()
                   if urlsplit(route.request.url).hostname in {"127.0.0.1", "localhost", "::1"}
                   else route.abort())
        yield page
        browser.close()


def fixture_apis(page, detector_health):
    status = {"status": "healthy", "service": "fixture", "version": "v1.0.0", "database": "x.db",
              "model_version": "fixture-model", "policy_version": "fixture-policy", "timestamp_ms": 1}
    if detector_health is not None:
        status["detector_health"] = detector_health
    page.route("**/api/v1/session", lambda route: route.fulfill(
        json=dict(user_id="synthetic-reader", roles=["reader"], auth_mode="fixture")))
    page.route("**/api/v1/alerts?*", lambda route: route.fulfill(json=[ALERT]))
    page.route("**/api/v1/status", lambda route: route.fulfill(json=status))


def test_banner_shown_when_degraded(page, ui_url):
    from playwright.sync_api import expect

    fixture_apis(page, DEGRADED)
    page.goto(ui_url)
    banner = page.get_by_test_id("detector-degraded-banner")
    expect(banner).to_be_visible()
    expect(banner).to_have_attribute("role", "alert")
    expect(page.get_by_test_id("detector-degraded-title")).to_have_text("Detector suy giảm: rủi ro bỏ sót tăng")
    expect(page.get_by_test_id("detector-degraded-last-run")).to_contain_text("2026-12-10T07:43:43Z (2 giờ trước)")
    link = page.get_by_test_id("detector-degraded-runbook")
    expect(link).to_have_attribute("href", "https://runbook.example/degraded")
    assert banner.get_by_role("button").count() == 0  # banner cố định, không đóng được
    # Banner không đổi priority/score: bảng alert vẫn hiện đúng dữ liệu API.
    expect(page.get_by_text(ALERT["alert_id"]).first).to_be_visible()
    expect(page.get_by_text("High").first).to_be_visible()
    # Cuộn xuống vẫn thấy banner (sticky).
    page.mouse.wheel(0, 2000)
    expect(banner).to_be_in_viewport()


@pytest.mark.parametrize("health", [None, dict(DEGRADED, degraded=False, title=None)])
def test_banner_hidden_when_not_degraded(page, ui_url, health):
    from playwright.sync_api import expect

    fixture_apis(page, health)
    page.goto(ui_url)
    expect(page.get_by_text(ALERT["alert_id"]).first).to_be_visible()
    assert page.get_by_test_id("detector-degraded-banner").count() == 0
    assert page.get_by_test_id("detector-status-notice").count() == 0


MISMATCH_TEXT = "Trạng thái monitor thuộc model khác model đang chạy; không dùng để kết luận"
UNAVAILABLE_TEXT = "Không có trạng thái monitor hợp lệ; không suy ra detector ổn"


@pytest.mark.parametrize("health, kind, text", [
    (dict(DEGRADED, model_match=False, title=None), "model_mismatch", MISMATCH_TEXT),
    (dict(DEGRADED, available=False, degraded=None, model_match=None, title=None, run_finished_at=None,
          run_age_s=None, stale=None), "unavailable", UNAVAILABLE_TEXT),
    (dict(DEGRADED, degraded=False, stale=True, run_age_s=3 * 86400, title=None), "unavailable", UNAVAILABLE_TEXT),
])
def test_neutral_notice_instead_of_red_banner(page, ui_url, health, kind, text):
    from playwright.sync_api import expect

    fixture_apis(page, health)
    page.goto(ui_url)
    expect(page.get_by_text(ALERT["alert_id"]).first).to_be_visible()
    notice = page.get_by_test_id("detector-status-notice")
    expect(notice).to_be_visible()
    expect(notice).to_have_attribute("role", "status")
    expect(notice).to_have_attribute("data-kind", kind)
    expect(page.get_by_test_id("detector-status-notice-text")).to_have_text(text)
    assert page.get_by_test_id("detector-degraded-banner").count() == 0
    # Trung tính: không dùng màu đỏ của banner suy giảm.
    assert "bad" not in (notice.get_attribute("class") or "")
