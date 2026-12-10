"""Monitor theo lô trên traffic thật của backend (đọc run đang chạy, không tự dựng server hay cohort).

Mỗi lượt: đọc event mới của run qua ``GET /api/v1/runs/{run_id}/events`` (quyền reader, ``Authorization: Bearer``),
đưa vào ``evaluation.monitor_live.LiveMonitor`` theo đúng luật của protocol ``data/protocols/online-monitor.v2.json``
(reference = 500 event ``not_flagged`` đầu run, cửa sổ 250 event liên tiếp mọi trạng thái), chấm ba kênh không cần
nhãn với ngưỡng đã khóa (drift và capture_trace của online-monitor.v3, ``ttl_drift`` của ttl-drift.v1; không chỉnh),
rồi ghi file ``monitor-status.v1`` (``evaluation/monitor_status.py``) ra ``--output`` theo cách ghi nguyên tử.

- Con trỏ: giữ ``next_cursor`` của trang đầy cuối cùng và danh sách event đã đọc sau con trỏ đó (tối đa một trang),
  nên event không bao giờ được đưa vào monitor hai lần. Event còn ``processing`` chặn lượt đọc (giữ thứ tự) và được
  đọc lại ở lượt sau; quá ``PROCESSING_GRACE_S`` giây vẫn ``processing`` thì đưa vào như event không phải
  ``not_flagged`` để run không bị kẹt mãi.
- Trạng thái giữa các lượt (con trỏ, hàng reference, cửa sổ đang gom, các cửa sổ đã chấm) ghi nguyên tử vào file
  ``--state`` (mặc định ``.<tên output>.follow-state.json`` cạnh ``--output``), nên ``--once`` chạy bằng cron vẫn đọc
  tiếp chứ không đọc lại. File state không khớp run id, protocol hay file ngưỡng thì bỏ và đọc lại từ đầu run.
- Chưa có event hoặc reference chưa đủ: vẫn ghi status hợp lệ với ``reference_ready: false``, các kênh
  ``available: false`` kèm lý do, ``degraded: null``. Không bịa số.
- Model: mỗi reference và mỗi cửa sổ chỉ thuộc một model. ``model_version`` của status là model của reference
  hiện tại (lấy từ prediction thành công), không phải prediction mới nhất. Event có prediction thành công của model
  khác model hiện tại thì reset ``LiveMonitor`` (reference mới từ 500 event ``not_flagged`` đầu tiên của model mới,
  lý do reset ghi vào stderr, file state và lý do của kênh). Event của model cũ còn lẫn sau khi đổi bị bỏ qua có
  đếm; chỉ khi model cũ quay lại liên tiếp ``ROLLBACK_CONFIRM`` event (rollback) mới reset về model đó. Trước
  prediction thành công đầu tiên ``model_version`` là null và mọi kênh ghi ``available: false`` lý do
  ``model_unknown``.
- Không đọc hay ghi nhãn; API không trả nhãn và ``LiveMonitor`` từ chối item có trường nhãn. Token đọc từ
  ``--token-file`` mỗi lượt (đổi token không cần khởi động lại), không bao giờ in ra log.

Chạy:
    python -m evaluation.monitor_follow --base-url URL --run-id ID [--run-id-file PATH] --token-file PATH \\
        --every SECONDS --output PATH [--once] [--window 250]

``--run-id-file`` (nếu có và không rỗng) được đọc lại mỗi lượt và thắng ``--run-id``; đổi run id thì monitor bắt đầu
lại cho run mới. Mã thoát: 0 bình thường; 1 lỗi tạm thời ở ``--once`` (mạng, HTTP 5xx); 2 lỗi cấu hình (token sai
hoặc thiếu quyền reader, file token rỗng, run id sai, ``--window`` khác protocol, API trả trường nhãn). Ở chế độ lặp,
lỗi tạm thời được ghi ra stderr rồi thử lại ở lượt sau; lỗi cấu hình dừng process.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from evaluation import monitor_calibration as mc
from evaluation import monitor_live as ml
from evaluation import monitor_status as ms
from evaluation import monitor_ttl_drift as mtd
from evaluation import online_monitor as om

ROOT = ml.ROOT
STATE_VERSION = "monitor-follow-state.v2"  # v2: theo dõi model của reference
PAGE = ml.PAGE
PROCESSING_GRACE_S = 300
# Số event thành công liên tiếp của một model đã thay (không xen event của model hiện tại) để coi là rollback.
ROLLBACK_CONFIRM = 50
REASON_MAX = 300  # maxLength của reason trong monitor-status.v1
HTTP_TIMEOUT_S = 30
RUN_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,120}$")  # giao của schema monitor-status.v1 và path API (<= 120)
COMMIT_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

GetJson = Callable[[str], Tuple[int, Any]]


class FollowError(Exception):
    """Lỗi cấu hình hoặc hợp đồng: dừng process (mã 2)."""


class AuthError(FollowError):
    """API từ chối token (401) hoặc token thiếu quyền reader (403)."""


class TransientError(Exception):
    """Lỗi tạm thời (mạng, HTTP 5xx, JSON hỏng): giữ trạng thái, thử lại lượt sau."""


# --- HTTP ---------------------------------------------------------------------------------------
def read_token(path: Path) -> str:
    path = Path(path)
    try:
        token = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise FollowError(f"không đọc được --token-file ({type(exc).__name__})") from None
    if not token:
        raise FollowError("--token-file rỗng")
    if any(ch.isspace() for ch in token):
        raise FollowError("--token-file phải chứa đúng một token trên một dòng")
    return token


def http_get_json(base_url: str, token_file: Path, timeout: float = HTTP_TIMEOUT_S) -> GetJson:
    """GET ``base_url + path`` với ``Authorization: Bearer``; trả (status, body JSON hoặc None)."""
    base = base_url.rstrip("/")
    if not re.match(r"^https?://[^/\s]+", base):
        raise FollowError("--base-url phải bắt đầu bằng http:// hoặc https://")

    def get(path: str) -> Tuple[int, Any]:
        request = urllib.request.Request(base + path, headers={
            "Authorization": f"Bearer {read_token(token_file)}", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise TransientError(f"không kết nối được backend: {type(reason).__name__}") from None
        try:
            return status, json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            return status, None

    return get


def events_path(run_id: str, cursor: Optional[str], page: int) -> str:
    query = f"limit={page}" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else "")
    return f"/api/v1/runs/{urllib.parse.quote(run_id, safe='')}/events?{query}"


def check_response(status: int, body: Any) -> Dict[str, Any]:
    if status == 401:
        raise AuthError("API trả 401 AUTH_REQUIRED: token trong --token-file không hợp lệ hoặc backend không nhận "
                        "token (kiểm SOC_AUTH_TOKENS của backend)")
    if status == 403:
        detail = body.get("detail") if isinstance(body, dict) else None
        raise AuthError(f"API trả 403 {detail or 'FORBIDDEN'}: token không có quyền reader")
    if status in (400, 404, 422):
        raise FollowError(f"API trả {status} cho danh sách event của run (run id hoặc cursor không hợp lệ)")
    if status != 200:
        raise TransientError(f"API trả HTTP {status}")
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        raise TransientError("API trả body không đúng dạng {items, next_cursor}")
    return body


# --- Đọc run theo con trỏ ---------------------------------------------------------------------------
class RunReader:
    """Đọc event mới của một run, mỗi event đúng một lần, theo thứ tự lưu của backend.

    Backend phân trang theo rowid; ``next_cursor`` chỉ có khi trang đầy và là seq của item cuối trang. Trang cuối
    (chưa đầy) không có cursor, nên lượt sau đọc lại trang đó từ cursor cũ và bỏ các event đã có trong ``tail``.
    """

    def __init__(self, get_json: GetJson, run_id: str, cursor: Optional[str] = None,
                 tail: Optional[List[str]] = None, page: Optional[int] = None,
                 grace_s: Optional[float] = None,
                 clock: Callable[[], float] = time.time):
        self.get_json, self.run_id, self.clock = get_json, run_id, clock
        self.page = PAGE if page is None else page
        self.grace_s = PROCESSING_GRACE_S if grace_s is None else grace_s
        self.cursor = cursor
        self.tail: List[str] = list(tail or [])
        self.blocked_processing = False

    def _ready(self, item: Dict[str, Any]) -> bool:
        if item.get("state") != "processing":
            return True
        received = item.get("received_at_ms")
        return received is not None and self.clock() * 1000 - float(received) > self.grace_s * 1000

    def read_new(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        self.blocked_processing = False
        while True:
            body = check_response(*self.get_json(events_path(self.run_id, self.cursor, self.page)))
            seen = set(self.tail)
            blocked = False
            for item in body["items"]:
                event_id = item.get("event_id") if isinstance(item, dict) else None
                if not isinstance(event_id, str):
                    raise TransientError("API trả item không có event_id")
                if event_id in seen:
                    continue
                if not self._ready(item):  # ingest/prediction chưa xong: đọc lại lượt sau, giữ thứ tự
                    blocked = self.blocked_processing = True
                    break
                seen.add(event_id)
                self.tail.append(event_id)
                out.append(item)
            cursor = body.get("next_cursor")
            if cursor and not blocked:
                self.cursor, self.tail = str(cursor), []  # mọi item của trang đầy đã nằm sau con trỏ mới
                continue
            return out


# --- Cấu hình đã khóa ----------------------------------------------------------------------------------
def _sha(path: Path) -> Optional[str]:
    return om.sha256(path) if Path(path).is_file() else None


def locked_config() -> Dict[str, Any]:
    """Cột, protocol, ngưỡng v3 và ttl-drift.v1 đã khóa (không có tham số chỉnh)."""
    columns = list(json.loads((ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json")
                              .read_text(encoding="utf-8-sig"))["feature_columns"])
    thresholds = mc.load_thresholds()
    ttl = mtd.load_live_config()
    identity = {"protocol_sha256": om.sha256(ml.PROTOCOL), "reference_size": ml.REFERENCE_SIZE,
                "window": ml.WINDOW, "columns_sha256": hashlib.sha256("\n".join(columns).encode()).hexdigest(),
                "thresholds_v3_sha256": _sha(mc.THRESHOLDS) if thresholds else None,
                "ttl_thresholds_sha256": _sha(mtd.THRESHOLDS) if ttl else None,
                "ttl_support_sha256": _sha(mtd.SUPPORT) if ttl else None,
                "snapshot_version": ml.SNAPSHOT_VERSION}
    return {"columns": columns, "thresholds": thresholds, "ttl": ttl, "identity": identity,
            "v3_doc": ms.load_threshold_doc(mc.THRESHOLDS) if thresholds else None,
            "ttl_doc": ms.load_threshold_doc(mtd.THRESHOLDS) if ttl else None,
            "protocol": {"id": ml.PROTOCOL.relative_to(ROOT).as_posix(), "sha256": identity["protocol_sha256"]}}


def resolve_commit() -> str:
    """Commit của code monitor: ``SOC_COMMIT`` nếu đặt, nếu không thì git của checkout, cuối cùng ``unknown``."""
    value = os.environ.get("SOC_COMMIT", "").strip()
    if not value:
        try:
            value = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                                   timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            value = ""
    return value if COMMIT_RE.match(value) else "unknown"


def validate_run_id(run_id: str) -> str:
    if not RUN_ID_RE.match(run_id or ""):
        raise FollowError("run id phải gồm 1-120 ký tự A-Z a-z 0-9 . _ : -")
    return run_id


def current_run_id(run_id: Optional[str], run_id_file: Optional[Path]) -> Optional[str]:
    """``--run-id-file`` (đọc lại mỗi lượt) thắng ``--run-id``; file thiếu hoặc rỗng thì dùng ``--run-id``."""
    if run_id_file is not None:
        try:
            text = Path(run_id_file).read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            text = ""
        if text:
            return validate_run_id(text.splitlines()[0].strip())
    return validate_run_id(run_id) if run_id else None


# --- Một run được theo dõi --------------------------------------------------------------------------------
def item_model(item: Dict[str, Any]) -> Optional[str]:
    """Model đã chấm event: ``model_version`` của prediction thành công, nếu không có thì None.

    Prediction lỗi bị bỏ vì backend có thể ghi ``unavailable`` khi model chưa nạp được (không phải model thật).
    """
    prediction = item.get("prediction") or {}
    if prediction.get("status") == "success" and prediction.get("model_version"):
        return str(prediction["model_version"])
    return None


def _held(item: Dict[str, Any]) -> Dict[str, Any]:
    """Phần của item cần để đưa lại vào monitor sau này (không giữ score hay trường khác vào file state)."""
    prediction = item.get("prediction") or {}
    return {"event_id": item["event_id"], "state": item.get("state"), "features": item.get("features") or {},
            "prediction": {"status": prediction.get("status"), "model_version": prediction.get("model_version")}}


def _short(text: Any, limit: int = 60) -> str:
    text = str(text).replace("%", "")  # status cấm ký hiệu phần trăm
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _reason(text: str) -> str:
    return text if len(text) <= REASON_MAX else text[:REASON_MAX - 3] + "..."


class Follower:
    """Monitor của một run: reader + LiveMonitor + model của reference; lưu và dựng lại được từ file state.

    Mỗi ``LiveMonitor`` chỉ nhận event của một model (``self.model_version``). Event không có prediction thành công
    (unscored, processing quá hạn) không mang thông tin model nên được đưa vào monitor hiện tại như cũ.
    """

    def __init__(self, config: Dict[str, Any], run_id: str, get_json: GetJson, state: Optional[Dict[str, Any]] = None):
        self.config, self.run_id = config, run_id
        self.new_resets: List[Dict[str, Any]] = []
        if state is not None:
            self.monitor = ml.LiveMonitor.restore(state["monitor"], config["thresholds"], config["ttl"])
            self.reader = RunReader(get_json, run_id, state.get("cursor"), state.get("tail"))
            self.model_version = state.get("model_version")
            self.events_read = int(state.get("events_read", 0))
            self.retired_models = [str(m) for m in state.get("retired_models", [])]
            self.stale_model_skipped = {str(k): int(v) for k, v in state.get("stale_model_skipped", {}).items()}
            self.model_resets = list(state.get("model_resets", []))
            self.pending_model = state.get("pending_model")
            self.pending = list(state.get("pending", []))
        else:
            self.monitor = self._new_monitor()
            self.reader = RunReader(get_json, run_id)
            self.model_version: Optional[str] = None
            self.events_read = 0
            self.retired_models: List[str] = []
            self.stale_model_skipped: Dict[str, int] = {}
            self.model_resets: List[Dict[str, Any]] = []
            self.pending_model: Optional[str] = None
            self.pending: List[Dict[str, Any]] = []

    def _new_monitor(self) -> ml.LiveMonitor:
        return ml.LiveMonitor(self.config["columns"], thresholds=self.config["thresholds"], ttl=self.config["ttl"])

    # Event của model đã thay: gom tạm (giữ thứ tự) cho tới khi biết là lẫn sau khi đổi hay rollback thật.
    def _flush_pending(self) -> None:
        """Model hiện tại xuất hiện lại: event model cũ đang gom là event lẫn, bỏ qua có đếm."""
        for held in self.pending:
            model = item_model(held)
            if model is None:
                self.monitor.feed(held)
            else:
                self.stale_model_skipped[model] = self.stale_model_skipped.get(model, 0) + 1
        self.pending, self.pending_model = [], None

    def _reset(self, new_model: str, kind: str) -> None:
        old = self.model_version
        summary = self.monitor.summary()
        record = {"at_event": self.events_read, "from_model": old, "to_model": new_model, "reason": kind,
                  "discarded_events_seen": summary["events_seen"],
                  "discarded_windows": len(summary["windows"]),
                  "discarded_reference_ready": summary["reference_ready"]}
        self.model_resets.append(record)
        self.new_resets.append(record)
        if old is not None and old not in self.retired_models:
            self.retired_models.append(old)
        if new_model in self.retired_models:
            self.retired_models.remove(new_model)
        self.model_version = new_model
        self.monitor = self._new_monitor()

    def _feed(self, item: Dict[str, Any]) -> None:
        self.events_read += 1
        model = item_model(item)
        if self.pending:
            if model is None:
                self.pending.append(_held(item))
                return
            if model == self.pending_model:
                self.pending.append(_held(item))
                if sum(item_model(x) == model for x in self.pending) >= ROLLBACK_CONFIRM:
                    held, self.pending, self.pending_model = self.pending, [], None
                    self._reset(model, "model_rollback")
                    for x in held:
                        self.monitor.feed(x)
                return
            self._flush_pending()
        if model is None or model == self.model_version:
            self.monitor.feed(item)
            return
        if self.model_version is None:
            # Prediction thành công đầu tiên: event trước đó không có model (không phải not_flagged), giữ nguyên.
            self.model_version = model
            self.monitor.feed(item)
            return
        if model in self.retired_models:
            self.pending, self.pending_model = [_held(item)], model
            return
        self._reset(model, "model_changed")
        self.monitor.feed(item)

    def step(self) -> int:
        self.new_resets = []
        items = self.reader.read_new()
        for item in items:
            self._feed(item)
        self.monitor.features_by_event.clear()  # chỉ dùng cho parity của CI; không giữ feature trong bộ nhớ
        return len(items)

    def state(self) -> Dict[str, Any]:
        return {"state_version": STATE_VERSION, "run_id": self.run_id, "identity": self.config["identity"],
                "cursor": self.reader.cursor, "tail": list(self.reader.tail), "model_version": self.model_version,
                "events_read": self.events_read, "retired_models": list(self.retired_models),
                "stale_model_skipped": dict(self.stale_model_skipped), "model_resets": list(self.model_resets),
                "pending_model": self.pending_model, "pending": list(self.pending),
                "monitor": self.monitor.snapshot()}

    def reset_note(self) -> Optional[str]:
        if not self.model_resets:
            return None
        last = self.model_resets[-1]
        what = "rollback về" if last["reason"] == "model_rollback" else "model đổi sang"
        return (f"reset {last['reason']}: {what} {_short(last['to_model'])} (trước đó {_short(last['from_model'])}) "
                f"tại event thứ {last['at_event']} của run")

    def status(self, commit: str, now: Optional[float] = None) -> Dict[str, Any]:
        summary = self.monitor.summary()
        doc = ms.build_status(summary, run_id=self.run_id, run_finished_at=time.time() if now is None else now,
                              commit=commit, monitor_protocol=self.config["protocol"],
                              model={"model_version": self.model_version, "bundle_manifest_sha256": None},
                              v3_doc=self.config["v3_doc"], ttl_doc=self.config["ttl_doc"])
        if self.model_version is None:
            # Chưa biết model chấm các event này: không xuất kênh nào (dashboard sẽ thấy model khác, đúng ngữ nghĩa).
            got = len(self.monitor._ref_rows)
            reason = _reason(f"model_unknown: chưa có prediction thành công nào trong {self.events_read} event đã đọc "
                             "của run, chưa biết model đang chấm nên chưa chấm kênh nào"
                             + ("" if doc["reference_ready"] else
                                f"; reference chưa đủ: {got}/{self.monitor.reference_size} event not_flagged"))
            doc["channels"] = {name: {"available": False, "reason": reason} for name in doc["channels"]}
            doc["degraded"] = None
            ms.validate_status(doc)
            return doc
        if not doc["reference_ready"]:
            # Lý do cụ thể hơn cho kênh có ngưỡng nhưng chưa chấm được cửa sổ nào vì reference chưa đủ.
            got = len(self.monitor._ref_rows)
            note = self.reset_note()
            reason = _reason(f"reference chưa đủ: {got}/{self.monitor.reference_size} event not_flagged đầu "
                             + (f"model {_short(self.model_version)}" if note else "run")
                             + ", chưa có cửa sổ nào được chấm" + (f"; {note}" if note else ""))
            for channel in doc["channels"].values():
                if not channel["available"] and str(channel.get("reason", "")).startswith("chưa có cửa sổ"):
                    channel["reason"] = reason
            ms.validate_status(doc)
        return doc


def default_state_path(output: Path) -> Path:
    output = Path(output)
    return output.with_name(f".{output.name}.follow-state.json")


def load_state(path: Path, run_id: str, identity: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """State hợp lệ của đúng run và cấu hình, hoặc (None, lý do bỏ)."""
    path = Path(path)
    if not path.is_file():
        return None, None
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "file state hỏng"
    if not isinstance(state, dict) or state.get("state_version") != STATE_VERSION:
        return None, "file state khác phiên bản"
    if state.get("run_id") != run_id:
        return None, "file state của run khác"
    if state.get("identity") != identity:
        return None, "protocol, cột hoặc file ngưỡng đã đổi so với file state"
    return state, None


def save_state(state: Dict[str, Any], path: Path) -> None:
    data = (json.dumps(state, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    ms.write_bytes_atomic(data, path, mode=0o600)


# --- Vòng chạy -------------------------------------------------------------------------------------------
class App:
    def __init__(self, args: argparse.Namespace, get_json: Optional[GetJson] = None,
                 log: Callable[[str], None] = print, err: Callable[[str], None] = None):
        self.args = args
        self.get_json = get_json or http_get_json(args.base_url, args.token_file)
        self.config = locked_config()
        self.commit = args.commit or resolve_commit()
        self.state_path = Path(args.state) if args.state else default_state_path(args.output)
        self.follower: Optional[Follower] = None
        self.log = log
        self.err = err or (lambda text: print(text, file=sys.stderr, flush=True))

    def _follower(self, run_id: str) -> Follower:
        if self.follower is not None and self.follower.run_id == run_id:
            return self.follower
        state, reason = load_state(self.state_path, run_id, self.config["identity"])
        if reason:
            self.err(json.dumps({"monitor_follow": "state_reset", "reason": reason}, ensure_ascii=False))
        self.follower = Follower(self.config, run_id, self.get_json, state)
        return self.follower

    def cycle(self) -> Dict[str, Any]:
        """Một lượt: đọc event mới, chấm, ghi state rồi status. Trả dòng log (không có token hay feature)."""
        run_id = current_run_id(self.args.run_id, self.args.run_id_file)
        if run_id is None:
            return {"monitor_follow": "waiting_run_id", "output_written": False}
        follower = self._follower(run_id)
        fed = follower.step()
        for record in follower.new_resets:
            self.err(json.dumps({"monitor_follow": "model_reset", "run_id": run_id, **record}, ensure_ascii=False))
        doc = follower.status(self.commit)
        save_state(follower.state(), self.state_path)
        ms.write_status_atomic(doc, self.args.output)
        return {"monitor_follow": "ok", "run_id": run_id, "fed": fed, "events_seen": doc["events_seen"],
                "model_version": follower.model_version, "model_resets": len(follower.model_resets),
                "stale_model_skipped": sum(follower.stale_model_skipped.values()),
                "stale_model_pending": sum(item_model(x) is not None for x in follower.pending),
                "reference_ready": doc["reference_ready"], "windows_evaluated": doc["windows_evaluated"],
                "blocked_processing": follower.reader.blocked_processing,
                "alarms": {k: v.get("alarm") for k, v in doc["channels"].items()}, "degraded": doc["degraded"],
                "output_written": True}

    def run(self, stop: Optional[threading.Event] = None) -> int:
        stop = stop or threading.Event()
        while True:
            try:
                self.log(json.dumps(self.cycle(), ensure_ascii=False))
            except FollowError as exc:
                self.err(f"monitor_follow: lỗi cấu hình: {exc}")
                return 2
            except ValueError as exc:  # LiveMonitor từ chối item có trường nhãn/định danh
                self.err(f"monitor_follow: dữ liệu vi phạm hợp đồng: {exc}")
                return 2
            except TransientError as exc:
                self.err(f"monitor_follow: lỗi tạm thời, giữ file trạng thái cũ: {exc}")
                if self.args.once:
                    return 1
            if self.args.once or stop.wait(self.args.every):
                return 0


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", required=True, help="URL backend, ví dụ http://backend:8000")
    parser.add_argument("--run-id", default=None, help="run cần theo dõi")
    parser.add_argument("--run-id-file", type=Path, default=None,
                        help="file chứa run id, đọc lại mỗi lượt; có nội dung thì thắng --run-id")
    parser.add_argument("--token-file", type=Path, required=True, help="file chứa token quyền reader")
    parser.add_argument("--every", type=float, default=60.0, help="số giây giữa hai lượt (chế độ lặp)")
    parser.add_argument("--output", type=Path, required=True, help="file monitor-status.v1 (ghi nguyên tử)")
    parser.add_argument("--once", action="store_true", help="chạy một lượt rồi thoát (cron, test)")
    parser.add_argument("--window", type=int, default=ml.WINDOW,
                        help=f"kích thước cửa sổ; protocol chỉ khóa ngưỡng cho {ml.WINDOW} event")
    parser.add_argument("--state", type=Path, default=None,
                        help="file state giữa các lượt (mặc định .<tên output>.follow-state.json cạnh --output)")
    parser.add_argument("--commit", default=None, help="commit ghi vào status (mặc định SOC_COMMIT hoặc git)")
    args = parser.parse_args(argv)
    if args.window != ml.WINDOW:
        parser.error(f"--window {args.window}: ngưỡng v3 và ttl-drift.v1 chỉ khóa cho reference "
                     f"{ml.REFERENCE_SIZE} và cửa sổ {ml.WINDOW} event (đổi kích thước phải hiệu chỉnh lại)")
    if args.run_id is None and args.run_id_file is None:
        parser.error("cần --run-id hoặc --run-id-file")
    if args.every <= 0:
        parser.error("--every phải lớn hơn 0")
    if args.commit is not None and not COMMIT_RE.match(args.commit):
        parser.error("--commit chỉ gồm A-Z a-z 0-9 . _ - (tối đa 64 ký tự)")
    return args


def main(argv: Optional[List[str]] = None, get_json: Optional[GetJson] = None) -> int:
    args = parse_args(argv)
    try:
        app = App(args, get_json=get_json)
        if args.run_id:
            validate_run_id(args.run_id)
    except FollowError as exc:
        print(f"monitor_follow: lỗi cấu hình: {exc}", file=sys.stderr)
        return 2
    stop = threading.Event()
    if not args.once and threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
    return app.run(stop)


if __name__ == "__main__":
    raise SystemExit(main())
