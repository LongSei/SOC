"""Gửi replay không nhãn qua HTTP; retry gửi lại cùng bytes, ID và timestamp."""
import argparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
import hashlib
import json
import math
import os
from pathlib import Path
import random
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


def simulate(replay_path, url, output_root, *, manifest_path=None, rate=5.0, seed=42,
             shuffle=False, timeout=5.0, retries=2, backoff=0.25, run_id=None,
             api_key=None, dry_run=False, _clock=time.monotonic, _sleep=time.sleep,
             _wall_time=time.time):
    """Rate là event logic/giây; timeout là socket I/O, không phải SLO cả run."""
    output_root = Path(output_root)
    if output_root.exists():
        raise FileExistsError("Choose a new run output directory")
    numeric = [rate, timeout, backoff]
    if (any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in numeric)
            or rate <= 0 or timeout <= 0 or backoff < 0
            or isinstance(retries, bool) or not isinstance(retries, int) or not 0 <= retries <= 10):
        raise ValueError("Invalid rate/timeout/retries/backoff")
    if not math.isfinite(1.0 / rate) or isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("Invalid rate interval or seed")
    if api_key is not None and (not isinstance(api_key, str) or any(not 32 <= ord(c) <= 126 for c in api_key)):
        raise ValueError("Invalid API key header value")
    parsed = urllib.parse.urlsplit(url)
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Invalid URL port") from None
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None or parsed.fragment
            or port == 0):
        raise ValueError("Expected HTTP(S) URL without embedded credentials or fragment")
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
    results = [{"run_id": e["run_id"], "event_id": e["event_id"], "logical_index": index,
                "payload_sha256": hashlib.sha256(body).hexdigest(), "attempts": 0,
                "first_sent_at_utc": None, "last_attempt_finished_at_utc": None,
                "http_status": None, "response_body_received": False,
                "outcome": "dry_run" if dry_run else "not_sent"} for index, (e, body) in enumerate(prepared)]
    output_root.mkdir(parents=True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    safe_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    if api_key:
        safe_url = safe_url.replace(api_key, "[redacted]")
    report = {"started_at_utc": now(), "url": safe_url,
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


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--replay", type=Path, required=True)
    p.add_argument("--url", required=True)
    p.add_argument("--output-root", type=Path, required=True)
    p.add_argument("--manifest", type=Path)
    p.add_argument("--rate", type=float, default=5)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--shuffle", action="store_true")
    p.add_argument("--timeout", type=float, default=5)
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--backoff", type=float, default=0.25)
    p.add_argument("--run-id")
    p.add_argument("--api-key-env", default="SOC_INGEST_API_KEY")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    result = simulate(a.replay, a.url, a.output_root, manifest_path=a.manifest, rate=a.rate,
                      seed=a.seed, shuffle=a.shuffle, timeout=a.timeout, retries=a.retries,
                      backoff=a.backoff, run_id=a.run_id, api_key=os.environ.get(a.api_key_env), dry_run=a.dry_run)
    print(json.dumps({k: result[k] for k in ["event_count", "http_attempts", "http_accepted", "alert_returned", "ack_only", "failed", "not_sent", "unknown", "interrupted", "dry_run"]}))
    raise SystemExit(130 if result["interrupted"] else (1 if result["failed"] else 0))
