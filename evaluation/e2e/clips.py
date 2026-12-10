"""Clip e2e có chú thích trên màn hình cho bản xem trước tích hợp (v1.0.0-A, S01-S12).

Mỗi kịch bản quay MỘT clip (một context trình duyệt; S10 ghép 3 đoạn vì phải chờ luật ``for:``),
có overlay tiếng Việt ở đầu mỗi bước (đang làm gì, kỳ vọng gì) và kiểm bất biến tự động. Dùng lại
harness của ``evaluation/e2e/scenarios.py`` (server uvicorn thật, SQLite riêng, token sinh ngẫu
nhiên, log được che token/đường dẫn).

- Dữ liệu: fixture validation ``data/fixtures/unsw-v2-demo-val`` (event không nhãn). Không bịa
  IP/thời gian; ``replay_timestamp`` là của fixture.
- Brief thành công đến từ generator stub xác định của C (không gọi LLM); overlay ghi "stub".
- Lỗi LLM 503/429 là lỗi giả lập trong process server (``llm_fault_launcher``), không gọi mạng.
- Server dùng cấu hình production đề xuất của #132 (seed 42, ngưỡng t_R, binary-review), trừ khi ghi khác;
  S01 đối chiếu với stage production trong ``ml/registry/models.v1.json``. S10 dùng mặc định compose của #165.
- S05 kiểm popup brief lỗi của #145 (mã lỗi, nút Xem alert) và nút "Xem chi tiết flow" trong panel lỗi (#137).
- S12 (``evaluation/e2e/s12.py``): luồng liên tục trên compose monitoring, một clip có tua nhanh đoạn chờ.

    python -m evaluation.e2e.clips --output-dir artifacts/clips/run-1
    python -m evaluation.e2e.clips --output-dir artifacts/clips/run-g --only S10   # cần compose monitoring
    python -m evaluation.e2e.clips --output-dir artifacts/clips/run-s12 --only S12  # compose + evaluation/e2e/compose.s12.yml
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from evaluation.e2e import scenarios as base
from evaluation.e2e.scenarios import (Harness, Masker, Scenario, Server, _expect, git_commit, http,
                                      make_tokens, public_env, ui_action, ui_open_action, ui_refresh,
                                      ui_row, ui_submit_action, utc_now)

ROOT = base.ROOT
FIXTURE = ROOT / "data" / "fixtures" / "unsw-v2-demo-val" / "runtime" / "replay.jsonl"
RUN_SCHEMA = "soc-e2e-clips-v1"
VIEW = base.VIEW
LAUNCHER = "evaluation.e2e.llm_fault_launcher"
PROD_ENV = {
    "SOC_ML_BUNDLE_DIR": "ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42",
    "SOC_ML_THRESHOLD_OVERRIDE": "0.617296224162088",
}
PROD_MODEL = "v0.2.0-baseline-seed-42"
REGISTRY = ROOT / "ml" / "registry" / "models.v1.json"
FAKE_KEY = "e2e-fake-key-khong-phai-key-that"
EXCLUDED_DEVIATION = ("sport", "dsport", "stcpb", "dtcpb")
CATEGORIES = ("Generic", "Exploits", "Fuzzers", "Reconnaissance", "DoS", "Analysis", "Backdoor", "Shellcode", "Worms")

# id -> (slug, tiêu đề, mục tiêu, PR liên quan)
CLIPS: Dict[str, tuple] = {
    "S01": ("alert-truoc-brief", "Event vào, model chấm, alert hiện trước khi brief xong",
            "Alert được lưu và xem được ngay; brief (stub) đến sau, không chặn alert; model là DEC04 seed 42.", "#116 #127 #132 #137 #145 + bản xem trước"),
    "S02": ("bieu-do-feature-lech", "Chi tiết alert: biểu đồ feature lệch so với phân vị train",
            "Biểu đồ khớp API, bỏ cột định danh, ghi rõ không phải giải thích model.", "#135 #121"),
    "S03": ("brief-claim-nguon", "Brief thành công (stub): claim -> câu nguồn, huy hiệu",
            "Bấm claim có citation thấy thẻ nguồn và câu được cite; huy hiệu ghi MOCK / STUB.", "#137 #146"),
    "S04": ("brief-dang-tao", "Brief đang tạo: huy hiệu \"Đang tạo\"",
            "Khi chưa có BriefResult, panel chỉ nêu trạng thái thật, alert vẫn xem được.", "#137 #145 + bản xem trước"),
    "S05": ("llm-loi-503-429-cau-hinh", "LLM lỗi 503, 429 và cấu hình sai: alert vẫn còn",
            "Brief failed có mã lỗi và popup báo lỗi; alert, priority, score không đổi; vẫn xem flow và xử lý được.", "#137 #145 #149 #151 #166"),
    "S06": ("invalid-unscored", "Record invalid / thiếu feature và ML hỏng: không hiện như Normal",
            "Event sai bị 422 không lưu; ML hỏng ra Unscored, score N/A, không có Not flagged.", "#116 #148"),
    "S07": ("event-trung", "Event trùng không tạo alert trùng",
            "Gửi lại cùng event trả kết quả cũ; khác payload bị 409; số alert không đổi.", "#125"),
    "S08": ("phan-quyen-sai-case", "Chưa đăng nhập, sai quyền, thao tác sai case",
            "Backend từ chối 401/403/409; trạng thái và audit không đổi khi bị chặn.", "#125 #145"),
    "S09": ("hien-thi-an-toan", "Hiển thị an toàn: score, Not flagged, category",
            "Score không dạng %, Not flagged không phải an toàn, category không là kết luận.", "#145 #146 #137"),
    "S10": ("grafana-suc-khoe-model", "Grafana: bảng model DEC04, hàng Sức khỏe model, TTL drift, monitor stale",
            "Bảng model ghi DEC04 và t_R đủ chữ số; bình thường -> degraded (SocTTLDriftDegraded firing) -> thiếu file (SocMonitorStale).", "#130 #133 #162 #163 #165"),
    "S11": ("rollback-bundle", "Rollback bundle production -> shadow bằng biến môi trường",
            "Đổi bundle không mất alert cũ; event mới chấm bằng bundle shadow.", "#132 #149"),
    "S12": ("luong-lien-tuc", "Luồng liên tục: alert và brief stub hiện dần, lỗi LLM 503 ngắn, analyst, TTL lệch, Grafana",
            "Hệ thống chạy như thật trên compose với luồng cùng đợt ghi (kiểm trước khi phát): không mất alert khi LLM "
            "lỗi, mọi event có kết quả, ttl_drift báo đúng đoạn lệch, capture_trace không báo trước đoạn lệch, banner "
            "suy giảm hiện, UI phân trang khớp API, Grafana thấy cả phiên.",
            "#125 #130 #133 #137 #145 #162 #163 #165 #172 #176 #177"),
}
DEFAULT_ORDER = ("S01", "S02", "S03", "S04", "S05", "S06", "S07", "S08", "S09", "S11")


def registry_production() -> Dict[str, Any]:
    """Model stage production duy nhất trong registry B (#127, #132: DEC04 seed 42). Chỉ đọc."""
    rows = [m for m in json.loads(REGISTRY.read_text(encoding="utf-8")).get("models", []) if m.get("stage") == "production"]
    if len(rows) != 1:
        raise RuntimeError(f"registry cần đúng 1 model production, có {len(rows)}")
    return rows[0]


def load_fixture() -> List[Dict[str, Any]]:
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


class Clip(Scenario):
    def __init__(self, sid: str, out_root: Path, masker: Masker):  # noqa: D401 (giữ API Scenario)
        self.sid = sid
        self.slug, self.title, self.goal, self.prs = CLIPS[sid]
        self.masker = masker
        self.dir = out_root / sid
        self.dir.mkdir(parents=True)
        self.steps, self.checks, self.observations, self.console, self.dialogs = [], [], [], [], []
        self.shots = 0
        self.started = utc_now()
        self.error = None
        self.notes: List[str] = []
        self.skips: List[Dict[str, str]] = []
        self.step_no = 0

    def skip(self, name: str, reason: str) -> None:
        """Bất biến không kiểm được trong lần chạy này (không tính đạt/không đạt), ghi rõ lý do."""
        self.skips.append({"name": name, "reason": reason})
        print(f"[{self.sid}] BỎ QUA {name} :: {reason}", flush=True)

    def result(self) -> Dict[str, Any]:
        out = super().result()
        out.update(slug=self.slug, goal=self.goal, prs=self.prs, notes=self.notes, skipped=self.skips)
        return out


# --------------------------------------------------------------------------- overlay
_OVERLAY_JS = r"""
([kind, head, lines, tone, pos]) => {
  const colors = {info: '#3b82f6', ok: '#16a34a', bad: '#dc2626', warn: '#d97706'};
  const id = kind === 'card' ? '__e2e_card' : '__e2e_caption';
  let el = document.getElementById(id);
  if (!el) { el = document.createElement('div'); el.id = id; document.documentElement.appendChild(el); }
  if (kind === 'clear') { for (const k of ['__e2e_card', '__e2e_caption']) { const x = document.getElementById(k); if (x) x.remove(); } return; }
  if (kind === 'card') {
    el.setAttribute('style', 'position:fixed;inset:0;z-index:2147483647;display:flex;align-items:center;justify-content:center;' +
      'background:rgba(15,23,42,.88);pointer-events:none;font-family:system-ui,sans-serif');
  } else {
    el.setAttribute('style', 'position:fixed;left:50%;transform:translateX(-50%);' + (pos === 'top' ? 'top:16px' : 'bottom:16px') + ';z-index:2147483646;' +
      'width:min(1180px,calc(100% - 60px));background:rgba(15,23,42,.93);color:#fff;pointer-events:none;' +
      'font:600 17px/1.45 system-ui,sans-serif;padding:12px 18px;border-radius:10px;box-shadow:0 6px 24px rgba(0,0,0,.35);' +
      'border-left:8px solid ' + (colors[tone] || colors.info));
  }
  el.textContent = '';
  const box = kind === 'card' ? document.createElement('div') : el;
  if (kind === 'card') {
    box.setAttribute('style', 'max-width:1000px;color:#fff;padding:36px 44px;border-radius:14px;background:#111827;' +
      'border-top:10px solid ' + (colors[tone] || colors.info));
    el.appendChild(box);
  }
  const h = document.createElement('div');
  h.textContent = head;
  h.setAttribute('style', kind === 'card' ? 'font:700 30px/1.3 system-ui,sans-serif;margin-bottom:16px' : 'font-weight:700');
  box.appendChild(h);
  for (const line of lines) {
    const p = document.createElement('div');
    p.textContent = line;
    p.setAttribute('style', kind === 'card' ? 'font:500 20px/1.5 system-ui,sans-serif;margin-top:6px' : 'font-weight:500;opacity:.95');
    box.appendChild(p);
  }
}
"""


def _overlay(page: Any, kind: str, head: str, lines: List[str], tone: str = "info", pos: str = "bottom") -> None:
    try:
        page.evaluate(_OVERLAY_JS, [kind, head, lines, tone, pos])
    except Exception:  # overlay chỉ để xem; không để lỗi overlay che kết quả kịch bản
        pass


def card(page: Any, head: str, lines: List[str], ms: int = 3500, tone: str = "info") -> None:
    _overlay(page, "card", head, lines, tone)
    page.wait_for_timeout(ms)
    page.evaluate("() => { const x = document.getElementById('__e2e_card'); if (x) x.remove(); }")


def say(page: Any, sc: Clip, doing: str, expect: str = "", ms: int = 2200, tone: str = "info", pos: str = "bottom") -> None:
    """pos="top": đặt chú thích ở trên để không che popup góc phải dưới của dashboard."""
    sc.step_no += 1
    sc.step(doing)
    lines = [f"Kỳ vọng: {expect}"] if expect else []
    _overlay(page, "caption", f"{sc.sid} · Bước {sc.step_no}: {doing}", lines, tone, pos)
    page.wait_for_timeout(ms)


def chk(page: Optional[Any], sc: Clip, name: str, ok: bool, detail: Any = None, ms: int = 1300, pos: str = "bottom") -> bool:
    sc.check(name, ok, detail)
    if page is not None:
        _overlay(page, "caption", ("ĐẠT: " if ok else "KHÔNG ĐẠT: ") + name, [], "ok" if ok else "bad", pos)
        page.wait_for_timeout(ms)
    return bool(ok)


def intro(page: Any, sc: Clip, extra: List[str]) -> None:
    card(page, f"{sc.sid} · {sc.title}", [f"Mục tiêu: {sc.goal}", f"PR liên quan: {sc.prs}",
                                           f"Branch v1.0/a-integration-preview, commit {git_commit()[:7]}", *extra],
         ms=4500)


def outro(page: Any, sc: Clip) -> None:
    passed = sum(c["ok"] for c in sc.checks)
    failed = [c["name"] for c in sc.checks if not c["ok"]]
    lines = [f"Bất biến đạt {passed}/{len(sc.checks)}"]
    lines += [f"Không đạt: {n}" for n in failed[:6]]
    if not failed:
        lines.append("Không có bất biến nào sai.")
    lines += [f"Bỏ qua (không tính): {k['name']}" for k in getattr(sc, "skips", [])]
    card(page, f"{sc.sid} · Kết quả", lines, ms=6000 if failed else 4500, tone="ok" if not failed else "bad")


# --------------------------------------------------------------------------- server / browser
def start_server(h: Harness, name: str, profile: str, db: str = "soc.db", require_ready: bool = True,
                 hold_file: Optional[Path] = None) -> Server:
    """profile: prod | shadow | hold | llm503 | llm429 | llm-config | ml-down."""
    state = h.sc.dir / "state"
    state.mkdir(exist_ok=True)
    base_profile = {"llm-config": "llm-fail", "ml-down": "ml-down"}.get(profile, "main")
    srv = Server(h.sc, name, base_profile, h.tokens, state / db)
    if profile not in ("shadow", "ml-down"):
        srv.env.update(PROD_ENV)
    if profile in ("llm503", "llm429"):
        srv.env.update(SOC_BRIEF_WORKER="gemini", GEMINI_API_KEY=FAKE_KEY, D_LLM_MAX_RETRIES="0",
                       E2E_FAKE_LLM="http503" if profile == "llm503" else "http429")
        srv.launcher = LAUNCHER
    if profile == "hold":
        srv.env["E2E_STUB_HOLD_FILE"] = str(hold_file)
        srv.launcher = LAUNCHER
    h.servers.append(srv)
    shown = public_env(srv.env)
    if srv.env.get("E2E_FAKE_LLM"):
        shown["GEMINI_API_KEY"] = "key giả (không gọi mạng, lỗi giả lập trong process)"
        shown["E2E_FAKE_LLM"] = srv.env["E2E_FAKE_LLM"]
    if srv.env.get("E2E_STUB_HOLD_FILE"):
        shown["E2E_STUB_HOLD_FILE"] = "<file giữ stub trong thư mục state>"
    shown["launcher"] = srv.launcher
    h.profiles[name] = shown
    info = srv.start(require_ready=require_ready)
    h.sc.observe(f"/ready của server {name}", info)
    return srv


def open_ui(h: Harness, actor: str, srv: Server, extra_intro: List[str], user: Optional[str] = "analyst-a",
            show_intro: bool = True) -> Any:
    ctx = h.browser.new_context(viewport=VIEW, record_video_dir=str(h.sc.dir / "_video" / actor),
                                record_video_size=VIEW, locale="vi-VN")
    page = ctx.new_page()
    sc = h.sc
    page.on("console", lambda m: sc.console.append(
        {"actor": actor, "type": m.type, "text": sc.masker(m.text)[:1000]}) if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: sc.console.append({"actor": actor, "type": "pageerror", "text": sc.masker(str(e))[:1000]}))

    def on_dialog(dialog: Any) -> None:
        sc.dialogs.append({"actor": actor, "type": dialog.type, "message": dialog.message})
        dialog.accept()

    page.on("dialog", on_dialog)
    h.contexts[actor] = {"ctx": ctx, "page": page, "trace": False}
    page.goto(srv.base + "/")
    if show_intro:
        intro(page, sc, extra_intro)
    if user:
        login(page, sc, h.tokens[user], user)
    ctx.tracing.start(screenshots=True, snapshots=True)
    h.contexts[actor]["trace"] = True
    return page


def login(page: Any, sc: Clip, token: str, user: str) -> None:
    say(page, sc, f"Đăng nhập dashboard bằng tài khoản {user}", "token sinh ngẫu nhiên mỗi lần chạy, ô nhập ẩn ký tự", ms=1200)
    page.get_by_label("Token truy cập").fill(token)
    page.get_by_role("button", name="Đăng nhập").click()
    _expect()(page.get_by_role("button", name="Đăng xuất")).to_be_visible()


def logout(page: Any) -> None:
    page.get_by_role("button", name="Đăng xuất").click()
    _expect()(page.get_by_label("Token truy cập")).to_be_visible()


def switch_server(page: Any, sc: Clip, srv: Server, token: str, user: str) -> None:
    """Mở UI của server mới. Cookie phiên theo host (không theo cổng) nên có thể đã đăng nhập sẵn."""
    page.goto(srv.base + "/")
    field, logout_button = page.get_by_label("Token truy cập"), page.get_by_role("button", name="Đăng xuất")
    _expect()(field.or_(logout_button).first).to_be_visible()
    if logout_button.count():
        logout(page)
    login(page, sc, token, user)


def ingest(h: Harness, srv: Server, events: List[Dict[str, Any]], label: str = "ingest") -> List[tuple]:
    return h.ingest(srv, events, label)


def flagged(results: List[tuple]) -> List[Dict[str, Any]]:
    return [r for s, r in results if s == 201 and isinstance(r, dict) and r.get("alert_id")]


def header_text(page: Any) -> str:
    return page.locator("header").first.inner_text() if page.locator("header").count() else page.inner_text("body")[:600]


def brief_dialog(page: Any) -> Any:
    return page.get_by_role("dialog", name="Incident Brief", exact=True)


def wait_until(fn: Callable[[], Any], timeout: float, interval: float = 1.0) -> Any:
    end = time.monotonic() + timeout
    value = fn()
    while not value and time.monotonic() < end:
        time.sleep(interval)
        value = fn()
    return value


def trace(h: Harness, srv: Server, event: Dict[str, Any]) -> tuple:
    return h.api(srv, "GET", f"/api/v1/runs/{event['run_id']}/events/{event['event_id']}", "reader-1", label="tra event")


# --------------------------------------------------------------------------- S01
def S01(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    hold = h.sc.dir / "state" / "release-stub"
    srv = start_server(h, "main", "hold", hold_file=hold)
    page = open_ui(h, "clip", srv, ["Brief: generator stub xác định của C (không gọi LLM).",
                                    "Worker stub bị giữ có chủ đích để thấy khoảng alert có trước brief."])
    hdr = header_text(page)
    chk(page, sc, f"header ghi model production {PROD_MODEL} và brief stub (chưa LLM thật)",
        PROD_MODEL in hdr and "stub" in hdr and "chưa LLM thật" in hdr, hdr[-200:])
    prod = registry_production()
    say(page, sc, "Đối chiếu model đang chạy với registry (stage production)",
        f"{PROD_MODEL} = DEC04 seed 42, ngưỡng t_R {PROD_ENV['SOC_ML_THRESHOLD_OVERRIDE']}, chỉ binary-review")
    chk(page, sc, "cấu hình server khớp model production của registry (DEC04 seed 42, t_R, binary-review)",
        prod["model_version"] == PROD_MODEL and prod.get("bundle_dir") == PROD_ENV["SOC_ML_BUNDLE_DIR"]
        and repr(float(prod["threshold"])) == PROD_ENV["SOC_ML_THRESHOLD_OVERRIDE"] and prod.get("policy_mode") == "binary-review",
        {k: prod.get(k) for k in ("model_version", "bundle_dir", "threshold", "policy_mode", "high_tier")})
    code, status = h.api(srv, "GET", "/api/v1/status", "reader-1", label="đọc status (model đang chạy)")
    status = status if isinstance(status, dict) else {}
    chk(page, sc, f"/api/v1/status: model_version {PROD_MODEL} (DEC04), policy binary-review",
        code == 200 and status.get("model_version") == PROD_MODEL and status.get("policy_mode") == "binary-review",
        {"status": code, "model_version": status.get("model_version"), "policy_mode": status.get("policy_mode")})
    batch = events[:30]
    say(page, sc, "Simulator gửi 30 event validation (không nhãn) qua API ingest",
        "model chấm từng event; event bị gắn cờ thành alert, còn lại Not flagged (không alert)")
    results = ingest(h, srv, batch)
    alerts = flagged(results)
    sc.observe("kết quả ingest (201 alert / 200 Not flagged)", {"201": sum(s == 201 for s, _ in results),
                                                              "200": sum(s == 200 for s, _ in results)})
    chk(page, sc, "mọi event được nhận (200/201)", all(s in (200, 201) for s, _ in results), [s for s, _ in results])
    if not chk(page, sc, "có alert được tạo", bool(alerts), len(alerts)):
        return
    say(page, sc, "Làm mới dashboard ngay sau khi gửi", "alert đã hiện, cột Brief ghi Đang tạo")
    ui_refresh(page)
    api_alerts = h.alerts(srv)
    status_now = {a["brief_status"] for a in api_alerts}
    aid = alerts[0]["alert_id"]
    row = ui_row(page, aid)
    _expect()(row).to_be_visible()
    sc.shot(page, "alert-hien-khi-brief-chua-xong")
    chk(page, sc, "alert hiện trên dashboard khi brief còn pending (chưa có BriefResult)",
        row.is_visible() and "Đang tạo" in row.inner_text() and status_now == {"pending"},
        {"brief_status": sorted(status_now)})
    code, _ = h.api(srv, "GET", f"/api/v1/alerts/{aid}/brief", "reader-1", label="đọc brief khi chưa xong")
    chk(page, sc, "API brief chưa có kết quả (không 200) lúc alert đã xem được", code != 200, code)
    chk(page, sc, "alert có score và priority Medium (binary-review)",
        all(a["priority"] == "Medium" and a["score"] is not None for a in api_alerts))
    code, tr = trace(h, srv, api_alerts[0])
    served = ((tr or {}).get("prediction") or {}).get("model_version") if isinstance(tr, dict) else None
    chk(page, sc, f"Prediction của alert ghi model_version {PROD_MODEL} (DEC04)", code == 200 and served == PROD_MODEL,
        {"status": code, "model_version": served})
    say(page, sc, "Mở chi tiết flow trong lúc brief chưa xong", "dữ liệu flow xem được ngay, không cần chờ brief")
    row.get_by_title("Xem chi tiết flow").click()
    modal = page.locator("div.fixed").filter(has_text="Chi Tiết Network Flow")
    _expect()(modal).to_be_visible()
    page.wait_for_timeout(1500)
    sc.shot(page, "flow-khi-brief-chua-xong")
    modal.get_by_role("button", name="Đóng", exact=True).click()
    say(page, sc, "Thả worker brief (generator stub, không gọi LLM)", "brief chuyển sang ready sau đó")
    hold.write_text("release\n", encoding="utf-8")
    states = h.wait_briefs(srv, [a["alert_id"] for a in api_alerts], 90)
    chk(page, sc, "mọi brief kết thúc ready sau khi thả worker", all(v == "ready" for v in states.values()),
        {v: list(states.values()).count(v) for v in set(states.values())})
    ui_refresh(page)
    _expect()(ui_row(page, aid).get_by_role("button", name="Xem Brief")).to_be_visible()
    say(page, sc, "Mở brief vừa xong", "huy hiệu ghi MOCK / STUB, chưa gọi LLM thật")
    ui_row(page, aid).get_by_role("button", name="Xem Brief").click()
    dialog = brief_dialog(page)
    _expect()(dialog).to_be_visible()
    page.wait_for_timeout(1500)
    sc.shot(page, "brief-stub")
    chk(page, sc, "brief ghi rõ MOCK / STUB", "MOCK / STUB" in dialog.inner_text())
    dialog.get_by_role("button", name="Đóng Incident Brief").click()
    after = {a["alert_id"]: a for a in h.alerts(srv)}
    chk(page, sc, "brief không đổi priority/score của alert",
        all((after[a["alert_id"]]["priority"], after[a["alert_id"]]["score"]) == (a["priority"], a["score"]) for a in api_alerts))
    sc.notes.append("Worker stub được giữ bằng file (launcher e2e) để quay khoảng alert có trước brief; không đổi code sản phẩm.")
    outro(page, sc)
    h.save_state(srv)


# --------------------------------------------------------------------------- S02
def S02(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    srv = start_server(h, "main", "prod")
    page = open_ui(h, "clip", srv, ["Phân vị train: bảng rút gọn từ reference train của monitor (#121)."])
    say(page, sc, "Gửi 30 event validation qua API ingest", "có alert để mở chi tiết")
    alerts = flagged(ingest(h, srv, events[:30]))
    if not chk(page, sc, "có alert", bool(alerts), len(alerts)):
        return
    aid = alerts[0]["alert_id"]
    status, dev = h.api(srv, "GET", f"/api/v1/alerts/{aid}/feature-deviation?top=5", "reader-1", label="feature deviation")
    chk(page, sc, "API feature-deviation trả 200", status == 200, status)
    ui_refresh(page)
    say(page, sc, f"Mở chi tiết flow của alert {aid[:18]}...", "có biểu đồ feature lệch so với dải p10-p90 của train")
    ui_row(page, aid).get_by_title("Xem chi tiết flow").click()
    chart = page.get_by_test_id("feature-deviation")
    _expect()(chart).to_be_visible()
    chart.scroll_into_view_if_needed()
    page.wait_for_timeout(1500)
    sc.shot(page, "bieu-do-feature-lech")
    rows = page.locator("[data-testid^='deviation-row-']")
    ui_features = [r.get_attribute("data-testid").removeprefix("deviation-row-") for r in rows.all()]
    api_features = [r.get("feature") for r in (dev or {}).get("top", [])]
    sc.observe("feature trên biểu đồ / API", {"ui": ui_features, "api": api_features})
    chk(page, sc, "feature trên biểu đồ khớp API, đúng thứ tự", ui_features == api_features and bool(ui_features),
        {"ui": ui_features, "api": api_features})
    count = page.get_by_test_id("deviation-count").inner_text()
    summary = (dev or {}).get("summary", {})
    chk(page, sc, "số feature ngoài dải trên UI khớp API",
        f"{summary.get('outside_band')}/{summary.get('evaluated')}" in count, {"ui": count, "api": summary})
    chk(page, sc, "không vẽ cột định danh cổng/số thứ tự TCP (sport, dsport, stcpb, dtcpb)",
        not set(ui_features) & set(EXCLUDED_DEVIATION), ui_features)
    say(page, sc, "Đọc chú thích dưới biểu đồ", "nói rõ nằm trong dải không có nghĩa là an toàn, không phải đóng góp của model")
    note = page.get_by_test_id("deviation-note")
    note.scroll_into_view_if_needed()
    page.wait_for_timeout(1800)
    note_text = note.inner_text()
    chk(page, sc, "chú thích ghi 'không có nghĩa là an toàn'", "không có nghĩa là an toàn" in note_text, note_text[:300])
    sc.shot(page, "chu-thich-bieu-do")
    flow_text = page.locator("div.fixed").filter(has_text="Chi Tiết Network Flow").inner_text()
    chk(page, sc, "chi tiết flow không hiện nhãn/attack_cat", "attack_cat" not in flow_text and "label" not in flow_text.lower().split())
    page.locator("div.fixed").filter(has_text="Chi Tiết Network Flow").get_by_role("button", name="Đóng", exact=True).click()
    outro(page, sc)
    h.save_state(srv)


# --------------------------------------------------------------------------- S03
def S03(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    srv = start_server(h, "main", "prod")
    page = open_ui(h, "clip", srv, ["Brief: generator stub xác định của C (không gọi LLM), retrieval corpus development."])
    say(page, sc, "Gửi 30 event và chờ brief stub xong", "ít nhất một brief ready")
    alerts = flagged(ingest(h, srv, events[:30]))
    if not chk(page, sc, "có alert", bool(alerts), len(alerts)):
        return
    states = h.wait_briefs(srv, [a["alert_id"] for a in alerts], 90)
    ready = [a for a in alerts if states.get(a["alert_id"]) == "ready"]
    if not chk(page, sc, "có brief ready", bool(ready), states):
        return
    aid = ready[0]["alert_id"]
    _, brief = h.api(srv, "GET", f"/api/v1/alerts/{aid}/brief", "reader-1", label="đọc brief")
    sc.observe("brief: model/prompt/corpus", {k: (brief or {}).get(k) for k in ("status", "model_version", "prompt_version", "corpus_version")})
    ui_refresh(page)
    say(page, sc, "Mở Incident Brief", "huy hiệu nguồn sinh MOCK / STUB, câu core 'cần xem xét (Review Required)'")
    ui_row(page, aid).get_by_role("button", name="Xem Brief").click()
    dialog = brief_dialog(page)
    _expect()(dialog).to_be_visible()
    page.wait_for_timeout(1500)
    sc.shot(page, "brief")
    origin = dialog.get_by_test_id("brief-origin")
    chk(page, sc, "huy hiệu nguồn sinh là mock/stub", origin.get_attribute("data-origin") == "mock"
        and "MOCK / STUB" in origin.inner_text(), [origin.get_attribute("data-origin"), origin.inner_text()])
    core = dialog.get_by_test_id("brief-core-status")
    core_text = core.inner_text() if core.count() else ""
    chk(page, sc, "câu core là 'cần xem xét (Review Required)'", "cần xem xét (Review Required)" in core_text, core_text)
    claims = dialog.locator("[data-claim-id][role='button']")
    n_claims = claims.count()
    sc.observe("số claim có citation", n_claims)
    if not chk(page, sc, "có claim có citation để bấm", n_claims > 0, n_claims):
        outro(page, sc)
        h.save_state(srv)
        return
    panel = dialog.get_by_test_id("claim-evidence")
    say(page, sc, "Bấm claim có citation", "hiện panel đối chiếu: loại thẻ, mã thẻ, nguồn được cite")
    chosen, kinds = None, []
    for k in range(min(n_claims, 8)):
        claim = claims.nth(k)
        claim.scroll_into_view_if_needed()
        claim.click()
        _expect()(panel).to_be_visible()
        kind = panel.get_by_test_id("claim-citation").first.get_attribute("data-source-kind")
        kinds.append(kind)
        if chosen is None:
            chosen = (claim, kind)
        if kind != "development_doc":
            chosen = (claim, kind)
            break
    sc.observe("loại thẻ của các claim đã bấm", kinds)
    target, kind = chosen
    claim_text = target.inner_text()
    cited = re.findall(r"\[([^\]]+)\]", claim_text)
    panel.scroll_into_view_if_needed()
    page.wait_for_timeout(2000)
    sc.shot(page, "claim-panel-nguon")
    ids = [x.inner_text() for x in panel.get_by_test_id("citation-id").all()]
    chk(page, sc, "mã thẻ trong panel khớp citation trong claim", bool(ids) and bool(set(ids) & set(cited) or not cited),
        {"claim": cited, "panel": ids})
    chk(page, sc, "panel ghi loại thẻ", panel.get_by_test_id("citation-kind").count() > 0
        and bool(panel.get_by_test_id("citation-kind").first.inner_text().strip()))
    if kind == "development_doc":
        sc.notes.append("Profile retrieval development (legacy-development.v1) chỉ có tài liệu .md; UI không nạp câu nguồn .md "
                        "vào panel mà cho link mở tài liệu. Câu nguồn tô sáng của thẻ PDF cần corpus đã review (không có trong repo).")
        link = panel.get_by_role("link", name="mở tài liệu để đối chiếu").first
        href = link.get_attribute("href") if link.count() else None
        status, doc = h.api(srv, "GET", (href or "").split("#")[0], "reader-1", label="mở tài liệu nguồn") if href else (None, None)
        chk(page, sc, "thẻ .md có link mở tài liệu nguồn, tài liệu trả 200", bool(href) and status == 200, {"href": href, "status": status})
        say(page, sc, "Mở tài liệu nguồn development được cite", "thấy đoạn tài liệu chứa bước xác minh của claim")
        page.goto(srv.base + href)
        page.wait_for_timeout(2500)
        sc.shot(page, "tai-lieu-nguon")
        body = page.inner_text("body")
        snippet = re.sub(r"\s*\[[^\]]+\]\s*$", "", claim_text).strip()[:40]
        chk(page, sc, "tài liệu nguồn chứa nội dung claim", snippet[:25] in body, {"claim": snippet, "found": snippet[:25] in body})
        page.go_back()
        _expect()(page.get_by_role("button", name="Đăng xuất")).to_be_visible()
        ui_refresh(page)
        ui_row(page, aid).get_by_role("button", name="Xem Brief").click()
        dialog = brief_dialog(page)
        _expect()(dialog).to_be_visible()
    else:
        source = panel.get_by_test_id("citation-source-text").first
        _expect()(source).to_be_visible()
        chk(page, sc, "câu nguồn được tải (không rỗng, không lỗi)", len(source.inner_text().strip()) > 20
            and panel.get_by_test_id("citation-error").count() == 0, source.inner_text()[:200])
        chk(page, sc, "panel nêu cách đánh dấu câu nguồn", panel.get_by_test_id("citation-span-note").count() > 0)
    say(page, sc, "Mở phần phiên bản và truy vết", "thấy model c-deterministic-stub-v1, prompt, corpus")
    dialog.locator("details summary").click()
    page.wait_for_timeout(1500)
    sc.shot(page, "truy-vet")
    chk(page, sc, "truy vết ghi model stub", "c-deterministic-stub-v1" in dialog.inner_text())
    dialog.get_by_role("button", name="Đóng Incident Brief").click()
    outro(page, sc)
    h.save_state(srv)


# --------------------------------------------------------------------------- S04
def S04(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    hold = h.sc.dir / "state" / "release-stub"
    srv = start_server(h, "main", "hold", hold_file=hold)
    page = open_ui(h, "clip", srv, ["Worker stub bị giữ có chủ đích để brief ở trạng thái pending.",
                                    "Nút 'Đang tạo' là thay đổi CHỈ của bản xem trước (không thuộc PR nào)."])
    say(page, sc, "Gửi 20 event validation", "alert hiện, brief pending")
    alerts = flagged(ingest(h, srv, events[30:50]))
    if not chk(page, sc, "có alert", bool(alerts), len(alerts)):
        return
    aid = alerts[0]["alert_id"]
    ui_refresh(page)
    row = ui_row(page, aid)
    chk(page, sc, "hàng alert ghi 'Đang tạo', vẫn có score", "Đang tạo" in row.inner_text()
        and re.search(r"\d\.\d{4}", row.inner_text()) is not None, row.inner_text()[:200])
    say(page, sc, "Bấm ô 'Đang tạo' để mở panel brief", "panel chỉ nêu trạng thái thật, không dựng nội dung brief")
    button = row.get_by_role("button", name="Đang tạo")
    if not chk(page, sc, "ô 'Đang tạo' là nút bấm được (bản xem trước)", button.count() == 1, button.count()):
        outro(page, sc)
        h.save_state(srv)
        return
    button.click()
    dialog = brief_dialog(page)
    _expect()(dialog).to_be_visible()
    page.wait_for_timeout(1800)
    sc.shot(page, "huy-hieu-dang-tao")
    origin = dialog.get_by_test_id("brief-origin")
    chk(page, sc, "huy hiệu 'Đang tạo' (origin pending)", origin.count() == 1 and origin.get_attribute("data-origin") == "pending"
        and "Đang tạo" in origin.inner_text(), origin.inner_text() if origin.count() else None)
    text = dialog.inner_text()
    chk(page, sc, "panel nói alert đã lưu và xem được ngay", "Alert đã được lưu" in text, text[:300])
    chk(page, sc, "panel không dựng nội dung brief (không có checklist/summary)",
        dialog.get_by_test_id("brief-summary").count() == 0 and dialog.get_by_test_id("brief-checklist").count() == 0)
    dialog.get_by_role("button", name="Đóng Incident Brief").click()
    say(page, sc, "Thả worker stub", "brief ready, nút đổi thành Xem Brief")
    hold.write_text("release\n", encoding="utf-8")
    states = h.wait_briefs(srv, [a["alert_id"] for a in alerts], 90)
    chk(page, sc, "brief ready sau khi thả worker", all(v == "ready" for v in states.values()), states)
    ui_refresh(page)
    _expect()(ui_row(page, aid).get_by_role("button", name="Xem Brief")).to_be_visible()
    sc.shot(page, "sau-khi-ready")
    sc.notes.append("Nút 'Đang tạo' và alert={briefAlert} là commit chỉ cho bản xem trước.")
    outro(page, sc)
    h.save_state(srv)


# --------------------------------------------------------------------------- S05
def short_alert_id(alert_id: str) -> str:
    """Giống shortAlertId trong app/ui/shell/briefToastModel.ts (#145): chỉ để so nội dung popup."""
    return f"{alert_id[:12]}..." if len(alert_id) > 16 else alert_id


def dismiss_toasts(page: Any) -> int:
    """Đóng mọi popup brief lỗi (nút Đóng thông báo) để popup không che nút trên bảng alert."""
    closed = 0
    buttons = page.get_by_test_id("brief-failure-toast").get_by_role("button", name="Đóng thông báo")
    while buttons.count() and closed < 10:
        buttons.first.click()
        closed += 1
        page.wait_for_timeout(300)
    return closed


def ingest_until_alert(h: Harness, srv: Server, events: List[Dict[str, Any]]) -> tuple:
    """Gửi lần lượt tới event đầu tiên thành alert. Trả (kết quả đã gửi, event còn lại)."""
    results: List[tuple] = []
    for index, event in enumerate(events):
        reply = ingest(h, srv, [event], "ingest từng event tới alert đầu tiên")
        results += reply
        if flagged(reply):
            return results, events[index + 1:]
    return results, []


def S05(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    cases = (("llm503", "ERR_LLM_HTTP_503", "Provider trả 503 (giả lập trong process)"),
             ("llm429", "ERR_LLM_HTTP_429", "Provider trả 429 (giả lập trong process)"),
             ("llm-config", "ERR_LLM_CONFIG", "Cấu hình sai: worker gemini nhưng không có key"))
    page = None
    popups: Dict[str, Any] = {}
    for index, (profile, code, label) in enumerate(cases):
        srv = start_server(h, profile, profile, db=f"{profile}.db", require_ready=False)
        if page is None:
            page = open_ui(h, "clip", srv, ["Không gọi LLM thật: 503/429 là lỗi giả lập trong process server,",
                                            "cấu hình sai là worker gemini không có key. D_LLM_MAX_RETRIES=0."])
        else:
            switch_server(page, sc, srv, h.tokens["analyst-a"], "analyst-a")
        ready_status, ready = http("GET", srv.base + "/ready", timeout=5)
        llm_ok = ((ready or {}).get("checks") or {}).get("brief_llm_configured") if isinstance(ready, dict) else None
        if profile == "llm-config":
            chk(page, sc, f"[{code}] /ready 503, check brief_llm_configured = false (#166), server vẫn nhận event",
                ready_status == 503 and llm_ok is False, {"status": ready_status, "brief_llm_configured": llm_ok})
        else:
            chk(page, sc, f"[{code}] /ready 200, brief_llm_configured = true (có key giả, lỗi xảy ra lúc gọi provider)",
                ready_status == 200 and llm_ok is True, {"status": ready_status, "brief_llm_configured": llm_ok})
        # Phần 1: một alert, để popup lẻ có nút "Xem alert" (quá 3 lỗi trong 30 s thì #145 gộp popup).
        say(page, sc, f"{label}: gửi lần lượt event tới khi có alert đầu tiên", "alert được tạo và lưu dù LLM lỗi")
        results, rest = ingest_until_alert(h, srv, events[:30])
        first = flagged(results)
        if not chk(page, sc, f"[{code}] có alert", bool(first), len(first)):
            continue
        aid = first[0]["alert_id"]
        state = h.wait_briefs(srv, [aid], 90)
        say(page, sc, "Chờ dashboard polling thấy brief chuyển failed (không bấm gì)",
            f"popup góc phải dưới: brief lỗi, mã {code}, alert vẫn được lưu, nút Xem alert", ms=1500, pos="top")
        toast = page.get_by_test_id("brief-failure-toast").filter(has_text=short_alert_id(aid))
        try:
            _expect()(toast.first).to_be_visible(timeout=15_000)
        except Exception:
            pass
        shown = toast.count() > 0 and toast.first.is_visible()
        toast_text = toast.first.inner_text() if shown else ""
        if shown:
            toast.first.hover()  # giữ popup (tự ẩn sau 10 s trừ khi hover) để quay và kiểm
        popups[code] = {"brief_status": state.get(aid), "kind": toast.first.get_attribute("data-kind") if shown else None,
                        "text": toast_text}
        sc.shot(page, f"popup-brief-loi-{code.lower()}")
        chk(page, sc, f"[{code}] popup xuất hiện khi brief chuyển failed", shown and state.get(aid) == "failed",
            {"brief_status": state.get(aid), "popup": shown}, pos="top")
        chk(page, sc, f"[{code}] popup ghi đúng mã lỗi {code} và 'Alert vẫn được lưu'",
            f"mã {code}" in toast_text and "Alert vẫn được lưu" in toast_text, toast_text[:300], pos="top")
        view = toast.first.get_by_role("button", name="Xem alert") if shown else None
        clicked_view = bool(view is not None and view.count())
        if clicked_view:
            page.wait_for_timeout(1200)
            view.click()
        else:
            dismiss_toasts(page)
            ui_refresh(page)
            ui_row(page, aid).get_by_role("button", name="Failed").click()
        dialog = brief_dialog(page)
        _expect()(dialog).to_be_visible()
        page.wait_for_timeout(1800)
        sc.shot(page, f"panel-loi-{code.lower()}")
        full = dialog.text_content() or ""
        text = dialog.inner_text()
        chk(page, sc, f"[{code}] nút 'Xem alert' trên popup mở panel brief lỗi của đúng alert đó",
            clicked_view and aid in full and f"Mã lỗi: {code}" in text,
            {"bam_xem_alert": clicked_view, "alert_trong_panel": aid in full, "popup_con_lai": toast.count()}, pos="top")
        chk(page, sc, f"[{code}] panel lỗi hiện mã lỗi và 'Alert vẫn được giữ'", f"Mã lỗi: {code}" in text and "Alert vẫn được giữ" in text,
            text[:300])
        flow_button = dialog.get_by_role("button", name="Xem chi tiết flow")
        chk(page, sc, f"[{code}] panel lỗi có nút 'Xem chi tiết flow'", flow_button.count() > 0,
            "panel chỉ có câu hướng dẫn dùng nút trên bảng" if flow_button.count() == 0 else None)
        modal = page.locator("div.fixed").filter(has_text="Chi Tiết Network Flow")
        if flow_button.count():
            say(page, sc, "Bấm 'Xem chi tiết flow' trong panel lỗi", "panel brief đóng, mở chi tiết flow của cùng alert", ms=1500)
            flow_button.first.click()
            _expect()(modal).to_be_visible()
            page.wait_for_timeout(1500)
            sc.shot(page, f"flow-tu-panel-loi-{code.lower()}")
            chk(page, sc, f"[{code}] nút 'Xem chi tiết flow' mở flow của đúng alert, panel brief đã đóng",
                aid in (modal.first.text_content() or "") and brief_dialog(page).count() == 0)
        else:
            dialog.get_by_role("button", name="Đóng Incident Brief").click()
            say(page, sc, "Mở flow bằng nút trên bảng alert", "dữ liệu flow vẫn xem được khi brief lỗi", ms=1500)
            dismiss_toasts(page)
            ui_row(page, aid).get_by_title("Xem chi tiết flow").click()
            _expect()(modal).to_be_visible()
            page.wait_for_timeout(1200)
        modal.get_by_role("button", name="Đóng", exact=True).click()
        # Phần 2: phần còn lại của 30 event, nhiều brief lỗi cùng lúc.
        say(page, sc, f"Gửi nốt {len(rest)} event còn lại của lô 30", "các alert mới đều failed; nhiều lỗi dồn dập thì popup gộp",
            pos="top")
        more = ingest(h, srv, rest)
        results += more
        alerts = first + flagged(more)
        chk(page, sc, f"[{code}] mọi event được nhận", all(s in (200, 201) for s, _ in results), [s for s, _ in results])
        states = h.wait_briefs(srv, [a["alert_id"] for a in alerts], 90)
        page.wait_for_timeout(6000)  # một chu kỳ polling 5 s của dashboard
        kinds = [page.get_by_test_id("brief-failure-toast").nth(i).get_attribute("data-kind")
                 for i in range(page.get_by_test_id("brief-failure-toast").count())]
        popups[code]["sau_lo_30"] = {"so_alert": len(alerts), "popup_dang_hien": kinds}
        sc.shot(page, f"popup-sau-lo-{code.lower()}")
        chk(page, sc, f"[{code}] mọi brief kết thúc failed (không treo pending)", all(v == "failed" for v in states.values()), states)
        now = {a["alert_id"]: a for a in h.alerts(srv)}
        chk(page, sc, f"[{code}] alert còn đủ, priority/score không đổi, case open",
            len(now) == len(alerts) and all((now[a["alert_id"]]["priority"], now[a["alert_id"]]["score"], now[a["alert_id"]]["case_status"])
                                            == (a["priority"], a["score"], "open") for a in alerts), len(now))
        status, brief = h.api(srv, "GET", f"/api/v1/alerts/{aid}/brief", "reader-1", label="đọc brief lỗi")
        chk(page, sc, f"[{code}] BriefResult failure có mã {code}",
            status == 200 and (brief or {}).get("status") == "failure" and (brief or {}).get("error_code") == code,
            {"status": status, "error_code": (brief or {}).get("error_code")})
        dismiss_toasts(page)
        if index == 0:
            ui_refresh(page)
            say(page, sc, "Analyst vẫn xử lý alert khi brief lỗi: bấm Xác nhận", "case chuyển acknowledged, priority giữ nguyên")
            ui_action(page, aid, "Xác nhận", "E2E: brief lỗi, xem tay dữ liệu flow")
            a = h.alert(srv, aid)
            chk(page, sc, f"[{code}] vẫn xác nhận được alert, priority/score giữ nguyên",
                a["case_status"] == "acknowledged" and (a["priority"], a["score"]) == (first[0]["priority"], first[0]["score"]))
        h.save_state(srv, f"state-after-{profile}")
        srv.stop()
    sc.observe("popup brief lỗi theo ca (loại, nội dung, popup còn hiện sau lô 30)", popups)
    sc.notes.append("Popup lẻ có nút Xem alert chỉ khi không quá 3 lỗi trong 30 s (#145); vì vậy mỗi ca gửi tới alert "
                    "đầu tiên, kiểm popup, rồi mới gửi phần còn lại.")
    outro(page, sc)


# --------------------------------------------------------------------------- S06
def S06(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    srv = start_server(h, "main", "prod")
    page = open_ui(h, "clip", srv, ["Event sai lấy từ một event validation rồi sửa có chủ đích (ghi rõ từng loại)."])
    say(page, sc, "Gửi 20 event hợp lệ", "có alert Medium")
    ingest(h, srv, events[100:120])
    ui_refresh(page)
    count_before = len(h.alerts(srv))
    base_event = events[120]
    bad = []
    missing = json.loads(json.dumps(base_event)); missing["event_id"] = "e2e-invalid-thieu-sttl"; del missing["features"]["sttl"]
    leak = json.loads(json.dumps(base_event)); leak["event_id"] = "e2e-invalid-co-label"; leak["features"]["label"] = 1
    wrong = json.loads(json.dumps(base_event)); wrong["event_id"] = "e2e-invalid-sai-kieu"; wrong["features"]["sbytes"] = "abc"
    say(page, sc, "Gửi 3 record sai: thiếu feature sttl, có trường label, sbytes sai kiểu", "422, không lưu, không gọi ML, không thành alert")
    for name, event in (("thiếu feature sttl", missing), ("có trường label", leak), ("sbytes sai kiểu", wrong)):
        status, reply = h.api(srv, "POST", "/api/v1/events", "sim-ingest", event, label=f"event lỗi: {name}")
        tstatus, _ = trace(h, srv, event)
        bad.append({"case": name, "status": status, "error_code": (reply or {}).get("error_code") if isinstance(reply, dict) else None,
                    "trace": tstatus})
        chk(page, sc, f"record {name}: 422 và không lưu state", status == 422 and tstatus == 404, bad[-1], ms=900)
    ui_refresh(page)
    chk(page, sc, "số alert không đổi sau record sai", len(h.alerts(srv)) == count_before, {"truoc": count_before, "sau": len(h.alerts(srv))})
    srv.stop()
    srv2 = start_server(h, "ml-hong", "ml-down", require_ready=False)
    switch_server(page, sc, srv2, h.tokens["analyst-a"], "analyst-a")
    say(page, sc, "Cùng DB, khởi động lại với bundle ML không tồn tại; gửi 10 event", "mọi event thành alert Unscored, score N/A, không có Not flagged")
    results = ingest(h, srv2, events[130:140])
    chk(page, sc, "ML hỏng: mọi event thành alert Unscored (201), không Not flagged",
        all(s == 201 and isinstance(r, dict) and r.get("priority") == "Unscored" and r.get("score") is None
            and r.get("outcome") == "Unscored" for s, r in results),
        [(s, (r or {}).get("priority"), (r or {}).get("outcome")) for s, r in results])
    unscored = [a for a in h.alerts(srv2) if a["priority"] == "Unscored"]
    chk(page, sc, "alert Unscored không có brief job", all(a["brief_status"] == "not_requested" for a in unscored))
    ui_refresh(page)
    page.locator("select").first.select_option("Unscored")
    page.wait_for_timeout(1200)
    sc.shot(page, "loc-unscored")
    body = page.locator("tbody").inner_text()
    chk(page, sc, "UI hiện Unscored với score N/A", bool(unscored) and "N/A" in ui_row(page, unscored[0]["alert_id"]).inner_text())
    chk(page, sc, "bảng không có chữ Normal / Not flagged / an toàn", not re.search(r"Normal|Not flagged|an toàn", body), body[:200])
    say(page, sc, "Xem bảng đầy đủ (bỏ lọc)", "Medium và Unscored cùng hiện; Unscored không bị ẩn", ms=1800)
    page.locator("select").first.select_option(index=0)
    page.wait_for_timeout(1200)
    sc.shot(page, "medium-va-unscored")
    outro(page, sc)
    h.save_state(srv2)


# --------------------------------------------------------------------------- S07
def S07(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    srv = start_server(h, "main", "prod")
    page = open_ui(h, "clip", srv, [])
    batch = events[150:170]
    say(page, sc, "Gửi 20 event validation lần đầu", "tạo một số alert")
    first = ingest(h, srv, batch)
    alerts = flagged(first)
    if not chk(page, sc, "có alert", bool(alerts), len(alerts)):
        return
    ui_refresh(page)
    n = len(h.alerts(srv))
    _expect()(page.get_by_text(f"/ {n} cảnh báo").first).to_be_visible()
    target_alert = alerts[0]
    event = next(e for e in batch if e["event_id"] == target_alert["event_id"])
    say(page, sc, f"Gửi lại đúng event {event['event_id']} (cùng run_id, event_id, payload)", "trả kết quả cũ, duplicate=true, cùng alert_id")
    status, reply = h.api(srv, "POST", "/api/v1/events", "sim-ingest", event, label="gửi lại cùng event")
    chk(page, sc, "gửi lại: duplicate=true, cùng alert_id",
        isinstance(reply, dict) and reply.get("duplicate") is True and reply.get("alert_id") == target_alert["alert_id"],
        {"status": status, "duplicate": (reply or {}).get("duplicate") if isinstance(reply, dict) else None})
    say(page, sc, "Gửi lại cả 20 event", "không tạo alert mới")
    again = ingest(h, srv, batch, "gửi lại")
    chk(page, sc, "gửi lại cả lô: mọi kết quả đều duplicate, số alert không đổi",
        all(isinstance(r, dict) and r.get("duplicate") is True for s, r in again if s in (200, 201)) and len(h.alerts(srv)) == n,
        {"truoc": n, "sau": len(h.alerts(srv))})
    changed = json.loads(json.dumps(event))
    changed["features"]["sbytes"] = int(changed["features"]["sbytes"]) + 1
    say(page, sc, "Gửi cùng event_id nhưng payload khác (sbytes + 1)", "409 EVENT_PAYLOAD_CONFLICT, không ghi đè alert cũ")
    status, reply = h.api(srv, "POST", "/api/v1/events", "sim-ingest", changed, label="cùng event_id, payload khác")
    chk(page, sc, "payload khác: 409 EVENT_PAYLOAD_CONFLICT", status == 409 and (reply or {}).get("error_code") == "EVENT_PAYLOAD_CONFLICT", status)
    after = h.alert(srv, target_alert["alert_id"])
    chk(page, sc, "alert cũ giữ nguyên score/priority", (after["score"], after["priority"]) == (target_alert["score"], target_alert["priority"]))
    ui_refresh(page)
    _expect()(page.get_by_text(f"/ {n} cảnh báo").first).to_be_visible()
    sc.shot(page, "so-alert-khong-doi")
    chk(page, sc, f"dashboard vẫn {n} cảnh báo", True, n)
    outro(page, sc)
    h.save_state(srv)


# --------------------------------------------------------------------------- S08
def S08(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    srv = start_server(h, "main", "prod")
    alerts = flagged(ingest(h, srv, events[200:230]))
    page = open_ui(h, "clip", srv, ["Đã gửi trước 30 event validation để có alert."], user=None)
    if not chk(page, sc, "có ít nhất 2 alert", len(alerts) >= 2, len(alerts)):
        return
    aid, aid2 = alerts[0]["alert_id"], alerts[1]["alert_id"]
    act = {"action": "acknowledge", "reason": "E2E: thử quyền"}
    say(page, sc, "Chưa đăng nhập: dashboard chỉ có ô nhập token", "API không token trả 401")
    for name, user, token, method, path, body, expected in (
        ("không token đọc alert", None, None, "GET", "/api/v1/alerts", None, 401),
        ("token sai đọc alert", None, "token-khong-ton-tai-0123456789", "GET", "/api/v1/alerts", None, 401),
        ("không token làm action", None, None, "POST", f"/api/v1/alerts/{aid}/actions", act, 401),
        ("reader làm action", "reader-1", None, "POST", f"/api/v1/alerts/{aid}/actions", act, 403),
        ("ingest đọc alert", "sim-ingest", None, "GET", "/api/v1/alerts", None, 403),
        ("analyst gửi event", "analyst-a", None, "POST", "/api/v1/events", events[240], 403),
    ):
        status, _ = h.api(srv, method, path, user, body, label=f"quyền: {name}", token=token)
        chk(page, sc, f"backend: {name} -> {expected}", status == expected, status, ms=900)
    say(page, sc, "Đăng nhập bằng token sai", "UI báo Token không hợp lệ")
    page.get_by_label("Token truy cập").fill("token-sai-hoan-toan-0123456789")
    page.get_by_role("button", name="Đăng nhập").click()
    _expect()(page.get_by_text("Token không hợp lệ").first).to_be_visible()
    sc.shot(page, "token-sai")
    login(page, sc, h.tokens["reader-1"], "reader-1")
    ui_refresh(page)
    say(page, sc, "Reader bấm 'Xác nhận' trên alert", "bị chặn, không mở hộp thoại action, backend 403")
    ui_open_action(page, aid, "Xác nhận")
    page.wait_for_timeout(1000)
    chk(page, sc, "UI không mở hộp thoại action cho reader", page.get_by_role("button", name="Xác nhận hành động").count() == 0)
    chk(page, sc, "alert vẫn open, audit không có action", h.alert(srv, aid)["case_status"] == "open" and not h.audit_actions(srv, aid))
    logout(page)
    login(page, sc, h.tokens["analyst-a"], "analyst-a")
    ui_refresh(page)
    say(page, sc, "Analyst đóng alert (Xác nhận rồi Đóng)", "case closed, audit 2 action")
    ui_action(page, aid, "Xác nhận", "E2E: tiếp nhận")
    ui_action(page, aid, "Đóng", "E2E: đóng hồ sơ")
    chk(page, sc, "case closed sau 2 action", h.alert(srv, aid)["case_status"] == "closed")
    say(page, sc, "Thao tác sai case: bấm 'Xác nhận' trên alert đã closed", "backend 409, trạng thái giữ closed")
    ui_open_action(page, aid, "Xác nhận")
    opened = page.get_by_role("button", name="Xác nhận hành động").count() > 0
    sc.observe("UI vẫn mở hộp thoại action trên alert đã closed", opened)
    if opened:
        ui_submit_action(page, "E2E: thao tác trên alert đã đóng")
        page.wait_for_timeout(2000)
        sc.shot(page, "thao-tac-alert-da-dong")
        if page.get_by_role("button", name="Hủy").count():
            page.get_by_role("button", name="Hủy").click()
    status, reply = h.api(srv, "POST", f"/api/v1/alerts/{aid}/actions", "analyst-a",
                          {"action": "acknowledge", "reason": "E2E: sai trạng thái"}, label="action sai trạng thái")
    chk(page, sc, "backend: action trên alert closed -> 409", status == 409, status)
    status, _ = h.api(srv, "POST", "/api/v1/alerts/alert-khong-ton-tai/actions", "analyst-a", act, label="action alert không tồn tại")
    chk(page, sc, "backend: action trên alert không tồn tại -> 404", status == 404, status)
    acts = h.audit_actions(srv, aid)
    chk(page, sc, "alert vẫn closed, audit đúng 2 action của analyst-a",
        h.alert(srv, aid)["case_status"] == "closed" and len(acts) == 2 and all(a["user_id"] == "analyst-a" for a in acts),
        [(a["user_id"], a["details"]) for a in acts])
    chk(page, sc, "alert khác không bị ảnh hưởng", h.alert(srv, aid2)["case_status"] == "open")
    outro(page, sc)
    h.save_state(srv)


# --------------------------------------------------------------------------- S09
def S09(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    srv = start_server(h, "main", "prod")
    page = open_ui(h, "clip", srv, ["Brief: generator stub xác định của C (không gọi LLM)."])
    batch = events[300:360]
    say(page, sc, "Gửi 60 event validation", "có cả alert lẫn Not flagged")
    results = ingest(h, srv, batch)
    alerts = flagged(results)
    not_flagged = [(e, r) for e, (s, r) in zip(batch, results) if s == 200]
    sc.observe("201 alert / 200 Not flagged", [len(alerts), len(not_flagged)])
    chk(page, sc, "Not flagged: 200, outcome 'Not flagged', không có alert_id",
        bool(not_flagged) and all(isinstance(r, dict) and r.get("outcome") == "Not flagged" and not r.get("alert_id") for _, r in not_flagged),
        [r for _, r in not_flagged[:3]])
    e0 = not_flagged[0][0] if not_flagged else None
    if e0:
        tstatus, tr = trace(h, srv, e0)
        sc.observe("trace event Not flagged", tr)
        chk(page, sc, "trace event Not flagged có state not_flagged, không có alert",
            tstatus == 200 and (tr or {}).get("state") == "not_flagged" and not (tr or {}).get("alert_id"), (tr or {}).get("state"))
    h.wait_briefs(srv, [a["alert_id"] for a in alerts], 90)
    ui_refresh(page)
    say(page, sc, "Đọc bảng alert", "score là số thập phân 4 chữ số, không có %; nhãn 'Cần xem xét', không có Normal/an toàn")
    sc.shot(page, "bang-alert")
    body = page.locator("tbody").inner_text()
    scores = [c.inner_text().strip() for c in page.locator("tbody tr td:nth-child(4)").all()]
    sc.observe("score trên bảng (5 đầu)", scores[:5])
    chk(page, sc, "score dạng 0.xxxx, không có %", bool(scores) and all(re.fullmatch(r"[01]\.\d{4}|N/A", s) for s in scores)
        and "%" not in body, scores[:5])
    nf_ids = {e["event_id"] for e, _ in not_flagged}
    chk(page, sc, "event Not flagged không xuất hiện trong bảng alert", not any(i in body for i in nf_ids))
    whole = page.inner_text("body")
    chk(page, sc, "trang không có chữ Normal / Safe / Benign", not re.search(r"\b(Normal|Safe|Benign)\b", whole))
    unsafe = [m.start() for m in re.finditer("an toàn", whole) if "không" not in whole[max(0, m.start() - 40):m.start()]]
    chk(page, sc, "mọi chữ 'an toàn' đi kèm phủ định", not unsafe, [whole[max(0, i - 40):i + 10] for i in unsafe][:3])
    score_spans = page.locator("tbody tr td:nth-child(4) span[title]")
    hint = score_spans.first.get_attribute("title") if score_spans.count() else ""
    chk(page, sc, "score có chú thích 'không phải xác suất'", "không phải xác suất" in (hint or ""), hint)
    stat = page.get_by_text("Cần xem xét (binary-review)")
    chk(page, sc, "thẻ thống kê ghi 'Cần xem xét (binary-review)', không ghi Nguy cấp", stat.count() > 0 and "Nguy Cấp" not in whole)
    api_alert = h.alerts(srv)[0]
    chk(page, sc, "API alert không có label / attack_cat", not {"label", "attack_cat"} & set(api_alert)
        and not {"label", "attack_cat"} & set(api_alert.get("flow_features") or {}))
    ready = [a for a in h.alerts(srv) if a["brief_status"] == "ready"]
    if ready:
        say(page, sc, "Mở brief (stub)", "câu core 'cần xem xét', không kết luận nhóm tấn công")
        ui_row(page, ready[0]["alert_id"]).get_by_role("button", name="Xem Brief").click()
        dialog = brief_dialog(page)
        _expect()(dialog).to_be_visible()
        page.wait_for_timeout(1500)
        sc.shot(page, "brief-an-toan")
        core = dialog.get_by_test_id("brief-core-status")
        core_text = core.inner_text() if core.count() else ""
        chk(page, sc, "câu core không nêu nhóm tấn công", not any(c in core_text for c in CATEGORIES) and "cần xem xét" in core_text, core_text)
        text = dialog.inner_text()
        found = [c for c in CATEGORIES if re.search(rf"\b{c}\b", text)]
        sc.observe("tên nhóm tấn công xuất hiện trong brief (nếu có)", found)
        cat_cites = dialog.locator("[data-claim-id][role='button']").filter(has_text="category:")
        if cat_cites.count():
            cat_cites.first.click()
            kind = dialog.get_by_test_id("claim-evidence").inner_text()
            chk(page, sc, "thẻ category ghi 'không phải kết luận'", "không phải kết luận" in kind, kind[:300])
        else:
            sc.observe("brief không cite thẻ category", "không có claim category để kiểm chú thích")
        dialog.get_by_role("button", name="Đóng Incident Brief").click()
    outro(page, sc)
    h.save_state(srv)


# --------------------------------------------------------------------------- S11
def S11(h: Harness) -> None:
    sc, events = h.sc, load_fixture()
    srv = start_server(h, "production", "prod")
    page = open_ui(h, "clip", srv, ["Production: seed 42 tại t_R (#132). Shadow/rollback: ml/bundle mặc định.",
                                    "Test cổng phát hành (#149) chạy riêng trong job, log trong artifact."])
    hdr = header_text(page)
    chk(page, sc, f"header ghi model production {PROD_MODEL}", PROD_MODEL in hdr, hdr[-160:])
    say(page, sc, "Gửi 30 event bằng bundle production", "alert chấm bằng seed 42")
    first = flagged(ingest(h, srv, events[400:430]))
    _, st = h.api(srv, "GET", "/api/v1/status", "reader-1", label="status production")
    prod_version = (st or {}).get("model_version")
    _, tr = trace(h, srv, next(e for e in events[400:430] if e["event_id"] == first[0]["event_id"])) if first else (None, None)
    sc.observe("model production theo /status và trace", {"status": prod_version, "trace": (tr or {}).get("prediction")})
    ui_refresh(page)
    sc.shot(page, "production")
    before = {a["alert_id"]: a for a in h.alerts(srv)}
    srv.stop()
    say(page, sc, "Rollback: bỏ SOC_ML_BUNDLE_DIR và ngưỡng override, khởi động lại cùng DB", "server lên với bundle shadow ml/bundle")
    srv2 = start_server(h, "shadow", "shadow")
    switch_server(page, sc, srv2, h.tokens["analyst-a"], "analyst-a")
    hdr2 = header_text(page)
    _, st2 = h.api(srv2, "GET", "/api/v1/status", "reader-1", label="status sau rollback")
    shadow_version = (st2 or {}).get("model_version")
    sc.observe("model sau rollback", shadow_version)
    chk(page, sc, "sau rollback model khác production và header cập nhật", shadow_version not in (None, prod_version)
        and str(shadow_version) in hdr2, {"truoc": prod_version, "sau": shadow_version})
    after = {a["alert_id"]: a for a in h.alerts(srv2)}
    chk(page, sc, "alert cũ còn đủ, giữ score/priority/case", set(before) <= set(after)
        and all((after[i]["score"], after[i]["priority"], after[i]["case_status"]) == (before[i]["score"], before[i]["priority"], before[i]["case_status"]) for i in before),
        {"truoc": len(before), "sau": len(after)})
    say(page, sc, "Gửi 30 event mới sau rollback", "event mới chấm bằng bundle shadow")
    new = flagged(ingest(h, srv2, events[430:460]))
    if new:
        _, tr2 = trace(h, srv2, next(e for e in events[430:460] if e["event_id"] == new[0]["event_id"]))
        sc.observe("trace event mới sau rollback", (tr2 or {}).get("prediction"))
        pv = json.dumps((tr2 or {}).get("prediction") or {})
        chk(page, sc, "event mới ghi model shadow trong trace", str(shadow_version) in pv, pv[:300])
    ui_refresh(page)
    sc.shot(page, "sau-rollback")
    outro(page, sc)
    h.save_state(srv2)


# --------------------------------------------------------------------------- S10 (cần compose monitoring)
def _grafana_env() -> Dict[str, str]:
    need = ("E2E_GRAFANA_URL", "E2E_PROMETHEUS_URL", "E2E_MONITOR_STATUS_DIR", "GRAFANA_ADMIN_PASSWORD")
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"S10 cần biến môi trường: {missing}")
    return {k: os.environ[k] for k in need}


def _prom_alert_state(prom: str, name: str) -> str:
    status, body = http("GET", prom + "/api/v1/alerts")
    if status != 200 or not isinstance(body, dict):
        return "unknown"
    states = [a.get("state") for a in body.get("data", {}).get("alerts", []) if a.get("labels", {}).get("alertname") == name]
    return "firing" if "firing" in states else ("pending" if "pending" in states else "inactive")


def _prom_value(prom: str, query: str) -> Optional[float]:
    status, body = http("GET", prom + "/api/v1/query?query=" + urllib.request.quote(query))
    try:
        return float(body["data"]["result"][0]["value"][1])
    except (TypeError, KeyError, IndexError, ValueError):
        return None


def _prom_series(prom: str, query: str) -> List[Dict[str, str]]:
    status, body = http("GET", prom + "/api/v1/query?query=" + urllib.request.quote(query))
    try:
        return [dict(r["metric"]) for r in body["data"]["result"]]
    except (TypeError, KeyError):
        return []


MODEL_ROW = "Sức khỏe model (monitor drift theo lô)"
MODEL_ROW_PANELS = ("Detector suy giảm (kênh ttl_drift)", "Alarm theo kênh (cửa sổ cuối)", "Lần chạy monitor gần nhất")


def _place_status(directory: Path, source: Optional[Path]) -> None:
    target = directory / "monitor-status.json"
    if source is None:
        target.unlink(missing_ok=True)
        return
    tmp = directory / ".monitor-status.tmp"
    tmp.write_bytes(source.read_bytes())
    os.replace(tmp, target)


def S10(h: Harness) -> None:
    sc = h.sc
    env = _grafana_env()
    graf, prom, status_dir = env["E2E_GRAFANA_URL"], env["E2E_PROMETHEUS_URL"], Path(env["E2E_MONITOR_STATUS_DIR"])
    examples = ROOT / "evaluation" / "reports" / "v1.0.0-A-monitor-status" / "examples"
    control, degraded = examples / "monitor-status.control.json", examples / "monitor-status.ttl_shift.json"
    sc.notes.append("File monitor-status đặt thủ công từ examples của #162 (control, ttl_shift) vào thư mục mount của compose.")
    sc.notes.append("Luật SocMonitorStale có for: 15m; clip ghép 3 đoạn, đoạn chờ không quay.")
    sc.notes.append("Compose dùng model mặc định của #165 (không truyền SOC_ML_BUNDLE_DIR/SOC_ML_THRESHOLD_OVERRIDE).")
    dash = graf + "/d/soc-operations?orgId=1&refresh=10s&from=now-30m&to=now&kiosk"

    def grafana_page(actor: str, head: str, lines: List[str]) -> Any:
        ctx = h.browser.new_context(viewport=VIEW, record_video_dir=str(sc.dir / "_video" / actor), record_video_size=VIEW,
                                    locale="vi-VN")
        # Đăng nhập Grafana bằng API (cookie phiên vào context), không gõ mật khẩu trên video.
        reply = ctx.request.post(graf + "/login", data={"user": "admin", "password": env["GRAFANA_ADMIN_PASSWORD"]})
        sc.observe(f"đăng nhập Grafana qua API ({actor})", reply.status)
        page = ctx.new_page()
        h.contexts[actor] = {"ctx": ctx, "page": page, "trace": False}
        page.goto(dash)
        page.wait_for_timeout(4000)
        card(page, head, lines, ms=4500)
        return page

    def show_model_row(page: Any, hold_ms: int = 8000) -> tuple:
        """Cuộn tới tiêu đề hàng (không phải chữ trong panel Cách đọc), dừng để panel nạp và hiện đủ.

        Trả (chữ trên trang, {panel: nằm trọn trong khung hình}).
        """
        row = page.get_by_text(MODEL_ROW, exact=True).first
        try:
            row.wait_for(timeout=15000)
            row.evaluate("e => e.scrollIntoView({block: 'start'})")
        except Exception:
            page.mouse.move(VIEW["width"] / 2, VIEW["height"] / 2)
            page.mouse.wheel(0, 2400)
        page.wait_for_timeout(hold_ms)
        visible = {}
        for title in MODEL_ROW_PANELS:
            box = None
            try:
                box = page.get_by_text(title, exact=True).first.bounding_box(timeout=3000)
            except Exception:
                pass
            visible[title] = bool(box) and box["y"] >= 0 and box["y"] + box["height"] <= VIEW["height"]
        return page.inner_text("body"), visible

    def show_prom_alerts(page: Any, name: str) -> None:
        page.goto(prom + "/alerts")
        page.wait_for_timeout(2500)
        try:
            rule = page.get_by_text(name, exact=True).first
            rule.scroll_into_view_if_needed(timeout=5000)
            rule.click(timeout=5000)  # mở chi tiết luật: expr, for, trạng thái
        except Exception:
            pass
        page.wait_for_timeout(3500)

    # Đoạn 1: bình thường
    _place_status(status_dir, control)
    available = wait_until(lambda: _prom_value(prom, "soc_monitor_status_available") == 1.0, 120, 5)
    p1 = grafana_page("p1-binh-thuong", f"{sc.sid} · {sc.title}",
                      [f"Mục tiêu: {sc.goal}", f"PR liên quan: {sc.prs}", f"Commit {git_commit()[:7]}",
                       "Đoạn 1/3: file monitor-status bình thường (control, examples của #162)."])
    prod = registry_production()
    want_threshold = repr(float(prod["threshold"]))
    say(p1, sc, "Xem bảng 'Model và policy đang chạy' (đầu dashboard)",
        f"model {prod['model_version']} (DEC04 seed 42), ngưỡng t_R {want_threshold} đủ chữ số", ms=3500)
    p1.wait_for_timeout(2500)
    sc.shot(p1, "bang-model-dec04")
    top_text = p1.inner_text("body")
    infos = _prom_series(prom, "soc_model_info == 1")
    sc.observe("soc_model_info qua Prometheus (nguồn bảng model)", infos)
    chk(p1, sc, f"Prometheus soc_model_info: model {prod['model_version']} (DEC04), threshold {want_threshold}",
        len(infos) == 1 and infos[0].get("model_version") == prod["model_version"] == PROD_MODEL
        and infos[0].get("threshold") == want_threshold == PROD_ENV["SOC_ML_THRESHOLD_OVERRIDE"], infos)
    chk(p1, sc, f"bảng model trên Grafana hiện {PROD_MODEL} và cột ngưỡng {want_threshold} (đủ chữ số)",
        PROD_MODEL in top_text and want_threshold in top_text,
        {"model": PROD_MODEL in top_text, "nguong": want_threshold in top_text})
    say(p1, sc, "Cuộn xuống hàng 'Sức khỏe model' với file trạng thái bình thường",
        "thấy 3 panel: detector suy giảm = 0, alarm theo kênh, tuổi lần chạy monitor", ms=1500)
    text, visible = show_model_row(p1)
    sc.shot(p1, "suc-khoe-binh-thuong")
    chk(p1, sc, "khung hình thấy trọn 3 panel của hàng Sức khỏe model (degraded, alarm, tuổi lần chạy)",
        all(visible.values()), visible)
    chk(p1, sc, "Prometheus đọc được file (soc_monitor_status_available = 1)", bool(available))
    chk(p1, sc, "soc_monitor_degraded = 0 khi file bình thường", _prom_value(prom, "soc_monitor_degraded") == 0.0)
    chk(p1, sc, "dashboard có hàng 'Sức khỏe model'", MODEL_ROW in text)
    chk(p1, sc, "SocTTLDriftDegraded không firing", _prom_alert_state(prom, "SocTTLDriftDegraded") == "inactive")
    # Đoạn 2: degraded
    say(p1, sc, "Thay file trạng thái bằng bản ttl_shift (kênh ttl_drift báo)", "soc_monitor_degraded = 1, sau for: 1m alert firing")
    _place_status(status_dir, degraded)
    t0 = time.monotonic()
    became = wait_until(lambda: _prom_value(prom, "soc_monitor_degraded") == 1.0, 120, 5)
    p1.reload()
    page_text, visible = show_model_row(p1)
    sc.shot(p1, "suc-khoe-degraded")
    sc.observe("panel hàng Sức khỏe model trong khung hình (degraded)", visible)
    chk(p1, sc, "soc_monitor_degraded = 1 sau khi đặt file ttl_shift", bool(became))
    firing = wait_until(lambda: _prom_alert_state(prom, "SocTTLDriftDegraded") == "firing", 240, 5)
    sc.observe("thời gian tới SocTTLDriftDegraded firing (giây)", round(time.monotonic() - t0))
    p1.reload()
    show_model_row(p1)
    sc.shot(p1, "dashboard-degraded")
    say(p1, sc, "Mở trang Alerts của Prometheus", "SocTTLDriftDegraded ở trạng thái firing")
    show_prom_alerts(p1, "SocTTLDriftDegraded")
    sc.shot(p1, "prometheus-ttl-firing")
    chk(p1, sc, "SocTTLDriftDegraded firing", bool(firing), _prom_alert_state(prom, "SocTTLDriftDegraded"))
    row_text = page_text[page_text.find(MODEL_ROW):] if MODEL_ROW in page_text else page_text
    sc.observe("chữ hàng Sức khỏe model khi degraded (rút gọn)", row_text[:400])
    # Đoạn 3: thiếu file
    say(p1, sc, "Xóa file trạng thái (monitor không chạy)", "soc_monitor_status_available = 0; SocMonitorStale pending rồi firing sau 15 phút")
    _place_status(status_dir, None)
    t1 = time.monotonic()
    gone = wait_until(lambda: _prom_value(prom, "soc_monitor_status_available") == 0.0, 120, 5)
    pending = wait_until(lambda: _prom_alert_state(prom, "SocMonitorStale") in ("pending", "firing"), 120, 5)
    show_prom_alerts(p1, "SocMonitorStale")
    sc.shot(p1, "prometheus-stale-pending")
    chk(p1, sc, "soc_monitor_status_available = 0 khi thiếu file", bool(gone))
    chk(p1, sc, "SocMonitorStale vào pending khi thiếu file", bool(pending), _prom_alert_state(prom, "SocMonitorStale"))
    h.close_browser("p1-binh-thuong")
    stale = wait_until(lambda: _prom_alert_state(prom, "SocMonitorStale") == "firing", 20 * 60, 15)
    waited = round(time.monotonic() - t1)
    sc.observe("thời gian chờ SocMonitorStale firing (giây)", waited)
    p3 = grafana_page("p3-stale", f"{sc.sid} · Đoạn 3/3",
                      [f"Đã chờ {waited // 60} phút {waited % 60} giây sau khi xóa file (luật for: 15m, đoạn chờ không quay)."])
    say(p3, sc, "Xem lại hàng 'Sức khỏe model' khi thiếu file", "panel báo không có trạng thái monitor")
    _, visible = show_model_row(p3)
    sc.shot(p3, "suc-khoe-thieu-file")
    sc.observe("panel hàng Sức khỏe model trong khung hình (thiếu file)", visible)
    say(p3, sc, "Mở trang Alerts của Prometheus", "SocMonitorStale firing")
    show_prom_alerts(p3, "SocMonitorStale")
    sc.shot(p3, "prometheus-stale-firing")
    chk(p3, sc, "SocMonitorStale firing sau for: 15m", bool(stale), _prom_alert_state(prom, "SocMonitorStale"))
    outro(p3, sc)


CLIP_FUNCS: Dict[str, Callable[[Harness], None]] = {
    "S01": S01, "S02": S02, "S03": S03, "S04": S04, "S05": S05, "S06": S06, "S07": S07, "S08": S08, "S09": S09,
    "S10": S10, "S11": S11, "S12": lambda h: __import__("evaluation.e2e.s12", fromlist=["run"]).run(h),
}


def summary_markdown(run: Dict[str, Any]) -> str:
    lines = ["# Clip e2e bản xem trước tích hợp", "",
             f"- Commit: `{run['commit']}`; chạy {run['started_at_utc']} đến {run['finished_at_utc']} (UTC).",
             f"- CI run: {run.get('ci_run') or 'không chạy trên CI'}.",
             f"- Fixture `{run['fixture']}` ({run['fixture_events']} event validation, không nhãn).", "",
             "| Clip | Nội dung | Bất biến đạt | Lỗi chạy | Video |", "|---|---|---:|---|---|"]
    for r in run["scenarios"]:
        videos = ", ".join(f"`{f}`" for f in r["files"] if f.endswith(".webm")) or "-"
        lines.append(f"| {r['id']} | {r['title']} | {r['invariants_passed']}/{r['invariants_total']} | {r['error'] or '-'} | {videos} |")
    for r in run["scenarios"]:
        lines += ["", f"## {r['id']}: {r['title']}", "", f"- Mục tiêu: {r['goal']}", f"- PR: {r['prs']}"]
        for c in r["checks"]:
            lines.append(f"- {'Đạt' if c['ok'] else '**Không đạt**'}: {c['name']}" + ("" if c["ok"] else f" (`{base.clip(c['detail'], 300)}`)"))
        for k in r.get("skipped", []):
            lines.append(f"- Bỏ qua (không tính): {k['name']}: {k['reason']}")
        for o in r["observations"]:
            lines.append(f"- Quan sát: {o['name']}: `{base.clip(o['value'], 300)}`")
        for n in r.get("notes", []):
            lines.append(f"- Ghi chú: {n}")
    lines += ["", "## Giới hạn", "",
              "- Kiểm thử e2e tự động, không thay user task với người thử thật, không chứng minh năng suất SOC.",
              "- Brief thành công đến từ stub xác định của C; lỗi 503/429 là giả lập trong process server.",
              "- Fixture validation đã dùng để chọn model/ngưỡng (V_A): không phải benchmark."]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--only", default="", help="ví dụ S01,S05 (mặc định S01-S09, S11; S10, S12 cần compose)")
    parser.add_argument("--slow-mo", type=int, default=200)
    args = parser.parse_args(argv)
    selected = [s.strip().upper() for s in args.only.split(",") if s.strip()] or list(DEFAULT_ORDER)
    unknown = [s for s in selected if s not in CLIP_FUNCS]
    if unknown:
        parser.error(f"clip không có: {unknown}")
    if args.output_dir.exists():
        parser.error(f"{args.output_dir} đã tồn tại; không ghi đè")
    args.output_dir.mkdir(parents=True)
    from importlib.metadata import version
    from playwright.sync_api import sync_playwright

    _expect().set_options(timeout=20_000)
    # S12 dùng backend compose: token do workflow sinh ngẫu nhiên và truyền qua E2E_TOKENS_JSON (đã mask trong log CI).
    tokens = json.loads(os.environ["E2E_TOKENS_JSON"]) if os.environ.get("E2E_TOKENS_JSON") else make_tokens()
    secrets_to_mask = {str(ROOT): "<repo>", str(Path.home()): "<home>"}
    if os.environ.get("GRAFANA_ADMIN_PASSWORD"):
        secrets_to_mask[os.environ["GRAFANA_ADMIN_PASSWORD"]] = "<grafana-password>"
    masker = Masker(tokens, secrets_to_mask)
    run: Dict[str, Any] = {
        "schema": RUN_SCHEMA, "commit": git_commit(), "started_at_utc": utc_now(),
        "ci_run": (f"{os.environ.get('GITHUB_SERVER_URL')}/{os.environ.get('GITHUB_REPOSITORY')}/actions/runs/"
                   f"{os.environ.get('GITHUB_RUN_ID')}") if os.environ.get("GITHUB_RUN_ID") else None,
        "playwright": version("playwright"), "python": sys.version.split()[0],
        "fixture": FIXTURE.relative_to(ROOT).as_posix(), "fixture_events": len(load_fixture()),
        "selected": selected, "scenarios": [],
    }
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, slow_mo=args.slow_mo)
        try:
            for sid in selected:
                sc = Clip(sid, args.output_dir, masker)
                harness = Harness(sc, tokens, browser, args)
                try:
                    CLIP_FUNCS[sid](harness)
                except Exception as exc:
                    sc.error = masker(f"{type(exc).__name__}: {exc}")[:800]
                    sc.check("kịch bản chạy hết không lỗi", False, sc.error)
                    (sc.dir / "error.txt").write_text(masker(traceback.format_exc()), encoding="utf-8")
                    for item in harness.contexts.values():
                        try:
                            sc.shot(item["page"], "loi")
                            card(item["page"], f"{sid} · Lỗi khi chạy", [sc.error[:200]], ms=3000, tone="bad")
                        except Exception:
                            pass
                finally:
                    harness.cleanup()
                run["scenarios"].append(sc.write())
        finally:
            browser.close()
    run["finished_at_utc"] = utc_now()
    run["all_invariants_passed"] = all(c["ok"] for r in run["scenarios"] for c in r["checks"])
    text = masker(json.dumps(run, ensure_ascii=False, indent=2))
    (args.output_dir / "run.json").write_text(text + "\n", encoding="utf-8")
    (args.output_dir / "summary.md").write_text(masker(summary_markdown(run)), encoding="utf-8")
    print(f"invariant đạt hết: {run['all_invariants_passed']}")
    return 0 if run["all_invariants_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
