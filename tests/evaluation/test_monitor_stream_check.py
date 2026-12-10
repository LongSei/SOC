import json
import unittest

from evaluation import monitor_calibration as mc
from evaluation import monitor_live as ml
from evaluation import monitor_stream_check as sc

DV = sc.ROOT / "data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl"
MS = sc.ROOT / "data/fixtures/unsw-v2-monitor/shift/runtime/replay.jsonl"
COLUMNS = ["sbytes", "proto", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd"]


def item(i, *, state="not_flagged", ftp=0):
    return {"event_id": f"evt-{i:05d}", "state": state,
            "features": {"sbytes": i % 50, "proto": "tcp", "ct_flw_http_mthd": ftp, "is_ftp_login": ftp,
                         "ct_ftp_cmd": ftp}}


class LockedThresholdTests(unittest.TestCase):
    def test_threshold_is_the_locked_v3_value(self):
        doc = json.loads(mc.THRESHOLDS.read_text(encoding="utf-8"))
        self.assertEqual(sc.locked_missing_threshold(), doc["selected"]["missing_threshold"])
        self.assertEqual(sc.locked_missing_threshold(), 0.15)


class FixtureCompositionTests(unittest.TestCase):
    """Hồi quy S12: demo-val (đợt P2) rồi monitor-shift (1.000 event P1 rồi 1.000 event P2)."""

    @classmethod
    def setUpClass(cls):
        cls.dv, cls.ms = sc.load_events(DV), sc.load_events(MS)

    def test_s12_composition_has_capture_trace_shift_at_join(self):
        events = sc.compose([(self.dv, "dv"), (self.ms, "ms")], (1500, 2500))
        result = sc.capture_trace_preflight([e["features"] for e in events])
        self.assertFalse(result["ok"])
        first_bad = result["windows"][result["unexpected_alarm_windows"][0]]
        self.assertEqual(first_bad["first"], 1000)
        self.assertGreaterEqual(first_bad["statistic"], 0.85)
        self.assertTrue(all(not w["alarm"] for w in result["windows"] if w["last"] < 1000))
        # Phần P2 của monitor-shift (từ event 2000 của phiên) lại cùng mã hóa với reference.
        self.assertTrue(all(not w["alarm"] for w in result["windows"] if w["first"] >= 2000))

    def test_declared_encoding_shift_is_not_unexpected(self):
        events = sc.compose([(self.dv, "dv"), (self.ms, "ms")])
        result = sc.capture_trace_preflight([e["features"] for e in events], declared_shifts=[(1000, 2000)])
        self.assertTrue(result["ok"])
        self.assertTrue(any(w["alarm"] for w in result["windows"]))

    def test_same_period_composition_is_clean(self):
        events = sc.compose([(self.dv, "dv"), (self.ms[1000:], "ms"), (self.dv, "dv2")], (1500, 2500))
        self.assertEqual(len(events), 3000)
        self.assertEqual(len({e["event_id"] for e in events}), 3000)
        result = sc.capture_trace_preflight([e["features"] for e in events])
        self.assertTrue(result["ok"])
        self.assertLess(max(w["statistic"] for w in result["windows"]), result["threshold"])

    def test_live_monitor_reproduces_capture_trace_on_s12_stream(self):
        events = sc.compose([(self.dv, "dv"), (self.ms, "ms")], (1500, 2500))
        replay = sc.replay_monitor(events, [False] * len(events))
        alarms = [w for w in replay["windows"] if w["capture_trace"]]
        self.assertTrue(alarms)
        self.assertTrue(all(w["last"] >= 1000 and w["first"] < 2000 for w in alarms))
        clean = sc.compose([(self.dv, "dv"), (self.ms[1000:], "ms"), (self.dv, "dv2")], (1500, 2500))
        replay_clean = sc.replay_monitor(clean, [False] * len(clean))
        self.assertFalse(any(w["capture_trace"] for w in replay_clean["windows"]))


class PreflightMatchesLiveMonitorTests(unittest.TestCase):
    def test_same_windows_and_statistic_as_live_monitor(self):
        items = [item(0, state="brief_ready"), item(1, state="brief_failed")]
        items += [item(i, ftp=None if i % 7 == 0 else 0) for i in range(2, 30)]
        items += [item(i, ftp=None) for i in range(30, 52)]
        monitor = ml.LiveMonitor(COLUMNS, reference_size=20, window=10, thresholds=mc.load_thresholds())
        for x in items:
            monitor.feed(x)
        result = sc.capture_trace_preflight([x["features"] for x in items],
                                            not_flagged=[x["state"] == "not_flagged" for x in items],
                                            reference_size=20, window=10)
        self.assertEqual(result["reference_end_index"], monitor.reference_end_index)
        self.assertEqual(len(result["windows"]), len(monitor.windows))
        for mine, live in zip(result["windows"], monitor.windows):
            self.assertEqual((mine["first"], mine["last"]), (live["start_index"], live["end_index"]))
            self.assertAlmostEqual(mine["statistic"], live["v3"]["capture_trace_statistic"], places=6)
            self.assertEqual(mine["alarm"], live["v3"]["capture_trace_alarm"])
        self.assertTrue(result["windows"][-1]["alarm"])

    def test_not_enough_reference_is_not_ok(self):
        result = sc.capture_trace_preflight([item(i)["features"] for i in range(5)], reference_size=20, window=10)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["reference_end_index"])


class ComposeTests(unittest.TestCase):
    def test_prefix_and_ttl_segment_with_clamp(self):
        rows = [{"event_id": f"evt-{i}", "features": {"sttl": 0 if i == 1 else 31, "dttl": None}} for i in range(4)]
        events = sc.compose([(rows, "a"), (rows[:1], "b")], (1, 3), -1)
        self.assertEqual([e["event_id"] for e in events], ["a-evt-0", "a-evt-1", "a-evt-2", "a-evt-3", "b-evt-0"])
        self.assertEqual([e["features"]["sttl"] for e in events], [31, 0, 30, 31, 31])
        self.assertTrue(all(e["features"]["dttl"] is None for e in events))
        self.assertEqual(rows[2]["features"]["sttl"], 31)

    def test_parse_source(self):
        self.assertEqual(sc.parse_source("a/b.jsonl:1000:"), (sc.Path("a/b.jsonl"), 1000, None))
        self.assertEqual(sc.parse_source("a/b.jsonl:0:250"), (sc.Path("a/b.jsonl"), 0, 250))
        self.assertEqual(sc.parse_source("a/b.jsonl"), (sc.Path("a/b.jsonl"), None, None))


if __name__ == "__main__":
    unittest.main()
