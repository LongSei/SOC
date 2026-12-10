"""UI build thật + API fixture: claim <-> câu nguồn và huy hiệu trạng thái brief. Không gọi provider.

Chạy sau `npm ci && npm run build` trong app/ui:
SOC_TEST_BRIEF_UI=1 python -m pytest tests/llm/test_brief_claim_sources_ui.py -p no:cacheprovider
"""
import os
from pathlib import Path
import re

import pytest
from tests.llm.test_source_reference_ui import browser_page, ui_url, fixture_apis  # noqa: F401

pytestmark = pytest.mark.skipif(os.getenv("SOC_TEST_BRIEF_UI") != "1",
    reason="Opt-in after app/ui build: SOC_TEST_BRIEF_UI=1")
OUTPUT = Path(os.getenv("SOC_BRIEF_UI_SCREENSHOTS", "artifacts/role-d-brief-claim-sources"))

PLAYBOOK = "cisa-ir-2021#155940d527a4a7493b1a"
SOURCES = {
    PLAYBOOK: ("CISA playbook (synthetic)", "Preparation comes first. Review firewall logs for repeated connections "
               "from the same source address. Escalate according to the incident policy."),
    "feature:sbytes": ("Feature sbytes (synthetic)", "sbytes is the number of bytes sent from source to destination. "
                       "It is a transaction size, not a damage estimate."),
    "technique:T1046": ("Network Service Discovery (synthetic)", "Adversaries may attempt to get a listing of services "
                        "running on remote hosts. Scans often show many short connections."),
    "mitigation:M1031": ("Network Intrusion Prevention (synthetic)", "Use intrusion detection signatures to block "
                         "traffic at network boundaries."),
}
CORE = "Mô hình gắn cờ luồng này cần xem xét, mức ưu tiên cao."
SUMMARY = (CORE + " Ghi nhận 534 bytes phía nguồn, đối chiếu sbytes của luồng [feature:sbytes]. "
           "Có thể liên quan quét dịch vụ, cần xác minh [technique:T1046] [feature:sbytes]. Câu không có citation.")
CHECKLIST = [f"Nếu có quyền đọc log; review firewall logs for repeated connections [{PLAYBOOK}]"]


def route_sources(page, calls=None):
    def handle(route):
        source_id = re.search(r"source_id=([^&]+)", route.request.url)[1]
        from urllib.parse import unquote
        source_id = unquote(source_id)
        if calls is not None:
            calls.append(source_id)
        if source_id not in SOURCES:
            return route.fulfill(status=404, json={"detail": "SOURCE_NOT_FOUND"})
        title, text = SOURCES[source_id]
        route.fulfill(json=dict(source_id=source_id, text=text, title=title, publisher="Test fixture",
                                revision="test-v1", section=None, page=None, url=None,
                                usage_limits="Chỉ kiểm browser.", attribution=None, license_url=None))
    page.route("**/api/v1/source-references?*", handle)


def tab_to(page, claim_id, limit=20):
    for _ in range(limit):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement.dataset.claimId") == claim_id:
            return
    raise AssertionError(f"Tab did not reach claim {claim_id}")


def open_brief(page, url, overrides, calls=None):
    fixture_apis(page, brief_overrides=overrides)
    route_sources(page, calls)
    page.goto(url)
    page.get_by_role("button", name="Xem Brief").click()
    return page.get_by_role("dialog", name="Incident Brief", exact=True)


def success(**extra):
    base = dict(summary=SUMMARY, checklist=CHECKLIST, uncertainty="Chưa có thời gian gốc.",
                source_references=["feature:sbytes", "technique:T1046", PLAYBOOK],
                model_version="gemini-3.5-flash-lite", prompt_version="source-brief-v8",
                created_at_ms=1765324800000)
    return {**base, **extra}


def test_keyboard_focus_shows_every_citation_with_kind_id_and_cited_sentence(browser_page, ui_url):
    from playwright.sync_api import expect
    page = browser_page
    dialog = open_brief(page, ui_url, success())
    # Text content of the summary stays byte-identical after claim wrapping.
    body = dialog.get_by_test_id("brief-observations")
    assert dialog.locator('[data-testid="brief-core-status"] > p').text_content() + body.text_content() == SUMMARY
    claims = dialog.locator('[role="button"][data-claim-id]')
    expect(claims).to_have_count(3)  # 2 cited summary sentences + 1 checklist step; uncited sentence is plain
    # Keyboard only: Tab reaches the first claim, focus opens the evidence panel.
    dialog.get_by_role("button", name="Đóng Incident Brief").focus()
    tab_to(page, "summary-1")
    panel = dialog.get_by_test_id("claim-evidence")
    expect(panel).to_be_visible()
    claim = page.locator('[data-claim-id="summary-1"][role="button"]')
    expect(claim).to_have_attribute("aria-expanded", "true")
    assert claim.get_attribute("aria-describedby") == panel.get_attribute("id")
    citations = panel.get_by_test_id("claim-citation")
    expect(citations).to_have_count(2)
    expect(citations.nth(0).get_by_test_id("citation-kind")).to_have_text("Thẻ kỹ thuật (technique)")
    expect(citations.nth(0).get_by_test_id("citation-id")).to_have_text("technique:T1046")
    expect(citations.nth(1).get_by_test_id("citation-kind")).to_have_text("Thẻ feature")
    expect(citations.nth(1).get_by_test_id("citation-id")).to_have_text("feature:sbytes")
    expect(panel.get_by_text("Kỹ thuật là giả thuyết tham chiếu, không phải kết luận.")).to_be_visible()
    # Checklist step: playbook passage, overlap sentence highlighted with <mark> + text note.
    tab_to(page, "checklist-0")
    step = dialog.get_by_test_id("claim-evidence").get_by_test_id("claim-citation")
    expect(step).to_have_attribute("data-source-kind", "corpus_passage")
    expect(step).to_have_attribute("data-span", "overlap")
    expect(step.get_by_test_id("cited-span")).to_contain_text("Review firewall logs for repeated connections")
    expect(step.get_by_test_id("citation-span-note")).to_contain_text("chỉ là gợi ý")
    page.keyboard.press("Escape")
    expect(dialog.get_by_test_id("claim-evidence")).to_have_count(0)
    # Checkbox still works and stays local; clicking claim text does not toggle it.
    dialog.get_by_text(CHECKLIST[0]).click()
    expect(dialog.get_by_role("checkbox")).not_to_be_checked()


def test_structured_quote_mismatch_exposes_wrong_card(browser_page, ui_url):
    from playwright.sync_api import expect
    claims = [
        dict(text="Quan sát số byte phía nguồn", citations=[
            dict(card_id="feature:sbytes", quote="number of bytes sent from source to destination")]),
        dict(text="Gợi ý chặn ở biên mạng (không tự thực thi)", citations=[
            dict(card_id="technique:T1046", quote="block traffic at network boundaries"),
            dict(card_id="mitigation:M1031", quote="block traffic at network boundaries"),
            dict(card_id="playbook:not-in-brief#p1", quote="anything")]),
        dict(text="", citations=[]),
    ]
    page = browser_page
    dialog = open_brief(page, ui_url, success(claims=claims, source_references=[
        "feature:sbytes", "technique:T1046", "mitigation:M1031", PLAYBOOK]))
    section = dialog.get_by_test_id("brief-structured-claims")
    expect(section.get_by_test_id("structured-rejected")).to_contain_text("1 claim sai dạng")
    page.locator('[data-claim-id="structured-0"]').focus()
    good = dialog.get_by_test_id("claim-evidence").get_by_test_id("claim-citation")
    expect(good).to_have_attribute("data-span", "quote")
    expect(good.get_by_test_id("cited-span")).to_contain_text("number of bytes sent from source to destination")
    page.locator('[data-claim-id="structured-1"]').focus()
    cits = dialog.get_by_test_id("claim-evidence").get_by_test_id("claim-citation")
    expect(cits).to_have_count(3)
    expect(cits.nth(0)).to_have_attribute("data-span", "quote_missing")
    expect(cits.nth(0).get_by_test_id("citation-span-note")).to_contain_text("KHÔNG có trong thẻ này")
    expect(cits.nth(0).get_by_test_id("cited-span")).to_have_count(0)
    expect(cits.nth(1)).to_have_attribute("data-span", "quote")
    expect(cits.nth(1).get_by_test_id("citation-kind")).to_have_text("Thẻ biện pháp giảm thiểu (mitigation)")
    expect(cits.nth(2).get_by_test_id("citation-unlisted")).to_be_visible()
    expect(cits.nth(2).get_by_test_id("citation-error")).to_have_text("Không tìm thấy nguồn trong snapshot này.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    dialog.get_by_test_id("claim-evidence").scroll_into_view_if_needed()
    dialog.screenshot(path=str(OUTPUT / "claim-wrong-card.png"))


def test_status_badge_llm_success_without_guard_counts(browser_page, ui_url):
    from playwright.sync_api import expect
    page = browser_page
    dialog = open_brief(page, ui_url, success())
    badge = dialog.get_by_test_id("brief-status")
    expect(badge.get_by_test_id("brief-origin")).to_have_attribute("data-origin", "llm")
    expect(badge.get_by_test_id("brief-origin")).to_have_text("LLM - Gemini (theo model version)")
    expect(badge.get_by_test_id("brief-guard")).to_have_text("Không có dữ liệu")
    expect(badge).to_contain_text("BriefResult v1 chưa có trường này")
    expect(badge.get_by_test_id("brief-created")).to_have_text("2025-12-10 00:00:00 UTC")
    expect(badge.get_by_test_id("brief-prompt")).to_have_text("source-brief-v8")
    expect(badge).to_contain_text("không phải mức xác nhận sự cố")
    text = badge.text_content()
    assert "%" not in text and "xác suất" not in text and "0.8" not in text
    OUTPUT.mkdir(parents=True, exist_ok=True)
    page.locator('[data-claim-id="summary-0"]').focus()
    dialog.screenshot(path=str(OUTPUT / "claim-sources-llm.png"))


@pytest.mark.parametrize("model,origin,label", [
    ("openrouter:google/gemini-3.5-flash-lite", "llm", "LLM - OpenRouter, google/gemini-3.5-flash-lite (theo model version)"),
    ("gemini-3.5-flash-lite", "llm", "LLM - Gemini (theo model version)"),
    ("c-deterministic-stub-v1", "mock", "MOCK / STUB - chưa gọi LLM thật"),
    ("", "unknown", "Chưa xác định nguồn sinh brief")])
def test_status_badge_origin_by_model_version(browser_page, ui_url, model, origin, label):
    from playwright.sync_api import expect
    dialog = open_brief(browser_page, ui_url, success(model_version=model))
    badge = dialog.get_by_test_id("brief-status")
    expect(badge.get_by_test_id("brief-origin")).to_have_attribute("data-origin", origin)
    expect(badge.get_by_test_id("brief-origin")).to_have_text(label)
    expect(badge.get_by_test_id("brief-model")).to_have_text(model or "Không có")
    text = badge.text_content()
    assert "%" not in text and "xác suất" not in text and "0.8" not in text


def test_status_badge_deterministic_fallback_with_proposed_fields(browser_page, ui_url):
    from playwright.sync_api import expect
    page = browser_page
    dialog = open_brief(page, ui_url, success(brief_source="deterministic", fallback_reason="ERR_LLM_HTTP_503",
        model_version="template-fallback-v1", claims_proposed=5, claims_kept=3,
        dropped_by_reason=dict(quote_not_substring=1, short_quote=1)))
    badge = dialog.get_by_test_id("brief-status")
    expect(badge.get_by_test_id("brief-origin")).to_have_text("Tất định (fallback, không gọi LLM)")
    expect(badge.get_by_test_id("brief-reason")).to_have_text("Nhà cung cấp LLM trả HTTP 503 (ERR_LLM_HTTP_503)")
    expect(badge.get_by_test_id("brief-guard")).to_have_text("2 trên 5 claim đề xuất")
    expect(badge.get_by_test_id("brief-guard-reasons")).to_contain_text("quote_not_substring")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    badge.screenshot(path=str(OUTPUT / "status-fallback.png"))


@pytest.mark.parametrize("code,label", [("ERR_LLM_TIMEOUT", "LLM quá thời gian chờ (timeout)"),
    ("ERR_LLM_HTTP_503", "Nhà cung cấp LLM trả HTTP 503"), ("ERR_LLM_OUTPUT_SCHEMA", "Output LLM sai schema")])
def test_failure_badge_keeps_alert_and_reason(browser_page, ui_url, code, label):
    from playwright.sync_api import expect
    page = browser_page
    dialog = open_brief(page, ui_url, dict(status="failure", error_code=code, model_version="gemini-3.5-flash-lite",
        summary="Chưa tạo được Incident Brief hợp lệ.", checklist=[], source_references=[],
        uncertainty="Không có kết luận điều tra từ lần xử lý này."))
    badge = dialog.get_by_test_id("brief-status")
    expect(badge.get_by_test_id("brief-origin")).to_have_attribute("data-origin", "failure")
    expect(badge.get_by_test_id("brief-reason")).to_have_text(f"{label} ({code})")
    expect(dialog.get_by_role("alert")).to_contain_text("Alert vẫn được giữ")
    expect(dialog.get_by_role("alert")).to_contain_text("xem trực tiếp dữ liệu flow")
    expect(dialog.locator('[data-claim-id]')).to_have_count(0)
    dialog.get_by_role("button", name="Đóng Brief", exact=True).click()
    # Alert row is still listed after closing a failed brief.
    expect(page.get_by_role("button", name="Xem Brief")).to_be_visible()
    if code == "ERR_LLM_HTTP_503":
        OUTPUT.mkdir(parents=True, exist_ok=True)
        page.get_by_role("button", name="Xem Brief").click()
        page.get_by_role("dialog", name="Incident Brief", exact=True).screenshot(path=str(OUTPUT / "status-failure-503.png"))
