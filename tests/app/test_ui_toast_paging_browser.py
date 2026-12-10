"""Browser check tùy chọn: toast brief lỗi (#145) khi danh sách alert có phân trang "Tải thêm" (#176).

UI build thật, API fixture (không backend, không gọi LLM). Hơn 200 alert, có alert brief failed.
Chạy sau `npm run build` trong app/ui:
SOC_TEST_BRIEF_UI=1 SOC_TEST_BROWSER_CHANNEL=chromium-headless-shell pytest tests/app/test_ui_toast_paging_browser.py
"""
import os
from pathlib import Path
import socket
import threading
import time
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
import pytest
import uvicorn

pytestmark = pytest.mark.skipif(os.getenv("SOC_TEST_BRIEF_UI") != "1",
                                reason="Opt-in sau khi build app/ui: SOC_TEST_BRIEF_UI=1")

POLL_MS = 5000  # chu kỳ polling của App.tsx
SERVER_MS = 10_000_000  # đồng hồ backend giả (timestamp_ms của /api/v1/status), tách khỏi đồng hồ trình duyệt
TOTAL = 450
FAILED_EVERY = 10  # 45 alert failed trên toàn bộ, 20 trong 200 alert đầu
# Toast "vừa lỗi" (lẻ) và "N brief lỗi gần đây" (gộp); khác toast tổng lúc mở trang (initial).
NEW_FAILURE_TOASTS = "[data-testid=brief-failure-toast][data-kind=single], [data-testid=brief-failure-toast][data-kind=group]"


def alert_n(i, status, updated_at_ms=1, created_at_ms=1):
    return dict(alert_id=f"alt-{i:012d}", run_id="synthetic-run", event_id=f"synthetic-event-{i}", priority="Medium",
                score=0.8123, policy_version="synthetic-policy", case_status="open", brief_status=status,
                created_at_ms=created_at_ms, updated_at_ms=updated_at_ms)


def initial_alerts():
    # created_at_ms=1: các alert đã failed từ lâu trước khi mở trang (như clip S12, ~278 s trước).
    return [alert_n(i, "failed" if i % FAILED_EVERY == 0 else "ready") for i in range(TOTAL)]


def failure(alert_id, code):
    return dict(job_id=f"job-{alert_id}", alert_id=alert_id, run_id="synthetic-run", event_id="synthetic-event",
                status="failure", schema_version="1.0.0", summary="Chưa tạo được Incident Brief hợp lệ.", checklist=[],
                uncertainty="Không có kết luận điều tra từ lần xử lý này.", source_references=[], error_code=code,
                model_version="synthetic-model", created_at_ms=1)


def counts_of(alerts):
    by_brief = {}
    for a in alerts:
        by_brief[a["brief_status"]] = by_brief.get(a["brief_status"], 0) + 1
    return dict(total=len(alerts), by_priority={"Medium": len(alerts)}, by_case_status={"open": len(alerts)},
                by_brief_status=by_brief)


def paged_apis(page, state, briefs, counts_ok=True):
    """API fixture có phân trang offset/limit và X-Total-Count; state["alerts"] đổi được giữa các lần polling.

    /api/v1/status trả timestamp_ms = state["server_ms"] (đồng hồ backend giả); state["status_ok"] = False thì trả 500.
    """
    state.setdefault("server_ms", SERVER_MS)
    page.route("**/api/v1/session", lambda route: route.fulfill(
        json=dict(user_id="synthetic-reader", roles=["reader"], auth_mode="fixture")))

    def status(route):
        if state.get("status_ok", True):
            route.fulfill(json={"status": "ok", "service": "fixture", "version": "test", "timestamp_ms": state["server_ms"]})
        else:
            route.fulfill(status=500, json={"detail": "fixture"})
    page.route("**/api/v1/status", status)

    def alerts(route):
        query = parse_qs(urlsplit(route.request.url).query)
        offset = int(query.get("offset", ["0"])[0])
        limit = int(query.get("limit", ["50"])[0])
        items = state["alerts"]
        route.fulfill(json=items[offset:offset + limit], headers={"X-Total-Count": str(len(items))})
    page.route("**/api/v1/alerts?*", alerts)

    def counts(route):
        state["count_calls"] = state.get("count_calls", 0) + 1
        if counts_ok:
            route.fulfill(json=counts_of(state["alerts"]))
        else:
            route.fulfill(status=500, json={"detail": "fixture"})
    page.route("**/api/v1/alerts/count", counts)

    def brief(route):
        alert_id = urlsplit(route.request.url).path.split("/")[-2]
        body = briefs.get(alert_id)
        route.fulfill(status=200 if body else 404, json=body or {"detail": "not found"})

    def one(route):
        alert_id = urlsplit(route.request.url).path.split("/")[-1]
        match = [a for a in state["alerts"] if a["alert_id"] == alert_id]
        route.fulfill(status=200 if match else 404, json=match[0] if match else {"detail": "not found"})
    # Glob `*` không khớp qua dấu `/`: route thứ nhất cho GET /alerts/{id}, route thứ hai cho /alerts/{id}/brief.
    page.route("**/api/v1/alerts/alt-*", one)
    page.route("**/api/v1/alerts/*/brief", brief)


@pytest.fixture
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, channel=os.getenv("SOC_TEST_BROWSER_CHANNEL", "chrome"))
        yield browser
        browser.close()


def new_page(browser, width=1440, height=900):
    page = browser.new_page(viewport={"width": width, "height": height})
    page.set_default_timeout(5000)
    page.route("**/*", lambda route: route.continue_()
               if urlsplit(route.request.url).hostname in {"127.0.0.1", "localhost", "::1"} else route.abort())
    return page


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


def assert_load_more_not_covered(page):
    """Nút Tải thêm nằm ngoài mọi toast và là phần tử nhận click tại tâm nút."""
    button = page.get_by_role("button", name="Tải thêm")
    box = button.bounding_box()
    assert box is not None
    viewport = page.viewport_size
    assert 0 <= box["y"] and box["y"] + box["height"] <= viewport["height"], (box, viewport)
    # Vùng toast (role=status) là phần hiển thị thật; toast tràn bị cắt và cuộn bên trong vùng này.
    t = page.get_by_role("status", name="Thông báo brief lỗi").bounding_box()
    if t and t["height"] > 0:
        overlap = not (box["x"] + box["width"] <= t["x"] or t["x"] + t["width"] <= box["x"]
                       or box["y"] + box["height"] <= t["y"] or t["y"] + t["height"] <= box["y"])
        assert not overlap, (box, t)
    hit = page.evaluate("""([x, y]) => {
        const el = document.elementFromPoint(x, y);
        return el ? (el.closest('button')?.textContent ?? el.tagName) : null;
    }""", [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2])
    assert hit == "Tải thêm", hit


def scroll_to_bottom(page):
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    page.wait_for_timeout(50)


def test_load_more_does_not_toast_old_failures_and_summary_uses_backend_count(browser, ui_url):
    from playwright.sync_api import expect
    page = new_page(browser)
    state = {"alerts": initial_alerts()}
    paged_apis(page, state, {})
    page.clock.install()
    page.goto(ui_url)
    expect(page.get_by_test_id("alert-truncation")).to_contain_text("Đang hiện 200/450 alert")
    toasts = page.get_by_test_id("brief-failure-toast")
    expect(toasts).to_have_count(1)
    # Số tổng theo /alerts/count (45), không chỉ 20 alert failed trong trang đầu.
    expect(toasts.first).to_have_attribute("data-kind", "initial")
    expect(toasts.first).to_contain_text("45 alert có brief lỗi (20 trong các alert đã tải; bấm Tải thêm")
    # Toast lúc mở trang đang hiện: nút Tải thêm vẫn bấm được, không bị che khi cuộn tới cuối.
    scroll_to_bottom(page)
    assert_load_more_not_covered(page)
    # Analyst vừa đổi case_status các alert failed cũ ở trang 2 (updated_at_ms mới theo đồng hồ backend,
    # created_at_ms vẫn cũ): không phải lỗi brief mới.
    state["server_ms"] += 1000
    for i in range(200, 400, FAILED_EVERY):
        state["alerts"][i] = {**state["alerts"][i], "case_status": "acknowledged", "updated_at_ms": state["server_ms"]}
    page.get_by_role("button", name="Tải thêm").click()
    expect(page.get_by_test_id("alert-truncation")).to_contain_text("Đang hiện 400/450 alert")
    page.clock.run_for(POLL_MS + 100)
    # 20 alert failed của trang 2 đã failed từ trước: không có toast "vừa lỗi" hay "N brief lỗi gần đây".
    expect(page.locator(NEW_FAILURE_TOASTS)).to_have_count(0)
    scroll_to_bottom(page)
    page.get_by_role("button", name="Tải thêm").click()
    expect(page.get_by_role("row").filter(has_text="0.8123")).to_have_count(TOTAL)
    page.clock.run_for(POLL_MS + 100)
    expect(page.locator(NEW_FAILURE_TOASTS)).to_have_count(0)


def test_transition_after_paging_toasts_and_view_alert_opens_right_alert(browser, ui_url):
    from playwright.sync_api import expect
    page = new_page(browser)
    state = {"alerts": initial_alerts()}
    target = state["alerts"][321]  # nằm ở trang 2; đặt pending để có chuyển trạng thái sau khi tải thêm
    state["alerts"][321] = {**target, "brief_status": "pending"}
    briefs = {target["alert_id"]: failure(target["alert_id"], "ERR_LLM_HTTP_503")}
    paged_apis(page, state, briefs)
    page.clock.install()
    page.goto(ui_url)
    toasts = page.get_by_test_id("brief-failure-toast")
    expect(toasts).to_have_count(1)
    toasts.first.get_by_role("button", name="Đóng thông báo").click()
    scroll_to_bottom(page)
    page.get_by_role("button", name="Tải thêm").click()
    row = page.get_by_role("row").filter(has_text="synthetic-event-321")
    expect(row).to_contain_text("Đang tạo")
    expect(toasts).to_have_count(0)
    # Alert đã biết ở pending chuyển failed: có toast lẻ đúng alert, đúng mã lỗi.
    state["alerts"][321] = {**target, "brief_status": "failed", "updated_at_ms": 2}
    page.clock.run_for(POLL_MS + 100)
    expect(toasts).to_have_count(1)
    expect(toasts.first).to_have_attribute("data-kind", "single")
    expect(toasts.first).to_contain_text("Brief cho alert alt-000000000321 lỗi (mã ERR_LLM_HTTP_503)")
    toasts.first.get_by_role("button", name="Xem alert").click()
    dialog = page.get_by_role("dialog", name="Incident Brief", exact=True)
    expect(dialog.get_by_role("alert")).to_contain_text("ERR_LLM_HTTP_503")
    expect(dialog.get_by_role("alert")).to_contain_text("Alert vẫn được giữ")
    dialog.get_by_role("button", name="Đóng Incident Brief").click()
    # Alert vẫn ở bảng, priority/score không đổi.
    expect(row).to_contain_text("0.8123")
    expect(row).to_contain_text("Medium")
    expect(page.get_by_role("row").filter(has_text="0.8123")).to_have_count(400)

    # Alert mới (tạo sau lần polling trước theo đồng hồ backend) lần đầu thấy đã failed: là lỗi mới, có toast.
    # Lần polling này /api/v1/status lỗi: UI giữ mốc backend cũ, không thay bằng đồng hồ trình duyệt.
    state["status_ok"] = False
    created = state["server_ms"] + POLL_MS
    fresh = alert_n(9001, "failed", updated_at_ms=created, created_at_ms=created)
    briefs[fresh["alert_id"]] = failure(fresh["alert_id"], "ERR_LLM_HTTP_429")
    state["alerts"] = [fresh, *state["alerts"]]
    page.clock.run_for(POLL_MS + 100)
    expect(toasts.filter(has_text="ERR_LLM_HTTP_429")).to_have_count(1)


def test_view_alert_failure_keeps_toast_with_error_and_401_returns_to_login(browser, ui_url):
    from playwright.sync_api import expect
    page = new_page(browser)
    state = {"alerts": initial_alerts()}
    target = state["alerts"][321]
    state["alerts"][321] = {**target, "brief_status": "pending"}
    paged_apis(page, state, {target["alert_id"]: failure(target["alert_id"], "ERR_LLM_HTTP_503")})
    page.clock.install()
    page.goto(ui_url)
    toasts = page.get_by_test_id("brief-failure-toast")
    expect(toasts).to_have_count(1)
    toasts.first.get_by_role("button", name="Đóng thông báo").click()
    scroll_to_bottom(page)
    page.get_by_role("button", name="Tải thêm").click()
    expect(page.get_by_role("row").filter(has_text="synthetic-event-321")).to_contain_text("Đang tạo")
    state["alerts"][321] = {**target, "brief_status": "failed"}
    page.clock.run_for(POLL_MS + 100)
    expect(toasts).to_have_count(1)
    # Alert rời cửa sổ đã tải (về cuối danh sách): "Xem alert" phải gọi GET /alerts/{id}.
    moved = state["alerts"].pop(321)
    state["alerts"].append(moved)
    page.clock.run_for(POLL_MS + 100)
    expect(page.get_by_role("row").filter(has_text="synthetic-event-321")).to_have_count(0)
    expect(toasts).to_have_count(1)

    seen = []

    def one_fails(route):
        seen.append(urlsplit(route.request.url).path)
        route.fulfill(status=500, json={"detail": "fixture"})
    page.route("**/api/v1/alerts/alt-*", one_fails)
    toasts.first.get_by_role("button", name="Xem alert").click()
    # Lỗi khác 401: toast vẫn còn, có lỗi ngắn; không mở brief.
    expect(toasts.first.get_by_test_id("brief-toast-view-error")).to_contain_text("Không mở được alert này")
    expect(toasts).to_have_count(1)
    expect(page.get_by_role("dialog", name="Incident Brief", exact=True)).to_have_count(0)
    assert seen == [f"/api/v1/alerts/{target['alert_id']}"]

    # 401: về màn đăng nhập như các view khác.
    page.route("**/api/v1/alerts/alt-*", lambda route: route.fulfill(status=401, json={"detail": "fixture"}))
    toasts.first.get_by_role("button", name="Xem alert").click()
    expect(page.get_by_label("Token truy cập")).to_be_visible()
    expect(page.get_by_role("button", name="Đăng nhập")).to_be_visible()


def test_summary_without_count_endpoint_says_loaded_only(browser, ui_url):
    from playwright.sync_api import expect
    page = new_page(browser)
    state = {"alerts": initial_alerts()}
    paged_apis(page, state, {}, counts_ok=False)
    page.clock.install()
    page.goto(ui_url)
    toasts = page.get_by_test_id("brief-failure-toast")
    expect(toasts).to_have_count(1)
    expect(toasts.first).to_contain_text("20 alert có brief lỗi trong các alert đã tải.")
    assert state["count_calls"] >= 1


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 720), (1024, 640), (390, 760)])
def test_toasts_do_not_cover_load_more(browser, ui_url, width, height):
    from playwright.sync_api import expect
    page = new_page(browser, width, height)
    state = {"alerts": initial_alerts()}
    for i in (1, 2, 3):
        state["alerts"][i] = {**state["alerts"][i], "brief_status": "pending"}
    paged_apis(page, state, {})
    page.clock.install()
    page.goto(ui_url)
    toasts = page.get_by_test_id("brief-failure-toast")
    expect(toasts).to_have_count(1)
    # Người dùng đã cuộn tới cuối (ngay nút Tải thêm) rồi mới có thêm toast: trang tự chừa chỗ, nút không bị che.
    scroll_to_bottom(page)
    assert_load_more_not_covered(page)
    for i in (1, 2, 3):
        state["alerts"][i] = {**state["alerts"][i], "brief_status": "failed"}
    page.clock.run_for(POLL_MS + 100)
    expect(toasts).to_have_count(4)  # toast lúc mở trang + 3 toast lẻ (tối đa cùng lúc)
    page.wait_for_timeout(100)
    assert_load_more_not_covered(page)
    # Cuộn lại tới cuối từ đầu trang cũng không bị che.
    page.evaluate("window.scrollTo(0, 0)")
    scroll_to_bottom(page)
    assert_load_more_not_covered(page)
    page.get_by_role("button", name="Tải thêm").click()
    expect(page.get_by_test_id("alert-truncation")).to_contain_text("Đang hiện 400/450 alert")
