"""Browser check tùy chọn (UI build thật, API fixture, không gọi LLM): alert brief failed mở được panel.

Chạy sau `npm run build` trong app/ui: SOC_TEST_BRIEF_UI=1 pytest tests/app/test_ui_failed_brief_browser.py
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
             score=0.8123, policy_version="synthetic-policy", case_status="open", brief_status="failed",
             created_at_ms=1, updated_at_ms=1)
FAILURE = dict(job_id="synthetic-job", alert_id="synthetic-alert", run_id="synthetic-run", event_id="synthetic-event",
               status="failure", schema_version="1.0.0", summary="Chưa tạo được Incident Brief hợp lệ.", checklist=[],
               uncertainty="Không có kết luận điều tra từ lần xử lý này.", source_references=[],
               error_code="ERR_LLM_CONFIG", model_version="synthetic-model", created_at_ms=1)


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


def fixture_apis(page, alert, brief_status=200, brief=None):
    page.route("**/api/v1/session", lambda route: route.fulfill(
        json=dict(user_id="synthetic-reader", roles=["reader"], auth_mode="fixture")))
    page.route("**/api/v1/alerts?*", lambda route: route.fulfill(json=[alert]))
    page.route("**/api/v1/status", lambda route: route.fulfill(json={"status": "ok", "service": "fixture", "version": "test"}))
    page.route(f"**/api/v1/alerts/{alert['alert_id']}/brief", lambda route: route.fulfill(
        status=brief_status, json=brief if brief is not None else {"detail": "not found"}))


def test_failed_brief_opens_panel_with_error_code_and_flow_hint(page, ui_url):
    from playwright.sync_api import expect
    fixture_apis(page, ALERT, brief=FAILURE)
    page.goto(ui_url)
    row = page.get_by_role("row").filter(has_text="synthetic-event")
    expect(row.get_by_role("button", name="Xem Brief")).to_have_count(0)
    row.get_by_role("button", name="Failed").click()
    dialog = page.get_by_role("dialog", name="Incident Brief", exact=True)
    alert_box = dialog.get_by_role("alert")
    expect(alert_box).to_contain_text("ERR_LLM_CONFIG")
    expect(alert_box).to_contain_text("Alert vẫn được giữ")
    expect(alert_box).to_contain_text("dữ liệu flow")
    expect(dialog.get_by_role("checkbox")).to_have_count(0)
    dialog.get_by_role("button", name="Đóng Incident Brief").click()
    expect(dialog).not_to_be_visible()
    # Priority/score của alert không đổi sau khi mở brief lỗi.
    expect(row).to_contain_text("0.8123")
    expect(row).to_contain_text("Medium")


def test_failed_alert_without_brief_result_still_opens_notice(page, ui_url):
    from playwright.sync_api import expect
    fixture_apis(page, ALERT, brief_status=404)
    page.goto(ui_url)
    row = page.get_by_role("row").filter(has_text="synthetic-event")
    row.get_by_role("button", name="Failed").click()
    dialog = page.get_by_role("dialog", name="Incident Brief", exact=True)
    expect(dialog.get_by_role("alert")).to_contain_text("Mã lỗi: không có")
    expect(dialog.get_by_role("alert")).to_contain_text("dữ liệu flow")
    dialog.get_by_role("button", name="Xem chi tiết flow").click()
    expect(dialog).not_to_be_visible()
    expect(page.get_by_text("Chi Tiết Network Flow: synthetic-event")).to_be_visible()


def test_pending_brief_shows_dang_tao_without_open_button(page, ui_url):
    from playwright.sync_api import expect
    fixture_apis(page, {**ALERT, "brief_status": "pending"})
    page.goto(ui_url)
    row = page.get_by_role("row").filter(has_text="synthetic-event")
    expect(row).to_contain_text("Đang tạo")
    expect(row.get_by_role("button", name="Failed")).to_have_count(0)
    expect(row.get_by_role("button", name="Xem Brief")).to_have_count(0)


# --- Toast brief lỗi (shell/BriefFailureToasts) và nút flow trong panel lỗi có BriefResult ---
POLL_MS = 5000  # chu kỳ polling của App.tsx


def failure(alert_id, code):
    return {**FAILURE, "alert_id": alert_id, "job_id": f"job-{alert_id}", "error_code": code}


def live_apis(page, state, briefs):
    """API fixture đổi được giữa các lần polling: state["alerts"] là danh sách hiện tại."""
    page.route("**/api/v1/session", lambda route: route.fulfill(
        json=dict(user_id="synthetic-reader", roles=["reader"], auth_mode="fixture")))
    page.route("**/api/v1/alerts?*", lambda route: route.fulfill(json=state["alerts"]))
    page.route("**/api/v1/status", lambda route: route.fulfill(json={"status": "ok", "service": "fixture", "version": "test"}))

    def brief(route):
        alert_id = urlsplit(route.request.url).path.split("/")[-2]
        state.setdefault("brief_calls", []).append(alert_id)
        body = briefs.get(alert_id)
        route.fulfill(status=200 if body else 404, json=body or {"detail": "not found"})
    page.route("**/api/v1/alerts/*/brief", brief)


def alert_n(i, status):
    return {**ALERT, "alert_id": f"alt-{i:012d}", "event_id": f"synthetic-event-{i}", "brief_status": status,
            "score": 0.8123}


def test_toast_on_load_summarizes_already_failed_alerts(page, ui_url):
    from playwright.sync_api import expect
    state = {"alerts": [alert_n(1, "failed"), alert_n(2, "failed"), alert_n(3, "ready")]}
    live_apis(page, state, {})
    page.clock.install()
    page.goto(ui_url)
    region = page.get_by_role("status", name="Thông báo brief lỗi")
    expect(region).to_have_attribute("aria-live", "polite")
    toasts = region.get_by_test_id("brief-failure-toast")
    expect(toasts).to_have_count(1)
    expect(toasts.first).to_contain_text("2 alert có brief lỗi")
    expect(toasts.first).to_contain_text("vẫn được lưu")
    # Không hiện toast lẻ cho alert đã failed từ trước, không gọi brief để lấy mã.
    expect(toasts.first.get_by_role("button", name="Xem alert")).to_have_count(0)
    page.clock.run_for(POLL_MS + 100)
    expect(toasts).to_have_count(1)
    assert state.get("brief_calls", []) == []


def test_toast_on_transition_opens_failed_panel_and_auto_hides(page, ui_url):
    from playwright.sync_api import expect
    pending = alert_n(7, "pending")
    state = {"alerts": [pending]}
    live_apis(page, state, {pending["alert_id"]: failure(pending["alert_id"], "ERR_LLM_HTTP_503")})
    page.clock.install()
    page.goto(ui_url)
    row = page.get_by_role("row").filter(has_text="synthetic-event-7")
    expect(row).to_contain_text("Đang tạo")
    toasts = page.get_by_test_id("brief-failure-toast")
    expect(toasts).to_have_count(0)
    state["alerts"] = [{**pending, "brief_status": "failed"}]
    page.clock.run_for(POLL_MS + 100)
    expect(toasts).to_have_count(1)
    expect(toasts.first).to_have_text(
        "Brief cho alert alt-000000000007 lỗi (mã ERR_LLM_HTTP_503). Alert vẫn được lưu; xem trực tiếp dữ liệu flow.Xem alert")
    text = toasts.first.text_content()
    assert "%" not in text and "0.8123" not in text and "an toàn" not in text
    # Toast không chặn thao tác: bảng vẫn bấm được khi toast đang hiện.
    expect(row.get_by_role("button", name="Failed")).to_be_enabled()
    toasts.first.get_by_role("button", name="Xem alert").click()
    expect(toasts).to_have_count(0)
    dialog = page.get_by_role("dialog", name="Incident Brief", exact=True)
    expect(dialog.get_by_role("alert")).to_contain_text("ERR_LLM_HTTP_503")
    expect(dialog.get_by_role("alert")).to_contain_text("Alert vẫn được giữ")
    dialog.get_by_role("button", name="Đóng Incident Brief").click()
    expect(row).to_contain_text("0.8123")
    expect(row).to_contain_text("Medium")
    # Lỗi khác: hover giữ toast, bỏ hover thì tự ẩn sau ~10 s.
    other = alert_n(8, "pending")
    state["alerts"] = [*state["alerts"], other]
    page.clock.run_for(POLL_MS + 100)
    # Chờ lần polling này thật sự nhận alert 8 ở pending rồi mới đổi sang failed (tránh race trong fixture).
    expect(page.get_by_role("row").filter(has_text="synthetic-event-8")).to_contain_text("Đang tạo")
    state["alerts"] = [state["alerts"][0], {**other, "brief_status": "failed"}]
    page.clock.run_for(POLL_MS + 100)
    expect(toasts).to_have_count(1)
    expect(toasts.first).to_contain_text("(mã không có)")
    toasts.first.hover()
    page.clock.run_for(12_000)
    expect(toasts).to_have_count(1)
    page.mouse.move(5, 5)
    page.clock.run_for(10_500)
    expect(toasts).to_have_count(0)


def test_toast_groups_burst_of_failures(page, ui_url):
    from playwright.sync_api import expect
    alerts = [alert_n(i, "pending") for i in range(10, 15)]
    state = {"alerts": alerts}
    live_apis(page, state, {a["alert_id"]: failure(a["alert_id"], "ERR_LLM_HTTP_429") for a in alerts})
    page.clock.install()
    page.goto(ui_url)
    expect(page.get_by_role("row").filter(has_text="synthetic-event-10")).to_be_visible()
    state["alerts"] = [{**a, "brief_status": "failed"} for a in alerts]
    page.clock.run_for(POLL_MS + 100)
    toasts = page.get_by_test_id("brief-failure-toast")
    expect(toasts).to_have_count(1)
    expect(toasts.first).to_have_attribute("data-kind", "group")
    expect(toasts.first).to_contain_text("5 brief lỗi gần đây")
    toasts.first.get_by_role("button", name="Đóng thông báo").click()
    expect(toasts).to_have_count(0)
    # Alert vẫn đủ trong bảng, không đổi score.
    expect(page.get_by_role("row").filter(has_text="0.8123")).to_have_count(5)


INCIDENT_BRIEF = Path("app/ui/brief/IncidentBrief.tsx")


@pytest.mark.skipif("onShowFlow" not in INCIDENT_BRIEF.read_text(encoding="utf-8"),
                    reason="Cần prop onShowFlow của IncidentBrief (PR #137); chạy sau khi merge #137")
@pytest.mark.parametrize("code", ["ERR_LLM_HTTP_503", "ERR_LLM_HTTP_429", "ERR_LLM_CONFIG"])
def test_failed_panel_with_brief_result_has_flow_button(page, ui_url, code):
    from playwright.sync_api import expect
    fixture_apis(page, ALERT, brief={**FAILURE, "error_code": code})
    page.goto(ui_url)
    row = page.get_by_role("row").filter(has_text="synthetic-event")
    row.get_by_role("button", name="Failed").click()
    dialog = page.get_by_role("dialog", name="Incident Brief", exact=True)
    expect(dialog.get_by_role("alert")).to_contain_text(f"Mã lỗi: {code}")
    dialog.get_by_role("button", name="Xem chi tiết flow").click()
    expect(dialog).not_to_be_visible()
    expect(page.get_by_text("Chi Tiết Network Flow: synthetic-event")).to_be_visible()
    expect(row).to_contain_text("0.8123")
