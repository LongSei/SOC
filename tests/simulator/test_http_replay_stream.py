"""Chế độ liên tục của simulator.http_replay: lặp, nhịp, giới hạn, dịch TTL, nhiều nguồn, token file."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import signal
import tempfile
import unittest
from unittest.mock import patch

from simulator import http_replay as hr
from simulator.events import canonical_bytes, file_sha256, load_replay
from test_http_replay import alert, server

ROOT = Path(__file__).resolve().parents[2]
DEV = ROOT / "data/fixtures/unsw-v2-development/runtime"
DEMO_VAL = ROOT / "data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl"
MONITOR_SHIFT = ROOT / "data/fixtures/unsw-v2-monitor/shift/runtime/replay.jsonl"
EVENT_KEYS = {"run_id", "event_id", "schema_version", "replay_timestamp", "features"}
FORBIDDEN = {"label", "attack_cat", "ground_truth", "target", "record_id", "srcip", "dstip", "stime", "ltime"}


def make_replay(directory, count, run_id, start="2026-12-01T00:00:00Z", sttl=31, dttl=29):
    """Fixture runtime nhỏ đúng schema development (một event mẫu, đổi ID/thời gian/sbytes)."""
    template = json.loads((DEV / "replay.jsonl").read_text().splitlines()[0])
    runtime = Path(directory) / "runtime"
    runtime.mkdir(parents=True)
    shutil.copyfile(DEV / "event.schema.json", runtime / "event.schema.json")
    base = hr._parse_time(start)
    lines = []
    for i in range(count):
        event = json.loads(json.dumps(template))
        event.update(run_id=run_id, event_id=f"evt-{i + 1:05d}",
                     replay_timestamp=hr._format_time(base + i * hr.timedelta(seconds=1), start))
        event["features"].update(sbytes=i, sttl=sttl, dttl=dttl)
        lines.append(canonical_bytes(event))
    (runtime / "replay.jsonl").write_bytes(b"\n".join(lines) + b"\n")
    manifest = {"dataset_version": "2.0.0", "schema_status": "test_fixture", "run_id": run_id,
                "event_count": count, "schema_file": "event.schema.json",
                "schema_sha256": file_sha256(runtime / "event.schema.json"),
                "replay_sha256": file_sha256(runtime / "replay.jsonl")}
    (runtime / "manifest.json").write_text(json.dumps(manifest))
    return runtime / "replay.jsonl"


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def now(self):
        return self.value

    def sleep(self, delay):
        self.value += delay


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.replay = make_replay(self.root / "a", 3, "run-a")
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))

    def capture(self):
        bodies = []

        def callback(handler, body):
            bodies.append((handler.headers.get("X-API-Key"), body))
            return 201, alert(body), {}
        return bodies, callback

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hr.main([str(x) for x in argv])
        return code, out.getvalue(), err.getvalue()

    # --- tương thích ngược -----------------------------------------------------------------
    def test_plain_replay_cli_keeps_single_pass_behaviour(self):
        out = self.root / "old"
        code, stdout, _ = self.run_cli(["--replay", self.replay, "--url", "http://127.0.0.1:1/api/v1/events",
                                        "--output-root", out, "--dry-run", "--shuffle", "--seed", "7"])
        self.assertEqual(code, 0)
        report = json.loads((out / "run_report.json").read_text())
        self.assertNotIn("mode", report)
        self.assertEqual(len(report["events"]), 3)
        self.assertEqual(set(json.loads(stdout)), set(hr.SUMMARY_KEYS))
        direct = hr.simulate(self.replay, "http://127.0.0.1:1/api/v1/events", self.root / "direct",
                             dry_run=True, shuffle=True, seed=7)
        self.assertEqual(report["event_order_sha256"], direct["event_order_sha256"])
        self.assertFalse(hr.is_continuous(hr.build_parser().parse_args(
            ["--replay", "x", "--url", "http://h/e", "--output-root", "o", "--rate", "3", "--run-id", "r"])))

    def test_single_pass_stream_sends_original_payload_bytes(self):
        bodies, callback = self.capture()
        with server(callback) as url:
            report = hr.stream([hr.Source(self.replay)], url, self.root / "s", rate=10000)
        events, _, _ = load_replay(self.replay)
        self.assertEqual([b for _, b in bodies], [canonical_bytes(e) for e in events])
        self.assertEqual(report["alert_returned"], 3)
        self.assertEqual(report["not_sent"], 0)
        self.assertEqual(report["run_status"], "completed")

    # --- nhịp ------------------------------------------------------------------------------
    def test_rate_paces_logical_starts_with_fake_clock(self):
        clock, starts = FakeClock(), []

        def callback(handler, body):
            starts.append(clock.now())
            return 201, alert(body), {}
        with server(callback) as url:
            hr.stream([hr.Source(self.replay)], url, self.root / "pace", rate=4, loop=True, max_events=6,
                      _clock=clock.now, _sleep=clock.sleep)
        self.assertEqual(starts, [0, 0.25, 0.5, 0.75, 1.0, 1.25])

    # --- lặp -------------------------------------------------------------------------------
    def test_loop_creates_new_unique_deterministic_ids_and_timestamps(self):
        bodies, callback = self.capture()
        with server(callback) as url:
            report = hr.stream([hr.Source(self.replay)], url, self.root / "loop", rate=10000, loop=True,
                               max_events=8, run_id="demo-run")
        sent = [json.loads(b) for _, b in bodies]
        ids = [e["event_id"] for e in sent]
        self.assertEqual(ids, ["evt-00001", "evt-00002", "evt-00003", "r1-evt-00001", "r1-evt-00002",
                               "r1-evt-00003", "r2-evt-00001", "r2-evt-00002"])
        self.assertEqual(len(set(ids)), 8)
        self.assertEqual({e["run_id"] for e in sent}, {"demo-run"})
        # Chu kỳ = (max - min) + 1 giây = 3 giây; đồng hồ ảo tăng đều qua các lượt.
        self.assertEqual([e["replay_timestamp"] for e in sent],
                         [f"2026-12-01T00:00:0{i}Z" for i in range(8)])
        self.assertEqual(sent[3]["features"], sent[0]["features"])
        self.assertEqual(report["cycles_started"], 3)
        self.assertEqual(report["last_event_id"], "r2-evt-00002")
        again = list(hr.generate(*hr.compose([hr.Source(self.replay)], "demo-run")[:2], loop=True, max_events=8))
        self.assertEqual([canonical_bytes(e) for _, e in again], [b for _, b in bodies])

    def test_loop_without_limit_runs_until_interrupt_and_saves_report(self):
        calls = []

        def interrupt_on_fifth_pacing(delay):
            calls.append(delay)
            if len(calls) == 5:
                raise KeyboardInterrupt
        with server(lambda h, b: (201, alert(b), {})) as url:
            out = self.root / "forever"
            report = hr.stream([hr.Source(self.replay)], url, out, rate=10000, loop=True,
                               _sleep=interrupt_on_fifth_pacing)
        self.assertTrue(report["interrupted"])
        self.assertEqual(report["logical_events_attempted"], 4)
        self.assertIsNone(report["not_sent"])
        self.assertEqual(json.loads((out / "run_report.json").read_text())["run_status"], "interrupted")
        self.assertNotIn("events", report)

    # --- không nhãn ------------------------------------------------------------------------
    def test_payload_has_no_label_or_metadata_fields(self):
        evaluator = self.replay.parent.parent / "evaluator"
        evaluator.mkdir()
        (evaluator / "ground_truth.csv").write_text("event_id,label,attack_cat\nevt-00001,1,Exploits\n")
        bodies, callback = self.capture()
        with server(callback) as url:
            hr.stream([hr.Source(self.replay, prefix="dv")], url, self.root / "nolabel", rate=10000, loop=True,
                      max_events=5, ttl_shift=-1, run_id="r")
        for _, body in bodies:
            event = json.loads(body)
            self.assertEqual(set(event), EVENT_KEYS)
            self.assertFalse(FORBIDDEN & set(event["features"]))
            self.assertNotIn(b"Exploits", body)

    def test_demo_val_fixture_stream_has_no_labels(self):
        if not DEMO_VAL.is_file():
            self.skipTest("demo-val fixture (#115) not on this base")
        base, schema, described, run_id = hr.compose([hr.Source(DEMO_VAL, prefix="dv")], "demo")
        self.assertEqual(len(base), 1000)
        self.assertEqual(described[0]["replay"], "data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl")
        for _, event in hr.generate(base, schema, max_events=1000):
            self.assertEqual(set(event), EVENT_KEYS)
            self.assertFalse(FORBIDDEN & set(event["features"]))

    # --- dịch TTL --------------------------------------------------------------------------
    def test_ttl_shift_applies_only_inside_segment_and_clamps(self):
        replay = make_replay(self.root / "ttl", 4, "run-t", sttl=0, dttl=254)
        base, schema, _, _ = hr.compose([hr.Source(replay)])
        events = [e for _, e in hr.generate(base, schema, loop=True, max_events=10, ttl_shift=-1,
                                             ttl_shift_start=3, ttl_shift_end=7)]
        for i, event in enumerate(events):
            inside = 3 <= i < 7
            self.assertEqual(event["features"]["sttl"], 0, i)        # kẹp ở 0
            self.assertEqual(event["features"]["dttl"], 253 if inside else 254, i)
            other = dict(event["features"], dttl=None)
            self.assertEqual(other, dict(base[i % 4]["features"], dttl=None))
        up = [e for _, e in hr.generate(base, schema, max_events=4, ttl_shift=5, ttl_shift_start=1)]
        self.assertEqual([e["features"]["dttl"] for e in up], [254, 255, 255, 255])
        report = hr.stream([hr.Source(replay)], "http://127.0.0.1:1/e", self.root / "ttl-dry", dry_run=True,
                           loop=True, max_events=10, ttl_shift=-1, ttl_shift_start=3, ttl_shift_end=7)
        self.assertEqual(report["ttl_segment_events"], 4)
        self.assertEqual(report["ttl_transform"]["hop"], -1)
        self.assertIn("phía simulator", report["ttl_transform"]["note"])

    # --- giới hạn --------------------------------------------------------------------------
    def test_max_events_limits_single_pass_and_loop(self):
        for loop, limit, expected in [(False, 2, 2), (False, 10, 3), (True, 7, 7)]:
            with self.subTest(loop=loop, limit=limit):
                bodies, callback = self.capture()
                with server(callback) as url:
                    report = hr.stream([hr.Source(self.replay)], url, self.root / f"max-{loop}-{limit}",
                                       rate=10000, loop=loop, max_events=limit)
                self.assertEqual(len(bodies), expected)
                self.assertEqual(report["planned_events"], expected)
                self.assertEqual(report["not_sent"], 0)

    def test_invalid_stream_config_rejected_before_run_files(self):
        cases = [{"max_events": 0}, {"max_events": True}, {"ttl_shift": 0}, {"ttl_shift": 300},
                 {"ttl_shift": -1, "ttl_shift_start": 5, "ttl_shift_end": 5}, {"ttl_shift_end": 4},
                 {"dry_run": True, "loop": True}, {"rate": 0}]
        for i, config in enumerate(cases):
            out = self.root / f"bad-{i}"
            with self.subTest(config=config), self.assertRaises(ValueError):
                hr.stream([hr.Source(self.replay)], "http://127.0.0.1:1/e", out, **config)
            self.assertFalse(out.exists())

    # --- nhiều nguồn và preset -------------------------------------------------------------
    def test_sources_prefix_slice_and_run_id_rules(self):
        other = make_replay(self.root / "b", 5, "run-b", start="2026-12-02T00:00:00Z")
        sources = [hr.parse_source(f"dv={self.replay}"), hr.parse_source(f"ms={other}:1:4")]
        self.assertEqual((sources[1].start, sources[1].end), (1, 4))
        with self.assertRaisesRegex(ValueError, "run-id"):
            hr.compose(sources)
        base, _, described, run_id = hr.compose(sources, "joined")
        self.assertEqual([e["event_id"] for e in base],
                         ["dv-evt-00001", "dv-evt-00002", "dv-evt-00003",
                          "ms-evt-00002", "ms-evt-00003", "ms-evt-00004"])
        self.assertEqual([d["events"] for d in described], [3, 3])
        for bad in ([hr.Source(self.replay, "x"), hr.Source(other, "x")],
                    [hr.Source(self.replay), hr.Source(other, "ms")],
                    [hr.Source(self.replay, "bad prefix")],
                    [hr.Source(other, "ms", 3, 9)]):
            with self.assertRaises(ValueError):
                hr.compose(bad, "r")

    def test_demo_preset_is_same_period_and_reports_missing_dependency(self):
        self.assertEqual([(p, str(r), s, e) for p, r, s, e in hr.PRESETS["demo-p2"]],
                         [("dv", "data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl", None, None),
                          ("ms", "data/fixtures/unsw-v2-monitor/shift/runtime/replay.jsonl", 1000, 2000)])
        fake = self.root / "repo"
        make_replay(fake / "data/fixtures/unsw-v2-demo-val", 3, "demo-unsw-v2-val")
        with self.assertRaisesRegex(FileNotFoundError, "#129"):
            hr.preset_sources("demo-p2", root=fake)
        small = {"demo-p2": (hr.PRESETS["demo-p2"][0],
                             ("ms", hr.PRESETS["demo-p2"][1][1], 2, 4))}
        make_replay(fake / "data/fixtures/unsw-v2-monitor/shift", 4, "monitor-shift")
        with patch.dict(hr.PRESETS, small):
            base, _, _, _ = hr.compose(hr.preset_sources("demo-p2", root=fake), "demo")
        self.assertEqual([e["event_id"] for e in base],
                         ["dv-evt-00001", "dv-evt-00002", "dv-evt-00003", "ms-evt-00003", "ms-evt-00004"])
        if DEMO_VAL.is_file() and MONITOR_SHIFT.is_file():
            base, _, _, _ = hr.compose(hr.preset_sources("demo-p2"), "demo")
            self.assertEqual(len(base), 2000)
            self.assertEqual(base[1000]["event_id"], "ms-evt-01001")

    # --- CLI: token file, base URL, log ----------------------------------------------------
    def test_cli_token_file_base_url_and_no_token_in_output(self):
        token = "tok-" + "s" * 30
        token_file = self.root / "ingest.token"
        token_file.write_text(token + "\n")
        bodies, callback = self.capture()
        with server(callback) as url:
            base_url = url[: -len("/api/v1/events")]
            out = self.root / "cli"
            code, stdout, stderr = self.run_cli(
                ["--source", f"dv={self.replay}", "--base-url", base_url + "/", "--output-root", out,
                 "--run-id", "monitor-run", "--token-file", token_file, "--loop", "--max-events", "5",
                 "--rate", "10000", "--progress-every", "2"])
        self.assertEqual(code, 0)
        self.assertEqual(len(bodies), 5)
        self.assertTrue(all(h == token for h, _ in bodies))
        summary = json.loads(stdout)
        self.assertEqual(summary["effective_run_id"], "monitor-run")
        self.assertEqual(summary["logical_events_attempted"], 5)
        self.assertEqual(len(stderr.strip().splitlines()), 2)
        for text in [stdout, stderr, (out / "run_report.json").read_text(), (out / "attempts.jsonl").read_text()]:
            self.assertNotIn(token, text)
        self.assertNotIn(str(self.root), (out / "run_report.json").read_text())

    def test_token_file_must_be_one_non_empty_line(self):
        for i, text in enumerate(["", "\n", "a\nb\n"]):
            path = self.root / f"t{i}"
            path.write_text(text)
            with self.assertRaises(ValueError):
                hr.read_token_file(path)

    def test_cli_rejects_shuffle_in_continuous_mode(self):
        with self.assertRaises(SystemExit):
            self.run_cli(["--replay", self.replay, "--url", "http://127.0.0.1:1/e", "--output-root",
                          self.root / "x", "--loop", "--max-events", "2", "--shuffle", "--dry-run"])


if __name__ == "__main__":
    unittest.main()
