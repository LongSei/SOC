"""Trang prototype đóng vai A: chạy replay HTTP của simulator A tới backend C đã cấu hình.

- Dùng nguyên ``simulator.http_replay.simulate`` (cùng bytes/ID/timestamp, retry, report của A),
  không tự dựng request riêng. Event development không nhãn, ``run_id`` mới cho mỗi lần.
- URL backend C cố định từ cấu hình server (không nhận URL từ trình duyệt -> không SSRF).
- Mỗi lần chỉ một replay, có khoảng nghỉ tối thiểu: endpoint đang public, chưa có auth.
- Chỉ đọc kết quả phía C qua API công khai của C; không ghi state C ngoài đường ingest.
"""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import secrets
import threading
import time
from collections import Counter
import urllib.parse

import httpx

from simulator.http_replay import simulate

COOLDOWN_SECONDS = 10.0
REPORT_KEYS = ("run_status", "event_count", "logical_events_attempted", "http_attempts", "http_accepted",
               "alert_returned", "ack_only", "failed", "not_sent", "unknown", "elapsed_seconds",
               "started_at_utc", "completed_at_utc", "source_replay_sha256", "dataset_version")


class ReplayBusy(Exception):
    pass


class AReplayTrigger:
    def __init__(self, c_url: str, fixture: Path, output_root: Path, *, rate=10.0, timeout=10.0, retries=1,
                 _simulate=simulate, _http=None):
        parsed = urllib.parse.urlsplit(c_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("C URL phải là http(s) không kèm credentials")
        self.c_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))
        self.c_port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self.fixture, self.output_root = Path(fixture), Path(output_root)
        self.rate, self.timeout, self.retries = rate, timeout, retries
        self._simulate, self._http = _simulate, _http
        self._lock = threading.Lock()
        self._state: dict | None = None
        self._last_start = -COOLDOWN_SECONDS
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    def start(self) -> dict:
        with self._lock:
            if self._state and self._state["state"] == "running":
                raise ReplayBusy("Đang có replay A chạy; đợi xong rồi thử lại.")
            if time.monotonic() - self._last_start < COOLDOWN_SECONDS:
                raise ReplayBusy("Vừa chạy replay A; đợi vài giây rồi thử lại.")
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            run_id = f"a-replay-{stamp}-{secrets.token_hex(3)}"
            self._state = {"state": "running", "run_id": run_id, "report": None, "error": None}
            self._last_start = time.monotonic()
            self._thread = threading.Thread(target=self._run, args=(run_id,), name="a-replay", daemon=True)
            self._thread.start()
            return dict(self._state)

    def _run(self, run_id: str) -> None:
        try:
            report = self._simulate(
                self.fixture, self.c_url + "/api/v1/events", self.output_root / run_id,
                rate=self.rate, timeout=self.timeout, retries=self.retries, seed=42, run_id=run_id,
                api_key=os.environ.get("SOC_INGEST_API_KEY") or None,
            )
            summary = {k: report.get(k) for k in REPORT_KEYS}
            with self._lock:
                self._state.update(state="completed" if report.get("run_status") == "completed" else "failed",
                                   report=summary)
        except Exception as exc:  # không đưa chi tiết (có thể chứa URL/key) ra API
            with self._lock:
                self._state.update(state="failed", error=type(exc).__name__)

    def wait(self, timeout=None) -> None:
        """Chỉ dùng trong tests."""
        if self._thread:
            self._thread.join(timeout)

    # ------------------------------------------------------------------
    def _c_summary(self, run_id: str) -> dict:
        """Đọc kết quả phía C cho run này qua API của C.

        /health của C chỉ còn liveness; chi tiết ở /api/v1/status và alerts cần quyền reader
        (issue #36/#28): token lấy từ SOC_C_READER_TOKEN, không bao giờ trả ra API.
        """
        client = self._http or httpx.Client(timeout=3.0)
        token = os.environ.get("SOC_C_READER_TOKEN") or ""
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            status_res = client.get(self.c_url + "/api/v1/status", headers=headers)
            alerts_res = client.get(self.c_url + "/api/v1/alerts", params={"limit": 500}, headers=headers)
            if status_res.status_code in (401, 403) or alerts_res.status_code in (401, 403):
                return {"reachable": True, "auth_required": True,
                        "hint": "Đặt SOC_C_READER_TOKEN (token role reader của C)."}
            health = status_res.json() if status_res.status_code == 200 else {}
            alerts = [a for a in alerts_res.json() if a.get("run_id") == run_id]
        except (httpx.HTTPError, ValueError) as exc:
            return {"reachable": False, "error": type(exc).__name__}
        finally:
            if self._http is None:
                client.close()
        worker = health.get("brief_worker")
        return {
            "reachable": True,
            "ml_adapter": health.get("ml_adapter"),
            "model_version": health.get("model_version"),
            "policy_mode": health.get("policy_mode"),
            "brief_worker": worker if isinstance(worker, dict) else {"mode": worker},
            "alerts": len(alerts),
            "priorities": dict(Counter(a.get("priority") for a in alerts)),
            "brief_status": dict(Counter(a.get("brief_status") for a in alerts)),
        }

    def status(self) -> dict:
        with self._lock:
            state = dict(self._state) if self._state else {"state": "idle", "run_id": None}
        state.update(c_port=self.c_port, c_path="/")
        if state.get("run_id"):
            state["c"] = self._c_summary(state["run_id"])
        return state
