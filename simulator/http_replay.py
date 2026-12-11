"""Gửi replay không nhãn qua HTTP; retry gửi lại cùng bytes, ID và timestamp.

Mặc định (chỉ ``--replay``) giữ hành vi cũ: gửi đúng một lượt fixture. Chế độ liên tục bật khi có
``--loop``, ``--max-events``, ``--ttl-shift``, ``--source`` hoặc ``--preset``; xem ``stream``.
"""
import argparse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import http.client
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from simulator.events import canonical_bytes, file_sha256, load_replay, validate_event

RETRYABLE = {408, 429, 500, 502, 503, 504}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def now():
    return datetime.now(timezone.utc).isoformat()


class InvalidResponse(ValueError):
    """Mã lỗi cố định; không lưu raw response/secret vào exception report."""


def response_result(status, payload, event, api_key=None):
    def reject_constant(value):
        raise InvalidResponse("non_finite_json")
    try:
        reply = json.loads(payload, parse_constant=reject_constant) if payload else None
    except InvalidResponse:
        raise
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise InvalidResponse("non_json_response") from None
    if reply is not None and not isinstance(reply, dict):
        raise InvalidResponse("response_not_object")
    for name in ["run_id", "event_id"]:
        if reply is not None and name in reply and reply[name] != event[name]:
            raise InvalidResponse("response_id_mismatch")
    if status in {202, 204} or reply is None or "alert_id" not in reply:
        return {"outcome": "ack_only"}
    if reply.get("run_id") != event["run_id"] or reply.get("event_id") != event["event_id"]:
        raise InvalidResponse("response_id_mismatch")
    alert_id, brief = reply["alert_id"], reply.get("brief_status")
    if not isinstance(alert_id, str) or not 1 <= len(alert_id) <= 120:
        raise InvalidResponse("invalid_alert_id")
    if brief is not None and (not isinstance(brief, str) or not 1 <= len(brief) <= 120):
        raise InvalidResponse("invalid_brief_status")
    if api_key and any(api_key in text for text in [alert_id, brief or ""]):
        raise InvalidResponse("sensitive_response")
    return {"outcome": "alert_returned", "alert_id": alert_id, "brief_status": brief}


def retry_wait(header, backoff, attempt, wall_time):
    seconds = 0.0
    if header:
        try:
            seconds = float(header)
        except (TypeError, ValueError):
            try:
                date = parsedate_to_datetime(header)
                if date.tzinfo is not None:
                    seconds = date.timestamp() - wall_time
            except (TypeError, ValueError, OverflowError):
                pass
    if not math.isfinite(seconds):
        seconds = 0.0
    return min(30.0, max(0.0, seconds, backoff * 2 ** attempt))


def _check_config(rate, timeout, retries, backoff, seed, api_key):
    numeric = [rate, timeout, backoff]
    if (any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in numeric)
            or rate <= 0 or timeout <= 0 or backoff < 0
            or isinstance(retries, bool) or not isinstance(retries, int) or not 0 <= retries <= 10):
        raise ValueError("Invalid rate/timeout/retries/backoff")
    if not math.isfinite(1.0 / rate) or isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("Invalid rate interval or seed")
    if api_key is not None and (not isinstance(api_key, str) or any(not 32 <= ord(c) <= 126 for c in api_key)):
        raise ValueError("Invalid API key header value")


def _check_url(url):
    parsed = urllib.parse.urlsplit(url)
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Invalid URL port") from None
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None or parsed.fragment
            or port == 0):
        raise ValueError("Expected HTTP(S) URL without embedded credentials or fragment")
    return parsed


def _safe_url(parsed, api_key):
    safe_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    if api_key:
        safe_url = safe_url.replace(api_key, "[redacted]")
    return safe_url


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def _send(opener, url, event, body, item, log, *, api_key, timeout, retries, backoff, _clock, _sleep, _wall_time):
    """Gửi một event logic (tối đa 1 + retries attempt); cập nhật ``item`` tại chỗ, ghi log từng attempt."""
    for attempt in range(retries + 1):
        began = _clock()
        record = {"phase": "started", "run_id": event["run_id"], "event_id": event["event_id"],
                  "attempt": attempt + 1, "payload_sha256": item["payload_sha256"],
                  "sent_at_utc": now(), "http_status": None, "error_type": None}
        if item["first_sent_at_utc"] is None:
            item["first_sent_at_utc"] = record["sent_at_utc"]
        item.update(attempts=item["attempts"] + 1, outcome="in_flight", response_body_received=False)
        log.write(json.dumps(record) + "\n"); log.flush()
        status, retry, delay, complete = None, False, 0.0, False
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["X-API-Key"] = api_key
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with opener.open(request, timeout=timeout) as reply:
                status, expected = reply.status, reply.length
                if expected is not None and expected > 65536:
                    raise InvalidResponse("response_too_large")
                payload = reply.read(65537)
                if len(payload) > 65536:
                    raise InvalidResponse("response_too_large")
                if expected is not None and len(payload) != expected:
                    raise http.client.IncompleteRead(payload, expected - len(payload))
            complete = True
            item.update(response_result(status, payload, event, api_key))
        except urllib.error.HTTPError as error:
            status = error.code
            retry = status in RETRYABLE
            delay = retry_wait(error.headers.get("Retry-After") if error.headers else None,
                               backoff, attempt, _wall_time())
            error.close()
            item["outcome"] = "http_error"
            record["error_type"] = "retryable_http" if retry else "non_retryable_http"
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
            retry = True
            delay = retry_wait(None, backoff, attempt, _wall_time())
            item["outcome"] = "transport_error"
            record["error_type"] = "network_timeout_or_incomplete_response"
        except InvalidResponse as error:
            item["outcome"] = "invalid_response"
            record["error_type"] = str(error)
        finally:
            if item["outcome"] == "in_flight":
                record["error_type"] = "interrupted_or_internal_error"
            record.update(phase="finished", http_status=status,
                          elapsed_seconds=round(_clock() - began, 6), received_at_utc=now(),
                          response_body_received=complete)
            item.update(http_status=status, response_body_received=complete)
            item["last_attempt_finished_at_utc"] = record["received_at_utc"]
            log.write(json.dumps(record, allow_nan=False) + "\n"); log.flush()
        if not retry or attempt == retries:
            break
        _sleep(delay)


def _new_item(event, body, index, dry_run):
    return {"run_id": event["run_id"], "event_id": event["event_id"], "logical_index": index,
            "payload_sha256": hashlib.sha256(body).hexdigest(), "attempts": 0,
            "first_sent_at_utc": None, "last_attempt_finished_at_utc": None,
            "http_status": None, "response_body_received": False,
            "outcome": "dry_run" if dry_run else "not_sent"}


def simulate(replay_path, url, output_root, *, manifest_path=None, rate=5.0, seed=42,
             shuffle=False, timeout=5.0, retries=2, backoff=0.25, run_id=None,
             api_key=None, dry_run=False, _clock=time.monotonic, _sleep=time.sleep,
             _wall_time=time.time):
    """Rate là event logic/giây; timeout là socket I/O, không phải SLO cả run."""
    output_root = Path(output_root)
    if output_root.exists():
        raise FileExistsError("Choose a new run output directory")
    _check_config(rate, timeout, retries, backoff, seed, api_key)
    parsed = _check_url(url)
    events, manifest, schema = load_replay(replay_path, manifest_path)
    original_run_id = events[0]["run_id"]
    if run_id is not None:
        for event in events:
            event["run_id"] = run_id
            validate_event(event, schema)
    if shuffle:
        random.Random(seed).shuffle(events)
    # Freeze once; retries retain byte-for-byte ID, features and replay timestamp.
    prepared = [(e, canonical_bytes(e)) for e in events]
    results = [_new_item(e, body, index, dry_run) for index, (e, body) in enumerate(prepared)]
    output_root.mkdir(parents=True)
    opener = _opener()
    report = {"started_at_utc": now(), "url": _safe_url(parsed, api_key),
              "source_replay_sha256": file_sha256(replay_path), "dataset_version": manifest["dataset_version"],
              "schema_status": manifest["schema_status"], "original_run_id": original_run_id,
              "effective_run_id": events[0]["run_id"], "event_count": len(events),
              "rate_requested": rate, "seed": seed, "shuffle": shuffle, "timeout_seconds": timeout,
              "max_retries": retries, "backoff_seconds": backoff, "dry_run": dry_run,
              "events": results, "interrupted": False, "run_status": "running",
              "note": "HTTP acceptance/ACK is not proof of terminal completion, detection quality or spec compliance"}
    # Membership is independent of delivery order and attempts, but binds the
    # effective run ID and exact payload. No labels/cohort semantics are inferred.
    membership = sorted(({name: item[name] for name in ("run_id", "event_id", "payload_sha256")}
                         for item in results), key=lambda item: (item["run_id"], item["event_id"]))
    report["logical_cohort_sha256"] = hashlib.sha256(canonical_bytes(membership)).hexdigest()
    start = next_start = _clock()
    active = None
    try:
        with (output_root / "attempts.jsonl").open("w") as log:
            for (event, body), item in zip(prepared, results):
                active = item
                if dry_run:
                    continue
                _sleep(max(0.0, next_start - _clock()))
                _send(opener, url, event, body, item, log, api_key=api_key, timeout=timeout, retries=retries,
                      backoff=backoff, _clock=_clock, _sleep=_sleep, _wall_time=_wall_time)
                next_start = max(next_start + 1.0 / rate, _clock())
        report["run_status"] = "completed"
    except KeyboardInterrupt:
        report.update(interrupted=True, run_status="interrupted")
        if active is not None and active["outcome"] == "in_flight":
            active["outcome"] = "interrupted_unknown"
    except Exception:
        report["run_status"] = "internal_error"
        if active is not None and active["outcome"] == "in_flight":
            active["outcome"] = "internal_error_unknown"
        raise
    finally:
        elapsed = max(0.0, _clock() - start)
        report.update(completed_at_utc=now(), elapsed_seconds=elapsed,
                      logical_events_attempted=sum(e["attempts"] > 0 for e in results),
                      http_attempts=sum(e["attempts"] for e in results),
                      http_accepted=sum(e["response_body_received"] and e["http_status"] is not None and 200 <= e["http_status"] < 300 for e in results),
                      alert_returned=sum(e["outcome"] == "alert_returned" for e in results),
                      ack_only=sum(e["outcome"] == "ack_only" for e in results),
                      failed=sum(e["outcome"] in {"http_error", "transport_error", "invalid_response"} for e in results),
                      not_sent=sum(e["outcome"] == "not_sent" for e in results),
                      unknown=sum(e["outcome"] in {"interrupted_unknown", "internal_error_unknown"} for e in results))
        report["rate_actual_logical_per_second"] = report["logical_events_attempted"] / elapsed if elapsed else 0.0
        report["event_order_sha256"] = hashlib.sha256("\n".join(e["event_id"] for e in events).encode()).hexdigest()
        (output_root / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    return report


# --- Chế độ liên tục -----------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path("data/fixtures")
# Nguồn demo mặc định: chỉ đợt ghi P2 (17-18/02/2015), không trộn P1. demo-val (#115) là P2;
# event 1000-1999 của unsw-v2-monitor/shift (#129) là phần P2 của fixture đó. Lý do ở #177.
PRESETS = {
    "demo-p2": (("dv", FIXTURES / "unsw-v2-demo-val/runtime/replay.jsonl", None, None),
                ("ms", FIXTURES / "unsw-v2-monitor/shift/runtime/replay.jsonl", 1000, 2000)),
}
PRESET_DEPENDENCIES = {"unsw-v2-demo-val": "PR #115", "unsw-v2-monitor": "PR #129"}
TTL_COLUMNS = ("sttl", "dttl")
TTL_MIN, TTL_MAX = 0, 255
PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.]{0,15}$")
PASS_TAG_RE = re.compile(r"^r[0-9]+-")
MAX_BASE_ID_LENGTH = 100
EVENT_ID_RULE = ("lượt 0: event_id gốc, thêm '<prefix>-' nếu nguồn có prefix; lượt k >= 1 (--loop): "
                 "'r<k>-' + event_id của lượt 0")
TIMESTAMP_RULE = ("lượt 0: replay_timestamp gốc; lượt k >= 1: cộng k * chu kỳ, chu kỳ = (max - min "
                  "replay_timestamp của lượt 0) + 1 giây; đồng hồ ảo, không phải thời gian traffic gốc")


class Source:
    """Một lát fixture: ``prefix`` (None = giữ event_id), ``replay`` path, lát ``[start, end)``."""

    def __init__(self, replay, prefix=None, start=None, end=None, manifest=None):
        self.replay, self.prefix, self.start, self.end, self.manifest = Path(replay), prefix, start, end, manifest

    def describe(self):
        path = self.replay.resolve()
        shown = path.relative_to(REPO_ROOT).as_posix() if path.is_relative_to(REPO_ROOT) else path.name
        return {"prefix": self.prefix, "replay": shown, "slice": [self.start, self.end]}


def parse_source(spec):
    """``PREFIX=PATH`` hoặc ``PREFIX=PATH:START:END`` (lát [START, END), chỉ số từ 0)."""
    if "=" not in spec:
        raise ValueError("Source must be PREFIX=PATH[:START:END]")
    prefix, rest = spec.split("=", 1)
    start = end = None
    parts = rest.rsplit(":", 2)
    if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
        rest, start, end = parts[0], int(parts[1]), int(parts[2])
    return Source(rest, prefix=prefix, start=start, end=end)


def preset_sources(name, root=REPO_ROOT):
    if name not in PRESETS:
        raise ValueError(f"Unknown preset: {name}")
    sources = []
    for prefix, rel, start, end in PRESETS[name]:
        path = Path(root) / rel
        if not path.is_file():
            fixture = rel.parts[2]
            raise FileNotFoundError(f"Preset {name} cần fixture {fixture} ({PRESET_DEPENDENCIES.get(fixture, '?')}), "
                                    f"chưa có ở {rel}")
        sources.append(Source(path, prefix=prefix, start=start, end=end))
    return sources


def compose(sources, run_id=None):
    """Ghép lát các fixture thành lượt 0 (đã kiểm schema, ID duy nhất). Không đọc evaluator/nhãn."""
    if not sources:
        raise ValueError("At least one source is required")
    prefixes = [s.prefix for s in sources]
    if len(sources) > 1 and any(p is None for p in prefixes):
        raise ValueError("Every source needs a prefix when several sources are combined")
    if any(p is not None and not PREFIX_RE.match(p) for p in prefixes):
        raise ValueError("Source prefix must match [A-Za-z0-9][A-Za-z0-9_.]{0,15}")
    if len(set(prefixes)) != len(prefixes):
        raise ValueError("Source prefixes must be unique")
    base, described, schema, schema_sha = [], [], None, None
    original_run_ids = set()
    for source in sources:
        events, manifest, source_schema = load_replay(source.replay, source.manifest)
        if schema is None:
            schema, schema_sha = source_schema, manifest["schema_sha256"]
        elif manifest["schema_sha256"] != schema_sha:
            raise ValueError("Sources use different event schemas")
        start = 0 if source.start is None else source.start
        end = len(events) if source.end is None else source.end
        if not 0 <= start < end <= len(events):
            raise ValueError(f"Slice outside replay: [{start}, {end}) of {len(events)}")
        original_run_ids.add(events[0]["run_id"])
        for event in events[start:end]:
            if source.prefix is not None:
                event["event_id"] = f"{source.prefix}-{event['event_id']}"
            base.append(event)
        described.append(dict(source.describe(), replay_sha256=file_sha256(source.replay),
                              original_run_id=events[0]["run_id"], dataset_version=manifest["dataset_version"],
                              events=end - start))
    if run_id is None:
        if len(original_run_ids) > 1:
            raise ValueError("--run-id is required when sources have different run IDs")
        run_id = base[0]["run_id"]
    ids = [e["event_id"] for e in base]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate event_id after composing sources")
    if any(PASS_TAG_RE.match(i) or len(i) > MAX_BASE_ID_LENGTH for i in ids):
        raise ValueError("Base event_id must not start with r<k>- and must be at most 100 characters")
    for event in base:
        event["run_id"] = run_id
        validate_event(event, schema)
    return base, schema, described, run_id


def _parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _format_time(value, like):
    text = value.isoformat()
    return text.replace("+00:00", "Z") if like.endswith("Z") and value.utcoffset() == timedelta(0) else text


def generate(base, schema, *, loop=False, max_events=None, ttl_shift=None, ttl_shift_start=0, ttl_shift_end=None):
    """Sinh (chỉ số logic, event) xác định. Lượt k >= 1 đổi event_id/replay_timestamp theo luật đã ghi."""
    times = [_parse_time(e["replay_timestamp"]) for e in base]
    period = max(times) - min(times) + timedelta(seconds=1)
    index, cycle = 0, 0
    while True:
        for event, moment in zip(base, times):
            if max_events is not None and index >= max_events:
                return
            out = json.loads(json.dumps(event))
            if cycle:
                out["event_id"] = f"r{cycle}-{event['event_id']}"
                out["replay_timestamp"] = _format_time(moment + cycle * period, event["replay_timestamp"])
            if ttl_shift and index >= ttl_shift_start and (ttl_shift_end is None or index < ttl_shift_end):
                for column in TTL_COLUMNS:
                    value = out["features"].get(column)
                    if type(value) in (int, float):
                        out["features"][column] = int(min(TTL_MAX, max(TTL_MIN, value + ttl_shift)))
            validate_event(out, schema)
            yield index, out
            index += 1
        if not loop:
            return
        cycle += 1


def _check_stream_config(loop, max_events, ttl_shift, ttl_shift_start, ttl_shift_end, dry_run, progress_every):
    def is_int(value):
        return isinstance(value, int) and not isinstance(value, bool)
    if max_events is not None and (not is_int(max_events) or max_events < 1):
        raise ValueError("max_events must be a positive integer")
    if ttl_shift is not None and (not is_int(ttl_shift) or ttl_shift == 0 or abs(ttl_shift) > TTL_MAX):
        raise ValueError("ttl_shift must be a non-zero integer in [-255, 255]")
    if not is_int(ttl_shift_start) or ttl_shift_start < 0:
        raise ValueError("ttl_shift_start must be a non-negative integer")
    if ttl_shift_end is not None and (not is_int(ttl_shift_end) or ttl_shift_end <= ttl_shift_start):
        raise ValueError("ttl_shift_end must be an integer greater than ttl_shift_start")
    if ttl_shift is None and (ttl_shift_start != 0 or ttl_shift_end is not None):
        raise ValueError("ttl_shift_start/end need ttl_shift")
    if dry_run and loop and max_events is None:
        raise ValueError("Dry run with loop needs max_events")
    if not is_int(progress_every) or progress_every < 0:
        raise ValueError("progress_every must be a non-negative integer")


def stream(sources, url, output_root, *, run_id=None, rate=5.0, loop=False, max_events=None,
           ttl_shift=None, ttl_shift_start=0, ttl_shift_end=None, timeout=5.0, retries=2, backoff=0.25,
           api_key=None, dry_run=False, progress_every=0, _progress=None, _clock=time.monotonic,
           _sleep=time.sleep, _wall_time=time.time):
    """Gửi liên tục theo nhịp ``rate`` event logic/giây; lặp khi ``loop``; dừng ở ``max_events`` hoặc Ctrl+C.

    Report chỉ giữ số đếm (không danh sách từng event) để chạy dài không phình bộ nhớ; từng attempt
    vẫn ở attempts.jsonl. Dịch TTL là biến đổi phía simulator chỉ cho demo/kiểm monitor.
    """
    output_root = Path(output_root)
    if output_root.exists():
        raise FileExistsError("Choose a new run output directory")
    _check_config(rate, timeout, retries, backoff, 0, api_key)
    _check_stream_config(loop, max_events, ttl_shift, ttl_shift_start, ttl_shift_end, dry_run, progress_every)
    parsed = _check_url(url)
    base, schema, described, run_id = compose(sources, run_id)
    planned = max_events if loop else (len(base) if max_events is None else min(max_events, len(base)))
    output_root.mkdir(parents=True)
    opener = _opener()
    counts = {"logical_events_attempted": 0, "http_attempts": 0, "http_accepted": 0, "alert_returned": 0,
              "ack_only": 0, "failed": 0, "unknown": 0, "dry_run_events": 0, "ttl_segment_events": 0}
    report = {"mode": "continuous", "started_at_utc": now(), "url": _safe_url(parsed, api_key),
              "sources": described, "effective_run_id": run_id, "base_event_count": len(base),
              "loop": loop, "max_events": max_events, "planned_events": planned,
              "rate_requested": rate, "timeout_seconds": timeout, "max_retries": retries,
              "backoff_seconds": backoff, "dry_run": dry_run,
              "event_id_rule": EVENT_ID_RULE, "timestamp_rule": TIMESTAMP_RULE,
              "ttl_transform": None if ttl_shift is None else {
                  "columns": list(TTL_COLUMNS), "hop": ttl_shift, "start_index": ttl_shift_start,
                  "end_index_exclusive": ttl_shift_end, "clamp": [TTL_MIN, TTL_MAX],
                  "note": "Biến đổi phía simulator chỉ cho demo/kiểm monitor; không phải traffic gốc"},
              "interrupted": False, "run_status": "running", "first_event_id": None, "last_event_id": None,
              "cycles_started": 0,
              "note": "HTTP acceptance/ACK is not proof of terminal completion, detection quality or spec compliance; "
                      "report keeps counts only, per-attempt records are in attempts.jsonl"}
    report.update(counts)
    start = next_start = _clock()
    active = None

    def finish(final):
        elapsed = max(0.0, _clock() - start)
        report.update(elapsed_seconds=elapsed,
                      rate_actual_logical_per_second=report["logical_events_attempted"] / elapsed if elapsed else 0.0,
                      not_sent=None if planned is None else planned - report["logical_events_attempted"]
                      - report["dry_run_events"])
        if final:
            report["completed_at_utc"] = now()
        (output_root / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")

    def tally(item):
        report["logical_events_attempted"] += item["attempts"] > 0
        report["http_attempts"] += item["attempts"]
        report["http_accepted"] += bool(item["response_body_received"] and item["http_status"] is not None
                                        and 200 <= item["http_status"] < 300)
        outcome = item["outcome"]
        report["alert_returned"] += outcome == "alert_returned"
        report["ack_only"] += outcome == "ack_only"
        report["failed"] += outcome in {"http_error", "transport_error", "invalid_response"}
        report["unknown"] += outcome in {"interrupted_unknown", "internal_error_unknown"}

    try:
        with (output_root / "attempts.jsonl").open("w") as log:
            for index, event in generate(base, schema, loop=loop, max_events=max_events, ttl_shift=ttl_shift,
                                         ttl_shift_start=ttl_shift_start, ttl_shift_end=ttl_shift_end):
                if index % len(base) == 0:
                    report["cycles_started"] += 1
                if ttl_shift and index >= ttl_shift_start and (ttl_shift_end is None or index < ttl_shift_end):
                    report["ttl_segment_events"] += 1
                if report["first_event_id"] is None:
                    report["first_event_id"] = event["event_id"]
                report["last_event_id"] = event["event_id"]
                body = canonical_bytes(event)
                if dry_run:
                    report["dry_run_events"] += 1
                else:
                    item = active = _new_item(event, body, index, False)
                    _sleep(max(0.0, next_start - _clock()))
                    _send(opener, url, event, body, item, log, api_key=api_key, timeout=timeout, retries=retries,
                          backoff=backoff, _clock=_clock, _sleep=_sleep, _wall_time=_wall_time)
                    active = None
                    tally(item)
                    next_start = max(next_start + 1.0 / rate, _clock())
                if progress_every and (index + 1) % progress_every == 0:
                    finish(False)
                    if _progress is not None:
                        _progress(progress_line(report))
        report["run_status"] = "completed"
    except KeyboardInterrupt:
        report.update(interrupted=True, run_status="interrupted")
        if active is not None:
            if active["outcome"] == "in_flight":
                active["outcome"] = "interrupted_unknown"
            tally(active)
    except Exception:
        report["run_status"] = "internal_error"
        if active is not None:
            if active["outcome"] == "in_flight":
                active["outcome"] = "internal_error_unknown"
            tally(active)
        raise
    finally:
        finish(True)
    return report


SUMMARY_KEYS = ["event_count", "http_attempts", "http_accepted", "alert_returned", "ack_only", "failed",
                "not_sent", "unknown", "interrupted", "dry_run"]
STREAM_SUMMARY_KEYS = ["effective_run_id", "logical_events_attempted", "http_attempts", "http_accepted",
                       "alert_returned", "ack_only", "failed", "not_sent", "unknown", "cycles_started",
                       "ttl_segment_events", "last_event_id", "interrupted", "dry_run"]


def progress_line(report):
    """Một dòng tóm tắt (không token, không feature) cho stderr."""
    return json.dumps({k: report.get(k) for k in STREAM_SUMMARY_KEYS + ["rate_actual_logical_per_second"]},
                      ensure_ascii=False)


def read_token_file(path):
    """Token một dòng; không in, không ghi vào report."""
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text or "\n" in text or "\r" in text:
        raise ValueError("Token file must contain exactly one non-empty line")
    return text


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--replay", type=Path, help="một fixture runtime/replay.jsonl (hành vi cũ nếu không bật chế độ liên tục)")
    source.add_argument("--source", action="append", metavar="PREFIX=PATH[:START:END]",
                        help="lát fixture, lặp được; event_id thêm tiền tố PREFIX-; lát [START, END)")
    source.add_argument("--preset", choices=sorted(PRESETS),
                        help="demo-p2: demo-val (#115) + unsw-v2-monitor/shift event 1000-1999 (#129), chỉ đợt P2")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--url", help="URL đầy đủ của endpoint ingest, ví dụ http://127.0.0.1:30123/api/v1/events")
    target.add_argument("--base-url", help="gốc backend, ví dụ http://localhost:30100; tự thêm /api/v1/events")
    p.add_argument("--output-root", type=Path, required=True, help="thư mục mới cho attempts.jsonl/run_report.json")
    p.add_argument("--manifest", type=Path)
    p.add_argument("--rate", type=float, default=5, metavar="EVENTS_PER_S", help="event logic/giây (mặc định 5)")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--shuffle", action="store_true", help="chỉ chế độ một lượt")
    p.add_argument("--timeout", type=float, default=5)
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--backoff", type=float, default=0.25)
    p.add_argument("--run-id", help="run_id cho mọi event; dùng chung với monitor (SOC_MONITOR_RUN_ID)")
    p.add_argument("--api-key-env", default="SOC_INGEST_API_KEY")
    p.add_argument("--token-file", type=Path, help="file một dòng chứa token ingest; ưu tiên hơn --api-key-env")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--loop", action="store_true", help="lặp lại nguồn, lượt k >= 1 có event_id 'r<k>-...'")
    p.add_argument("--max-events", type=int, metavar="N", help="dừng sau N event logic")
    p.add_argument("--ttl-shift", type=int, metavar="HOP", help="cộng HOP vào sttl/dttl (kẹp 0-255), chỉ demo/kiểm monitor")
    p.add_argument("--ttl-shift-start", type=int, default=0, metavar="K", help="chỉ số logic đầu đoạn dịch (gồm K)")
    p.add_argument("--ttl-shift-end", type=int, metavar="L", help="chỉ số logic cuối đoạn dịch (không gồm L)")
    p.add_argument("--progress-every", type=int, default=100, metavar="N",
                   help="chế độ liên tục: ghi một dòng tóm tắt ra stderr và cập nhật run_report.json sau mỗi N event")
    return p


def is_continuous(args):
    return bool(args.loop or args.max_events is not None or args.ttl_shift is not None
                or args.source or args.preset)


def main(argv=None):
    p = build_parser()
    a = p.parse_args(argv)
    url = a.url or a.base_url.rstrip("/") + "/api/v1/events"
    api_key = read_token_file(a.token_file) if a.token_file else os.environ.get(a.api_key_env)
    if not is_continuous(a):
        if a.ttl_shift_end is not None or a.ttl_shift_start != 0:
            p.error("--ttl-shift-start/--ttl-shift-end need --ttl-shift")
        result = simulate(a.replay, url, a.output_root, manifest_path=a.manifest, rate=a.rate,
                          seed=a.seed, shuffle=a.shuffle, timeout=a.timeout, retries=a.retries,
                          backoff=a.backoff, run_id=a.run_id, api_key=api_key, dry_run=a.dry_run)
        print(json.dumps({k: result[k] for k in SUMMARY_KEYS}))
        return 130 if result["interrupted"] else (1 if result["failed"] else 0)
    if a.shuffle:
        p.error("--shuffle is only supported in single-pass mode")
    if a.replay:
        sources = [Source(a.replay, manifest=a.manifest)]
    elif a.source:
        sources = [parse_source(spec) for spec in a.source]
    else:
        try:
            sources = preset_sources(a.preset)
        except FileNotFoundError as error:
            p.error(str(error))
    signal.signal(signal.SIGTERM, _raise_interrupt)
    result = stream(sources, url, a.output_root, run_id=a.run_id, rate=a.rate, loop=a.loop,
                    max_events=a.max_events, ttl_shift=a.ttl_shift, ttl_shift_start=a.ttl_shift_start,
                    ttl_shift_end=a.ttl_shift_end, timeout=a.timeout, retries=a.retries, backoff=a.backoff,
                    api_key=api_key, dry_run=a.dry_run, progress_every=a.progress_every,
                    _progress=lambda line: print(line, file=sys.stderr, flush=True))
    print(json.dumps({k: result[k] for k in STREAM_SUMMARY_KEYS}, ensure_ascii=False))
    return 130 if result["interrupted"] else (1 if result["failed"] else 0)


if __name__ == "__main__":
    raise SystemExit(main())
