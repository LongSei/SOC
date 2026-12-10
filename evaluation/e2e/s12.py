"""S12: luồng liên tục trên stack compose (backend + Prometheus + Grafana), quay thành MỘT clip có tua nhanh.

Mô phỏng hệ thống chạy như thật: simulator phát event validation theo nhịp cố định, alert và brief stub hiện dần,
giữa luồng có một đoạn lỗi LLM giả lập (503) ngắn, analyst xử lý một alert, rồi một đoạn TTL lệch -1 hop để monitor
theo lô báo ``ttl_drift`` trên chính traffic của phiên. Cuối phiên xem Grafana (tải alert, fallback brief, chờ brief).

Mọi thông số của phiên khai báo ở đầu file này (trước khi chạy), không chỉnh theo kết quả:

- Dữ liệu: ba lát fixture validation đã commit, cùng đợt ghi P2 (17-18/02) theo đề xuất của #177, phát theo thứ tự,
  giữ nguyên thứ tự và tỷ lệ benign/attack của từng lát: ``unsw-v2-demo-val`` (1.000 event, ``dv-``), rồi
  ``unsw-v2-monitor/shift`` event 1000-1999 (phần P2 của fixture, ``ms-``), rồi ``unsw-v2-demo-val`` lặp lại (``dv2-``).
  Không dùng phần P1 (event 0-999) của fixture shift: ghép P2 với P1 tạo một dịch đợt ghi thật mà kênh capture_trace
  báo đúng (#177). Phần cuối lặp lại demo-val nên feature trùng phần đầu (giới hạn của bản xem trước, không phải dữ
  liệu mới). Không dùng test split, không gửi nhãn (``evaluator/`` không được đọc). ``run_id`` mới cho phiên,
  ``event_id`` thêm tiền tố nguồn vì các fixture cùng đánh số ``evt-xxxxx``; feature và ``replay_timestamp`` giữ nguyên.
- Kiểm luồng trước khi phát: ``evaluation.monitor_stream_check.capture_trace_preflight`` trên luồng đã ghép (sau khi
  sửa TTL), ngưỡng capture_trace đã khóa. ``ok`` sai thì dừng kịch bản trước khi mở trình duyệt và phát event.
- Nhịp: ``RATE`` event/giây (simulator A, ``simulator.http_replay.simulate``).
- Lỗi LLM: file bật lỗi tồn tại trong khoảng thời gian ứng với event ``FAULT_EVENTS`` theo nhịp danh nghĩa; generator
  stub ném ``ERR_LLM_HTTP_503`` (``llm_fault_launcher``), không gọi provider thật.
- TTL lệch: ``sttl``/``dttl`` cộng ``TTL_SHIFT`` (kẹp 0-255) cho event có chỉ số trong ``TTL_SEGMENT``, sửa phía
  simulator trước khi gửi, giống run ``ttl_shift`` của workflow online-monitor.
- Monitor: ``evaluation.monitor_live.LiveMonitor`` (reference 500 event not_flagged đầu run, cửa sổ 250 event,
  ngưỡng v3 và ttl-drift.v1 đã khóa, không chỉnh) đọc event qua ``GET /api/v1/runs/{run_id}/events`` mỗi
  ``MONITOR_EVERY_S`` giây, ghi ``monitor-status.json`` (``evaluation.monitor_status``) vào thư mục mount của compose.

Chạy trong CI (job ``s12`` của ``.github/workflows/e2e-clips.yml``):
    python -m evaluation.e2e.clips --only S12 --output-dir OUT
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from evaluation import monitor_calibration as mc
from evaluation import monitor_live as ml
from evaluation import monitor_stream_check as msc
from evaluation import monitor_status as ms
from evaluation import monitor_ttl_drift as mtd
from evaluation import online_monitor as om
from evaluation.e2e import clips as C
from evaluation.e2e.scenarios import _expect, git_commit, http, ui_action, ui_row

ROOT = C.ROOT
DEMO_VAL = ROOT / "data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl"
MONITOR_SHIFT = ROOT / "data/fixtures/unsw-v2-monitor/shift/runtime/replay.jsonl"
# (tiền tố, replay, lát [start, end) theo chỉ số trong fixture; None = hết). Cả ba lát thuộc đợt P2 (#177).
SOURCES = (("dv", DEMO_VAL, None, None), ("ms", MONITOR_SHIFT, 1000, 2000), ("dv2", DEMO_VAL, None, None))
RATE = 10.0                    # event/giây
FAULT_EVENTS = (300, 400)      # đoạn lỗi LLM: thời gian ứng với event 300-399 theo nhịp danh nghĩa (10 giây)
TTL_SEGMENT = (1500, 2500)     # đoạn TTL lệch: event 1500-2499
TTL_SHIFT = -1
MONITOR_EVERY_S = 15           # chu kỳ chạy monitor theo lô
PROM_SAMPLE_S = 5
POPUP_GRACE_S = 15             # popup phải hiện trong đoạn lỗi hoặc tối đa 15 giây sau (polling UI 5 giây)
PAGE = 500
DASH_WINDOW = "15m"            # giá trị nhỏ nhất của biến $window trên dashboard
FAULT_NAME = "llm503"
BADGE = "Brief: stub xác định, không gọi LLM thật · lỗi 503 là giả lập"
ALLOWED_STATES = {"not_flagged", "brief_ready", "brief_failed", "brief_pending", "brief_not_requested", "unscored"}
MODEL_ROW = C.MODEL_ROW
DEGRADED_TEXT, CLEAR_TEXT = "Detector suy giảm: rủi ro bỏ sót tăng", "Kênh TTL không báo"


class Remote:
    """Backend chạy trong compose (không do harness khởi động); chỉ cần ``base`` cho ``Harness.api``."""

    def __init__(self, base: str):
        self.base = base.rstrip("/")


def _rel(path: Path) -> str:
    return Path(path).resolve().relative_to(ROOT.resolve()).as_posix()


def percentile(values: List[float], q: float) -> Optional[float]:
    """Phân vị kiểu nearest-rank (không nội suy)."""
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(q * len(ordered)) - 1)], 4)


# --------------------------------------------------------------------------- dữ liệu phiên
def build_session_replay(out_dir: Path, run_id: str, sources_spec=SOURCES, ttl_segment=TTL_SEGMENT,
                         purpose: str = "e2e_s12_continuous_stream_not_benchmark") -> Dict[str, Any]:
    """Ghép các lát fixture thành replay của phiên, sửa TTL trong ``ttl_segment``, rồi kiểm luồng (capture_trace)."""
    from simulator.events import canonical_bytes, file_sha256, load_replay, validate_event

    events: List[Dict[str, Any]] = []
    sources, schema_path, base_manifest = [], None, None
    for prefix, path, first, end in sources_spec:
        rows, manifest, schema = load_replay(path)
        total = len(rows)
        rows = rows[first:end]
        start = len(events)
        for event in rows:
            event = json.loads(json.dumps(event))
            event["run_id"], event["event_id"] = run_id, f"{prefix}-{event['event_id']}"
            events.append(event)
        lo = first or 0
        sources.append({"prefix": prefix, "replay": _rel(path), "replay_sha256": file_sha256(path),
                        "original_run_id": manifest["run_id"], "source_split": manifest.get("source_split", "validation"),
                        "slice": [lo, lo + len(rows)], "fixture_events": total, "events": len(rows),
                        "session_index": [start, len(events) - 1]})
        schema_path = schema_path or path.parent / manifest["schema_file"]
        base_manifest = base_manifest or manifest
    shifted = 0
    for index, event in enumerate(events):
        if ttl_segment[0] <= index < ttl_segment[1]:
            for column in ("sttl", "dttl"):
                value = event["features"].get(column)
                if type(value) in (int, float):
                    event["features"][column] = int(min(mtd.TTL_MAX, max(mtd.TTL_MIN, value + TTL_SHIFT)))
            shifted += 1
        validate_event(event, schema)
    runtime = out_dir / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "replay.jsonl").write_bytes(b"\n".join(canonical_bytes(e) for e in events) + b"\n")
    (runtime / "event.schema.json").write_bytes(schema_path.read_bytes())
    # Kiểm luồng trước khi phát (#177): capture_trace theo luật cửa sổ của LiveMonitor, ngưỡng đã khóa, không trạng
    # thái (coi mọi event là not_flagged). Dịch TTL không đụng ba cột FTP/HTTP nên không khai báo đoạn dịch nào.
    preflight = msc.capture_trace_preflight([e["features"] for e in events])
    (out_dir / "stream-preflight.json").write_text(json.dumps(preflight, ensure_ascii=False, indent=2) + "\n",
                                                   encoding="utf-8")
    manifest = {"purpose": purpose, "dataset_version": base_manifest["dataset_version"],
                "schema_file": "event.schema.json", "schema_status": base_manifest["schema_status"], "run_id": run_id,
                "event_count": len(events), "sources": sources,
                "transform": f"sttl/dttl {TTL_SHIFT:+d} (kẹp {mtd.TTL_MIN}-{mtd.TTL_MAX}) cho event {ttl_segment[0]}-{ttl_segment[1] - 1}",
                "ttl_segment": list(ttl_segment), "ttl_shifted_events": shifted,
                "stream_preflight": {"ok": preflight["ok"], "unexpected_alarm_windows": preflight["unexpected_alarm_windows"],
                                     "threshold": preflight["threshold"], "windows": len(preflight["windows"])},
                "schema_sha256": file_sha256(runtime / "event.schema.json"),
                "replay_sha256": file_sha256(runtime / "replay.jsonl")}
    (runtime / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"replay": runtime / "replay.jsonl", "manifest": manifest, "preflight": preflight,
            "index_of": {e["event_id"]: i for i, e in enumerate(events)}}


def preflight_gate(sc: Any, session: Dict[str, Any]) -> None:
    """Ghi kết quả kiểm luồng vào run.json; luồng hỏng thì dừng trước khi mở trình duyệt và phát event."""
    pf = session["preflight"]
    sc.observe("kiểm luồng trước khi phát (capture_trace, không trạng thái, ngưỡng đã khóa)", {
        "ok": pf["ok"], "threshold": pf["threshold"], "reference_end_index": pf.get("reference_end_index"),
        "unexpected_alarm_windows": pf["unexpected_alarm_windows"],
        "windows": [{"window": w["window"], "first": w["first"], "last": w["last"], "statistic": w["statistic"],
                     "alarm": w["alarm"]} for w in pf["windows"]]})
    C.chk(None, sc, "kiểm luồng trước khi phát: capture_trace không có cửa sổ báo ngoài đoạn khai báo (#177)",
          pf["ok"], {"unexpected_alarm_windows": pf["unexpected_alarm_windows"], "threshold": pf["threshold"]})
    if not pf["ok"]:
        raise RuntimeError(f"luồng ghép hỏng (capture_trace báo ở cửa sổ {pf['unexpected_alarm_windows']}); "
                           "dừng trước khi phát, xem stream-preflight.json")


# --------------------------------------------------------------------------- monitor theo lô + Prometheus
class BatchMonitor(threading.Thread):
    """Mỗi ``MONITOR_EVERY_S`` giây đọc event mới của run qua API, đưa vào LiveMonitor, ghi file trạng thái."""

    def __init__(self, base: str, token: str, run_id: str, status_dir: Path, model: Dict[str, Any], t_stream: float):
        super().__init__(daemon=True)
        columns = list(json.loads((ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json")
                                  .read_text(encoding="utf-8-sig"))["feature_columns"])
        self.monitor = ml.LiveMonitor(columns, thresholds=mc.load_thresholds(), ttl=mtd.load_live_config())
        self.v3_doc, self.ttl_doc = ms.load_threshold_doc(mc.THRESHOLDS), ms.load_threshold_doc(mtd.THRESHOLDS)
        self.protocol = {"id": _rel(ml.PROTOCOL), "sha256": om.sha256(ml.PROTOCOL)}
        self.base, self.token, self.run_id, self.status_dir, self.model = base, token, run_id, status_dir, model
        self.t_stream = t_stream
        self.cursor: Optional[str] = None
        self.seen: set = set()
        self.order: List[str] = []
        self.batches: List[Dict[str, Any]] = []
        self.stop_after: Optional[int] = None   # dừng khi đã đọc đủ số event này
        self.stop = threading.Event()
        self.error: Optional[str] = None

    def batch(self) -> int:
        fed = 0
        while True:
            query = f"limit={PAGE}" + (f"&cursor={urllib.parse.quote(self.cursor)}" if self.cursor else "")
            status, body = http("GET", f"{self.base}/api/v1/runs/{urllib.parse.quote(self.run_id)}/events?{query}",
                                token=self.token, timeout=30)
            if status != 200 or not isinstance(body, dict):
                raise RuntimeError(f"GET /runs/<run>/events trả {status}")
            blocked = False
            for item in body["items"]:
                if item["event_id"] in self.seen:
                    continue
                if item.get("state") == "processing":  # ingest chưa xong: đọc lại ở lô sau, giữ thứ tự
                    blocked = True
                    break
                self.seen.add(item["event_id"])
                self.order.append(item["event_id"])
                self.monitor.feed(item)
                fed += 1
            if body.get("next_cursor") and not blocked:
                self.cursor = body["next_cursor"]
                continue
            return fed

    def write_status(self) -> Dict[str, Any]:
        doc = ms.build_status(self.monitor.summary(), run_id=self.run_id, run_finished_at=time.time(),
                              commit=git_commit(), monitor_protocol=self.protocol, model=self.model,
                              v3_doc=self.v3_doc, ttl_doc=self.ttl_doc)
        ms.write_status_atomic(doc, self.status_dir / "monitor-status.json")
        return doc

    def run(self) -> None:
        after_stop = 0
        try:
            while True:
                fed = self.batch()
                doc = self.write_status() if self.order else None
                self.batches.append({"t_s": round(time.monotonic() - self.t_stream, 1), "fed": fed,
                                     "events_seen": len(self.order), "windows": len(self.monitor.windows),
                                     "degraded": None if doc is None else doc["degraded"]})
                if self.stop.is_set():
                    # Lô cuối: đọc tới khi đủ event của phiên (event invalid không được lưu nên có giới hạn lần thử).
                    after_stop += 1
                    if self.stop_after is None or len(self.order) >= self.stop_after or after_stop >= 5:
                        break
                    time.sleep(2)
                    continue
                self.stop.wait(MONITOR_EVERY_S)
        except Exception as exc:  # ghi lại, kịch bản chính kiểm và báo
            self.error = f"{type(exc).__name__}: {exc}"[:400]

    def windows_in_stream_index(self, index_of: Dict[str, int]) -> List[Dict[str, Any]]:
        out = []
        for w in self.monitor.windows:
            ids = self.order[w["start_index"]:w["end_index"] + 1]
            idx = [index_of[i] for i in ids if i in index_of]
            ttl = w.get("ttl_drift") or {}
            out.append({"window": w["window"], "stream_first": min(idx), "stream_last": max(idx),
                        "ttl_alarm": bool(ttl.get("alarm")), "ttl_features": ttl.get("features", []),
                        "v3_drift": bool((w.get("v3") or {}).get("drift_alarm")),
                        "v3_capture_trace": bool((w.get("v3") or {}).get("capture_trace_alarm"))})
        return out


class PromSampler(threading.Thread):
    def __init__(self, prom: str, t_stream: float):
        super().__init__(daemon=True)
        self.prom, self.t_stream = prom, t_stream
        self.samples: List[Dict[str, Any]] = []
        self.stop = threading.Event()

    def run(self) -> None:
        while not self.stop.is_set():
            self.samples.append({"t_s": round(time.monotonic() - self.t_stream, 1),
                                 "degraded": C._prom_value(self.prom, "soc_monitor_degraded"),
                                 "available": C._prom_value(self.prom, "soc_monitor_status_available"),
                                 "ttl_alert": C._prom_alert_state(self.prom, "SocTTLDriftDegraded")})
            self.stop.wait(PROM_SAMPLE_S)


# --------------------------------------------------------------------------- video timeline
class Timeline:
    """Mốc tốc độ phát của clip (giây tính từ lúc trang bắt đầu quay). ``encode_clips`` đọc ``timeline.json``."""

    def __init__(self, t0: float):
        self.t0 = t0
        self.marks: List[Dict[str, Any]] = [{"t": 0.0, "speed": 1, "label": ""}]

    def set(self, speed: int, label: str = "") -> None:
        t = round(time.monotonic() - self.t0, 2)
        if self.marks[-1]["speed"] == speed and self.marks[-1]["label"] == label:
            return
        if t - self.marks[-1]["t"] < 0.05:
            self.marks[-1] = {"t": self.marks[-1]["t"], "speed": speed, "label": label}
        else:
            self.marks.append({"t": t, "speed": speed, "label": label})

    def write(self, path: Path) -> None:
        path.write_text(json.dumps({"schema": "soc-e2e-timeline-v1", "badge": BADGE, "marks": self.marks},
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def wait_ff(page: Any, tl: Timeline, sc: Any, speed: int, label: str, until: Callable[[], bool], timeout: float,
            tick_ms: int = 1000, on_tick: Optional[Callable[[], None]] = None) -> bool:
    """Chờ tới khi ``until()`` đúng; đoạn này được tua nhanh ``speed`` lần trong clip (ghi mốc + chú thích)."""
    sc.step(f"Chờ (tua nhanh x{speed} trong clip): {label}")
    C._overlay(page, "caption", f"{sc.sid} · Đang chờ: {label}", [f"Đoạn này tua nhanh x{speed} trong clip"], "warn", "top")
    tl.set(speed, label)
    end = time.monotonic() + timeout
    ok = bool(until())
    while not ok and time.monotonic() < end:
        page.wait_for_timeout(tick_ms)
        if on_tick:
            on_tick()
        ok = bool(until())
    tl.set(1)
    return ok


# --------------------------------------------------------------------------- Grafana helpers
def show_prom_alerts(page: Any, prom: str, name: str) -> None:
    page.goto(prom + "/alerts")
    page.wait_for_timeout(2500)
    try:
        rule = page.get_by_text(name, exact=True).first
        rule.scroll_into_view_if_needed(timeout=5000)
        rule.click(timeout=5000)  # mở chi tiết luật: expr, for, trạng thái
    except Exception:
        pass
    page.wait_for_timeout(3500)


def show_row(page: Any, title: str, hold_ms: int = 5000) -> str:
    row = page.get_by_text(title, exact=True).first
    try:
        row.wait_for(timeout=15000)
        row.evaluate("e => e.scrollIntoView({block: 'start'})")
    except Exception:
        page.mouse.move(C.VIEW["width"] / 2, C.VIEW["height"] / 2)
        page.mouse.wheel(0, 2400)
    page.wait_for_timeout(hold_ms)
    return page.inner_text("body")


def prom_start_epoch(prom: str) -> Optional[float]:
    from datetime import datetime

    status, body = http("GET", prom + "/api/v1/status/runtimeinfo")
    try:
        text = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", body["data"]["startTime"]).group(1)
        return datetime.fromisoformat(text + "+00:00").timestamp()
    except (TypeError, KeyError, AttributeError, ValueError):
        return None


# --------------------------------------------------------------------------- kịch bản
def run(h: Any) -> None:
    sc = h.sc
    need = ("E2E_BACKEND_URL", "E2E_GRAFANA_URL", "E2E_PROMETHEUS_URL", "E2E_MONITOR_STATUS_DIR", "E2E_FAULT_DIR",
            "GRAFANA_ADMIN_PASSWORD")
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"S12 cần biến môi trường: {missing}")
    srv = Remote(os.environ["E2E_BACKEND_URL"])
    graf, prom = os.environ["E2E_GRAFANA_URL"].rstrip("/"), os.environ["E2E_PROMETHEUS_URL"].rstrip("/")
    status_dir, fault = Path(os.environ["E2E_MONITOR_STATUS_DIR"]), Path(os.environ["E2E_FAULT_DIR"]) / FAULT_NAME
    fault.unlink(missing_ok=True)
    run_id = "s12-" + (os.environ.get("GITHUB_RUN_ID") or time.strftime("%Y%m%dT%H%M%S"))
    session = build_session_replay(sc.dir / "replay", run_id)
    preflight_gate(sc, session)
    index_of, n_events = session["index_of"], session["manifest"]["event_count"]
    t_fault = (FAULT_EVENTS[0] / RATE, FAULT_EVENTS[1] / RATE)
    t_ttl = (TTL_SEGMENT[0] / RATE, TTL_SEGMENT[1] / RATE)
    sc.observe("phiên: run_id, nguồn, nhịp, đoạn lỗi, đoạn TTL", {
        "run_id": run_id, "events": n_events, "rate_per_s": RATE, "sources": session["manifest"]["sources"],
        "fault_events": list(FAULT_EVENTS), "fault_seconds": list(t_fault), "ttl_segment": list(TTL_SEGMENT),
        "ttl_seconds": list(t_ttl), "ttl_shift": TTL_SHIFT, "monitor_every_s": MONITOR_EVERY_S})
    sc.notes += [
        f"Luồng {n_events} event validation cùng đợt ghi P2 (#177): demo-val (1.000), monitor-shift event 1000-1999, "
        f"demo-val lặp lại; giữ thứ tự và tỷ lệ attack của từng lát; run_id {run_id}; event_id thêm tiền tố dv-/ms-/dv2-. "
        "Phần cuối lặp lại demo-val (feature trùng phần đầu). Không gửi nhãn, không dùng test split.",
        "Kiểm luồng trước khi phát (monitor_stream_check, ngưỡng capture_trace đã khóa): luồng hỏng thì dừng, không phát.",
        f"Nhịp {RATE:g} event/giây (khai báo trước). Brief thành công là stub xác định (không gọi LLM).",
        f"Lỗi LLM: generator stub ném ERR_LLM_HTTP_503 trong {t_fault[1] - t_fault[0]:g} giây ứng với event "
        f"{FAULT_EVENTS[0]}-{FAULT_EVENTS[1] - 1} (giả lập, không có provider thật).",
        f"TTL lệch {TTL_SHIFT:+d} hop cho event {TTL_SEGMENT[0]}-{TTL_SEGMENT[1] - 1} (sửa phía simulator).",
        f"Monitor theo lô mỗi {MONITOR_EVERY_S} giây trên chính traffic của phiên (API events theo run), ngưỡng đã khóa.",
    ]
    prod = C.registry_production()
    code, st = h.api(srv, "GET", "/api/v1/status", "reader-1", label="status (model đang chạy)")
    st = st if isinstance(st, dict) else {}
    model = {"model_version": st.get("model_version"),
             "bundle_manifest_sha256": om.sha256(ROOT / prod["bundle_dir"] / "manifest.json"),
             "source": "registry"}  # stage production của ml/registry/models.v1.json; model_version theo /api/v1/status
    p_start = prom_start_epoch(prom)
    h.banner_before = None

    # ---- trang duy nhất: UI, Grafana, Prometheus (một video liên tục)
    ctx = h.browser.new_context(viewport=C.VIEW, record_video_dir=str(sc.dir / "_video" / "clip"),
                                record_video_size=C.VIEW, locale="vi-VN")
    reply = ctx.request.post(graf + "/login", data={"user": "admin", "password": os.environ["GRAFANA_ADMIN_PASSWORD"]})
    sc.observe("đăng nhập Grafana qua API (không gõ mật khẩu trên video)", reply.status)
    page = ctx.new_page()
    tl = Timeline(time.monotonic())
    h.contexts["clip"] = {"ctx": ctx, "page": page, "trace": False}
    page.on("console", lambda m: sc.console.append({"actor": "clip", "type": m.type, "text": sc.masker(m.text)[:500]})
            if m.type == "error" else None)
    page.on("dialog", lambda d: (sc.dialogs.append({"actor": "clip", "type": d.type, "message": d.message}), d.accept()))
    page.goto(srv.base + "/")
    C.intro(page, sc, [f"Luồng {n_events} event validation cùng đợt ghi P2, {RATE:g} event/giây, run {run_id}.",
                       "Brief thành công: stub xác định (không gọi LLM). Lỗi 503: giả lập.",
                       f"Đoạn lỗi LLM ứng với event {FAULT_EVENTS[0]}-{FAULT_EVENTS[1] - 1}; TTL lệch {TTL_SHIFT:+d} hop ở event "
                       f"{TTL_SEGMENT[0]}-{TTL_SEGMENT[1] - 1}.", "Đoạn chờ được tua nhanh; tốc độ ghi ở dải chữ dưới khung hình."])
    C.login(page, sc, h.tokens["analyst-a"], "analyst-a")
    hdr = C.header_text(page)
    C.chk(page, sc, f"/api/v1/status và header: model production {C.PROD_MODEL} (DEC04 seed 42), binary-review",
          code == 200 and st.get("model_version") == prod["model_version"] == C.PROD_MODEL
          and st.get("policy_mode") == "binary-review" and C.PROD_MODEL in hdr,
          {"status": code, "model_version": st.get("model_version"), "policy_mode": st.get("policy_mode")})

    from simulator.http_replay import simulate

    sim: Dict[str, Any] = {}
    t_stream = time.monotonic()
    wall_stream = time.time()
    sender = threading.Thread(daemon=True, target=lambda: sim.update(report=simulate(
        session["replay"], srv.base + "/api/v1/events", sc.dir / "simulator", rate=RATE, timeout=10, retries=2,
        api_key=h.tokens["sim-ingest"])))
    monitor = BatchMonitor(srv.base, h.tokens["reader-1"], run_id, status_dir, model, t_stream)
    sampler = PromSampler(prom, t_stream)
    fault_log: Dict[str, Any] = {}

    def director() -> None:
        time.sleep(max(0.0, t_stream + t_fault[0] - time.monotonic()))
        fault.write_text("on\n", encoding="utf-8")
        fault_log["on_wall"] = time.time()
        time.sleep(max(0.0, t_stream + t_fault[1] - time.monotonic()))
        fault.unlink(missing_ok=True)
        fault_log["off_wall"] = time.time()

    fault_thread = threading.Thread(target=director, daemon=True)
    for thread in (sender, monitor, sampler, fault_thread):
        thread.start()
    elapsed = lambda: time.monotonic() - t_stream
    try:
        _session(h, page, tl, srv, graf, prom, sc, run_id, n_events, index_of, prod, t_stream, wall_stream, t_fault,
                 t_ttl, fault_log, monitor, sampler, sender, sim, p_start, elapsed)
    finally:
        fault.unlink(missing_ok=True)
        monitor.stop.set()
        sampler.stop.set()
        tl.write(sc.dir / "timeline.json")
        (sc.dir / "monitor-batches.json").write_text(json.dumps(
            {"batches": monitor.batches, "windows": monitor.windows_in_stream_index(index_of) if monitor.order else [],
             "prometheus_samples": sampler.samples, "error": monitor.error}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")


def _session(h, page, tl, srv, graf, prom, sc, run_id, n_events, index_of, prod, t_stream, wall_stream, t_fault,
             t_ttl, fault_log, monitor, sampler, sender, sim, p_start, elapsed) -> None:
    dash = (graf + f"/d/soc-operations?orgId=1&refresh=10s&var-window={DASH_WINDOW}"
            f"&from={int((wall_stream - 120) * 1000)}&to=now&kiosk")

    # ---- Đoạn 1: alert xuất hiện dần
    C.say(page, sc, f"Simulator bắt đầu phát {RATE:g} event/giây (chạy nền tới hết phiên)",
          "alert hiện dần trên dashboard (polling 5 giây), brief stub chuyển từ Đang tạo sang Xem Brief", ms=2500)
    wait_ff(page, tl, sc, 2, "alert và brief stub xuất hiện dần", lambda: elapsed() >= t_fault[0] - 4, t_fault[0] + 30)
    api_now = h.alerts(srv)
    sc.observe("số alert API ngay trước đoạn lỗi", len(api_now))

    # ---- Đoạn 2: lỗi LLM giả lập
    C.say(page, sc, f"Bật lỗi giả lập LLM 503 trong {t_fault[1] - t_fault[0]:g} giây",
          "brief của alert mới chuyển failed, popup góc phải dưới báo lỗi; alert vẫn được lưu", ms=1500, pos="top")
    toast = page.get_by_test_id("brief-failure-toast")
    first_seen, toast_text, toast_kind = None, "", None
    while elapsed() < t_fault[1] + POPUP_GRACE_S + 5:
        page.wait_for_timeout(500)
        if first_seen is not None and time.time() - first_seen >= 7:
            break
        if first_seen is None and toast.count() and toast.first.is_visible():
            first_seen = time.time()
            toast_text, toast_kind = toast.first.inner_text(), toast.first.get_attribute("data-kind")
            try:
                toast.first.hover()
            except Exception:
                pass
            sc.shot(page, "popup-brief-loi-503")
    on, off = fault_log.get("on_wall"), fault_log.get("off_wall")
    delay = None if (first_seen is None or on is None) else round(first_seen - on, 1)
    sc.observe("popup brief lỗi: giây sau khi bật lỗi, loại, nội dung", {"delay_s": delay, "kind": toast_kind,
                                                                     "text": toast_text[:300]})
    C.chk(page, sc, f"popup báo brief lỗi xuất hiện trong đoạn lỗi (tối đa {POPUP_GRACE_S} giây sau khi tắt lỗi)",
          first_seen is not None and on is not None and off is not None and on <= first_seen <= off + POPUP_GRACE_S,
          {"delay_s": delay, "fault_s": round((off or 0) - (on or 0), 1)}, pos="top")
    C.dismiss_toasts(page)
    C.say(page, sc, "Đã tắt lỗi: alert mới lại có brief stub ready", "luồng không dừng, alert vẫn vào đều", ms=1500)
    off_ms = int((off or time.time()) * 1000)
    recovered = wait_ff(page, tl, sc, 2, "brief ready lại cho alert tạo sau đoạn lỗi",
                        lambda: any(a["created_at_ms"] > off_ms and a["brief_status"] == "ready" for a in h.alerts(srv)), 90,
                        tick_ms=2000)
    C.chk(page, sc, "sau đoạn lỗi, alert mới lại có brief ready (worker không kẹt)", recovered)
    C.dismiss_toasts(page)

    # ---- Đoạn 3: analyst
    analyst(h, page, sc, srv)

    # ---- Đoạn 4: Grafana, TTL lệch
    page.goto(dash)
    page.wait_for_timeout(3000)
    C.say(page, sc, "Chuyển sang Grafana: hàng 'Sức khỏe model' trước đoạn TTL lệch",
          "monitor theo lô đã chạy trên traffic của phiên; kênh TTL không báo", ms=1500, pos="top")
    text = show_row(page, MODEL_ROW, 4000)
    before = {"elapsed_s": round(elapsed(), 1), "windows": len(monitor.monitor.windows),
              "clear_text": CLEAR_TEXT in text, "degraded_text": DEGRADED_TEXT in text}
    sc.shot(page, "suc-khoe-truoc-doan-lech")
    sc.observe("hàng Sức khỏe model trước đoạn lệch", before)
    if elapsed() < t_ttl[0]:
        wait_ff(page, tl, sc, 4, f"tới đoạn TTL lệch (event {TTL_SEGMENT[0]})", lambda: elapsed() >= t_ttl[0], t_ttl[0] + 5)
        text = show_row(page, MODEL_ROW, 1500)
        before.update(at_segment_start_clear=CLEAR_TEXT in text, at_segment_start_degraded=DEGRADED_TEXT in text)
    C.say(page, sc, f"Bắt đầu đoạn TTL lệch {TTL_SHIFT:+d} hop (event {TTL_SEGMENT[0]}-{TTL_SEGMENT[1] - 1})",
          "monitor lô sau báo ttl_drift; Prometheus soc_monitor_degraded = 1 rồi SocTTLDriftDegraded firing", ms=2000, pos="top")
    became = wait_ff(page, tl, sc, 3, "monitor theo lô báo ttl_drift, Prometheus thấy degraded = 1",
                     lambda: C._prom_value(prom, "soc_monitor_degraded") == 1.0, t_ttl[1] - elapsed() + 180, tick_ms=2000)
    t_degraded = round(elapsed(), 1)
    page.reload()
    text = show_row(page, MODEL_ROW, 6000)
    sc.shot(page, "suc-khoe-degraded")
    C.chk(page, sc, "Prometheus: soc_monitor_degraded = 1 trong/sau đoạn lệch", became, {"t_s": t_degraded}, pos="top")
    C.chk(page, sc, f"Grafana hàng Sức khỏe model chuyển sang '{DEGRADED_TEXT}'",
          DEGRADED_TEXT in text and not before["degraded_text"],
          {"truoc": before, "sau_co_chu_suy_giam": DEGRADED_TEXT in text}, pos="top")
    firing = wait_ff(page, tl, sc, 3, "SocTTLDriftDegraded qua for: 1m rồi firing",
                     lambda: C._prom_alert_state(prom, "SocTTLDriftDegraded") == "firing", 300, tick_ms=2000)
    t_firing = round(elapsed(), 1)
    C.say(page, sc, "Mở trang Alerts của Prometheus", "SocTTLDriftDegraded firing", ms=800, pos="top")
    show_prom_alerts(page, prom, "SocTTLDriftDegraded")
    sc.shot(page, "prometheus-ttl-firing")
    C.chk(page, sc, "Prometheus: SocTTLDriftDegraded firing", firing, {"t_s": t_firing}, pos="top")
    # Banner UI của #172 (đọc detector_health trong /api/v1/status, UI poll 5 giây).
    page.goto(srv.base + "/")
    _expect()(page.get_by_role("button", name="Đăng xuất")).to_be_visible()
    banner = page.get_by_test_id("detector-degraded-banner")
    C.say(page, sc, "Quay lại dashboard SOC khi monitor báo suy giảm", "banner cố định 'Detector suy giảm' ở đầu trang (#172)",
          ms=1500, pos="bottom")
    try:
        _expect()(banner).to_be_visible(timeout=20_000)
    except Exception:
        pass
    shown = banner.count() > 0 and banner.first.is_visible()
    banner_text = banner.first.inner_text() if shown else ""
    page.wait_for_timeout(6000)
    sc.shot(page, "ui-banner-suy-giam")
    C.chk(page, sc, f"banner UI '{DEGRADED_TEXT}' hiện khi monitor báo degraded, không hiện trước đoạn lệch",
          shown and DEGRADED_TEXT in banner_text and h.banner_before == 0,
          {"hien": shown, "chu": banner_text[:200], "banner_truoc_doan_lech": h.banner_before})
    page.goto(dash)
    page.wait_for_timeout(2500)
    show_row(page, MODEL_ROW, 1000)
    sender_done = lambda: not sender.is_alive()
    recovered_ttl = wait_ff(page, tl, sc, 4, "hết đoạn lệch: monitor lô sau có cửa sổ bình thường, luồng chạy nốt",
                            lambda: sender_done() and C._prom_value(prom, "soc_monitor_degraded") == 0.0,
                            max(60.0, n_events / RATE - elapsed()) + 150, tick_ms=2000)
    text = show_row(page, MODEL_ROW, 4000)
    sc.shot(page, "suc-khoe-sau-doan-lech")
    sc.observe("sau đoạn lệch: Prometheus degraded = 0 và Grafana về 'Kênh TTL không báo'",
               {"prom_degraded_0": recovered_ttl, "grafana_clear": CLEAR_TEXT in text, "t_s": round(elapsed(), 1)})
    sender.join(timeout=max(5.0, n_events / RATE - elapsed() + 60))

    # ---- Đoạn 5: kết thúc luồng, đếm
    monitor.stop_after = len(index_of)
    monitor.stop.set()
    monitor.join(timeout=120)
    final = account(h, page, tl, sc, srv, run_id, n_events, index_of, prod, monitor, sampler, sim, fault_log, t_ttl,
                    t_degraded, t_firing)

    # ---- Đoạn 6: Grafana cả phiên
    target = (p_start + 15 * 60 + 30) if p_start else time.time()
    wait_s = max(0.0, target - time.time())
    if wait_s > 0:
        page.goto(dash)
        page.wait_for_timeout(2000)
        speed = int(min(60, max(8, math.ceil(wait_s / 60))))
        wait_ff(page, tl, sc, speed, f"Prometheus đủ {DASH_WINDOW} dữ liệu để panel '$window' bao trọn phiên",
                lambda: time.time() >= target, wait_s + 30, tick_ms=2000)
    page.goto(dash)
    page.wait_for_timeout(5000)
    C.say(page, sc, f"Grafana cả phiên ($window = {DASH_WINDOW}): tải alert",
          "alert mới theo priority (binary-review chỉ Medium) và mẫu số event", ms=1500, pos="top")
    show_row(page, "Tải alert", 6000)
    sc.shot(page, "grafana-tai-alert")
    C.say(page, sc, "Brief LLM và fallback", "tỉ lệ fallback = brief failed / (ready + failed), có mẫu số", ms=1500, pos="top")
    show_row(page, "Brief LLM và fallback", 7000)
    sc.shot(page, "grafana-fallback")
    page.mouse.wheel(0, 700)
    C.say(page, sc, "Chờ brief: job active lâu nhất và độ sâu hàng đợi",
          "dashboard chưa có metric độ trễ alert; P95 độ trễ alert lấy từ log simulator", ms=1500, pos="top")
    page.wait_for_timeout(5000)
    sc.shot(page, "grafana-cho-brief")
    prom_session = {
        "alerts_15m": C._prom_value(prom, f"round(sum(increase(soc_alerts_total[{DASH_WINDOW}])))"),
        "events_15m": C._prom_value(prom, f"round(sum(increase(soc_events_total[{DASH_WINDOW}])))"),
        "ready_15m": C._prom_value(prom, f'sum(soc_alerts_by_brief_status{{brief_status="ready"}}) - '
                                         f'sum(soc_alerts_by_brief_status{{brief_status="ready"}} offset {DASH_WINDOW})'),
        "failed_15m": C._prom_value(prom, f'sum(soc_alerts_by_brief_status{{brief_status="failed"}}) - '
                                          f'sum(soc_alerts_by_brief_status{{brief_status="failed"}} offset {DASH_WINDOW})'),
    }
    sc.observe("Prometheus trong cửa sổ dashboard (để đối chiếu với API, không phải bất biến)", prom_session)
    lat = final["latency"]
    C.card(page, f"{sc.sid} · Số liệu cả phiên", [
        f"Event: {final['events']['sent']} gửi; alert {final['alerts']}; Not flagged {final['states'].get('not_flagged', 0)}; "
        f"Invalid {final['events']['invalid']}; Unscored {final['states'].get('unscored', 0)}.",
        f"Brief: ready {final['brief'].get('ready', 0)}, failed {final['brief'].get('failed', 0)} trên mẫu số {final['alerts']} alert; "
        f"fallback {final['fallback_rate_text']}.",
        f"Độ trễ alert (gửi tới khi có alert, log simulator): P50 {lat['p50_s']} s, P95 {lat['p95_s']} s, n = {lat['n']}.",
        f"ttl_drift: cửa sổ trước đoạn lệch báo {final['ttl']['pre_alarm']}/{final['ttl']['pre_windows']}; "
        f"trong/sau báo {final['ttl']['post_alarm']}/{final['ttl']['post_windows']}. capture_trace: trước đoạn lệch báo "
        f"{final['ttl']['capture_trace']['pre_alarm']}/{final['ttl']['capture_trace']['pre_windows']}; trong/sau báo "
        f"{final['ttl']['capture_trace']['post_alarm']}/{final['ttl']['capture_trace']['post_windows']}.",
        f"UI: thẻ tổng {final['ui']['first_page']['the_tong']}, trang đầu {final['ui']['first_page']['nhan'] or '-'}; "
        f"sau 'Tải thêm' bảng có {final['ui']['after_load_more']['hang']} hàng.",
        f"Popup tóm tắt lúc mở trang: {final['ui']['summary_popup']['so_tren_popup']} alert có brief lỗi "
        f"(API failed {final['ui']['summary_popup']['api_failed']}).",
        "Brief stub, lỗi 503 giả lập; không phải benchmark."], ms=8000)
    C.outro(page, sc)


def analyst(h: Any, page: Any, sc: Any, srv: Remote) -> None:
    page.goto(srv.base + "/")
    _expect()(page.get_by_role("button", name="Đăng xuất")).to_be_visible()
    page.wait_for_timeout(6000)  # một chu kỳ poll /api/v1/status
    h.banner_before = page.get_by_test_id("detector-degraded-banner").count()
    C.dismiss_toasts(page)
    aid = None
    for a in h.alerts(srv):
        if a["brief_status"] == "ready" and a["case_status"] == "open" and ui_row(page, a["alert_id"]).count():
            aid = a["alert_id"]
            break
    if not C.chk(page, sc, "analyst tìm được alert có brief ready trên dashboard", aid is not None):
        return
    C.say(page, sc, f"Analyst mở chi tiết flow của alert {aid[:18]}...", "biểu đồ feature lệch so với dải p10-p90 của train")
    status, dev = h.api(srv, "GET", f"/api/v1/alerts/{aid}/feature-deviation?top=5", "reader-1", label="feature deviation")
    ui_row(page, aid).get_by_title("Xem chi tiết flow").click()
    chart = page.get_by_test_id("feature-deviation")
    _expect()(chart).to_be_visible()
    chart.scroll_into_view_if_needed()
    page.wait_for_timeout(3000)
    sc.shot(page, "analyst-bieu-do-feature-lech")
    ui_features = [r.get_attribute("data-testid").removeprefix("deviation-row-")
                   for r in page.locator("[data-testid^='deviation-row-']").all()]
    api_features = [r.get("feature") for r in (dev or {}).get("top", [])] if isinstance(dev, dict) else []
    C.chk(page, sc, "biểu đồ feature lệch khớp API, không có cột định danh",
          status == 200 and ui_features == api_features and bool(ui_features) and not set(ui_features) & set(C.EXCLUDED_DEVIATION),
          {"ui": ui_features, "api": api_features})
    page.locator("div.fixed").filter(has_text="Chi Tiết Network Flow").get_by_role("button", name="Đóng", exact=True).click()
    C.say(page, sc, "Mở Incident Brief (stub)", "huy hiệu MOCK / STUB; bấm claim để xem nguồn được cite")
    C.dismiss_toasts(page)
    ui_row(page, aid).get_by_role("button", name="Xem Brief").click()
    dialog = C.brief_dialog(page)
    _expect()(dialog).to_be_visible()
    page.wait_for_timeout(1500)
    origin = dialog.get_by_test_id("brief-origin")
    C.chk(page, sc, "huy hiệu nguồn sinh brief là MOCK / STUB",
          origin.count() == 1 and origin.get_attribute("data-origin") == "mock" and "MOCK / STUB" in origin.inner_text())
    claims = dialog.locator("[data-claim-id][role='button']")
    ok_claim, detail = False, {"claims": claims.count()}
    if claims.count():
        claim = claims.first
        claim.scroll_into_view_if_needed()
        claim.click()
        panel = dialog.get_by_test_id("claim-evidence")
        _expect()(panel).to_be_visible()
        panel.scroll_into_view_if_needed()
        page.wait_for_timeout(3000)
        sc.shot(page, "analyst-claim-nguon")
        cited = re.findall(r"\[([^\]]+)\]", claim.inner_text())
        ids = [x.inner_text() for x in panel.get_by_test_id("citation-id").all()]
        ok_claim = bool(ids) and (not cited or bool(set(ids) & set(cited)))
        detail.update(claim=cited, panel=ids)
    C.chk(page, sc, "bấm claim thấy thẻ nguồn khớp citation của claim", ok_claim, detail)
    dialog.get_by_role("button", name="Đóng Incident Brief").click()
    note = "S12: đã xem flow, feature lệch và nguồn của brief stub; đóng hồ sơ trong phiên luồng liên tục"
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


def all_alerts(h: Any, srv: Remote) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    while True:
        status, reply = h.api(srv, "GET", f"/api/v1/alerts?limit=500&offset={len(out)}", "reader-1", label="đọc alert (trang)")
        if status != 200 or not isinstance(reply, list):
            raise RuntimeError(f"GET /alerts lỗi: {status}")
        out += reply
        if len(reply) < 500:
            return out


def run_events(srv: Remote, token: str, run_id: str) -> List[Dict[str, Any]]:
    items, cursor = [], None
    while True:
        query = f"limit={PAGE}" + (f"&cursor={cursor}" if cursor else "")
        status, body = http("GET", f"{srv.base}/api/v1/runs/{urllib.parse.quote(run_id)}/events?{query}", token=token,
                            timeout=30)
        if status != 200:
            raise RuntimeError(f"GET /runs/<run>/events lỗi: {status}")
        items += body["items"]
        cursor = body.get("next_cursor")
        if not cursor:
            return items


def account(h, page, tl, sc, srv, run_id, n_events, index_of, prod, monitor, sampler, sim, fault_log, t_ttl,
            t_degraded, t_firing) -> Dict[str, Any]:
    report = sim.get("report") or {}
    attempts_path = sc.dir / "simulator" / "attempts.jsonl"
    attempts = [json.loads(x) for x in attempts_path.read_text().splitlines()] if attempts_path.exists() else []
    finished = [a for a in attempts if a.get("phase") == "finished"]
    events = report.get("events", [])
    by_outcome = Counter(e["outcome"] for e in events)
    invalid = sum(1 for e in events if e.get("http_status") == 422)
    sc.observe("simulator: kết quả theo event", {"sent": len(events), **dict(by_outcome), "invalid_422": invalid,
                                                 "rate_actual": round(report.get("rate_actual_logical_per_second", 0), 2),
                                                 "elapsed_s": round(report.get("elapsed_seconds", 0), 1)})
    # Chờ hàng đợi brief xong (đếm đủ mẫu số).
    drained = wait_ff(page, tl, sc, 4, "hàng đợi brief xử lý nốt",
                      lambda: not any(a["brief_status"] == "pending" for a in all_alerts(h, srv)), 180, tick_ms=3000)
    alerts = [a for a in all_alerts(h, srv) if a["run_id"] == run_id]
    items = run_events(srv, h.tokens["reader-1"], run_id)
    states = Counter(i["state"] for i in items)
    returned = {e["alert_id"] for e in events if e.get("outcome") == "alert_returned"}
    api_ids = {a["alert_id"] for a in alerts}
    on_ms, off_ms = int(fault_log.get("on_wall", 0) * 1000), int(fault_log.get("off_wall", 0) * 1000)
    in_fault = [a for a in alerts if on_ms <= a["created_at_ms"] <= off_ms]
    failed = [a for a in alerts if a["brief_status"] == "failed"]
    codes = Counter()
    for a in failed:
        _, b = h.api(srv, "GET", f"/api/v1/alerts/{a['alert_id']}/brief", "reader-1", label="mã lỗi brief")
        codes[(b or {}).get("error_code") if isinstance(b, dict) else None] += 1
    brief = Counter(a["brief_status"] for a in alerts)
    sc.observe("brief theo trạng thái (mẫu số = mọi alert của phiên)", {"alerts": len(alerts), **dict(brief)})
    sc.observe("brief failed theo error_code", dict(codes))
    sc.observe("alert tạo trong đoạn lỗi: số lượng và trạng thái brief", {
        "n": len(in_fault), **dict(Counter(a["brief_status"] for a in in_fault))})
    sc.observe("event theo trạng thái (API events theo run)", dict(states))

    C.chk(None, sc, "không mất alert khi LLM lỗi: mọi alert ingest trả về có trong API, alert brief failed vẫn còn "
                    "score/priority",
          returned == api_ids and bool(failed) and all(a["score"] is not None and a["priority"] == "Medium" for a in failed)
          and all(a["alert_id"] in api_ids for a in in_fault),
          {"ingest_tra_alert": len(returned), "api": len(api_ids), "thieu": sorted(returned - api_ids)[:5],
           "brief_failed": len(failed), "tao_trong_doan_loi": len(in_fault)})
    accepted = sum(1 for e in events if e.get("http_status") in (200, 201))
    bad_states = {k: v for k, v in states.items() if k not in ALLOWED_STATES}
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

    # Bất biến kênh ttl_drift theo chỉ số event của phiên.
    windows = monitor.windows_in_stream_index(index_of) if monitor.order else []
    pre = [w for w in windows if w["stream_last"] < TTL_SEGMENT[0]]
    post = [w for w in windows if w["stream_last"] >= TTL_SEGMENT[0]]
    first_alarm = next((w for w in windows if w["ttl_alarm"]), None)
    ttl = {"pre_windows": len(pre), "pre_alarm": sum(w["ttl_alarm"] for w in pre), "post_windows": len(post),
           "post_alarm": sum(w["ttl_alarm"] for w in post), "first_alarm_window": first_alarm,
           "monitor_error": monitor.error, "events_read": len(monitor.order)}
    sc.observe("cửa sổ monitor theo chỉ số event của phiên", windows)
    C.chk(None, sc, "kênh ttl_drift KHÔNG báo trước đoạn lệch và báo trong hoặc sau đoạn lệch",
          monitor.error is None and len(pre) >= 1 and ttl["pre_alarm"] == 0 and ttl["post_alarm"] >= 1, ttl)
    ttl["capture_trace"] = capture = capture_trace_summary(windows)
    C.chk(None, sc, "kênh capture_trace KHÔNG báo cửa sổ nào trước đoạn TTL (luồng cùng đợt P2, #177); "
                    "số cửa sổ báo sau ghi lại",
          monitor.error is None and capture["pre_windows"] >= 1 and capture["pre_alarm"] == 0, capture)
    prom_pre = [s for s in sampler.samples if s["t_s"] < t_ttl[0]]
    C.chk(None, sc, "Prometheus: soc_monitor_degraded không bằng 1 trước đoạn lệch",
          bool(prom_pre) and all(s["degraded"] != 1.0 for s in prom_pre),
          {"mau_truoc_doan": len(prom_pre), "degraded_1": sum(s["degraded"] == 1.0 for s in prom_pre)})
    # Độ trễ alert: từ lúc gửi tới khi nhận phản hồi 201 có alert (ingest đồng bộ), lấy từ log simulator.
    alert_lat = [a["elapsed_seconds"] for a in finished if a.get("http_status") == 201]
    all_lat = [a["elapsed_seconds"] for a in finished if a.get("http_status") in (200, 201)]
    latency = {"n": len(alert_lat), "p50_s": percentile(alert_lat, 0.5), "p95_s": percentile(alert_lat, 0.95),
               "max_s": percentile(alert_lat, 1.0), "all_events_p95_s": percentile(all_lat, 0.95)}
    sc.observe("độ trễ alert (giây, gửi tới khi có alert; báo số, không đặt ngưỡng)", latency)
    # UI so với API (cuối phiên): phân trang của #176 (thẻ tổng từ /alerts/count, "Đang hiện X/Y", nút "Tải thêm").
    ui = ui_vs_api(h, page, sc, srv, len(alerts))
    ready_n, failed_n = brief.get("ready", 0), brief.get("failed", 0)
    denom = ready_n + failed_n
    return {"events": {"sent": len(events), "accepted": accepted, "invalid": invalid}, "alerts": len(alerts),
            "states": dict(states), "brief": dict(brief), "latency": latency, "ttl": ttl,
            "fallback_rate_text": f"{failed_n}/{denom}" + (f" = {failed_n / denom:.3f}" if denom else ""),
            "t_degraded_s": t_degraded, "t_firing_s": t_firing, "ui": ui}


def capture_trace_summary(windows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Kênh capture_trace theo chỉ số event của phiên: trước đoạn TTL (bất biến) và trong/sau (ghi số)."""
    pre = [w for w in windows if w["stream_last"] < TTL_SEGMENT[0]]
    post = [w for w in windows if w["stream_last"] >= TTL_SEGMENT[0]]
    return {"pre_windows": len(pre), "pre_alarm": sum(w["v3_capture_trace"] for w in pre),
            "post_windows": len(post), "post_alarm": sum(w["v3_capture_trace"] for w in post),
            "alarm_windows": [w["window"] for w in windows if w["v3_capture_trace"]]}


def _int_or_none(text: str) -> Optional[int]:
    digits = re.sub(r"[^0-9]", "", text or "")
    return int(digits) if digits else None


TOAST_OBSERVE_MS = 6500        # sau mỗi lần "Tải thêm": theo dõi popup qua hơn một chu kỳ polling UI (5 giây)

# Vị trí nút "Tải thêm" so với popup brief lỗi: điểm giữa nút có thuộc nút không (elementFromPoint bỏ qua lớp
# pointer-events:none như vùng chứa toast và chú thích của clip) và khung nút có giao phần nhìn thấy của toast không.
_COVER_JS = r"""
() => {
  const btn = [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Tải thêm');
  if (!btn) return null;
  const r = btn.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  const boxes = [];
  for (const t of document.querySelectorAll('[data-testid="brief-failure-toast"]')) {
    const a = t.getBoundingClientRect();
    const reg = (t.closest('[role="status"]') || t).getBoundingClientRect();
    const b = {left: Math.max(a.left, reg.left), right: Math.min(a.right, reg.right),
               top: Math.max(a.top, reg.top), bottom: Math.min(a.bottom, reg.bottom)};
    if (b.right > b.left && b.bottom > b.top) boxes.push(b);
  }
  const overlap = boxes.some(b => !(b.right <= r.left || b.left >= r.right || b.bottom <= r.top || b.top >= r.bottom));
  return {in_viewport: r.top >= 0 && r.bottom <= window.innerHeight, hit_button: !!hit && btn.contains(hit),
          overlap_toast: overlap, toasts_visible: boxes.length,
          button_top_bottom: [Math.round(r.top), Math.round(r.bottom)],
          toast_top: boxes.length ? Math.round(Math.min(...boxes.map(b => b.top))) : null,
          viewport_h: window.innerHeight};
}
"""


def visible_toasts(page: Any) -> List[Dict[str, Any]]:
    """Popup brief lỗi đang hiện: loại (initial/single/group) và nội dung."""
    out: List[Dict[str, Any]] = []
    loc = page.get_by_test_id("brief-failure-toast")
    for i in range(loc.count()):
        item = loc.nth(i)
        try:
            if item.is_visible():
                out.append({"kind": item.get_attribute("data-kind"), "text": item.inner_text()[:240]})
        except Exception:  # toast hết giờ giữa hai lần đọc
            pass
    return out


def summary_check(text: str, api_failed: int, count_failed: Optional[int], loaded_failed: int) -> Dict[str, Any]:
    """Popup tóm tắt lúc mở trang (#178): số đầu câu là số failed của backend, không phải số trong các alert đã tải."""
    head = re.match(r"\s*(\d+)\s+alert có brief lỗi", text or "")
    part = re.search(r"\((\d+)\s+trong các alert đã tải", text or "")
    shown = int(head.group(1)) if head else None
    shown_loaded = int(part.group(1)) if part else None
    scope_loaded_only = bool(re.search(r"brief lỗi trong các alert đã tải", text or ""))
    loaded_ok = shown_loaded == loaded_failed if loaded_failed < api_failed else shown_loaded is None
    return {"so_tren_popup": shown, "api_failed": api_failed, "count_failed": count_failed,
            "so_da_tai_tren_popup": shown_loaded, "failed_trong_200_dau_api": loaded_failed,
            "chi_dem_alert_da_tai": scope_loaded_only, "phan_da_tai_khop": loaded_ok,
            "ok": shown is not None and shown == api_failed == count_failed and not scope_loaded_only}


def ui_vs_api(h: Any, page: Any, sc: Any, srv: Remote, run_alerts: int) -> Dict[str, Any]:
    """So số alert UI với API khi tổng vượt một trang UI (200): thẻ tổng, nhãn "Đang hiện X/Y", "Tải thêm" tới đủ.

    Thêm theo #178: popup tóm tắt lúc mở trang dùng số failed của backend; bấm "Tải thêm" không bật popup cho alert
    đã failed từ trước; popup không che nút "Tải thêm" (không đóng popup trước khi bấm, bấm thường không force).
    """
    page.goto(srv.base + "/")
    _expect()(page.get_by_role("button", name="Đăng xuất")).to_be_visible()
    summary: Optional[Dict[str, Any]] = None
    end = time.monotonic() + 12
    while time.monotonic() < end and summary is None:
        summary = next((t for t in visible_toasts(page) if t["kind"] == "initial"), None)
        if summary is None:
            page.wait_for_timeout(300)
    if summary is not None:
        try:  # giữ popup (hover dừng hẹn giờ tự ẩn) để kiểm nó không che nút "Tải thêm"
            page.get_by_test_id("brief-failure-toast").filter(has_text="alert có brief lỗi").first.hover()
        except Exception:
            pass
    api_order = all_alerts(h, srv)  # thứ tự API (Priority, Score, Event ID) cũng là thứ tự bảng
    api_all = len(api_order)
    api_failed = sum(a["brief_status"] == "failed" for a in api_order)
    code, counts = h.api(srv, "GET", "/api/v1/alerts/count", "reader-1", label="đếm alert (thẻ tổng)")
    counts = counts if code == 200 and isinstance(counts, dict) else {}
    count_total = counts.get("total")
    count_failed = (counts.get("by_brief_status") or {}).get("failed")
    loaded_first = sum(a["brief_status"] == "failed" for a in api_order[:200])
    sm = summary_check((summary or {}).get("text", ""), api_failed, count_failed, loaded_first)
    sm["popup"] = (summary or {}).get("text", "")
    sc.shot(page, "ui-popup-tom-tat-mo-trang")
    C.say(page, sc, "Mở lại dashboard cuối luồng: popup tóm tắt brief lỗi",
          f"số đầu popup là số failed của backend ({api_failed}), không phải số trong 200 alert đã tải", ms=1500, pos="top")
    C.chk(page, sc, "popup tóm tắt lúc mở trang dùng số brief failed của backend (= API, = /alerts/count), "
                    "không chỉ đếm alert đã tải", sm["ok"], sm, pos="top")
    C.say(page, sc, "Cuối luồng: so số alert trên dashboard với API",
          f"API có {api_all} alert; thẻ Tổng Cảnh Báo = {api_all}; bảng tải trang 200, ghi 'Đang hiện 200/{api_all}'",
          ms=1500, pos="top")
    card = page.locator("div.rounded-inner").filter(has_text="Tổng Cảnh Báo").locator("div.text-2xl").first
    card_total = _int_or_none(card.inner_text()) if card.count() else None
    trunc = page.get_by_test_id("alert-truncation")
    trunc_text = trunc.first.inner_text() if trunc.count() else ""
    m = re.search(r"Đang hiện\s*(\d+)\s*/\s*(\d+)", trunc_text)
    shown_x, shown_y = (int(m.group(1)), int(m.group(2))) if m else (None, None)
    rows_first = page.locator("tbody tr").count()
    more = page.get_by_role("button", name="Tải thêm")
    more_visible = more.count() > 0 and more.first.is_visible()
    sc.observe("banner suy giảm còn hiện ở cuối phiên (monitor lô cuối)", page.get_by_test_id("detector-degraded-banner").count() > 0)
    sc.shot(page, "ui-cuoi-phien-dang-hien")
    first = {"api": api_all, "api_count_total": count_total, "alert_cua_phien": run_alerts, "the_tong": card_total,
             "nhan": trunc_text, "x": shown_x, "y": shown_y, "hang": rows_first, "nut_tai_them": more_visible}
    C.chk(page, sc, "trang đầu: thẻ Tổng Cảnh Báo = API, nhãn 'Đang hiện 200/Y' với Y = API, có nút 'Tải thêm' (tổng > 200)",
          api_all > 200 and card_total == api_all == count_total == run_alerts and shown_y == api_all
          and shown_x == rows_first == 200 and more_visible, first, pos="top")
    C.say(page, sc, "Cuộn tới cuối trang và bấm 'Tải thêm' khi popup còn hiện (không đóng popup trước)",
          "nút nằm trên chồng popup; sau mỗi lần tải không có popup 'vừa lỗi' cho alert đã failed từ trước", ms=1500, pos="top")
    now_ms = int(time.time() * 1000)
    clicks: List[Dict[str, Any]] = []
    toast_shot = cover_shot = False
    for _ in range(12):
        more = page.get_by_role("button", name="Tải thêm")
        if not (more.count() and more.first.is_visible()):
            break
        before = page.locator("tbody tr").count()
        # Người dùng cuộn tới cuối trang để thấy nút; trang chừa vùng an toàn bằng chiều cao chồng popup (#178).
        page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
        page.wait_for_timeout(700)
        cover = page.evaluate(_COVER_JS) or {}
        if cover.get("toasts_visible") and not cover_shot:
            sc.shot(page, "ui-tai-them-va-popup")
            cover_shot = True
        try:
            more.first.click(timeout=5000)  # bấm thường: Playwright kiểm điểm bấm không bị phần tử khác che
            dismissed = 0
        except Exception:
            dismissed = C.dismiss_toasts(page)  # nút bị che: ghi lại, đóng popup rồi bấm để kịch bản chạy tiếp
            more.first.click()
        end = time.monotonic() + 20
        while time.monotonic() < end and page.locator("tbody tr").count() <= before:
            page.wait_for_timeout(300)
        new_toasts: List[Dict[str, Any]] = []
        end = time.monotonic() + TOAST_OBSERVE_MS / 1000
        while time.monotonic() < end:
            for t in visible_toasts(page):
                if t["kind"] != "initial" and t not in new_toasts:
                    new_toasts.append(t)
            page.wait_for_timeout(500)
        after_rows = page.locator("tbody tr").count()
        loaded_failed = [a for a in api_order[before:after_rows] if a["brief_status"] == "failed"]
        if new_toasts and not toast_shot:
            sc.shot(page, "ui-popup-sau-tai-them")
            toast_shot = True
        clicks.append({"truoc": before, "sau": after_rows, "popup": " | ".join(t["text"] for t in new_toasts)[:300],
                       "popup_loai": sorted({t["kind"] for t in new_toasts}),
                       "brief_failed_trong_hang_moi": len(loaded_failed),
                       "tuoi_brief_failed_s": [round((now_ms - a["created_at_ms"]) / 1000) for a in loaded_failed][:3],
                       "vi_tri_nut": cover, "phai_dong_popup_moi_bam_duoc": dismissed})
    sc.observe("popup brief lỗi khi bấm 'Tải thêm' (alert failed đã có từ trước, lần đầu được tải lên bảng)",
               [c for c in clicks if c["popup"] or c["brief_failed_trong_hang_moi"]])
    old_failed_loaded = sum(c["brief_failed_trong_hang_moi"] for c in clicks)
    no_toast = {"so_lan_bam": len(clicks), "brief_failed_cu_duoc_tai": old_failed_loaded,
                "lan_bam_co_popup": [c for c in clicks if c["popup"]]}
    C.chk(page, sc, "bấm 'Tải thêm' KHÔNG bật popup brief lỗi cho alert đã failed từ trước (lần đầu được tải lên bảng)",
          len(clicks) >= 1 and old_failed_loaded >= 1 and not no_toast["lan_bam_co_popup"], no_toast, pos="top")
    with_toast = [c for c in clicks if (c["vi_tri_nut"] or {}).get("toasts_visible")]
    covered = [c for c in with_toast if not (c["vi_tri_nut"].get("in_viewport") and c["vi_tri_nut"].get("hit_button")
                                             and not c["vi_tri_nut"].get("overlap_toast"))]
    forced = [c for c in clicks if c["phai_dong_popup_moi_bam_duoc"]]
    cover_detail = {"lan_bam_khi_co_popup": len(with_toast), "bi_che": [c["vi_tri_nut"] for c in covered],
                    "phai_dong_popup": len(forced), "vi_tri": [c["vi_tri_nut"] for c in with_toast][:3]}
    C.chk(page, sc, "popup không che nút 'Tải thêm' khi cuộn tới cuối trang (bấm được khi popup còn hiện)",
          len(with_toast) >= 1 and not covered and not forced, cover_detail, pos="top")
    C.dismiss_toasts(page)
    page.mouse.wheel(0, -100000)
    page.wait_for_timeout(1500)
    rows_all = page.locator("tbody tr").count()
    counter = page.get_by_text(re.compile(r"/\s*\d+\s*cảnh báo đã tải")).first
    counter_text = counter.inner_text() if counter.count() else ""
    cm = re.search(r"(\d+)\s*/\s*(\d+)\s*cảnh báo", counter_text)
    loaded = int(cm.group(2)) if cm else None
    left = page.get_by_test_id("alert-truncation").count()
    more_left = page.get_by_role("button", name="Tải thêm").count()
    sc.shot(page, "ui-cuoi-phien-da-tai-het")
    after = {"bam_tai_them": clicks, "hang": rows_all, "chu_dem": counter_text, "da_tai": loaded,
             "con_nhan_dang_hien": left, "con_nut_tai_them": more_left}
    C.chk(page, sc, "số alert API = số alert UI: bấm 'Tải thêm' tới khi bảng đủ Y hàng, nhãn và nút biến mất",
          rows_all == loaded == api_all and left == 0 and more_left == 0 and len(clicks) >= 1, after)
    return {"first_page": first, "after_load_more": after, "summary_popup": sm}
