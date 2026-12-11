import json
import unittest

from evaluation import monitor_live as ml

COLUMNS = ["sbytes", "proto", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd"]


def item(i, *, state="not_flagged", ftp=0, sbytes=None, proto="tcp"):
    value = None if ftp is None else ftp
    return {"event_id": f"evt-{i:05d}", "state": state, "received_at_ms": 0,
            "features": {"sbytes": i % 50 if sbytes is None else sbytes, "proto": proto,
                         "ct_flw_http_mthd": value, "is_ftp_login": value, "ct_ftp_cmd": value}}


def stream(n, switch=None, start=0, **kw):
    out = []
    for i in range(start, start + n):
        shifted = switch is not None and i >= switch
        out.append(item(i, ftp=None if shifted else 0, **kw))
    return out


class LiveMonitorTests(unittest.TestCase):
    def test_reference_only_from_not_flagged_then_windows(self):
        m = ml.LiveMonitor(COLUMNS, reference_size=20, window=10)
        items = [item(0, state="alert_brief_ready"), item(1, state="unscored")] + stream(45, start=2)
        reports = [r for r in (m.feed(x) for x in items) if r]
        self.assertEqual(m.warmup_skipped, {"alert_brief_ready": 1, "unscored": 1})
        self.assertEqual(m.reference_end_index, 21)
        self.assertEqual([r["start_index"] for r in reports], [22, 32])
        self.assertEqual(m.summary()["trailing_events_not_in_window"], 5)
        self.assertTrue(all(not r["missingness_alert"] for r in reports))

    def test_missingness_alert_and_persistent_psi(self):
        m = ml.LiveMonitor(COLUMNS, reference_size=20, window=10)
        items = [item(i, sbytes=i % 10) for i in range(30)] + [item(i, ftp=None, sbytes=10_000, proto="udp")
                                                                for i in range(30, 50)]
        reports = [r for r in (m.feed(x) for x in items) if r]
        self.assertEqual(reports[0]["missingness_alert"], [])
        self.assertEqual(set(reports[1]["missingness_alert"]), set(ml.FTP_HTTP))
        self.assertIn("sbytes", reports[1]["alarm_features"])
        self.assertEqual(reports[1]["persistent_alarm_features"], [])
        self.assertIn("sbytes", reports[2]["persistent_alarm_features"])

    def test_snapshot_restore_continues_like_single_pass(self):
        items = [item(0, state="unscored")] + [item(i, sbytes=i % 10) for i in range(1, 40)] + \
            [item(i, ftp=None, sbytes=10_000) for i in range(40, 70)]
        single = ml.LiveMonitor(COLUMNS, reference_size=20, window=10)
        for x in items:
            single.feed(x)
        for cut in (5, 21, 27, 45):
            first = ml.LiveMonitor(COLUMNS, reference_size=20, window=10)
            for x in items[:cut]:
                first.feed(x)
            snap = json.loads(json.dumps(first.snapshot()))
            resumed = ml.LiveMonitor.restore(snap)
            for x in items[cut:]:
                resumed.feed(x)
            self.assertEqual(resumed.summary(), single.summary(), cut)
        with self.assertRaises(ValueError):
            ml.LiveMonitor.restore({**snap, "snapshot_version": 0})

    def test_forbidden_feature_rejected(self):
        m = ml.LiveMonitor(COLUMNS, reference_size=2, window=2)
        bad = item(0)
        bad["features"]["Label"] = 1
        with self.assertRaises(ValueError):
            m.feed(bad)


class PollTests(unittest.TestCase):
    def test_poll_follows_cursor_and_waits_for_late_events(self):
        events = stream(30)
        visible = {"n": 12}

        def get_page(cursor):
            start = int(cursor or 0)
            page = events[start:min(start + 5, visible["n"])]
            nxt = start + len(page)
            more = nxt < visible["n"]
            visible["n"] = min(len(events), visible["n"] + 3)  # event mới tới giữa các lần poll
            return {"items": page, "next_cursor": str(nxt) if more else None}

        m = ml.LiveMonitor(COLUMNS, reference_size=10, window=10)
        result = ml.poll_run(get_page, m, expected=30, timeout=5, interval=0.0)
        self.assertTrue(result["complete"])
        self.assertEqual(m.seen, 30)
        self.assertEqual(len(m.windows), 2)

    def test_poll_times_out_incomplete(self):
        m = ml.LiveMonitor(COLUMNS, reference_size=10, window=10)
        result = ml.poll_run(lambda c: {"items": stream(3), "next_cursor": None}, m, expected=5, timeout=0.2,
                             interval=0.01)
        self.assertFalse(result["complete"])
        self.assertEqual(result["events_read"], 3)


class AcceptanceTests(unittest.TestCase):
    def test_feature_parity_detects_mismatch_and_missing(self):
        sent = [{"event_id": "a", "features": {"x": 1.0, "y": None}}, {"event_id": "b", "features": {"x": 2}},
                {"event_id": "c", "features": {"x": 3}}]
        read = {"a": {"y": None, "x": 1.0}, "b": {"x": 5}}
        p = ml.feature_parity(sent, read)
        self.assertEqual((p["compared"], p["mismatched"], p["missing"], p["passed"]), (2, 1, 1, False))
        self.assertTrue(ml.feature_parity(sent[:1], read)["passed"])

    def run_pair(self, switch):
        control = ml.LiveMonitor(COLUMNS, reference_size=500, window=250)
        for x in stream(2000):
            control.feed(x)
        shift = ml.LiveMonitor(COLUMNS, reference_size=500, window=250)
        for x in stream(2000, switch=switch):
            shift.feed(x)
        return ml.acceptance(control.summary(), shift.summary(), switch, True)

    def test_acceptance_on_clean_switch(self):
        acc = self.run_pair(1000)
        self.assertTrue(all(v for k, v in acc.items() if k != "details"), acc)
        self.assertEqual(acc["details"]["shift_windows_fully_after_switch"], [2, 3, 4, 5])
        self.assertEqual(acc["details"]["detection_latency_events_after_switch"], 250)

    def test_acceptance_flags_early_alert(self):
        control = ml.LiveMonitor(COLUMNS, reference_size=500, window=250)
        for x in stream(2000):
            control.feed(x)
        shift = ml.LiveMonitor(COLUMNS, reference_size=500, window=250)
        for x in stream(2000, switch=500):
            shift.feed(x)
        acc = ml.acceptance(control.summary(), shift.summary(), 1500, True)
        self.assertFalse(acc["A4_shift_first_alert_timely_not_early"])
        bad_control = {"windows": [{"window": 0, "missingness_alert": ["ct_ftp_cmd"]}]}
        self.assertFalse(ml.acceptance(bad_control, shift.summary(), 500, True)["A2_control_no_missingness_alert"])


if __name__ == "__main__":
    unittest.main()
