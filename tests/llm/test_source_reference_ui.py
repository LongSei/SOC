"""Browser checks tùy chọn trên UI build thật, API fixture; không gọi provider."""
import json
import os
from pathlib import Path
import socket
import threading
import time

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
import pytest
import uvicorn

CASES = json.loads(Path("tests/llm/fixtures/source_reference_cases.v1.json").read_text(encoding="utf-8"))
pytestmark = pytest.mark.skipif(os.environ.get("SOC_TEST_SOURCE_UI") != "1", reason="Chạy riêng SOC_TEST_SOURCE_UI=1 sau build app/ui")


@pytest.fixture
def browser_page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, channel="chrome")
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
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
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(.01)
        assert server.started
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)
        sock.close()


def fixture_apis(page, source_status=200, url="https://nvlpubs.nist.gov/report.pdf#page=3", corpus_version="source-sha256:test"):
    alert = dict(alert_id="synthetic-ui-alert", run_id="synthetic-ui-run", event_id="synthetic-ui-event",
                 priority="Medium", score=.8, policy_version="synthetic-policy", case_status="open",
                 brief_status="ready", created_at_ms=1, updated_at_ms=1)
    brief = dict(job_id="synthetic-ui-job", **{k: alert[k] for k in ("alert_id", "run_id", "event_id")},
                 status="success", schema_version="1.0.0", summary="Brief synthetic cho kiểm UI.", checklist=[],
                 source_references=["synthetic#chunk"], corpus_version=corpus_version, index_version="test-index")
    page.route("**/api/v1/alerts?*", lambda route: route.fulfill(json=[alert]))
    page.route("**/health", lambda route: route.fulfill(json={"status": "ok", "service": "fixture", "version": "test"}))
    page.route("**/api/v1/alerts/synthetic-ui-alert/brief", lambda route: route.fulfill(json=brief))
    def source(route):
        route.fulfill(status=source_status, json=dict(source_id="synthetic#chunk", text=CASES["html"],
            title="Nguồn synthetic", publisher="Test fixture", revision="test-v1", section="Test section", page=3,
            url=url, usage_limits="Chỉ kiểm browser; không phải nguồn chung.",
            attribution="Attribution synthetic cho kiểm UI, không phải source review.",
            license_url="https://creativecommons.org/licenses/by/4.0/"))
    page.route("**/api/v1/source-references?*", source)


def open_reference(page, base_url):
    page.goto(base_url)
    page.get_by_role("button", name="Xem Brief").click()
    page.get_by_role("button", name="synthetic#chunk").click()


def test_ui_source_text_is_not_html_and_opens_safe_original(browser_page, ui_url, tmp_path):
    from playwright.sync_api import expect
    page = browser_page
    fixture_apis(page)
    open_reference(page, ui_url)
    expect(page.locator("blockquote")).to_have_text(CASES["html"])
    assert page.locator("blockquote img, blockquote script").count() == 0
    assert page.evaluate("window.sourceExecuted") is None
    link = page.get_by_role("link", name="Mở tài liệu gốc")
    expect(link).to_have_attribute("href", "https://nvlpubs.nist.gov/report.pdf#page=3")
    expect(link).to_have_attribute("rel", "noopener noreferrer")
    expect(page.get_by_role("link", name="Giấy phép CC BY 4.0")).to_have_attribute("href", "https://creativecommons.org/licenses/by/4.0/")
    page.screenshot(path=str(tmp_path / "source-viewer.png"), full_page=True)


@pytest.mark.parametrize("status,message", [(401, "Bạn chưa có quyền đọc nguồn."),
    (403, "Bạn chưa có quyền đọc nguồn."), (404, "Không tìm thấy nguồn trong snapshot này."),
    (409, "Nguồn hiện tại khác phiên bản của brief; cần đúng snapshot."),
    (503, "Chưa tải được corpus nguồn. Vui lòng thử lại.")])
def test_ui_reports_auth_missing_and_stale_sources(browser_page, ui_url, status, message):
    from playwright.sync_api import expect
    fixture_apis(browser_page, source_status=status)
    open_reference(browser_page, ui_url)
    expect(browser_page.get_by_role("alert")).to_have_text(message)
    assert browser_page.get_by_role("link", name="Mở tài liệu gốc").count() == 0


def test_ui_rejects_unsafe_link_even_if_api_response_is_compromised(browser_page, ui_url):
    from playwright.sync_api import expect
    fixture_apis(browser_page, url="javascript:alert(1)")
    open_reference(browser_page, ui_url)
    expect(browser_page.locator("blockquote")).to_be_visible()
    assert browser_page.get_by_role("link", name="Mở tài liệu gốc").count() == 0


def test_ui_does_not_resolve_a_brief_without_corpus_version(browser_page, ui_url):
    from playwright.sync_api import expect
    fixture_apis(browser_page, corpus_version=None)
    calls = []
    browser_page.on("request", lambda request: calls.append(request.url) if "/source-references?" in request.url else None)
    open_reference(browser_page, ui_url)
    expect(browser_page.get_by_role("alert")).to_have_text("Brief thiếu phiên bản corpus; chưa thể đối chiếu nguồn.")
    assert calls == []
