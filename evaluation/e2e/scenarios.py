"""Kịch bản e2e có ghi hình trên backend C + UI + simulator A thật (v1.0.0-A).

Mỗi kịch bản dựng server riêng (uvicorn, SQLite riêng), gửi Event qua simulator hoặc API ingest,
điều khiển dashboard bằng Playwright và ghi lại: video, Playwright trace, ảnh chụp, log API
(request/response), console trình duyệt, log server, trạng thái DB sau khi chạy.

- ``invariant``: điều kiện phải đúng theo AGENTS.md/spec (alert giữ khi LLM lỗi, không Normal khi
  ML lỗi, phân quyền ở backend, không nhân đôi khi gửi lại...). Sai thì exit code 1.
- ``observation``: hành vi quan sát được (UI hiển thị gì, thứ tự sort...), không chấm đạt/không đạt.

Token được sinh ngẫu nhiên cho mỗi lần chạy, chỉ sống trong process server tạm, và được che trong
mọi file log do công cụ này ghi. Đây là kiểm thử e2e, KHÔNG thay user task với người thử thật
(docs/evaluation.md) và không phải bằng chứng năng suất SOC.

    python -m evaluation.e2e.scenarios --output-dir artifacts/e2e/run-1
    python -m evaluation.e2e.scenarios --output-dir artifacts/e2e/run-g --only s1g --llm-real
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
REPLAY = ROOT / "data" / "fixtures" / "unsw-v2-development" / "runtime" / "replay.jsonl"
RUN_SCHEMA = "soc-e2e-scenarios-v1"
VIEW = {"width": 1440, "height": 900}
USERS = {"analyst-a": "analyst", "analyst-b": "analyst", "reader-1": "reader", "sim-ingest": "ingest"}
TERMINAL_BRIEF = ("ready", "failed")
MISSING_BUNDLE = ROOT / "artifacts" / "e2e-bundle-khong-ton-tai"
# Corpus đã review (public-pdfs-reviewed) nằm trong artifacts/ không có trong repo; dùng profile
# development như hướng dẫn demo ở README gốc. Ghi rõ trong summary.
RETRIEVAL_PROFILE = "llm/runtime/legacy-development.v1.json"

TITLES = {
    "s1": "Analyst xử lý một alert từ đầu đến cuối (brief stub)",
    "s1g": "Như S1 nhưng brief do LLM Gemini thật sinh",
    "s2": "LLM lỗi: alert vẫn được giữ và vẫn xử lý được",
    "s3": "Event lỗi và ML không chạy: không bao giờ thành Normal",
    "s4": "Phân quyền: reader, ingest, không token, token sai",
    "s5": "Hai analyst cùng thao tác, thao tác sai trạng thái, bấm hai lần",
    "s6": "Server sập rồi khởi động lại: dữ liệu còn nguyên, gửi lại không nhân đôi",
}
DEFAULT_ORDER = ("s1", "s2", "s3", "s4", "s5", "s6")


# --------------------------------------------------------------------------- helpers (pure)
def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_tokens() -> Dict[str, str]:
    return {user: secrets.token_urlsafe(24) for user in USERS}


def token_spec(tokens: Dict[str, str]) -> str:
    return ",".join(f"{USERS[user]}:{user}:{token}" for user, token in tokens.items())


class Masker:
    """Thay mọi token bằng nhãn ``<token:user>`` trước khi ghi ra file."""

    def __init__(self, tokens: Dict[str, str], paths: Optional[Dict[str, str]] = None):
        pairs = [(t, f"<token:{u}>") for u, t in tokens.items()]
        # Đường dẫn máy chạy (repo, home) cũng được thay để log không lộ chi tiết máy.
        pairs += [(k, v) for k, v in (paths or {}).items() if k and k != "/"]
        self.pairs = sorted(pairs, key=lambda p: -len(p[0]))

    def __call__(self, text: str) -> str:
        for token, label in self.pairs:
            text = text.replace(token, label)
        return text


def run_lengths(values: List[str]) -> str:
    """['Medium','Medium','Unscored'] -> 'Medium x2, Unscored x1' (giữ thứ tự xuất hiện)."""
    out: List[List[Any]] = []
    for value in values:
        if out and out[-1][0] == value:
            out[-1][1] += 1
        else:
            out.append([value, 1])
    return ", ".join(f"{v} x{n}" for v, n in out) or "(trống)"


def load_events(path: Path = REPLAY) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def clip(value: Any, limit: int = 4000) -> Any:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f"...(+{len(text) - limit} ký tự)"


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http(method: str, url: str, *, token: Optional[str] = None, body: Any = None,
         timeout: float = 30) -> Tuple[Optional[int], Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with _OPENER.open(request, timeout=timeout) as reply:
            status, raw = reply.status, reply.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    except (urllib.error.URLError, OSError):
        return None, None
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw.decode("utf-8", "replace")[:2000]


# --------------------------------------------------------------------------- scenario record
class Scenario:
    def __init__(self, sid: str, out_root: Path, masker: Masker):
        self.sid, self.title, self.masker = sid, TITLES[sid], masker
        self.dir = out_root / sid
        self.dir.mkdir(parents=True)
        self.steps: List[Dict[str, Any]] = []
        self.checks: List[Dict[str, Any]] = []
        self.observations: List[Dict[str, Any]] = []
        self.console: List[Dict[str, Any]] = []
        self.dialogs: List[Dict[str, Any]] = []
        self.shots = 0
        self.started = utc_now()
        self.error: Optional[str] = None

    def step(self, text: str) -> None:
        self.steps.append({"at": utc_now(), "step": text})
        print(f"[{self.sid}] {text}", flush=True)

    def check(self, name: str, ok: bool, detail: Any = None) -> bool:
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        print(f"[{self.sid}] {'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f" :: {clip(detail, 300)}"), flush=True)
        return bool(ok)

    def observe(self, name: str, value: Any) -> None:
        self.observations.append({"name": name, "value": value})
        print(f"[{self.sid}] QUAN SÁT {name}: {clip(value, 300)}", flush=True)

    def shot(self, page: Any, name: str) -> str:
        self.shots += 1
        path = self.dir / f"{self.shots:02d}-{name}.png"
        page.screenshot(path=str(path), full_page=True)
        return path.name

    def result(self) -> Dict[str, Any]:
        files = sorted(p.relative_to(self.dir).as_posix() for p in self.dir.rglob("*") if p.is_file())
        return {
            "id": self.sid, "title": self.title, "started_at_utc": self.started, "finished_at_utc": utc_now(),
            "error": self.error,
            "invariants_passed": sum(c["ok"] for c in self.checks), "invariants_total": len(self.checks),
            "checks": self.checks, "observations": self.observations, "steps": self.steps,
            "browser_dialogs": self.dialogs, "console": self.console, "files": files,
        }

    def write(self) -> Dict[str, Any]:
        result = self.result()
        text = self.masker(json.dumps(result, ensure_ascii=False, indent=2))
        (self.dir / "scenario.json").write_text(text + "\n", encoding="utf-8")
        return json.loads(text)


# --------------------------------------------------------------------------- server
def profile_env(profile: str, tokens: Dict[str, str], db_path: Path, port: int,
                llm_max_calls: Optional[int] = None) -> Dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SOC_", "GEMINI_", "D_", "DATABASE_"))}
    env.update(
        PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1",
        SOC_AUTH_MODE="keys", SOC_AUTH_TOKENS=token_spec(tokens), SOC_PORT=str(port),
        DATABASE_URL=f"sqlite:///{db_path}", SOC_ML_ADAPTER="bundle", SOC_POLICY_MODE="binary-review",
        SOC_BRIEF_WORKER="stub", SOC_BRIEF_ASYNC="true", GEMINI_API_KEY="", GEMINI_KEY="",
        D_RETRIEVAL_CONFIG=RETRIEVAL_PROFILE,
    )
    if profile == "llm-fail":
        env["SOC_BRIEF_WORKER"] = "gemini"  # không có key -> BriefResult failure ERR_LLM_CONFIG
    elif profile == "ml-down":
        env["SOC_ML_BUNDLE_DIR"] = str(MISSING_BUNDLE)
    elif profile == "gemini-real":
        env["SOC_BRIEF_WORKER"] = "gemini"
        env["GEMINI_API_KEY"] = os.environ.get("GEMINI_API_KEY", "")
        if os.environ.get("GEMINI_MODEL"):
            env["GEMINI_MODEL"] = os.environ["GEMINI_MODEL"]
        if llm_max_calls is not None:
            env["SOC_LLM_MAX_CALLS"] = str(llm_max_calls)
    elif profile != "main":
        raise ValueError(f"profile lạ: {profile}")
    return env


def public_env(env: Dict[str, str]) -> Dict[str, str]:
    shown = {k: v for k, v in env.items() if k.startswith("SOC_") and k != "SOC_AUTH_TOKENS"}
    shown["SOC_AUTH_TOKENS"] = "<sinh ngẫu nhiên mỗi lần chạy, không ghi>"
    shown["GEMINI_API_KEY"] = "đã đặt" if env.get("GEMINI_API_KEY") else "trống"
    if env.get("GEMINI_MODEL"):
        shown["GEMINI_MODEL"] = env["GEMINI_MODEL"]
    shown["D_RETRIEVAL_CONFIG"] = env.get("D_RETRIEVAL_CONFIG", "")
    shown["DATABASE_URL"] = "sqlite:///<thư mục kịch bản>/state/" + Path(env["DATABASE_URL"]).name
    return dict(sorted(shown.items()))


class Server:
    def __init__(self, sc: Scenario, name: str, profile: str, tokens: Dict[str, str], db_path: Path,
                 llm_max_calls: Optional[int] = None):
        self.sc, self.name, self.profile = sc, name, profile
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.env = profile_env(profile, tokens, db_path, self.port, llm_max_calls)
        self.proc: Optional[subprocess.Popen] = None
        self._raw_dir = Path(tempfile.mkdtemp(prefix="soc-e2e-"))
        self._raw_log = self._raw_dir / "server.log"
        self.starts = 0
        # Module chạy server: uvicorn, hoặc launcher lỗi giả lập của e2e (evaluation/e2e/llm_fault_launcher.py).
        self.launcher = "uvicorn"

    def start(self, require_ready: bool = True, timeout: float = 120) -> Dict[str, Any]:
        self.starts += 1
        self.sc.step(f"Khởi động server '{self.name}' (profile {self.profile}, lần {self.starts})")
        log = self._raw_log.open("ab")
        log.write(f"\n===== start {self.starts} {utc_now()} =====\n".encode())
        log.flush()
        cmd = [sys.executable, "-m", self.launcher, "app.backend.main:app", "--host", "127.0.0.1",
               "--port", str(self.port), "--log-level", "info"]
        self.proc = subprocess.Popen(cmd, cwd=ROOT, env=self.env, stdout=log, stderr=subprocess.STDOUT)
        log.close()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"server '{self.name}' thoát sớm, code {self.proc.returncode}")
            status, _ = http("GET", self.base + "/health", timeout=3)
            if status == 200:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError(f"server '{self.name}' không lên /health sau {timeout}s")
        ready: Any = None
        while time.monotonic() < deadline:
            status, ready = http("GET", self.base + "/ready", timeout=5)
            if status == 200 or not require_ready:
                break
            time.sleep(1)
        else:
            raise RuntimeError(f"server '{self.name}' /ready chưa 200: {ready}")
        return {"ready_status": status, "ready": ready}

    def stop(self, hard: bool = False) -> None:
        if self.proc is None or self.proc.poll() is not None:
            return
        self.sc.step(f"{'Kill -9' if hard else 'Dừng'} server '{self.name}' (PID do công cụ này tạo)")
        if hard:
            self.proc.send_signal(signal.SIGKILL)
        else:
            self.proc.terminate()
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)

    def save_log(self) -> None:
        if self._raw_log.exists():
            text = self._raw_log.read_text(encoding="utf-8", errors="replace")
            (self.sc.dir / f"server-{self.name}.log").write_text(self.sc.masker(text), encoding="utf-8")
        shutil.rmtree(self._raw_dir, ignore_errors=True)


# --------------------------------------------------------------------------- harness
class Harness:
    def __init__(self, sc: Scenario, tokens: Dict[str, str], browser: Any, args: argparse.Namespace):
        self.sc, self.tokens, self.browser, self.args = sc, tokens, browser, args
        self.servers: List[Server] = []
        self.contexts: Dict[str, Dict[str, Any]] = {}
        self.api_log = (sc.dir / "api-log.jsonl").open("a", encoding="utf-8")
        self.profiles: Dict[str, Dict[str, str]] = {}

    # ---- server / API
    def server(self, name: str, profile: str, db_name: str = "soc.db", require_ready: bool = True,
               llm_max_calls: Optional[int] = None) -> Server:
        state = self.sc.dir / "state"
        state.mkdir(exist_ok=True)
        srv = Server(self.sc, name, profile, self.tokens, state / db_name, llm_max_calls)
        self.servers.append(srv)
        self.profiles[name] = public_env(srv.env)
        info = srv.start(require_ready=require_ready)
        self.sc.observe(f"/ready của server {name}", info)
        return srv

    def api(self, srv: Server, method: str, path: str, user: Optional[str] = None, body: Any = None,
            label: str = "", token: Optional[str] = None) -> Tuple[Optional[int], Any]:
        tok = token if token is not None else (self.tokens[user] if user else None)
        started = time.monotonic()
        status, reply = http(method, srv.base + path, token=tok, body=body)
        entry = {"at": utc_now(), "label": label, "as": user or ("token-khac" if token else "khong-token"),
                 "method": method, "path": path, "status": status,
                 "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
                 "request": clip(body) if body is not None else None, "response": clip(reply)}
        self.api_log.write(self.sc.masker(json.dumps(entry, ensure_ascii=False)) + "\n")
        self.api_log.flush()
        return status, reply

    def alerts(self, srv: Server) -> List[Dict[str, Any]]:
        status, reply = self.api(srv, "GET", "/api/v1/alerts?limit=500", "reader-1", label="đọc danh sách alert")
        if status != 200 or not isinstance(reply, list):
            raise RuntimeError(f"GET /alerts lỗi: {status}")
        return reply

    def alert(self, srv: Server, alert_id: str) -> Dict[str, Any]:
        status, reply = self.api(srv, "GET", f"/api/v1/alerts/{alert_id}", "reader-1", label="đọc alert")
        if status != 200:
            raise RuntimeError(f"GET /alerts/{alert_id} lỗi: {status}")
        return reply

    def audit_actions(self, srv: Server, alert_id: str) -> List[Dict[str, Any]]:
        status, reply = self.api(srv, "GET", f"/api/v1/audit?entity_id={alert_id}&limit=500", "reader-1",
                                 label="đọc audit")
        if status != 200:
            raise RuntimeError(f"GET /audit lỗi: {status}")
        return [r for r in reply if r.get("event_type") == "ANALYST_ACTION"]

    def ingest(self, srv: Server, events: List[Dict[str, Any]], label: str = "ingest") -> List[Tuple[int, Any]]:
        return [self.api(srv, "POST", "/api/v1/events", "sim-ingest", e, label=f"{label} {e['event_id']}")
                for e in events]

    def simulate(self, srv: Server, name: str) -> Tuple[int, Dict[str, Any]]:
        self.sc.step(f"Simulator A gửi replay {REPLAY.name} qua HTTP ({name})")
        env = {k: v for k, v in os.environ.items() if not k.startswith("SOC_")}
        env["SOC_E2E_INGEST_TOKEN"] = self.tokens["sim-ingest"]
        cmd = [sys.executable, "-m", "simulator.http_replay", "--replay", str(REPLAY),
               "--url", srv.base + "/api/v1/events", "--output-root", str(self.sc.dir / name),
               "--rate", "25", "--api-key-env", "SOC_E2E_INGEST_TOKEN"]
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
        (self.sc.dir / f"{name}.stdout.txt").write_text(self.sc.masker(proc.stdout + proc.stderr), encoding="utf-8")
        report_path = self.sc.dir / name / "run_report.json"
        report = json.loads(report_path.read_text()) if report_path.exists() else {}
        return proc.returncode, report

    def wait_briefs(self, srv: Server, alert_ids: List[str], timeout: float) -> Dict[str, str]:
        deadline = time.monotonic() + timeout
        states: Dict[str, str] = {}
        while True:
            states = {a["alert_id"]: a["brief_status"] for a in self.alerts(srv) if a["alert_id"] in alert_ids}
            if all(states.get(i) in TERMINAL_BRIEF for i in alert_ids) or time.monotonic() > deadline:
                return states
            time.sleep(2)

    # ---- browser
    def browser_as(self, actor: str, user: Optional[str], trace: bool = True) -> Any:
        ctx = self.browser.new_context(viewport=VIEW, record_video_dir=str(self.sc.dir / "_video" / actor),
                                       record_video_size=VIEW, locale="vi-VN")
        page = ctx.new_page()
        sc = self.sc
        page.on("console", lambda m: sc.console.append(
            {"actor": actor, "type": m.type, "text": sc.masker(m.text)[:1000]}) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: sc.console.append({"actor": actor, "type": "pageerror", "text": sc.masker(str(e))[:1000]}))

        def on_dialog(dialog: Any) -> None:
            sc.dialogs.append({"actor": actor, "type": dialog.type, "message": dialog.message})
            dialog.accept()

        page.on("dialog", on_dialog)
        self.contexts[actor] = {"ctx": ctx, "page": page, "trace": False}
        page.goto(self._base_for_ui() + "/")
        if user:
            ui_login(page, self.tokens[user])  # trước khi bật trace: trace không chứa thao tác gõ token
        if trace:
            ctx.tracing.start(screenshots=True, snapshots=True)
            self.contexts[actor]["trace"] = True
        return page

    def _base_for_ui(self) -> str:
        live = [s for s in self.servers if s.proc is not None and s.proc.poll() is None]
        if not live:
            raise RuntimeError("chưa có server đang chạy cho UI")
        return live[-1].base

    def close_browser(self, actor: str) -> None:
        item = self.contexts.pop(actor, None)
        if not item:
            return
        ctx, page = item["ctx"], item["page"]
        try:
            if item["trace"]:
                ctx.tracing.stop(path=str(self.sc.dir / f"trace-{actor}.zip"))
        finally:
            video = page.video
            ctx.close()
            if video is not None:
                video.save_as(str(self.sc.dir / f"video-{actor}.webm"))

    def cleanup(self) -> None:
        for actor in list(self.contexts):
            try:
                self.close_browser(actor)
            except Exception as exc:  # không để lỗi đóng trình duyệt che kết quả kịch bản
                self.sc.observe(f"lỗi khi đóng trình duyệt {actor}", type(exc).__name__)
        shutil.rmtree(self.sc.dir / "_video", ignore_errors=True)
        for srv in self.servers:
            srv.stop()
            srv.save_log()
        self.api_log.close()
        (self.sc.dir / "server-profiles.json").write_text(
            self.sc.masker(json.dumps(self.profiles, ensure_ascii=False, indent=2)) + "\n", encoding="utf-8")

    def save_state(self, srv: Server, name: str = "state-after") -> List[Dict[str, Any]]:
        alerts = self.alerts(srv)
        _, audit = self.api(srv, "GET", "/api/v1/audit?limit=500", "reader-1", label="đọc toàn bộ audit")
        payload = {"alerts": alerts, "audit": audit}
        (self.sc.dir / f"{name}.json").write_text(
            self.sc.masker(json.dumps(payload, ensure_ascii=False, indent=2)) + "\n", encoding="utf-8")
        return alerts


# --------------------------------------------------------------------------- UI helpers
def _expect():
    from playwright.sync_api import expect
    return expect


def ui_login(page: Any, token: str) -> None:
    page.get_by_label("Token truy cập").fill(token)
    page.get_by_role("button", name="Đăng nhập").click()
    _expect()(page.get_by_role("button", name="Đăng xuất")).to_be_visible()


def ui_refresh(page: Any) -> None:
    page.get_by_role("button", name="Làm mới").click()
    page.wait_for_timeout(1200)


def ui_row(page: Any, alert_id: str) -> Any:
    return page.locator("tbody tr").filter(has_text=alert_id)


def ui_open_action(page: Any, alert_id: str, button: str) -> None:
    ui_row(page, alert_id).get_by_role("button", name=button, exact=True).click()


def ui_submit_action(page: Any, reason: str) -> None:
    page.locator("form textarea").fill(reason)
    page.get_by_role("button", name="Xác nhận hành động").click()


def ui_action(page: Any, alert_id: str, button: str, reason: str) -> None:
    ui_open_action(page, alert_id, button)
    ui_submit_action(page, reason)
    _expect()(page.get_by_role("button", name="Xác nhận hành động")).to_have_count(0)


def ui_priorities(page: Any) -> List[str]:
    out = []
    for row in page.locator("tbody tr").all():
        cells = row.locator("td")
        if cells.count() >= 7:
            out.append(cells.nth(2).inner_text().strip())
    return out


def is_alert_like(status: Optional[int], reply: Any) -> bool:
    return status == 201 and isinstance(reply, dict) and "alert_id" in reply


# --------------------------------------------------------------------------- scenarios
def s1(h: Harness, llm: str = "stub") -> None:
    sc = h.sc
    profile = "gemini-real" if llm == "gemini" else "main"
    srv = h.server("main", profile, llm_max_calls=h.args.llm_max_calls if llm == "gemini" else None)
    if llm == "gemini":
        events = load_events()[: h.args.llm_events]
        sc.step(f"Gửi {len(events)} event đầu của replay qua API ingest (giới hạn {h.args.llm_max_calls} lần gọi LLM)")
        results = h.ingest(srv, events, "ingest")
        sc.check("mọi event được nhận (200/201)", all(s in (200, 201) for s, _ in results),
                 [s for s, _ in results])
    else:
        code, report = h.simulate(srv, "simulator")
        sc.check("simulator chạy xong, không event lỗi", code == 0 and report.get("failed") == 0,
                 {k: report.get(k) for k in ("event_count", "http_accepted", "alert_returned", "ack_only", "failed")})
        sc.observe("simulator: alert_returned / ack_only (Not flagged)", [report.get("alert_returned"), report.get("ack_only")])
    alerts = h.alerts(srv)
    sc.check("có ít nhất một alert để xử lý", len(alerts) >= 1, len(alerts))
    sc.check("mọi alert binary-review là Medium có score",
             all(a["priority"] == "Medium" and a["score"] is not None for a in alerts),
             [(a["priority"], a["score"]) for a in alerts if a["priority"] != "Medium" or a["score"] is None])
    timeout = 240 if llm == "gemini" else 60
    states = h.wait_briefs(srv, [a["alert_id"] for a in alerts], timeout)
    sc.observe("trạng thái brief sau khi chờ", {s: list(states.values()).count(s) for s in set(states.values())})
    ready = [a for a in h.alerts(srv) if a["brief_status"] == "ready"]
    if not sc.check("có alert đã có brief ready", bool(ready), states):
        codes = {}
        for a in h.alerts(srv):
            _, b = h.api(srv, "GET", f"/api/v1/alerts/{a['alert_id']}/brief", "reader-1", label="đọc brief lỗi")
            codes[(b or {}).get("error_code")] = codes.get((b or {}).get("error_code"), 0) + 1
        sc.observe("không có brief ready; mã lỗi brief", codes)
        page = h.browser_as("analyst-a", "analyst-a")
        ui_refresh(page)
        sc.shot(page, "dashboard-brief-loi")
        h.save_state(srv)
        return
    target = ready[0]
    aid = target["alert_id"]
    status, brief = h.api(srv, "GET", f"/api/v1/alerts/{aid}/brief", "reader-1", label="đọc brief")
    sc.observe("brief: model/prompt/corpus", {k: (brief or {}).get(k) for k in
                                             ("status", "model_version", "prompt_version", "corpus_version", "error_code")})
    if llm == "gemini":
        failures = {}
        for a in h.alerts(srv):
            if a["brief_status"] == "failed":
                _, b = h.api(srv, "GET", f"/api/v1/alerts/{a['alert_id']}/brief", "reader-1", label="đọc brief lỗi")
                code_ = (b or {}).get("error_code")
                failures[code_] = failures.get(code_, 0) + 1
        sc.observe("brief Gemini lỗi theo mã", failures)
        sc.check("brief đọc được do Gemini sinh (model_version gemini-*)",
                 str((brief or {}).get("model_version", "")).startswith("gemini-"), (brief or {}).get("model_version"))

    page = h.browser_as("analyst-a", "analyst-a")
    sc.step("Analyst A đăng nhập dashboard")
    ui_refresh(page)
    sc.shot(page, "dashboard")
    _expect()(page.get_by_text(f"/ {len(alerts)} cảnh báo").first).to_be_visible()
    sc.check("dashboard hiện đủ số alert như API", True, len(alerts))
    row = ui_row(page, aid)
    _expect()(row).to_be_visible()
    sc.step(f"Mở chi tiết flow của {aid}")
    row.get_by_title("Xem chi tiết flow").click()
    modal = page.locator("div.fixed").filter(has_text="Chi Tiết Network Flow")
    _expect()(modal).to_be_visible()
    sc.shot(page, "flow-detail")
    modal.get_by_role("button", name="Đóng", exact=True).click()
    sc.step("Mở Incident Brief")
    row.get_by_role("button", name="Xem Brief").click()
    dialog = page.get_by_role("dialog", name="Incident Brief", exact=True)
    _expect()(dialog).to_be_visible()
    sc.shot(page, "brief")
    dialog.locator("details summary").click()
    sc.shot(page, "brief-truy-vet")
    text = dialog.inner_text()
    sc.check("brief hiển thị đúng alert/event", aid in text and target["event_id"] in text)
    if llm == "gemini":
        sc.check("UI ghi nguồn sinh là Gemini", "Gemini (theo model version)" in text)
    else:
        sc.check("UI ghi rõ brief là MOCK / STUB, chưa gọi LLM thật", "MOCK / STUB" in text)
    dialog.get_by_role("button", name="Đóng Incident Brief").click()

    before = h.alert(srv, aid)
    for button, reason, expected in (
        ("Xác nhận", "E2E: tiếp nhận, đã xem brief và flow", "acknowledged"),
        ("Chuyển cấp", "E2E: cần đội điều tra xem thêm", "escalated"),
        ("Đóng", "E2E: đóng hồ sơ sau khi chuyển cấp", "closed"),
    ):
        sc.step(f"Analyst A bấm '{button}'")
        ui_action(page, aid, button, reason)
        sc.check(f"case_status = {expected} sau '{button}'", h.alert(srv, aid)["case_status"] == expected)
    ui_refresh(page)
    _expect()(ui_row(page, aid)).to_contain_text("closed")
    sc.shot(page, "sau-khi-dong")
    after = h.alert(srv, aid)
    sc.check("action không đổi score/priority", (before["score"], before["priority"]) == (after["score"], after["priority"]),
             {"truoc": (before["score"], before["priority"]), "sau": (after["score"], after["priority"])})
    actions = h.audit_actions(srv, aid)
    sc.check("audit có 3 action, đều của analyst-a, đúng thứ tự trạng thái",
             sorted((a["details"]["from_status"], a["details"]["to_status"]) for a in actions)
             == sorted([("open", "acknowledged"), ("acknowledged", "escalated"), ("escalated", "closed")])
             and all(a["user_id"] == "analyst-a" for a in actions),
             [(a["user_id"], a["details"]) for a in actions])
    h.save_state(srv)


def s1g(h: Harness) -> None:
    s1(h, llm="gemini")


def s2(h: Harness) -> None:
    sc = h.sc
    srv = h.server("llm-loi", "llm-fail", require_ready=False)
    events = load_events()
    sc.step("Gửi 50 event qua API ingest; worker brief là Gemini nhưng không có key")
    results = h.ingest(srv, events)
    sc.check("mọi event được nhận dù LLM không chạy", all(s in (200, 201) for s, _ in results), [s for s, _ in results])
    alerts = h.alerts(srv)
    if not sc.check("có alert được lưu", bool(alerts), len(alerts)):
        return
    states = h.wait_briefs(srv, [a["alert_id"] for a in alerts], 60)
    sc.check("mọi brief kết thúc ở failed (không treo pending)", all(v == "failed" for v in states.values()), states)
    alerts = h.alerts(srv)
    sc.check("alert vẫn còn, giữ priority/score, case open",
             all(a["priority"] == "Medium" and a["score"] is not None and a["case_status"] == "open" for a in alerts),
             len(alerts))
    aid = alerts[0]["alert_id"]
    status, brief = h.api(srv, "GET", f"/api/v1/alerts/{aid}/brief", "reader-1", label="đọc brief lỗi")
    sc.check("BriefResult failure có mã lỗi ERR_LLM_CONFIG",
             status == 200 and (brief or {}).get("status") == "failure" and (brief or {}).get("error_code") == "ERR_LLM_CONFIG",
             {"status": status, "brief_status": (brief or {}).get("status"), "error_code": (brief or {}).get("error_code")})
    page = h.browser_as("analyst-a", "analyst-a")
    ui_refresh(page)
    row = ui_row(page, aid)
    _expect()(row).to_contain_text("Failed")
    sc.shot(page, "brief-failed")
    sc.observe("UI có nút mở brief lỗi để xem mã lỗi không",
               "có" if row.get_by_role("button", name="Xem Brief").count() else
               "không: hàng chỉ ghi 'Failed', analyst không xem được mã lỗi trên UI")
    ui_action(page, aid, "Xác nhận", "E2E: brief lỗi, vẫn tiếp nhận để xem tay")
    sc.check("vẫn tiếp nhận được alert khi brief lỗi", h.alert(srv, aid)["case_status"] == "acknowledged")
    ui_refresh(page)
    sc.shot(page, "sau-tiep-nhan")
    h.save_state(srv)


def s3(h: Harness) -> None:
    sc = h.sc
    events = load_events()
    srv = h.server("main", "main")
    sc.step("Gửi 40 event đầu khi ML chạy bình thường")
    h.ingest(srv, events[:40])
    base = dict(events[20])
    invalid_cases = []
    missing = json.loads(json.dumps(base))
    missing["event_id"] = "e2e-invalid-thieu-sttl"
    del missing["features"]["sttl"]
    leak = json.loads(json.dumps(base))
    leak["event_id"] = "e2e-invalid-co-label"
    leak["features"]["label"] = 1
    wrong = json.loads(json.dumps(base))
    wrong["event_id"] = "e2e-invalid-sai-kieu"
    wrong["features"]["sbytes"] = "abc"
    for name, event in (("thiếu feature sttl", missing), ("có trường label (lộ đáp án)", leak), ("sbytes sai kiểu", wrong)):
        status, reply = h.api(srv, "POST", "/api/v1/events", "sim-ingest", event, label=f"event lỗi: {name}")
        code = reply.get("error_code") if isinstance(reply, dict) else None
        trace_status, _ = h.api(srv, "GET", f"/api/v1/runs/{event['run_id']}/events/{event['event_id']}", "reader-1",
                                label="tra event lỗi")
        invalid_cases.append({"case": name, "status": status, "error_code": code, "trace_status": trace_status})
        layer = "schema A (INVALID_EVENT)" if code == "INVALID_EVENT" else (
            "contract Pydantic của C" if status == 422 and isinstance(reply, dict) and isinstance(reply.get("detail"), list)
            else "không rõ")
        invalid_cases[-1]["rejected_by"] = layer
        sc.check(f"event {name}: bị từ chối 422, không lưu state", status == 422 and layer != "không rõ"
                 and trace_status == 404, invalid_cases[-1])
    srv.stop()
    srv2 = h.server("ml-hong", "ml-down", require_ready=False)
    sc.step("Cùng DB, khởi động lại với bundle ML không tồn tại; gửi event 41-50")
    results = h.ingest(srv2, events[40:50])
    sc.check("ML không chạy: mọi event thành alert Unscored (201), không có Not flagged",
             all(is_alert_like(s, r) and r.get("priority") == "Unscored" and r.get("score") is None
                 and r.get("outcome") == "Unscored" for s, r in results),
             [(s, (r or {}).get("priority"), (r or {}).get("outcome")) for s, r in results])
    alerts = h.alerts(srv2)
    unscored = [a for a in alerts if a["priority"] == "Unscored"]
    sc.check("alert Unscored không có brief job (không có kết luận để tóm tắt)",
             all(a["brief_status"] == "not_requested" for a in unscored), [a["brief_status"] for a in unscored])
    page = h.browser_as("analyst-a", "analyst-a")
    ui_refresh(page)
    sc.shot(page, "medium-va-unscored")
    order = ui_priorities(page)
    sc.observe("thứ tự priority trên dashboard (mặc định)", run_lengths(order))
    sc.observe("thứ tự sort của API/DB", "Critical > High > Medium > Low > Unscored (db.py): Unscored nằm cuối")
    first_unscored = ui_row(page, unscored[0]["alert_id"]) if unscored else None
    if first_unscored is not None:
        sc.check("UI hiện score của Unscored là N/A, không phải số", "N/A" in first_unscored.inner_text())
    page.locator("select").first.select_option("Unscored")
    page.wait_for_timeout(500)
    _expect()(page.get_by_text(f"Hiển thị {len(unscored)} /").first).to_be_visible()
    sc.shot(page, "loc-unscored")
    sc.check("lọc Unscored trên UI ra đúng số alert Unscored", True, len(unscored))
    h.save_state(srv2)


def s4(h: Harness) -> None:
    sc = h.sc
    events = load_events()
    srv = h.server("main", "main")
    h.ingest(srv, events[:20])
    alerts = h.alerts(srv)
    if not sc.check("có alert để thử quyền", bool(alerts), len(alerts)):
        return
    aid = alerts[0]["alert_id"]
    act = {"action": "acknowledge", "reason": "E2E: thử quyền"}
    matrix = [
        ("không token đọc alert", None, None, "GET", "/api/v1/alerts", None, 401),
        ("token sai đọc alert", None, "token-khong-ton-tai-0123456789", "GET", "/api/v1/alerts", None, 401),
        ("reader đọc alert", "reader-1", None, "GET", "/api/v1/alerts", None, 200),
        ("reader đọc audit", "reader-1", None, "GET", "/api/v1/audit", None, 200),
        ("reader làm action", "reader-1", None, "POST", f"/api/v1/alerts/{aid}/actions", act, 403),
        ("ingest đọc alert", "sim-ingest", None, "GET", "/api/v1/alerts", None, 403),
        ("ingest làm action", "sim-ingest", None, "POST", f"/api/v1/alerts/{aid}/actions", act, 403),
        ("ingest tạo phiên dashboard", None, None, "POST", "/api/v1/session", {"token": h.tokens["sim-ingest"]}, 403),
        ("analyst gửi event (không có quyền ingest)", "analyst-a", None, "POST", "/api/v1/events", events[30], 403),
    ]
    for name, user, token, method, path, body, expected in matrix:
        status, _ = h.api(srv, method, path, user, body, label=f"quyền: {name}", token=token)
        sc.check(f"{name}: {expected}", status == expected, status)
    sc.check("sau các lần bị chặn: alert vẫn open, không có action trong audit",
             h.alert(srv, aid)["case_status"] == "open" and not h.audit_actions(srv, aid))
    page = h.browser_as("reader", "reader-1")
    ui_refresh(page)
    _expect()(page.get_by_text("(reader)").first).to_be_visible()
    sc.shot(page, "reader-dashboard")
    sc.step("Reader bấm 'Xác nhận' trên UI")
    ui_open_action(page, aid, "Xác nhận")
    page.wait_for_timeout(800)
    sc.check("UI không mở hộp thoại action cho reader",
             page.get_by_role("button", name="Xác nhận hành động").count() == 0)
    sc.observe("thông báo trình duyệt khi reader bấm action", [d["message"] for d in sc.dialogs if d["actor"] == "reader"])
    sc.observe("nút 'Gửi Test Event' bị khóa khi backend chạy luồng thật",
               page.get_by_role("button", name="Gửi Test Event").is_disabled())
    sc.check("alert vẫn open sau thao tác của reader", h.alert(srv, aid)["case_status"] == "open")
    sc.step("Thử đăng nhập bằng token sai và token ingest (không ghi trace cho bước gõ token)")
    login = h.browser_as("dang-nhap", None, trace=False)
    login.get_by_label("Token truy cập").fill("token-sai-hoan-toan-0123456789")
    login.get_by_role("button", name="Đăng nhập").click()
    _expect()(login.get_by_text("Token không hợp lệ").first).to_be_visible()
    sc.shot(login, "token-sai")
    login.get_by_label("Token truy cập").fill(h.tokens["sim-ingest"])
    login.get_by_role("button", name="Đăng nhập").click()
    _expect()(login.get_by_text("Token không có quyền reader/analyst").first).to_be_visible()
    sc.shot(login, "token-ingest")
    sc.check("UI từ chối token sai và token ingest", True)
    h.save_state(srv)


def s5(h: Harness) -> None:
    sc = h.sc
    srv = h.server("main", "main")
    h.ingest(srv, load_events())
    alerts = h.alerts(srv)
    if not sc.check("có ít nhất 3 alert", len(alerts) >= 3, len(alerts)):
        return
    x, y, z = (a["alert_id"] for a in alerts[:3])
    pa = h.browser_as("analyst-a", "analyst-a")
    pb = h.browser_as("analyst-b", "analyst-b")
    ui_refresh(pa)
    ui_refresh(pb)
    sc.step(f"Cả A và B mở hộp thoại 'Xác nhận' cho {x}")
    ui_open_action(pa, x, "Xác nhận")
    ui_open_action(pb, x, "Xác nhận")
    sc.shot(pb, "b-mo-hop-thoai")
    ui_submit_action(pa, "E2E: A tiếp nhận trước")
    _expect()(pa.get_by_role("button", name="Xác nhận hành động")).to_have_count(0)
    errors_before = len([c for c in sc.console if c["actor"] == "analyst-b"])
    ui_submit_action(pb, "E2E: B tiếp nhận sau")
    pb.wait_for_timeout(2500)
    sc.shot(pb, "b-sau-khi-gui")
    b_open = pb.get_by_role("button", name="Xác nhận hành động").count() > 0
    b_errors = [c for c in sc.console if c["actor"] == "analyst-b"][errors_before:]
    sc.observe("B gửi sau A (backend 409): hộp thoại còn mở", b_open)
    sc.observe("B gửi sau A: lỗi trong console, không có thông báo trên UI", [c["text"] for c in b_errors])
    if b_open:
        pb.get_by_role("button", name="Hủy").click()
    actions = h.audit_actions(srv, x)
    sc.check("chỉ một action được ghi cho X, của analyst-a",
             h.alert(srv, x)["case_status"] == "acknowledged" and len(actions) == 1 and actions[0]["user_id"] == "analyst-a",
             [(a["user_id"], a["details"]) for a in actions])
    ui_refresh(pb)
    _expect()(ui_row(pb, x)).to_contain_text("acknowledged")
    sc.check("B thấy trạng thái A vừa ghi sau khi làm mới", True)
    sc.step(f"A đóng {y} qua API; B (chưa làm mới) bấm 'Xác nhận' trên {y}")
    status, _ = h.api(srv, "POST", f"/api/v1/alerts/{y}/actions", "analyst-a",
                      {"action": "close", "reason": "E2E: A đóng"}, label="A đóng Y")
    sc.check("A đóng Y: 200", status == 200, status)
    ui_open_action(pb, y, "Xác nhận")
    sc.observe("UI vẫn cho mở action 'Xác nhận' trên alert đã closed",
               pb.get_by_role("button", name="Xác nhận hành động").count() > 0)
    if pb.get_by_role("button", name="Xác nhận hành động").count():
        ui_submit_action(pb, "E2E: B thao tác trên alert đã đóng")
        pb.wait_for_timeout(2000)
        sc.shot(pb, "b-thao-tac-alert-da-dong")
        if pb.get_by_role("button", name="Hủy").count():
            pb.get_by_role("button", name="Hủy").click()
    sc.check("Y vẫn closed, audit chỉ có action đóng",
             h.alert(srv, y)["case_status"] == "closed" and len(h.audit_actions(srv, y)) == 1)
    sc.step(f"Gửi 'acknowledge' hai lần liên tiếp cho {z} qua API")
    first, _ = h.api(srv, "POST", f"/api/v1/alerts/{z}/actions", "analyst-b", {"action": "acknowledge", "reason": "lần 1"},
                     label="bấm hai lần (1)")
    second, reply = h.api(srv, "POST", f"/api/v1/alerts/{z}/actions", "analyst-b", {"action": "acknowledge", "reason": "lần 2"},
                          label="bấm hai lần (2)")
    sc.check("bấm hai lần: 200 rồi 409, audit một action", (first, second) == (200, 409)
             and len(h.audit_actions(srv, z)) == 1, {"lan1": first, "lan2": second, "detail": reply})
    h.save_state(srv)


def s6(h: Harness) -> None:
    sc = h.sc
    srv = h.server("main", "main")
    code, report = h.simulate(srv, "simulator-lan-1")
    sc.check("simulator lần 1 chạy xong, không lỗi", code == 0 and report.get("failed") == 0,
             {k: report.get(k) for k in ("http_accepted", "alert_returned", "ack_only", "failed")})
    alerts = h.alerts(srv)
    if not sc.check("có alert", bool(alerts), len(alerts)):
        return
    h.wait_briefs(srv, [a["alert_id"] for a in alerts], 60)
    aid = alerts[0]["alert_id"]
    page = h.browser_as("analyst-a", "analyst-a")
    ui_refresh(page)
    ui_action(page, aid, "Xác nhận", "E2E: tiếp nhận trước khi server sập")
    before = {a["alert_id"]: a for a in h.save_state(srv, "state-truoc-khi-sap")}
    _, audit_before = h.api(srv, "GET", "/api/v1/audit?limit=500", "reader-1", label="audit trước khi sập")
    srv.stop(hard=True)
    srv.start()
    after = {a["alert_id"]: a for a in h.alerts(srv)}
    keys = ("run_id", "event_id", "priority", "score", "case_status", "brief_status")
    diff = [i for i in set(before) | set(after)
            if i not in before or i not in after or any(before[i][k] != after[i][k] for k in keys)]
    sc.check("sau kill -9 và khởi động lại: alert giữ nguyên (ID, priority, score, case, brief)", not diff, diff[:10])
    _, audit_after = h.api(srv, "GET", "/api/v1/audit?limit=500", "reader-1", label="audit sau khi khởi động lại")
    missing = {r["log_id"] for r in audit_before} - {r["log_id"] for r in audit_after}
    sc.check("audit trước khi sập vẫn còn đủ", not missing, sorted(missing)[:10])
    code2, report2 = h.simulate(srv, "simulator-lan-2")
    sc.check("gửi lại cả replay: không lỗi", code2 == 0 and report2.get("failed") == 0,
             {k: report2.get(k) for k in ("http_accepted", "alert_returned", "ack_only", "failed")})
    sc.check("gửi lại không tạo alert mới", len(h.alerts(srv)) == len(after), {"truoc": len(after), "sau": len(h.alerts(srv))})
    changed = json.loads(json.dumps(load_events()[0]))
    changed["features"]["sbytes"] = int(changed["features"]["sbytes"]) + 1
    status, reply = h.api(srv, "POST", "/api/v1/events", "sim-ingest", changed, label="cùng event_id, payload khác")
    sc.check("cùng (run_id, event_id) nhưng payload khác: 409 EVENT_PAYLOAD_CONFLICT",
             status == 409 and isinstance(reply, dict) and reply.get("error_code") == "EVENT_PAYLOAD_CONFLICT", status)
    ui_refresh(page)
    _expect()(ui_row(page, aid)).to_contain_text("acknowledged")
    sc.shot(page, "sau-khoi-dong-lai")
    sc.check("UI sau khởi động lại vẫn thấy trạng thái đã tiếp nhận", True)
    sc.observe("không kiểm trong kịch bản này",
               "worker chết giữa lúc đang lease brief job (C đã có app/backend/reports/v0.3.0-C-durable-queue/e2e_restart.sh)")
    h.save_state(srv)


SCENARIOS: Dict[str, Callable[[Harness], None]] = {"s1": s1, "s1g": s1g, "s2": s2, "s3": s3, "s4": s4, "s5": s5, "s6": s6}


# --------------------------------------------------------------------------- report
def git_commit() -> str:
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"]
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def summary_markdown(run: Dict[str, Any]) -> str:
    lines = [
        "# Kịch bản e2e có ghi hình", "",
        f"- Commit: `{run['commit']}`; chạy {run['started_at_utc']} đến {run['finished_at_utc']} (UTC).",
        f"- CI run: {run.get('ci_run') or 'không chạy trên CI'}.",
        f"- Playwright {run['playwright']}, Python {run['python']}; replay `{run['replay']}` ({run['replay_events']} event).",
        "- Server dùng ML bundle thật của B (`binary-review`), brief stub xác định trừ khi ghi khác. "
        "Token sinh ngẫu nhiên mỗi lần chạy và được che trong log.",
        f"- Retrieval profile `{RETRIEVAL_PROFILE}` (corpus development trong repo, không phải corpus PDF đã review).",
        "",
        "| Kịch bản | Nội dung | Invariant đạt | Lỗi chạy | Video |",
        "|---|---|---:|---|---|",
    ]
    for r in run["scenarios"]:
        videos = ", ".join(f"`{f}`" for f in r["files"] if f.endswith(".webm")) or "-"
        lines.append(f"| {r['id']} | {r['title']} | {r['invariants_passed']}/{r['invariants_total']} | "
                     f"{r['error'] or '-'} | {videos} |")
    for r in run["scenarios"]:
        lines += ["", f"## {r['id']}: {r['title']}", ""]
        failed = [c for c in r["checks"] if not c["ok"]]
        lines.append(f"- Invariant: {r['invariants_passed']}/{r['invariants_total']} đạt.")
        for c in failed:
            lines.append(f"- **Không đạt:** {c['name']} (`{clip(c['detail'], 300)}`)")
        for o in r["observations"]:
            lines.append(f"- Quan sát: {o['name']}: `{clip(o['value'], 400)}`")
        dialogs = [d["message"] for d in r["browser_dialogs"]]
        if dialogs:
            lines.append(f"- Hộp thoại trình duyệt: {dialogs}")
        errors = [c["text"] for c in r["console"] if c["type"] in ("error", "pageerror")]
        if errors:
            lines.append(f"- Lỗi console ({len(errors)}): `{clip(errors[:3], 400)}`")
    lines += [
        "", "## Giới hạn", "",
        "- Kiểm thử e2e tự động, không thay user task với người thử thật và không chứng minh năng suất SOC.",
        "- Replay là fixture development 50 event lấy từ train split, không phải benchmark.",
        "- Trace Playwright có thể chứa cookie phiên của token tạm; token chỉ hợp lệ với server tạm đã tắt.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--only", default="", help="danh sách id, ví dụ s1,s4 (mặc định s1-s6)")
    parser.add_argument("--llm-real", action="store_true", help="thêm s1g: brief Gemini thật (cần GEMINI_API_KEY)")
    parser.add_argument("--llm-events", type=int, default=20)
    parser.add_argument("--llm-max-calls", type=int, default=6)
    parser.add_argument("--slow-mo", type=int, default=250, help="ms giữa các thao tác để video dễ xem")
    args = parser.parse_args(argv)

    selected = [s.strip() for s in args.only.split(",") if s.strip()] or list(DEFAULT_ORDER)
    if args.llm_real and "s1g" not in selected:
        selected.append("s1g")
    unknown = [s for s in selected if s not in SCENARIOS]
    if unknown:
        parser.error(f"kịch bản không có: {unknown}")
    if "s1g" in selected and not os.environ.get("GEMINI_API_KEY"):
        parser.error("s1g cần GEMINI_API_KEY trong môi trường (không đọc từ file)")
    if args.output_dir.exists():
        parser.error(f"{args.output_dir} đã tồn tại; không ghi đè")
    args.output_dir.mkdir(parents=True)
    if MISSING_BUNDLE.exists():
        parser.error(f"{MISSING_BUNDLE} phải không tồn tại (dùng cho profile ml-down)")

    from importlib.metadata import version
    from playwright.sync_api import sync_playwright

    _expect().set_options(timeout=20_000)
    tokens = make_tokens()
    masker = Masker(tokens, {str(ROOT): "<repo>", str(Path.home()): "<home>"})
    run: Dict[str, Any] = {
        "schema": RUN_SCHEMA, "commit": git_commit(), "started_at_utc": utc_now(),
        "ci_run": (f"{os.environ.get('GITHUB_SERVER_URL')}/{os.environ.get('GITHUB_REPOSITORY')}/actions/runs/"
                   f"{os.environ.get('GITHUB_RUN_ID')}") if os.environ.get("GITHUB_RUN_ID") else None,
        "playwright": version("playwright"), "python": sys.version.split()[0],
        "replay": REPLAY.relative_to(ROOT).as_posix(), "replay_events": len(load_events()),
        "selected": selected, "scenarios": [],
    }
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, slow_mo=args.slow_mo)
        try:
            for sid in selected:
                sc = Scenario(sid, args.output_dir, masker)
                harness = Harness(sc, tokens, browser, args)
                try:
                    SCENARIOS[sid](harness)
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
