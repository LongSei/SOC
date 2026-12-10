"""Browser check tùy chọn: biểu đồ feature lệch trong modal chi tiết flow xử lý 401 như các view khác.

UI build thật, API fixture (không backend, không gọi LLM). Chạy sau `npm run build` trong app/ui:
SOC_TEST_BRIEF_UI=1 SOC_TEST_BROWSER_CHANNEL=chromium-headless-shell pytest tests/app/test_ui_feature_deviation_browser.py
"""
import os
from pathlib import Path
import socket
import threading
import time
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
import pytest
import uvicorn

pytestmark = pytest.mark.skipif(os.getenv("SOC_TEST_BRIEF_UI") != "1",
                                reason="Opt-in sau khi build app/ui: SOC_TEST_BRIEF_UI=1")

ALERT = dict(alert_id="synthetic-alert", run_id="synthetic-run", event_id="synthetic-event", priority="Medium",
             score=0.8123, policy_version="synthetic-policy", case_status="open", brief_status="ready",
             created_at_ms=1, updated_at_ms=1, flow_features={"sbytes": 500})


@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, channel=os.getenv("SOC_TEST_BROWSER_CHANNEL", "chrome"))
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.set_default_timeout(5000)
        page.route("**/*", lambda route: route.continue_()
                   if urlsplit(route.request.url).hostname in {"127.0.0.1", "localhost", "::1"} else route.abort())
        yield page
        browser.close()


@pytest.fixture
def ui_url():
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


def fixture_apis(page, deviation_status):
    page.route("**/api/v1/session", lambda route: route.fulfill(
        json=dict(user_id="synthetic-reader", roles=["reader"], auth_mode="fixture")))
    page.route("**/api/v1/alerts?*", lambda route: route.fulfill(json=[ALERT]))
    page.route("**/api/v1/status", lambda route: route.fulfill(json={"status": "ok", "service": "fixture", "version": "test"}))
    page.route("**/api/v1/alerts/*/feature-deviation?*", lambda route: route.fulfill(
        status=deviation_status, json={"detail": "fixture"}))


def open_flow(page, ui_url):
    from playwright.sync_api import expect
    page.goto(ui_url)
    row = page.get_by_role("row").filter(has_text="synthetic-event")
    row.get_by_role("button", name="Xem chi tiết flow").click()
    expect(page.get_by_text("Chi Tiết Network Flow: synthetic-event")).to_be_visible()


def test_deviation_401_returns_to_login_instead_of_inline_error(page, ui_url):
    from playwright.sync_api import expect
    fixture_apis(page, 401)
    page.goto(ui_url)
    row = page.get_by_role("row").filter(has_text="synthetic-event")
    row.get_by_role("button", name="Xem chi tiết flow").click()
    # Phiên hết hạn: về màn đăng nhập như các view khác, không hiện lỗi inline của biểu đồ.
    expect(page.get_by_label("Token truy cập")).to_be_visible()
    expect(page.get_by_role("button", name="Đăng nhập")).to_be_visible()
    expect(page.get_by_test_id("deviation-error")).to_have_count(0)
    expect(page.get_by_text("Chi Tiết Network Flow: synthetic-event")).to_have_count(0)


def test_deviation_other_error_stays_inline_and_modal_open(page, ui_url):
    from playwright.sync_api import expect
    fixture_apis(page, 500)
    open_flow(page, ui_url)
    expect(page.get_by_test_id("deviation-error")).to_contain_text("Không tải được biểu đồ độ lệch so với train")
    expect(page.get_by_text("Chi Tiết Network Flow: synthetic-event")).to_be_visible()
    expect(page.get_by_label("Token truy cập")).to_have_count(0)
