"""Unit test build_events: Event đúng contract, nhãn chỉ ở ground truth."""
import unittest

from simulator.attack_testbed import build_events
from simulator.attack_testbed.features import FEATURE_COLUMNS

# Nền tối thiểu: hai record giả với join_key + features đủ 43 cột.
def make_record(src, stime, dsport):
    features = {name: 0 for name in FEATURE_COLUMNS}
    features["proto"] = "tcp"
    features["state"] = "FIN"
    features["service"] = "-"
    features["ct_flw_http_mthd"] = None
    features["is_ftp_login"] = None
    features["ct_ftp_cmd"] = None
    return {"features": features,
            "join_key": {"srcip": src, "sport": 40000, "dstip": "10.77.1.2",
                         "dsport": dsport, "stime": stime}}


RULES = [
    {"src": "10.77.1.6", "stime_from": 10.0, "stime_to": 39.9,
     "scenario": "port_scan", "attacker": True},
    {"src": "10.77.1.6", "stime_from": 40.0, "stime_to": None,
     "scenario": "syn_flood", "attacker": True},
]


class TestBuildEvents(unittest.TestCase):
    def setUp(self):
        self.records = [
            make_record("10.77.1.3", 5.0, 80),     # benign client
            make_record("10.77.1.6", 15.0, 22),    # attacker scan window
            make_record("10.77.1.6", 50.0, 80),    # attacker flood window
        ]
        self.events, self.gt = build_events.build(
            self.records, "testbed-run-1", "2026-12-12T00:00:00Z", RULES)

    def test_event_contract_fields(self):
        for event in self.events:
            self.assertEqual(set(event),
                             {"run_id", "event_id", "schema_version",
                              "replay_timestamp", "features"})
            self.assertEqual(event["schema_version"], "1.0.0")
            self.assertEqual(set(event["features"]), set(FEATURE_COLUMNS))

    def test_no_labels_in_event(self):
        for event in self.events:
            for banned in ("label", "attack_cat", "srcip", "dstip", "scenario",
                           "is_attack", "stime"):
                self.assertNotIn(banned, event)
                self.assertNotIn(banned, event["features"])

    def test_ground_truth_separate_and_labeled(self):
        by_id = {g["event_id"]: g for g in self.gt}
        self.assertEqual(len(by_id), 3)
        scenarios = sorted(g["scenario"] for g in self.gt)
        self.assertEqual(scenarios, ["benign", "port_scan", "syn_flood"])
        attacks = sum(g["is_attack"] for g in self.gt)
        self.assertEqual(attacks, 2)

    def test_timestamps_monotonic_tz(self):
        stamps = [e["replay_timestamp"] for e in self.events]
        self.assertEqual(stamps, sorted(stamps))
        for s in stamps:
            self.assertTrue(s.endswith("Z"))

    def test_rejects_label_in_features(self):
        bad = make_record("10.77.1.3", 5.0, 80)
        bad["features"]["label"] = 1
        with self.assertRaises(ValueError):
            build_events.build([bad], "r", "2026-12-12T00:00:00Z", RULES)


if __name__ == "__main__":
    unittest.main()
