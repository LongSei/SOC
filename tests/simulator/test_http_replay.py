import copy
import csv
import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from email.utils import format_datetime
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from jsonschema import Draft202012Validator, FormatChecker

from simulator.build_replay import build
from simulator.events import file_sha256, load_replay, validate_event
from simulator.http_replay import simulate


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


@contextmanager
def server(callback):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            reply = callback(self, body)
            if reply is None:
                return
            status, payload, headers = reply
            self.send_response(status)
            for k, v in headers.items(): self.send_header(k, v)
            self.end_headers()
            try: self.wfile.write(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
            except (BrokenPipeError, ConnectionResetError): pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try: yield f"http://127.0.0.1:{s.server_port}/api/v1/events"
    finally: s.shutdown(); s.server_close(); thread.join(timeout=2)


def alert(body):
    event = json.loads(body)
    return {"run_id": event["run_id"], "event_id": event["event_id"],
            "alert_id": "alert-" + event["event_id"], "brief_status": "ready"}


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dataset = self.root / "dataset"; self.dataset.mkdir()
        inventory = Path(__file__).resolve().parents[2] / "data/reports/unsw-nb15-audit-v1/feature_inventory.csv"
        with inventory.open() as stream: self.columns = [r["column"] for r in csv.DictReader(stream) if r["column"] not in {"srcip", "dstip", "stime", "ltime", "label", "attack_cat"}]
        frames = {"features": [], "ids": [], "metadata": [], "ground_truth": []}
        for i in range(30):
            row = {c: "0" for c in self.columns}
            row.update(proto="tcp", service="-", state="FIN", dur="0.125", sbytes=str(i), ct_ftp_cmd="")
            frames["features"].append(row)
            frames["ids"].append({"record_id": f"source-{i}", "source_file": "fixture.csv", "source_row": i + 1})
            frames["metadata"].append({"record_id": f"source-{i}", "srcip": "192.0.2.1", "stime": "123"})
            frames["ground_truth"].append({"record_id": f"source-{i}", "label": i % 2, "attack_cat": "fixture"})
        for suffix, rows in frames.items(): write_csv(self.dataset / f"train_{suffix}.csv", rows)
        self.manifest = {"dataset_version": "2.0.0", "input_contract_ready": True,
                         "feature_columns": self.columns, "splits": {"train": {"rows": 30, "missing_by_feature": {"ct_ftp_cmd": 30}}},
                         "artifacts": {p.name: {"sha256": file_sha256(p)} for p in self.dataset.glob("*.csv")}}
        (self.dataset / "split_manifest.json").write_text(json.dumps(self.manifest))
        self.replay = self.root / "replay"
        build(self.dataset, self.replay, count=3)
        self.path = self.replay / "runtime/replay.jsonl"

    def test_build_reproducible_source_alignment_and_separate_truth(self):
        second = self.root / "second"
        build(self.dataset, second, count=3)
        self.assertEqual(self.path.read_bytes(), (second / "runtime/replay.jsonl").read_bytes())
        events, m, schema = load_replay(self.path)
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        self.assertEqual(len(events), 3)
        for e in events:
            validator.validate(e)
            self.assertEqual(len(e["features"]), 43)
            self.assertIsNone(e["features"]["ct_ftp_cmd"])
            self.assertEqual(e["features"]["service"], "-")
            self.assertNotIn("label", e["features"])
        self.assertEqual(set(p.name for p in self.path.parent.iterdir()), {"manifest.json", "replay.jsonl", "event.schema.json"})
        with (self.replay / "evaluator/ground_truth.csv").open() as stream:
            truth = list(csv.DictReader(stream))
        with (self.replay / "context/metadata.csv").open() as stream:
            context = list(csv.DictReader(stream))
        self.assertEqual([e["event_id"] for e in events], [r["event_id"] for r in truth])
        self.assertEqual([r["record_id"] for r in truth], [r["record_id"] for r in context])

    def test_checksum_mismatch_stops_before_build_or_send(self):
        (self.dataset / "train_features.csv").write_text("changed")
        with self.assertRaisesRegex(ValueError, "checksum"):
            build(self.dataset, self.root / "bad", count=3)
        self.path.write_text(self.path.read_text() + "\n")
        with self.assertRaisesRegex(ValueError, "checksum"):
            load_replay(self.path)

    def test_reject_labels_metadata_missing_field_bad_type_version_and_nan(self):
        events, _, schema = load_replay(self.path)
        variants = []
        for name in ["label", "attack_cat", "record_id", "srcip", "stime"]:
            e = copy.deepcopy(events[0]); e["features"][name] = 1; variants.append(e)
        e = copy.deepcopy(events[0]); del e["features"]["dur"]; variants.append(e)
        e = copy.deepcopy(events[0]); e["features"]["dur"] = "wrong"; variants.append(e)
        e = copy.deepcopy(events[0]); e["features"]["sttl"] = None; variants.append(e)
        e = copy.deepcopy(events[0]); e["features"]["dur"] = float("nan"); variants.append(e)
        e = copy.deepcopy(events[0]); e["features"]["dsport"] = 65536; variants.append(e)
        e = copy.deepcopy(events[0]); e["schema_version"] = "9"; variants.append(e)
        e = copy.deepcopy(events[0]); e["label"] = 1; variants.append(e)
        for e in variants:
            with self.assertRaises(ValueError): validate_event(e, schema)

    def test_dry_run_seeded_order_and_secret_not_logged(self):
        a = simulate(self.path, "http://127.0.0.1:1/events?token=query-secret", self.root / "dry1", dry_run=True, shuffle=True, seed=7, api_key="api-secret")
        b = simulate(self.path, "http://127.0.0.1:1/events", self.root / "dry2", dry_run=True, shuffle=True, seed=7)
        self.assertEqual(a["event_order_sha256"], b["event_order_sha256"])
        self.assertEqual(a["logical_cohort_sha256"], b["logical_cohort_sha256"])
        ordered = simulate(self.path, "http://127.0.0.1:1/events", self.root / "ordered", dry_run=True)
        self.assertEqual(a["logical_cohort_sha256"], ordered["logical_cohort_sha256"])
        renamed = simulate(self.path, "http://127.0.0.1:1/events", self.root / "renamed", dry_run=True, run_id="another-run")
        self.assertNotEqual(a["logical_cohort_sha256"], renamed["logical_cohort_sha256"])
        self.assertEqual([e["logical_index"] for e in a["events"]], [0, 1, 2])
        self.assertTrue(all(e["first_sent_at_utc"] is None and e["last_attempt_finished_at_utc"] is None for e in a["events"]))
        self.assertEqual(a["http_attempts"], 0)
        text = (self.root / "dry1/run_report.json").read_text()
        self.assertNotIn("query-secret", text); self.assertNotIn("api-secret", text)
        simulate(self.path, "http://127.0.0.1:1/events/api-secret", self.root / "dry-path", dry_run=True, api_key="api-secret")
        self.assertNotIn("api-secret", (self.root / "dry-path/run_report.json").read_text())

    def test_retryable_http_reuses_identical_payload_and_ids(self):
        bodies = []
        def callback(handler, body):
            bodies.append(body)
            return (503, {}, {"Retry-After": "0"}) if len(bodies) == 1 else (201, alert(body), {})
        with server(callback) as url:
            report = simulate(self.path, url, self.root / "retry", rate=10000, retries=2, backoff=0)
        self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(report["http_attempts"], 4)
        self.assertEqual(report["alert_returned"], 3)
        self.assertEqual(report["failed"], 0)

        attempts = [json.loads(line) for line in (self.root / "retry/attempts.jsonl").read_text().splitlines()]
        first = report["events"][0]
        records = [r for r in attempts if r["event_id"] == first["event_id"]]
        self.assertEqual(first["first_sent_at_utc"], records[0]["sent_at_utc"])
        self.assertEqual(first["last_attempt_finished_at_utc"], records[-1]["received_at_utc"])
        self.assertEqual(first["attempts"], 2)
        self.assertEqual(report["event_count"], 3)

    def test_connection_lost_after_acceptance_retry_does_not_change_event(self):
        bodies, logical = [], set()
        def callback(handler, body):
            bodies.append(body); e = json.loads(body); logical.add((e["run_id"], e["event_id"]))
            if len(bodies) == 1:
                handler.connection.shutdown(socket.SHUT_RDWR); handler.connection.close(); return None
            return 201, alert(body), {}
        with server(callback) as url:
            report = simulate(self.path, url, self.root / "reset", rate=10000, retries=1, backoff=0)
        self.assertEqual(bodies[0], bodies[1]); self.assertEqual(len(logical), 3)
        self.assertEqual(report["failed"], 0)

    def test_nonretryable_errors_and_bounded_retries(self):
        for code in [401, 409, 422, 503]:
            with self.subTest(status=code):
                with server(lambda h, b: (code, {}, {})) as url:
                    report = simulate(self.path, url, self.root / f"status-{code}", rate=10000, retries=2, backoff=0)
                self.assertEqual(report["http_attempts"], 9 if code == 503 else 3)
                self.assertEqual(report["failed"], 3)

    def test_timeout_is_retried_with_same_payload(self):
        bodies = []
        def callback(h, body):
            bodies.append(body)
            if len(bodies) == 1: time.sleep(0.04)
            return 201, alert(body), {}
        with server(callback) as url:
            report = simulate(self.path, url, self.root / "timeout", rate=10000, timeout=0.015, retries=1, backoff=0.05)
        self.assertEqual(bodies[0], bodies[1]); self.assertEqual(report["http_attempts"], 4)
        self.assertEqual(report["failed"], 0)

    def test_rate_limits_logical_event_starts(self):
        class Clock:
            value = 0.0
            def now(self): return self.value
            def sleep(self, delay): self.value += delay
        clock, starts = Clock(), []
        def callback(h, b):
            starts.append(clock.now()); return 201, alert(b), {}
        with server(callback) as url:
            simulate(self.path, url, self.root / "pace", rate=2, _clock=clock.now, _sleep=clock.sleep)
        self.assertEqual(starts, [0, 0.5, 1])

    def test_202_ack_is_not_counted_as_alert_result(self):
        with server(lambda h, b: (202, {"accepted": True}, {})) as url:
            r = simulate(self.path, url, self.root / "ack", rate=10000)
        self.assertEqual(r["http_accepted"], 3)
        self.assertEqual(r["alert_returned"], 0); self.assertEqual(r["ack_only"], 3)

    def test_wrong_response_ids_and_redirect_are_not_successful_results(self):
        with server(lambda h, b: (201, dict(alert(b), event_id="wrong"), {})) as url:
            r = simulate(self.path, url, self.root / "wrong", rate=10000)
        self.assertEqual(r["failed"], 3)
        with server(lambda h, b: (302, {}, {"Location": "/other"})) as url:
            r = simulate(self.path, url, self.root / "redirect", rate=10000)
        self.assertEqual(r["http_attempts"], 3); self.assertEqual(r["failed"], 3)

    def test_truncated_content_length_response_retries_same_bytes(self):
        bodies = []
        def callback(h, body):
            bodies.append(body)
            headers = {"Content-Length": "10000"} if len(bodies) == 1 else {}
            return 201, alert(body), headers
        with server(callback) as url:
            r = simulate(self.path, url, self.root / "truncated", rate=10000, retries=1, backoff=0)
        self.assertEqual(bodies[0], bodies[1]); self.assertEqual(r["http_attempts"], 4)
        self.assertEqual(r["alert_returned"], 3); self.assertEqual(r["failed"], 0)

    def test_broken_chunked_response_retries_instead_of_crashing(self):
        bodies = []
        def callback(h, body):
            bodies.append(body)
            return 201, alert(body), ({"Transfer-Encoding": "chunked"} if len(bodies) == 1 else {})
        with server(callback) as url:
            r = simulate(self.path, url, self.root / "chunked", rate=10000, retries=1, backoff=0)
        self.assertEqual(bodies[0], bodies[1]); self.assertEqual(r["alert_returned"], 3)

    def test_bad_json_types_nan_and_oversized_response_fail_with_report(self):
        cases = [b'{"unfinished":', ["not-object"], {"alert_id": float("nan")},
                 dict(alert(b'{"run_id":"dev-unsw-v2-50","event_id":"evt-0001"}'), alert_id=123),
                 b'x' * 65537]
        for i, payload in enumerate(cases):
            with self.subTest(case=i), server(lambda h, b: (201, payload, {})) as url:
                out = self.root / f"bad-response-{i}"
                r = simulate(self.path, url, out, rate=10000, retries=2)
                self.assertEqual(r["failed"], 3); self.assertEqual(r["http_attempts"], 3)
                self.assertTrue((out / "run_report.json").is_file())

    def test_malformed_brief_or_secret_echo_not_written_to_report(self):
        for i, change in enumerate([{"brief_status": ["ready"]}, {"alert_id": "prefix-api-secret"}]):
            with server(lambda h, b: (201, dict(alert(b), **change), {})) as url:
                out = self.root / f"bad-fields-{i}"
                r = simulate(self.path, url, out, rate=10000, api_key="api-secret")
            self.assertEqual(r["failed"], 3)
            self.assertNotIn("api-secret", (out / "run_report.json").read_text())
            self.assertNotIn("api-secret", (out / "attempts.jsonl").read_text())

    def test_retry_after_http_date_and_backoff_are_capped(self):
        class Clock:
            value = 0.0
            sleeps = []
            def now(self): return self.value
            def sleep(self, delay): self.sleeps.append(delay); self.value += delay
        clock, bodies = Clock(), []
        future = format_datetime(datetime.fromtimestamp(1700000120, timezone.utc), usegmt=True)
        def callback(h, body):
            bodies.append(body)
            return (429, {}, {"Retry-After": future}) if len(bodies) == 1 else (201, alert(body), {})
        with server(callback) as url:
            r = simulate(self.path, url, self.root / "retry-date", rate=10000, backoff=100,
                         _clock=clock.now, _sleep=clock.sleep, _wall_time=lambda: 1700000000)
        self.assertIn(30.0, clock.sleeps); self.assertLessEqual(max(clock.sleeps), 30)
        self.assertEqual(r["alert_returned"], 3)

    def test_keyboard_interrupt_saves_completed_and_unsent_events(self):
        calls = []
        def interrupt_on_second_pacing(delay):
            calls.append(delay)
            if len(calls) == 2: raise KeyboardInterrupt
        with server(lambda h, b: (201, alert(b), {})) as url:
            out = self.root / "interrupt"
            r = simulate(self.path, url, out, _sleep=interrupt_on_second_pacing)
        self.assertTrue(r["interrupted"]); self.assertEqual(r["http_attempts"], 1)
        self.assertEqual(r["alert_returned"], 1); self.assertEqual(r["not_sent"], 2)
        self.assertEqual(json.loads((out / "run_report.json").read_text())["run_status"], "interrupted")

    def test_interrupt_during_request_is_unknown_not_success(self):
        out = self.root / "interrupt-request"
        with patch('simulator.http_replay.urllib.request.build_opener') as mocked:
            mocked.return_value.open.side_effect = KeyboardInterrupt
            r = simulate(self.path, "http://127.0.0.1:1/events", out)
        self.assertEqual(r["unknown"], 1); self.assertEqual(r["not_sent"], 2)
        self.assertEqual(r["http_accepted"], 0); self.assertEqual(r["alert_returned"], 0)
        phases = [json.loads(line)["phase"] for line in (out / "attempts.jsonl").read_text().splitlines()]
        self.assertEqual(phases, ["started", "finished"])

    def test_invalid_config_rejected_before_any_run_files(self):
        for i, config in enumerate([{"retries": 1.5}, {"retries": True}, {"rate": 0},
                                    {"timeout": float('nan')}, {"api_key": "secret\nvalue"}]):
            out = self.root / f"invalid-config-{i}"
            with self.assertRaises(ValueError): simulate(self.path, "http://127.0.0.1:1/events", out, **config)
            self.assertFalse(out.exists())
        with self.assertRaises(ValueError):
            simulate(self.path, "http://127.0.0.1:invalid/events", self.root / "bad-port")


if __name__ == "__main__":
    unittest.main()
