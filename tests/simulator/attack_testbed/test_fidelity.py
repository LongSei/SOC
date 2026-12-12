"""Unit test fidelity: so feature trích với CSV gốc giả lập."""
import unittest

from simulator.attack_testbed.features import build_records
from simulator.attack_testbed.fidelity import check_fidelity


ARGUS = [{"stime": "100.0", "ltime": "101.0", "saddr": "10.77.1.3",
          "sport": "40000", "daddr": "10.77.1.2", "dport": "80", "proto": "tcp",
          "state": "FIN", "dur": "1.0", "sbytes": "500", "dbytes": "800",
          "sttl": "64", "dttl": "63", "sloss": "0", "dloss": "0", "sload": "4000",
          "dload": "6400", "spkts": "6", "dpkts": "8", "swin": "255",
          "dwin": "255", "stcpb": "123", "dtcpb": "456", "smeansz": "83",
          "dmeansz": "100", "sjit": "1.2", "djit": "0.9", "sintpkt": "20.0",
          "dintpkt": "15.0", "tcprtt": "0.002", "synack": "0.001",
          "ackdat": "0.001"}]
CONN = [{"id.orig_h": "10.77.1.3", "id.orig_p": "40000", "id.resp_h": "10.77.1.2",
         "id.resp_p": "80", "proto": "tcp", "service": "http"}]


class TestFidelity(unittest.TestCase):
    def _records(self):
        return build_records(ARGUS, CONN, [], [])[0]

    def test_exact_match_passes(self):
        records = self._records()
        f = records[0]["features"]
        # CSV gốc "khớp" với giá trị trích.
        reference = {("10.77.1.3", 40000, "10.77.1.2", 80, 100.0): {
            "srcip": "10.77.1.3", "sport": "40000", "dstip": "10.77.1.2",
            "dsport": "80", "stime": "100.0",
            **{k: str(v) for k, v in f.items()}}}
        per_feature, matched, unmatched = check_fidelity.compare(records, reference)
        self.assertEqual(matched, 1)
        report = check_fidelity.summarize(per_feature, matched, unmatched,
                                          {"core_exact_fraction_min": 0.9,
                                           "min_matched_flows": 1})
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["core_features_failing"], [])

    def test_core_deviation_fails(self):
        records = self._records()
        f = dict(records[0]["features"])
        f["sbytes"] = 999999   # lệch lớn so với giá trị trích (500)
        f["dbytes"] = 999999
        reference = {("10.77.1.3", 40000, "10.77.1.2", 80, 100.0): {
            "srcip": "10.77.1.3", "sport": "40000", "dstip": "10.77.1.2",
            "dsport": "80", "stime": "100.0",
            **{k: str(v) for k, v in f.items()}}}
        per_feature, matched, unmatched = check_fidelity.compare(records, reference)
        report = check_fidelity.summarize(per_feature, matched, unmatched,
                                          {"core_exact_fraction_min": 0.9,
                                           "min_matched_flows": 1})
        self.assertIn("sbytes", report["core_features_failing"])
        self.assertEqual(report["verdict"], "fail")

    def test_hard_feature_not_blocking(self):
        records = self._records()
        f = dict(records[0]["features"])
        f["stcpb"] = 999999    # feature khó tái tạo, lệch không chặn verdict
        reference = {("10.77.1.3", 40000, "10.77.1.2", 80, 100.0): {
            "srcip": "10.77.1.3", "sport": "40000", "dstip": "10.77.1.2",
            "dsport": "80", "stime": "100.0",
            **{k: str(v) for k, v in f.items()}}}
        per_feature, matched, unmatched = check_fidelity.compare(records, reference)
        report = check_fidelity.summarize(per_feature, matched, unmatched,
                                          {"core_exact_fraction_min": 0.9,
                                           "min_matched_flows": 1})
        self.assertNotIn("stcpb", report["core_features_failing"])
        self.assertTrue(report["per_feature"]["stcpb"]["hard_to_reproduce"])


if __name__ == "__main__":
    unittest.main()
