"""S12L: biến thể chạy local của S12 "luồng liên tục" với brief do LLM thật sinh (OpenRouter), quay một clip x1.

Khác S12 bản CI (``evaluation/e2e/s12.py``):

- Không có Docker/Prometheus/Grafana (đã chứng minh trong clip CI). Backend là uvicorn chạy riêng trên 127.0.0.1
  (do script khởi động ngoài repo dựng, giống cách CI dựng compose), UI build do backend phục vụ.
- Brief do worker thật sinh: ``SOC_BRIEF_WORKER=gemini``, ``LLM_PROVIDER=openrouter``. Harness KHÔNG đọc key; key chỉ
  nằm trong env của process server. Trần số lời gọi đặt ở server (``SOC_LLM_MAX_CALLS``).
- Lỗi LLM giả lập (tùy chọn): nếu server chạy qua ``llm_fault_launcher`` với ``E2E_PROVIDER_FAULT_FILE`` và harness có
  ``E2E_PROVIDER_FAULT_FILE`` cùng đường dẫn, kịch bản bật file trong thời gian ứng với event ``FAULT_EVENTS`` (như S12):
  request tới OpenRouter nhận 503 ngay trong process (không rời máy, không tốn token), brief của alert trong đoạn đó
  thành failed và popup phải hiện. Không đặt biến thì đoạn lỗi và bất biến popup ghi "bỏ qua" có lý do. Brief failed
  tự nhiên (nếu có) vẫn đếm.
- Không tua nhanh (không có ffmpeg): video webm của Playwright ở tốc độ x1, có nhãn cố định trên trang (DOM).
- Phiên nhỏ hơn để số alert vừa ngân sách. Nguồn cùng đợt ghi P2 như S12 (#177), giữ thứ tự và tỷ lệ benign/attack của
  từng lát: ``unsw-v2-demo-val`` 300 event đầu rồi ``unsw-v2-monitor/shift`` event 1000-1899 (phần P2). Không dùng phần
  P1 (event 0-999) của fixture shift: ghép P2 với P1 làm kênh capture_trace báo đúng một lần đổi đợt ghi (#177). Ước
  tính trước khi chạy từ log simulator của run CI 48546362293 (cùng model, mỗi event một kết quả): khoảng 184 alert
  (86 + 98), tức khoảng gấp đôi bản trước (86 alert); trần lời gọi và trần chi phí đặt ở server như cũ. Không dùng test
  split, không gửi nhãn.
- Đoạn TTL lệch -1 hop đặt ở event 900-1199: ước tính cùng cách cho thấy reference của monitor (500 event not_flagged
  đầu run) hết ở event 611, cửa sổ 0 (612-861) sạch, cửa sổ 1 (862-1111) gần như nằm trọn trong đoạn lệch. Ngưỡng
  monitor đã khóa, không chỉnh. Luồng được kiểm trước khi phát (``monitor_stream_check``); hỏng thì dừng.

Mọi thông số khai báo dưới đây trước khi chạy, không chỉnh theo kết quả.

    python -m evaluation.e2e.s12_local --output-dir OUT
    (cần E2E_BACKEND_URL, E2E_TOKENS_JSON, E2E_MONITOR_STATUS_DIR, E2E_LLM_MODEL, E2E_TELEMETRY_PATH,
     E2E_PRICE_IN_PER_TOKEN, E2E_PRICE_OUT_PER_TOKEN, E2E_LLM_MAX_CALLS, E2E_COST_CAP_USD)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from evaluation import online_monitor as om
from evaluation.e2e import clips as C
from evaluation.e2e import s12 as S
from evaluation.e2e.scenarios import Harness, Masker, _expect, git_commit, http, ui_action, ui_row, utc_now

ROOT = C.ROOT
SID = "S12L"
# (tiền tố, replay, lát [start, end)); cả hai lát thuộc đợt P2 (#177).
SOURCES = (("dv", S.DEMO_VAL, None, 300), ("ms", S.MONITOR_SHIFT, 1000, 1900))
RATE = 10.0                    # event/giây, như S12
FAULT_EVENTS = (300, 400)      # đoạn lỗi provider giả lập (chỉ khi có E2E_PROVIDER_FAULT_FILE), như S12
TTL_SEGMENT = (900, 1200)
TTL_SHIFT = -1
PROGRESS_EVERY_S = 5
FRAME_EVERY_S = 15
DEGRADED_TEXT = S.DEGRADED_TEXT
RUN_SCHEMA = "soc-e2e-clips-local-v1"

C.CLIPS[SID] = ("luong-lien-tuc-llm-that",
                "Luồng liên tục local: alert và brief LLM thật (OpenRouter) hiện dần, analyst, TTL lệch, banner",
                "Brief thật hiện dần sau alert; không mất alert; mọi event có kết quả; analyst xem brief thật, claim, đóng "
                "case; ttl_drift báo đúng đoạn lệch, banner suy giảm hiện. Không Grafana, không lỗi giả lập.",
                "#125 #137 #145 #162 #165 #166 #172")

_BADGE_JS = """
(text) => {
  const put = () => {
    if (document.getElementById('__e2e_badge')) return;
    const el = document.createElement('div');
    el.id = '__e2e_badge';
    el.textContent = text;
    el.setAttribute('style', 'position:fixed;left:12px;bottom:12px;z-index:2147483645;pointer-events:none;' +
      'background:rgba(30,64,175,.92);color:#fff;font:600 13px/1.3 system-ui,sans-serif;padding:6px 10px;border-radius:6px');
    document.documentElement.appendChild(el);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', put); else put();
}
"""


def percentile(values: List[float], q: float) -> Optional[float]:
    return S.percentile(values, q)


def build_session_replay(out_dir: Path, run_id: str) -> Dict[str, Any]:
    return S.build_session_replay(out_dir, run_id, SOURCES, TTL_SEGMENT, purpose="e2e_s12_local_llm_stream_not_benchmark")


def read_telemetry(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def telemetry_summary(records: List[Dict[str, Any]], price_in: float, price_out: float) -> Dict[str, Any]:
    p = sum(int(r.get("prompt_tokens") or 0) for r in records)
    c = sum(int(r.get("completion_tokens") or 0) for r in records)
    ok = [r for r in records if r.get("status") == "success"]
    return {"jobs": len(records), "attempts_total": sum(int(r.get("attempts") or 0) for r in records),
            "by_status": dict(Counter(r.get("status") for r in records)),
            "by_error_code": dict(Counter(r.get("error_code") for r in records if r.get("error_code"))),
            "by_provider_status": dict(Counter(r.get("provider_status") for r in records)),
            "model_versions": dict(Counter(r.get("model_version") for r in records)),
            "provider_model_versions": dict(Counter(r.get("provider_model_version") for r in records)),
            "prompt_versions": dict(Counter(r.get("prompt_version") for r in records)),
            "prompt_tokens": p, "completion_tokens": c, "total_tokens": p + c,
            "usage_unavailable": sum(1 for r in records if not r.get("usage_available")),
            "estimated_cost_usd": round(p * price_in + c * price_out, 6),
            "price_usd_per_token": {"prompt": price_in, "completion": price_out},
            "api_ms_success": {"n": len(ok), "p50": percentile([r["api_ms"] for r in ok], 0.5),
                               "p95": percentile([r["api_ms"] for r in ok], 0.95)},
            "total_ms_success": {"n": len(ok), "p50": percentile([r["total_ms"] for r in ok], 0.5),
                                 "p95": percentile([r["total_ms"] for r in ok], 0.95)}}


def run(h: Any) -> None:
    sc = h.sc
    need = ("E2E_BACKEND_URL", "E2E_MONITOR_STATUS_DIR", "E2E_LLM_MODEL", "E2E_TELEMETRY_PATH",
            "E2E_PRICE_IN_PER_TOKEN", "E2E_PRICE_OUT_PER_TOKEN", "E2E_LLM_MAX_CALLS", "E2E_COST_CAP_USD")
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"S12L cần biến môi trường: {missing}")
    srv = S.Remote(os.environ["E2E_BACKEND_URL"])
    status_dir, llm_model = Path(os.environ["E2E_MONITOR_STATUS_DIR"]), os.environ["E2E_LLM_MODEL"]
    telemetry_path = Path(os.environ["E2E_TELEMETRY_PATH"])
    price_in, price_out = float(os.environ["E2E_PRICE_IN_PER_TOKEN"]), float(os.environ["E2E_PRICE_OUT_PER_TOKEN"])
    max_calls, cost_cap = int(os.environ["E2E_LLM_MAX_CALLS"]), float(os.environ["E2E_COST_CAP_USD"])
    run_id = "s12l-" + time.strftime("%Y%m%dT%H%M%S")
    session = build_session_replay(sc.dir / "replay", run_id)
    S.preflight_gate(sc, session)
    index_of, n_events = session["index_of"], session["manifest"]["event_count"]
    fault_path = os.environ.get("E2E_PROVIDER_FAULT_FILE", "").strip()
    fault = Path(fault_path) if fault_path else None
    if fault is not None:
        fault.unlink(missing_ok=True)
    t_fault = (FAULT_EVENTS[0] / RATE, FAULT_EVENTS[1] / RATE)
    badge = f"LLM thật qua OpenRouter · model {llm_model} · tốc độ x1 · chạy local (không Grafana)"
    sc.observe("phiên: run_id, nguồn, nhịp, đoạn TTL", {
        "run_id": run_id, "events": n_events, "rate_per_s": RATE, "sources": session["manifest"]["sources"],
        "ttl_segment": list(TTL_SEGMENT), "ttl_shift": TTL_SHIFT, "monitor_every_s": S.MONITOR_EVERY_S,
        "llm_max_calls": max_calls, "cost_cap_usd": cost_cap,
        "provider_fault": None if fault is None else {"events": list(FAULT_EVENTS), "seconds": list(t_fault), "code": 503}})
    sc.notes += [
        f"Luồng {n_events} event validation cùng đợt ghi P2 (#177): demo-val 300 event đầu rồi monitor-shift event "
        f"1000-1899, giữ thứ tự; run_id {run_id}; event_id thêm tiền tố dv-/ms-. Không gửi nhãn, không dùng test split.",
        "Kiểm luồng trước khi phát (monitor_stream_check, ngưỡng capture_trace đã khóa): luồng hỏng thì dừng, không phát.",
        f"Brief do LLM thật sinh qua OpenRouter (model {llm_model}), prompt và guard production; nhịp {RATE:g} event/giây; "
        "video x1, chạy local.",
        f"TTL lệch {TTL_SHIFT:+d} hop cho event {TTL_SEGMENT[0]}-{TTL_SEGMENT[1] - 1}; monitor theo lô mỗi "
        f"{S.MONITOR_EVERY_S} giây, ngưỡng đã khóa; file trạng thái ghi vào thư mục server đọc.",
    ]
    if fault is None:
        sc.skip("popup báo brief lỗi trong đoạn lỗi LLM giả lập",
                "không đặt E2E_PROVIDER_FAULT_FILE (server cần chạy qua llm_fault_launcher với cùng biến); không gọi "
                "lỗi thật để tránh tốn phí. Popup đã có trong clip CI S12.")
    else:
        sc.notes.append(f"Lỗi provider giả lập: request tới OpenRouter nhận 503 trong process trong {t_fault[1] - t_fault[0]:g} "
                        f"giây ứng với event {FAULT_EVENTS[0]}-{FAULT_EVENTS[1] - 1} (không rời máy, không tốn token).")
    sc.skip("Prometheus/Grafana (soc_monitor_degraded, SocTTLDriftDegraded, panel cả phiên)",
            "máy local không có Docker; đã kiểm trong clip CI S12.")
    prod = C.registry_production()
    code, st = h.api(srv, "GET", "/api/v1/status", "reader-1", label="status")
    st = st if isinstance(st, dict) else {}
    worker = st.get("brief_worker") or {}
    sc.observe("brief worker theo /api/v1/status", {k: worker.get(k) for k in (
        "mode", "generator", "provider", "provider_chain", "llm_real", "config_error", "prompt_version",
        "corpus_version", "index_version", "budget")})
    model = {"model_version": st.get("model_version"),
             "bundle_manifest_sha256": om.sha256(ROOT / prod["bundle_dir"] / "manifest.json"), "source": "registry"}
    h.banner_before = None

    ctx = h.browser.new_context(viewport=C.VIEW, record_video_dir=str(sc.dir / "_video" / "clip"),
                                record_video_size=C.VIEW, locale="vi-VN")
    ctx.add_init_script(script=f"({_BADGE_JS})({json.dumps(badge)})")
    page = ctx.new_page()
    h.contexts["clip"] = {"ctx": ctx, "page": page, "trace": False}
    page.on("console", lambda m: sc.console.append({"actor": "clip", "type": m.type, "text": sc.masker(m.text)[:500]})
            if m.type == "error" else None)
    page.on("dialog", lambda d: (sc.dialogs.append({"actor": "clip", "type": d.type, "message": d.message}), d.accept()))
    frames = sc.dir / "frames"
    frames.mkdir()
    frame_state = {"n": 0, "last": 0.0}

    def frame(name: str, force: bool = False) -> None:
        if not force and time.monotonic() - frame_state["last"] < FRAME_EVERY_S:
            return
        frame_state["n"] += 1
        frame_state["last"] = time.monotonic()
        try:
            page.screenshot(path=str(frames / f"{frame_state['n']:03d}-{name}.png"))
        except Exception:
            pass

    page.goto(srv.base + "/")
    C.intro(page, sc, [f"Luồng {n_events} event validation, {RATE:g} event/giây, run {run_id}.",
                       f"Brief do LLM thật sinh qua OpenRouter, model {llm_model}; prompt source-brief-v8, guard production.",
                       f"Trần {max_calls} lời gọi LLM, trần chi phí {cost_cap:.2f} USD. Video tốc độ x1, chạy local.",
                       f"TTL lệch {TTL_SHIFT:+d} hop ở event {TTL_SEGMENT[0]}-{TTL_SEGMENT[1] - 1}. " + (
                           "Không có lỗi LLM giả lập." if fault is None else
                           f"Lỗi OpenRouter 503 giả lập ở event {FAULT_EVENTS[0]}-{FAULT_EVENTS[1] - 1}.")])
    frame("intro", True)
    C.login(page, sc, h.tokens["analyst-a"], "analyst-a")
    hdr = C.header_text(page)
    C.chk(page, sc, f"model production {C.PROD_MODEL} (DEC04 seed 42), binary-review, worker LLM thật provider openrouter",
          code == 200 and st.get("model_version") == prod["model_version"] == C.PROD_MODEL
          and st.get("policy_mode") == "binary-review" and C.PROD_MODEL in hdr
          and worker.get("mode") == "gemini" and worker.get("provider") == "openrouter" and worker.get("llm_real") is True,
          {"status": code, "model_version": st.get("model_version"), "policy_mode": st.get("policy_mode"),
           "provider": worker.get("provider"), "llm_real": worker.get("llm_real")})

    from simulator.http_replay import simulate

    sim: Dict[str, Any] = {}
    t_stream = time.monotonic()
    sender = threading.Thread(daemon=True, target=lambda: sim.update(report=simulate(
        session["replay"], srv.base + "/api/v1/events", sc.dir / "simulator", rate=RATE, timeout=10, retries=2,
        api_key=h.tokens["sim-ingest"])))
    monitor = S.BatchMonitor(srv.base, h.tokens["reader-1"], run_id, status_dir, model, t_stream)
    fault_log: Dict[str, Any] = {}

    def director() -> None:
        time.sleep(max(0.0, t_stream + t_fault[0] - time.monotonic()))
        fault.write_text("on\n", encoding="utf-8")
        fault_log["on_wall"] = time.time()
        time.sleep(max(0.0, t_stream + t_fault[1] - time.monotonic()))
        fault.unlink(missing_ok=True)
        fault_log["off_wall"] = time.time()

    threads = [sender, monitor] + ([threading.Thread(target=director, daemon=True)] if fault is not None else [])
    for thread in threads:
        thread.start()
    elapsed = lambda: time.monotonic() - t_stream
    try:
        _session(h, page, sc, srv, run_id, n_events, index_of, prod, monitor, sender, sim, elapsed, frame,
                 telemetry_path, price_in, price_out, max_calls, cost_cap, fault, fault_log, t_fault)
    finally:
        if fault is not None:
            fault.unlink(missing_ok=True)
        monitor.stop.set()
        (sc.dir / "monitor-batches.json").write_text(json.dumps(
            {"batches": monitor.batches, "windows": monitor.windows_in_stream_index(index_of) if monitor.order else [],
             "error": monitor.error}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def progress(h: Any, srv: Any, run_id: str) -> Dict[str, int]:
    alerts = [a for a in S.all_alerts(h, srv) if a["run_id"] == run_id]
    c = Counter(a["brief_status"] for a in alerts)
    return {"alerts": len(alerts), "ready": c.get("ready", 0), "failed": c.get("failed", 0), "pending": c.get("pending", 0)}


def wait_live(page: Any, sc: Any, h: Any, srv: Any, run_id: str, label: str, until, timeout: float, frame,
              elapsed) -> bool:
    """Chờ ở tốc độ thật (x1), chú thích cập nhật số alert/brief mỗi PROGRESS_EVERY_S giây."""
    sc.step(f"Chờ (x1): {label}")
    end = time.monotonic() + timeout
    ok = bool(until())
    while not ok and time.monotonic() < end:
        p = progress(h, srv, run_id)
        C._overlay(page, "caption", f"{sc.sid} · Đang chờ (thời gian thật, x1): {label}",
                   [f"Giây {elapsed():.0f} của luồng · alert {p['alerts']} · brief ready {p['ready']} · failed {p['failed']} · "
                    f"đang tạo {p['pending']}"], "warn", "top")
        frame("cho")
        page.wait_for_timeout(PROGRESS_EVERY_S * 1000)
        ok = bool(until())
    return ok


def watch_fault_popup(page: Any, sc: Any, elapsed, fault_log: Dict[str, Any], t_fault, frame) -> None:
    """Đoạn lỗi provider giả lập: popup brief lỗi phải hiện trong đoạn lỗi (tối đa POPUP_GRACE_S giây sau khi tắt)."""
    C.say(page, sc, f"Bật lỗi giả lập OpenRouter 503 trong {t_fault[1] - t_fault[0]:g} giây",
          "brief của alert mới chuyển failed, popup góc phải dưới báo lỗi; alert vẫn được lưu", ms=1500, pos="top")
    toast = page.get_by_test_id("brief-failure-toast")
    first_seen, text, kind = None, "", None
    while elapsed() < t_fault[1] + S.POPUP_GRACE_S + 30:
        page.wait_for_timeout(500)
        if first_seen is not None and time.time() - first_seen >= 7:
            break
        if first_seen is None and toast.count() and toast.first.is_visible():
            first_seen = time.time()
            text, kind = toast.first.inner_text(), toast.first.get_attribute("data-kind")
            sc.shot(page, "popup-brief-loi-503-openrouter")
            frame("popup-loi", True)
    on, off = fault_log.get("on_wall"), fault_log.get("off_wall")
    delay = None if (first_seen is None or on is None) else round(first_seen - on, 1)
    sc.observe("popup brief lỗi (OpenRouter 503 giả lập): giây sau khi bật lỗi, loại, nội dung",
               {"delay_s": delay, "kind": kind, "text": text[:300]})
    C.chk(page, sc, f"popup báo brief lỗi xuất hiện trong đoạn lỗi (tối đa {S.POPUP_GRACE_S} giây sau khi tắt lỗi)",
          first_seen is not None and on is not None and off is not None and on <= first_seen <= off + S.POPUP_GRACE_S,
          {"delay_s": delay, "fault_s": round((off or 0) - (on or 0), 1)}, pos="top")
    C.dismiss_toasts(page)


def _session(h, page, sc, srv, run_id, n_events, index_of, prod, monitor, sender, sim, elapsed, frame,
             telemetry_path, price_in, price_out, max_calls, cost_cap, fault=None, fault_log=None, t_fault=None) -> None:
    C.say(page, sc, f"Simulator bắt đầu phát {RATE:g} event/giây (chạy nền tới hết phiên)",
          "alert hiện ngay khi event vào; brief LLM thật đến sau (Đang tạo -> Xem Brief)", ms=2500, pos="top")
    pending_seen: Dict[str, Any] = {}

    def some_ready() -> bool:
        alerts = [a for a in S.all_alerts(h, srv) if a["run_id"] == run_id]
        if not pending_seen:
            pend = [a for a in alerts if a["brief_status"] == "pending"]
            if pend and ui_row(page, pend[0]["alert_id"]).count():
                pending_seen.update(alert_id=pend[0]["alert_id"], t_s=round(elapsed(), 1))
                frame("alert-truoc-brief", True)
        return sum(a["brief_status"] == "ready" for a in alerts) >= 10

    wait_live(page, sc, h, srv, run_id, "alert vào dần, brief LLM thật chuyển sang ready", some_ready, 120, frame, elapsed)
    sc.observe("alert hiện trên UI khi brief còn đang tạo (alert trước brief)", pending_seen or None)
    if fault is not None:
        if elapsed() < t_fault[0] - 2:
            wait_live(page, sc, h, srv, run_id, f"tới đoạn lỗi provider giả lập (event {FAULT_EVENTS[0]})",
                      lambda: elapsed() >= t_fault[0] - 2, t_fault[0] + 10, frame, elapsed)
        watch_fault_popup(page, sc, elapsed, fault_log, t_fault, frame)
    toast = page.get_by_test_id("brief-failure-toast")
    if toast.count():
        sc.observe("popup brief lỗi tự nhiên (không giả lập) xuất hiện", toast.first.inner_text()[:300])
        sc.shot(page, "popup-brief-loi-tu-nhien")
    C.dismiss_toasts(page)

    analyst(h, page, sc, srv, run_id, frame)

    # ---- TTL lệch -> monitor báo -> banner
    status_file = Path(os.environ["E2E_MONITOR_STATUS_DIR"]) / "monitor-status.json"

    def degraded() -> bool:
        try:
            return json.loads(status_file.read_text(encoding="utf-8")).get("degraded") is True
        except (OSError, ValueError):
            return False

    page.goto(srv.base + "/")
    _expect()(page.get_by_role("button", name="Đăng xuất")).to_be_visible()
    C.say(page, sc, f"Đoạn TTL lệch {TTL_SHIFT:+d} hop ở event {TTL_SEGMENT[0]}-{TTL_SEGMENT[1] - 1}",
          "monitor theo lô trên traffic của phiên báo ttl_drift; banner 'Detector suy giảm' hiện ở đầu trang (#172)",
          ms=2000, pos="top")
    became = wait_live(page, sc, h, srv, run_id, "monitor theo lô báo ttl_drift (file trạng thái degraded = true)",
                       degraded, max(60.0, n_events / RATE - elapsed()) + 120, frame, elapsed)
    t_degraded = round(elapsed(), 1)
    banner = page.get_by_test_id("detector-degraded-banner")
    try:
        _expect()(banner).to_be_visible(timeout=20_000)
    except Exception:
        pass
    shown = banner.count() > 0 and banner.first.is_visible()
    banner_text = banner.first.inner_text() if shown else ""
    C._overlay(page, "clear", "", [])
    page.wait_for_timeout(4000)
    sc.shot(page, "ui-banner-suy-giam")
    frame("banner", True)
    C.chk(page, sc, f"banner UI '{DEGRADED_TEXT}' hiện khi monitor báo degraded, không hiện trước đoạn lệch",
          became and shown and DEGRADED_TEXT in banner_text and h.banner_before == 0,
          {"degraded": became, "t_s": t_degraded, "hien": shown, "chu": banner_text[:200],
           "banner_truoc_doan_lech": h.banner_before})
    wait_live(page, sc, h, srv, run_id, "simulator phát nốt luồng", lambda: not sender.is_alive(),
              max(30.0, n_events / RATE - elapsed() + 60), frame, elapsed)
    sender.join(timeout=60)
    monitor.stop_after = len(index_of)
    monitor.stop.set()
    monitor.join(timeout=120)
    account(h, page, sc, srv, run_id, n_events, index_of, prod, monitor, sim, frame, elapsed, telemetry_path,
            price_in, price_out, max_calls, cost_cap)
    C.outro(page, sc)
    frame("ket-qua", True)


def pick_alert(h: Any, page: Any, srv: Any, run_id: str) -> Optional[Dict[str, Any]]:
    """Alert đầu tiên (theo thứ tự API) có brief ready do LLM thật, case open, đang hiện trên bảng, có nguồn được cite."""
    for a in S.all_alerts(h, srv):
        if a["run_id"] != run_id or a["brief_status"] != "ready" or a["case_status"] != "open":
            continue
        if not ui_row(page, a["alert_id"]).count():
            continue
        status, brief = h.api(srv, "GET", f"/api/v1/alerts/{a['alert_id']}/brief", "reader-1", label="brief của alert")
        if status == 200 and isinstance(brief, dict) and str(brief.get("model_version", "")).startswith("openrouter:") \
                and brief.get("source_references"):
            return {"alert": a, "brief": brief}
    return None


def analyst(h: Any, page: Any, sc: Any, srv: Any, run_id: str, frame) -> None:
    page.goto(srv.base + "/")
    _expect()(page.get_by_role("button", name="Đăng xuất")).to_be_visible()
    page.wait_for_timeout(6000)  # một chu kỳ poll /api/v1/status
    h.banner_before = page.get_by_test_id("detector-degraded-banner").count()
    C.dismiss_toasts(page)
    found = pick_alert(h, page, srv, run_id)
    if not C.chk(page, sc, "analyst tìm được alert có brief ready do LLM thật (model_version openrouter:...) có nguồn",
                 found is not None):
        return
    aid, brief = found["alert"]["alert_id"], found["brief"]
    sc.observe("brief được analyst mở", {"alert_id": aid, "model_version": brief.get("model_version"),
                                         "prompt_version": brief.get("prompt_version"),
                                         "source_references": len(brief.get("source_references") or [])})
    C.say(page, sc, f"Analyst mở chi tiết flow của alert {aid[:18]}...", "biểu đồ feature lệch so với dải p10-p90 của train")
    ui_row(page, aid).get_by_title("Xem chi tiết flow").click()
    chart = page.get_by_test_id("feature-deviation")
    _expect()(chart).to_be_visible()
    chart.scroll_into_view_if_needed()
    page.wait_for_timeout(2500)
    frame("analyst-flow", True)
    page.locator("div.fixed").filter(has_text="Chi Tiết Network Flow").get_by_role("button", name="Đóng", exact=True).click()
    C.say(page, sc, "Mở Incident Brief do LLM thật sinh", "huy hiệu nguồn sinh không phải MOCK / STUB; bấm claim để xem nguồn")
    C.dismiss_toasts(page)
    ui_row(page, aid).get_by_role("button", name="Xem Brief").click()
    dialog = C.brief_dialog(page)
    _expect()(dialog).to_be_visible()
    page.wait_for_timeout(3000)
    sc.shot(page, "analyst-brief-llm-that")
    frame("analyst-brief", True)
    origin = dialog.get_by_test_id("brief-origin")
    origin_kind = origin.get_attribute("data-origin") if origin.count() == 1 else None
    origin_text = origin.inner_text() if origin.count() == 1 else ""
    C.chk(page, sc, "huy hiệu nguồn sinh brief là LLM (không phải MOCK / STUB)",
          origin_kind == "llm" and "MOCK" not in origin_text, {"data_origin": origin_kind, "text": origin_text[:120]})
    claims = dialog.locator("[data-claim-id][role='button']")
    ok_claim, detail = False, {"claims": claims.count()}
    if claims.count():
        claim = claims.first
        claim.scroll_into_view_if_needed()
        claim.click()
        panel = dialog.get_by_test_id("claim-evidence")
        _expect()(panel).to_be_visible()
        panel.scroll_into_view_if_needed()
        page.wait_for_timeout(3500)
        sc.shot(page, "analyst-claim-nguon")
        frame("analyst-claim", True)
        cited = re.findall(r"\[([^\]]+)\]", claim.inner_text())
        ids = [x.inner_text() for x in panel.get_by_test_id("citation-id").all()]
        ok_claim = bool(ids) and (not cited or bool(set(ids) & set(cited)))
        detail.update(claim=cited, panel=ids)
    C.chk(page, sc, "bấm claim thấy thẻ nguồn khớp citation của claim", ok_claim, detail)
    dialog.get_by_role("button", name="Đóng Incident Brief").click()
    note = "S12L: đã xem flow, brief LLM thật và nguồn được cite; đóng hồ sơ trong phiên luồng liên tục local"
    C.say(page, sc, "Analyst đóng case kèm ghi chú", "case closed; audit ghi action close với ghi chú")
    C.dismiss_toasts(page)
    ui_action(page, aid, "Đóng", note)
    page.wait_for_timeout(1500)
    alert = h.alert(srv, aid)
    acts = h.audit_actions(srv, aid)
    closes = [a for a in acts if (a.get("details") or {}).get("action_type") == "close"]
    C.chk(page, sc, "audit có bản ghi đóng case (close, analyst-a, đúng ghi chú), alert closed",
          alert["case_status"] == "closed" and len(closes) == 1 and closes[0].get("user_id") == "analyst-a"
          and (closes[0].get("details") or {}).get("reason") == note,
          [(a.get("user_id"), a.get("details")) for a in acts])
    frame("analyst-dong-case", True)


def account(h, page, sc, srv, run_id, n_events, index_of, prod, monitor, sim, frame, elapsed, telemetry_path,
            price_in, price_out, max_calls, cost_cap) -> None:
    report = sim.get("report") or {}
    events = report.get("events", [])
    by_outcome = Counter(e["outcome"] for e in events)
    invalid = sum(1 for e in events if e.get("http_status") == 422)
    sc.observe("simulator: kết quả theo event", {"sent": len(events), **dict(by_outcome), "invalid_422": invalid,
                                                 "rate_actual": round(report.get("rate_actual_logical_per_second", 0), 2),
                                                 "elapsed_s": round(report.get("elapsed_seconds", 0), 1)})
    C.say(page, sc, "Luồng đã phát hết: chờ hàng đợi brief xử lý nốt", "ready + failed = số alert, không còn pending",
          ms=1500, pos="top")
    drained = wait_live(page, sc, h, srv, run_id, "hàng đợi brief LLM xử lý nốt",
                        lambda: progress(h, srv, run_id)["pending"] == 0, 300, frame, elapsed)
    alerts = [a for a in S.all_alerts(h, srv) if a["run_id"] == run_id]
    items = S.run_events(srv, h.tokens["reader-1"], run_id)
    states = Counter(i["state"] for i in items)
    returned = {e["alert_id"] for e in events if e.get("outcome") == "alert_returned"}
    api_ids = {a["alert_id"] for a in alerts}
    failed = [a for a in alerts if a["brief_status"] == "failed"]
    briefs: Dict[str, Dict[str, Any]] = {}
    for a in alerts:
        status, b = h.api(srv, "GET", f"/api/v1/alerts/{a['alert_id']}/brief", "reader-1", label="brief cuối phiên")
        if status == 200 and isinstance(b, dict):
            briefs[a["alert_id"]] = b
    (sc.dir / "briefs.json").write_text(json.dumps(
        [{"alert_id": k, "brief_status": next(a["brief_status"] for a in alerts if a["alert_id"] == k),
          "score": next(a["score"] for a in alerts if a["alert_id"] == k), **v} for k, v in briefs.items()],
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    brief = Counter(a["brief_status"] for a in alerts)
    codes = Counter(briefs.get(a["alert_id"], {}).get("error_code") for a in failed)
    model_versions = Counter(b.get("model_version") for b in briefs.values())
    sc.observe("brief theo trạng thái (mẫu số = mọi alert của phiên)", {"alerts": len(alerts), **dict(brief)})
    sc.observe("brief failed theo error_code", dict(codes))
    sc.observe("BriefResult theo model_version", dict(model_versions))
    sc.observe("event theo trạng thái (API events theo run)", dict(states))

    C.chk(None, sc, "không mất alert: mọi alert ingest trả về có trong API; alert brief failed (nếu có) vẫn giữ score/priority",
          returned == api_ids and bool(api_ids)
          and all(a["score"] is not None and a["priority"] == "Medium" for a in failed),
          {"ingest_tra_alert": len(returned), "api": len(api_ids), "thieu": sorted(returned - api_ids)[:5],
           "brief_failed": len(failed)})
    accepted = sum(1 for e in events if e.get("http_status") in (200, 201))
    bad_states = {k: v for k, v in states.items() if k not in S.ALLOWED_STATES}
    normal_like = [i["event_id"] for i in items if str(i.get("priority") or "").lower() in ("normal", "low", "safe")
                   or (i["state"] == "not_flagged" and (i.get("prediction") or {}).get("status") != "success")
                   or (i["state"] == "unscored" and (i.get("prediction") or {}).get("score") is not None)]
    alert_states = sum(v for k, v in states.items() if k.startswith("brief_"))
    C.chk(None, sc, "mọi event có kết quả (alert / Not flagged / Invalid / Unscored), không có Normal giả",
          len(events) == n_events and accepted + invalid == n_events and len(items) == accepted and not bad_states
          and not normal_like and alert_states == len(alerts) and by_outcome.get("failed", 0) == 0,
          {"gui": len(events), "nhan_200_201": accepted, "invalid_422": invalid, "api_events": len(items),
           "trang_thai_la": bad_states, "normal_gia": normal_like[:5], "alert_states": alert_states, "alerts": len(alerts)})
    versions = Counter((i.get("prediction") or {}).get("model_version") for i in items if i.get("prediction"))
    C.chk(None, sc, f"model_version {prod['model_version']} (DEC04) trên mọi Prediction",
          set(versions) == {prod["model_version"]} and sum(versions.values()) == len(items), dict(versions))
    C.chk(None, sc, "brief ready/failed đếm đủ mẫu số: ready + failed = số alert, không còn pending",
          drained and brief.get("ready", 0) + brief.get("failed", 0) == len(alerts) and len(alerts) > 0,
          {"alerts": len(alerts), **dict(brief)})
    ready_or = sum(1 for a in alerts if a["brief_status"] == "ready"
                   and str(briefs.get(a["alert_id"], {}).get("model_version", "")).startswith("openrouter:"))
    C.chk(None, sc, "mọi BriefResult có model_version openrouter:... (không có stub/mock)",
          len(briefs) == len(alerts) and all(str(m).startswith("openrouter:") for m in model_versions),
          {"briefs": len(briefs), "ready_openrouter": ready_or, "model_versions": dict(model_versions)})

    windows = monitor.windows_in_stream_index(index_of) if monitor.order else []
    pre = [w for w in windows if w["stream_last"] < TTL_SEGMENT[0]]
    post = [w for w in windows if w["stream_last"] >= TTL_SEGMENT[0]]
    ttl = {"pre_windows": len(pre), "pre_alarm": sum(w["ttl_alarm"] for w in pre), "post_windows": len(post),
           "post_alarm": sum(w["ttl_alarm"] for w in post), "monitor_error": monitor.error,
           "events_read": len(monitor.order)}
    sc.observe("cửa sổ monitor theo chỉ số event của phiên", windows)
    C.chk(None, sc, "kênh ttl_drift KHÔNG báo trước đoạn lệch và báo trong hoặc sau đoạn lệch",
          monitor.error is None and len(pre) >= 1 and ttl["pre_alarm"] == 0 and ttl["post_alarm"] >= 1, ttl)
    pre_ct = [w for w in pre if w["v3_capture_trace"]]
    capture = {"pre_windows": len(pre), "pre_alarm": len(pre_ct), "post_windows": len(post),
               "post_alarm": sum(w["v3_capture_trace"] for w in post),
               "alarm_windows": [w["window"] for w in windows if w["v3_capture_trace"]]}
    C.chk(None, sc, "kênh capture_trace KHÔNG báo cửa sổ nào trước đoạn TTL (luồng cùng đợt P2, #177); "
                    "số cửa sổ báo sau ghi lại",
          monitor.error is None and len(pre) >= 1 and not pre_ct, capture)

    tel = telemetry_summary(read_telemetry(telemetry_path), price_in, price_out)
    sc.observe("telemetry LLM (token, chi phí ước tính theo giá công bố, độ trễ)", tel)
    (sc.dir / "telemetry-summary.json").write_text(json.dumps(tel, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    C.chk(None, sc, f"lời gọi LLM <= {max_calls} và chi phí ước tính <= {cost_cap:.2f} USD",
          tel["attempts_total"] <= max_calls and tel["estimated_cost_usd"] <= cost_cap and tel["usage_unavailable"] == 0,
          {"attempts": tel["attempts_total"], "cost_usd": tel["estimated_cost_usd"], "usage_unavailable": tel["usage_unavailable"]})
    # Độ trễ alert -> brief terminal (thời điểm BriefResult được ghi so với lúc tạo alert), nếu API có trường thời gian.
    e2e = []
    for a in alerts:
        b = briefs.get(a["alert_id"]) or {}
        t = b.get("received_at_ms") or b.get("created_at_ms")
        if a["brief_status"] == "ready" and isinstance(t, (int, float)):
            e2e.append((t - a["created_at_ms"]) / 1000.0)
    sc.observe("độ trễ alert -> brief ready (giây, theo thời điểm lưu BriefResult; báo số, không đặt ngưỡng)",
               {"n": len(e2e), "p50_s": percentile(e2e, 0.5), "p95_s": percentile(e2e, 0.95), "max_s": percentile(e2e, 1.0)})

    if len(S.all_alerts(h, srv)) > 200:
        # Vượt một trang UI: kiểm thẻ tổng, "Đang hiện X/Y" và "Tải thêm" như S12 (#176).
        S.ui_vs_api(h, page, sc, srv, len(alerts))
        frame("cuoi-phien", True)
    else:
        page.goto(srv.base + "/")
        _expect()(page.get_by_role("button", name="Đăng xuất")).to_be_visible()
        page.wait_for_timeout(6000)
        C.dismiss_toasts(page)
        counter = page.get_by_text(re.compile(r"/\s*\d+\s*cảnh báo")).first
        shown = counter.inner_text() if counter.count() else ""
        m = re.search(r"/\s*(\d+)\s*cảnh báo", shown)
        ui_total = int(m.group(1)) if m else None
        card = page.locator("div.rounded-inner").filter(has_text="Tổng Cảnh Báo").locator("div.text-2xl").first
        card_total = S._int_or_none(card.inner_text()) if card.count() else None
        truncated = page.get_by_test_id("alert-truncation").count()
        sc.shot(page, "ui-cuoi-phien")
        frame("cuoi-phien", True)
        C.chk(page, sc, "số alert API = số alert UI (một trang UI đủ: bảng, thẻ tổng, không có nhãn bị cắt)",
              ui_total == card_total == len(alerts) and truncated == 0,
              {"api": len(alerts), "ui_tong": ui_total, "the_tong": card_total, "nhan_bi_cat": truncated,
               "chu_tren_ui": shown})
    C.card(page, f"{sc.sid} · Số liệu cả phiên", [
        f"Event: {len(events)} gửi; alert {len(alerts)}; Not flagged {states.get('not_flagged', 0)}; Invalid {invalid}; "
        f"Unscored {states.get('unscored', 0)}.",
        f"Brief LLM thật: ready {brief.get('ready', 0)}, failed {brief.get('failed', 0)} trên mẫu số {len(alerts)} alert.",
        f"Lời gọi LLM {tel['attempts_total']}; token {tel['prompt_tokens']} vào + {tel['completion_tokens']} ra; "
        f"chi phí ước tính {tel['estimated_cost_usd']:.4f} USD (giá công bố, chưa đối chiếu hóa đơn).",
        f"Độ trễ gọi LLM (brief ready): P50 {tel['api_ms_success']['p50']} ms, P95 {tel['api_ms_success']['p95']} ms.",
        f"ttl_drift: trước đoạn lệch báo {ttl['pre_alarm']}/{ttl['pre_windows']}; trong/sau {ttl['post_alarm']}/{ttl['post_windows']}. "
        f"capture_trace: trước {capture['pre_alarm']}/{capture['pre_windows']}; trong/sau {capture['post_alarm']}/{capture['post_windows']}.",
        "Không phải đánh giá chất lượng brief, không phải benchmark."], ms=8000)


def summary_markdown(run: Dict[str, Any]) -> str:
    return C.summary_markdown(run).replace(
        "- Brief thành công đến từ stub xác định của C; lỗi 503/429 là giả lập trong process server.",
        "- Brief do LLM thật qua OpenRouter sinh (không phải Gemini trực tiếp); không có lỗi giả lập; không phải đánh giá "
        "chất lượng brief.").replace("# Clip e2e bản xem trước tích hợp", "# Clip e2e S12L (local, LLM thật)")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--slow-mo", type=int, default=200)
    args = parser.parse_args(argv)
    if args.output_dir.exists():
        parser.error(f"{args.output_dir} đã tồn tại; không ghi đè")
    if not os.environ.get("E2E_TOKENS_JSON"):
        parser.error("cần E2E_TOKENS_JSON (token sinh tạm cho server)")
    args.output_dir.mkdir(parents=True)
    from importlib.metadata import version
    from playwright.sync_api import sync_playwright

    _expect().set_options(timeout=20_000)
    tokens = json.loads(os.environ["E2E_TOKENS_JSON"])
    masker = Masker(tokens, {str(ROOT): "<repo>", str(Path.home()): "<home>"})
    doc: Dict[str, Any] = {"schema": RUN_SCHEMA, "commit": git_commit(), "started_at_utc": utc_now(), "ci_run": None,
                           "playwright": version("playwright"), "python": sys.version.split()[0],
                           "fixture": "data/fixtures/unsw-v2-demo-val[0:300] + data/fixtures/unsw-v2-monitor/shift[1000:1900] (đợt P2)",
                           "fixture_events": sum((b or 0) - (a or 0) for _, _, a, b in SOURCES), "selected": [SID], "scenarios": []}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, slow_mo=args.slow_mo)
        try:
            sc = C.Clip(SID, args.output_dir, masker)
            harness = Harness(sc, tokens, browser, args)
            try:
                run(harness)
            except Exception as exc:
                sc.error = masker(f"{type(exc).__name__}: {exc}")[:800]
                sc.check("kịch bản chạy hết không lỗi", False, sc.error)
                (sc.dir / "error.txt").write_text(masker(traceback.format_exc()), encoding="utf-8")
                for item in harness.contexts.values():
                    try:
                        sc.shot(item["page"], "loi")
                    except Exception:
                        pass
            finally:
                harness.cleanup()
            doc["scenarios"].append(sc.write())
        finally:
            browser.close()
    doc["finished_at_utc"] = utc_now()
    doc["all_invariants_passed"] = all(c["ok"] for r in doc["scenarios"] for c in r["checks"])
    text = masker(json.dumps(doc, ensure_ascii=False, indent=2))
    (args.output_dir / "run.json").write_text(text + "\n", encoding="utf-8")
    (args.output_dir / "summary.md").write_text(masker(summary_markdown(doc)), encoding="utf-8")
    print(f"invariant đạt hết: {doc['all_invariants_passed']}")
    return 0 if doc["all_invariants_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
