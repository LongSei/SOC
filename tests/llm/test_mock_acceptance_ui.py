"""Kiểm UI C + component D trên server mock local, không gọi LLM thật.

Đặt SOC_D_ACCEPTANCE_REPORT và SOC_D_ACCEPTANCE_URL sau khi chạy verifier.
"""
import json
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.getenv("SOC_D_ACCEPTANCE_REPORT"), reason="Cần report/run mock local riêng."
)


@pytest.fixture(scope="module")
def evidence():
    path = Path(os.environ["SOC_D_ACCEPTANCE_REPORT"])
    return json.loads(path.read_text(encoding="utf-8")), path.parent


@pytest.fixture
def page():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1100})
        page.goto(os.getenv("SOC_D_ACCEPTANCE_URL", "http://127.0.0.1:30120"))
        yield page
        browser.close()


def case_for(evidence, name):
    return next(case for case in evidence[0]["cases"] if case["case"] == name)


def open_success(page, evidence):
    from playwright.sync_api import expect
    case = case_for(evidence, "success")
    row = page.get_by_role("row").filter(has_text=case["ids"]["alert_id"])
    expect(row).to_be_visible()
    row.get_by_role("button", name="Xem Brief").click()
    dialog = page.get_by_role("dialog", name="Incident Brief", exact=True)
    expect(dialog).to_be_visible()
    return case, dialog


def test_mock_success_readable_with_all_ids(page, evidence):
    from playwright.sync_api import expect
    case, dialog = open_success(page, evidence)
    for value in case["ids"].values():
        expect(dialog).to_contain_text(value)
    expect(dialog).to_contain_text("MOCK / STUB — chưa gọi LLM thật")
    expect(dialog).to_contain_text(case["brief"]["model_version"])
    expect(dialog).to_contain_text(case["brief"]["summary"])
    expect(dialog).to_contain_text(case["brief"]["uncertainty"])
    expect(dialog.get_by_role("checkbox")).to_have_count(len(case["brief"]["checklist"]))
    for item in case["brief"]["checklist"] + case["brief"]["source_references"]:
        expect(dialog).to_contain_text(item)
    page.screenshot(path=str(evidence[1] / "ui-success.png"), full_page=True)
    dialog.get_by_role("button", name="Đóng Incident Brief").click()
    expect(dialog).not_to_be_visible()


def test_failure_alert_remains_in_dashboard(page, evidence):
    from playwright.sync_api import expect
    case = case_for(evidence, "failure")
    row = page.get_by_role("row").filter(has_text=case["ids"]["alert_id"])
    expect(row).to_be_visible()
    for value in (case["ids"]["event_id"], case["ids"]["run_id"],
                  case["alert_after"]["priority"], f"{case['alert_after']['score']:.4f}", "Failed"):
        expect(row).to_contain_text(value)
    expect(row.get_by_role("button", name="Xem Brief")).to_have_count(0)
    page.screenshot(path=str(evidence[1] / "ui-failure-alert.png"), full_page=True)


@pytest.mark.parametrize("version,label", [
    ("gemini-fixture-only", "LLM — Gemini (theo model version)"),
    (None, "Chưa xác định nguồn sinh brief"),
])
def test_generation_label_uses_result_version_not_server_mode(page, evidence, version, label):
    from playwright.sync_api import expect
    case = case_for(evidence, "success")
    payload = {**case["brief"], "model_version": version}
    # Fixture chỉ kiểm cách render; không phải bằng chứng đã gọi Gemini thật.
    page.route("**/api/v1/alerts/" + case["ids"]["alert_id"] + "/brief",
               lambda route: route.fulfill(json=payload))
    _, dialog = open_success(page, evidence)
    expect(dialog).to_contain_text(label)
    expect(dialog).not_to_contain_text("MOCK / STUB — chưa gọi LLM thật")


def test_failed_result_modal_has_error_and_no_checklist(page, evidence):
    from playwright.sync_api import expect
    case = case_for(evidence, "success")
    failure = case_for(evidence, "failure")["brief"]
    # Dashboard C không mở failed brief: render fixture để kiểm riêng component D.
    page.route("**/api/v1/alerts/" + case["ids"]["alert_id"] + "/brief",
               lambda route: route.fulfill(json=failure))
    _, dialog = open_success(page, evidence)
    expect(dialog.get_by_role("alert")).to_contain_text("ERR_LLM_TIMEOUT_INJECTED")
    expect(dialog.get_by_role("alert")).to_contain_text("Alert vẫn được giữ")
    expect(dialog.get_by_role("checkbox")).to_have_count(0)
