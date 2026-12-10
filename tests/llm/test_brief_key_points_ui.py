"""UI build thật, fixture APIs và historical text; không gọi provider."""
import json
import os
from pathlib import Path

import pytest
from tests.llm.test_source_reference_ui import browser_page, ui_url, fixture_apis

pytestmark = pytest.mark.skipif(os.getenv("SOC_TEST_BRIEF_UI") != "1",
    reason="Opt-in after app/ui build: SOC_TEST_BRIEF_UI=1")
OUTPUT = Path("artifacts/role-d-brief-ui-20261203")
HISTORY = Path("artifacts/issue33-flash-lite-20261130/combined-human-review/review-material.json")
CASES = (json.loads(HISTORY.read_text(encoding="utf8")) if HISTORY.exists() else [])
SUCCESS = [c for c in CASES if (c.get("result") or {}).get("status") == "success"]

def open_brief(page, url, overrides):
    fixture_apis(page,brief_overrides=overrides)
    page.goto(url)
    page.get_by_role("button",name="Xem Brief").click()
    return page.get_by_role("dialog",name="Incident Brief",exact=True)

@pytest.mark.parametrize("case", SUCCESS, ids=[c["case_id"] for c in SUCCESS])
def test_historical_content_preserved_and_key_sections_ordered(browser_page,ui_url,case):
    from playwright.sync_api import expect
    raw=case["result"]
    overrides={k:raw[k] for k in ("summary","checklist","uncertainty","source_references",
                                "model_version","prompt_version","corpus_version","index_version")}
    dialog=open_brief(browser_page,ui_url,overrides)
    status=dialog.locator('[data-testid="brief-core-status"] > p')
    body=dialog.get_by_test_id("brief-observations")
    assert status.text_content()+body.text_content()==raw["summary"]
    expect(dialog.get_by_role("heading",name="Quan sát chính",exact=True)).to_be_visible()
    assert dialog.get_by_test_id("brief-checklist-text").all_text_contents()==raw["checklist"]
    assert dialog.get_by_test_id("brief-uncertainty").locator("p").text_content()==raw["uncertainty"]
    # DOM order without hiding uncertainty or rewriting/shortening text.
    assert dialog.evaluate("""d => {
      const checklist=d.querySelector('[data-testid="brief-checklist"]');
      const limits=d.querySelector('[data-testid="brief-uncertainty"]');
      return !!(checklist.compareDocumentPosition(limits) & Node.DOCUMENT_POSITION_FOLLOWING);
    }""")
    expect(dialog.get_by_text("Phiên bản & thông tin truy vết",exact=True)).to_be_visible()
    assert not dialog.locator("details").get_attribute("open")
    if case["case_id"]=="flow-1":
        OUTPUT.mkdir(exist_ok=True)
        dialog.screenshot(path=str(OUTPUT/"brief-desktop.png"))

def test_unknown_summary_is_not_reclassified_or_rendered_as_html(browser_page,ui_url):
    from playwright.sync_api import expect
    text='<img src=x onerror="window.briefExecuted=1"> Ghi nhận 42 gói tin. **Chưa kết luận**.'
    dialog=open_brief(browser_page,ui_url,dict(summary=text,checklist=[],source_references=[]))
    expect(dialog.get_by_test_id("brief-core-status")).to_have_count(0)
    assert dialog.get_by_test_id("brief-observations").text_content()==text
    expect(dialog.locator('[data-testid="brief-observations"] strong')).to_have_text("42 gói tin")
    assert dialog.locator('[data-testid="brief-observations"] img, [data-testid="brief-observations"] script').count()==0
    assert browser_page.evaluate("window.briefExecuted") is None

def test_failure_keeps_error_and_limits_without_actionable_checklist(browser_page,ui_url):
    from playwright.sync_api import expect
    dialog=open_brief(browser_page,ui_url,dict(status="failure",summary="Chưa tạo được Incident Brief hợp lệ.",
        uncertainty="Không có kết luận điều tra; cần bổ sung bằng chứng.",
        checklist=["Không được hiển thị bước này."],error_code="ERR_LLM_PREDICTION_STATE_ASSERTION"))
    expect(dialog.get_by_role("alert")).to_contain_text("ERR_LLM_PREDICTION_STATE_ASSERTION")
    expect(dialog.get_by_test_id("brief-core-status")).to_have_count(0)
    expect(dialog.get_by_role("checkbox")).to_have_count(0)
    expect(dialog.get_by_test_id("brief-uncertainty")).to_be_visible()

def test_trace_is_expandable_mock_warning_visible_and_close_is_not_review(browser_page,ui_url):
    from playwright.sync_api import expect
    page=browser_page
    dialog=open_brief(page,ui_url,dict(model_version="fake-ui",prompt_version="source-brief-v8"))
    expect(dialog.get_by_text("MOCK / STUB - chưa gọi LLM thật",exact=True)).to_be_visible()
    expect(dialog.get_by_text("Nội dung giả lập để kiểm tích hợp, không dùng làm kết luận điều tra.",exact=True)).to_be_visible()
    dialog.locator("details > summary").click()
    expect(dialog.locator("details").get_by_text("source-brief-v8",exact=True)).to_be_visible()
    expect(dialog.get_by_text("synthetic-ui-job",exact=True)).to_be_visible()
    dialog.get_by_role("button",name="Đóng Brief",exact=True).click()
    expect(page.get_by_role("dialog",name="Incident Brief",exact=True)).to_have_count(0)

def test_mobile_layout_checkbox_local_only_and_long_ids_wrap(browser_page,ui_url):
    from playwright.sync_api import expect
    page=browser_page
    page.set_viewport_size(dict(width=390,height=844))
    summary="Mô hình chưa gắn cờ luồng này; cần đối chiếu thêm ngữ cảnh để đánh giá. Ghi nhận 2 gói tin."
    step="Nếu có quyền; đối chiếu dữ liệu và giữ nguyên điều kiện. [source#"+"a"*120+"]"
    dialog=open_brief(page,ui_url,dict(summary=summary,checklist=[step],uncertainty="Chưa có thời gian gốc."))
    calls=[]
    page.on("request",lambda r:calls.append(r.url) if r.method!="GET" else None)
    dialog.get_by_role("checkbox").check()
    expect(dialog.get_by_role("checkbox")).to_be_checked()
    assert calls==[]
    assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")
    expect(dialog.get_by_role("button",name="Đóng Brief",exact=True)).to_be_in_viewport()
    OUTPUT.mkdir(exist_ok=True)
    dialog.screenshot(path=str(OUTPUT/"brief-mobile.png"))
    dialog.get_by_role("button",name="Đóng Brief",exact=True).click()
    page.get_by_role("button",name="Xem Brief").click()
    expect(page.get_by_role("dialog").get_by_role("checkbox")).not_to_be_checked()
