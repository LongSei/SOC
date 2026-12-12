"""Test đo độ trung thực testbed (protocol attack-testbed-fidelity.v1)."""
import json
import tempfile
import unittest
from pathlib import Path

from simulator.attack_testbed.features import FEATURE_COLUMNS
from simulator.attack_testbed.fidelity.testbed_fidelity import evaluate

ROOT = Path(__file__).resolve().parents[3]
REFERENCE = ROOT / "evaluation/reports/v1.0.0-A-online-monitor/reference/train-reference.json"


def _features(**over):
    feats = {name: 0 for name in FEATURE_COLUMNS}
    feats.update({"proto": "tcp", "state": "FIN", "service": "http", "swin": 255, "dwin": 255,
                  "stcpb": 12345, "dtcpb": 67890, "synack": 0.0005, "ct_flw_http_mthd": 1,
                  "is_ftp_login": None, "ct_ftp_cmd": None})
    feats.update(over)
    return feats


class TestTestbedFidelity(unittest.TestCase):
    def test_suspect_checks(self):
        events = [
            {"event_id": "e1", "features": _features()},
            {"event_id": "e2", "features": _features(swin=262140, stcpb=1, service="-", synack=0.4)},
            {"event_id": "e3", "features": _features(state="RST", service="-", synack=0.4)},
        ]
        truth = [
            {"event_id": "e1", "is_attack": 0, "srcip": "10.77.1.3", "sport": 49153,
             "dstip": "10.77.1.1", "dsport": 80, "source_stime": 1.0},
            {"event_id": "e2", "is_attack": 0, "srcip": "10.77.1.3", "sport": 49154,
             "dstip": "10.77.1.1", "dsport": 80, "source_stime": 20.0},
            {"event_id": "e3", "is_attack": 1, "srcip": "10.77.1.6", "sport": 50000,
             "dstip": "10.77.1.2", "dsport": 80, "source_stime": 20.0},
        ]
        conn = [
            {"id.orig_h": "10.77.1.3", "id.orig_p": 49154, "id.resp_h": "10.77.1.1",
             "id.resp_p": 80, "proto": "tcp", "service": "http", "history": "ShAD", "ts": 20.0},
            {"id.orig_h": "10.77.1.3", "id.orig_p": 49154, "id.resp_h": "10.77.1.1",
             "id.resp_p": 80, "proto": "tcp", "history": "F", "ts": 50.0},
        ]
        argus = ("stime,saddr,sport,daddr,dport,proto\n"
                 "20.0,10.77.1.3,49154,10.77.1.1,80,6\n")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "replay.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
            (tmp / "gt.jsonl").write_text("".join(json.dumps(t) + "\n" for t in truth))
            (tmp / "conn.log").write_text("".join(json.dumps(c) + "\n" for c in conn))
            (tmp / "argus.csv").write_text(argus)
            report = evaluate(tmp / "replay.jsonl", tmp / "gt.jsonl", REFERENCE,
                              tmp / "argus.csv", tmp / "conn.log")
        sus = report["suspects"]
        self.assertAlmostEqual(sus["S1_swin_dwin"]["share"], 1 / 3)
        self.assertEqual(sus["S2_stcpb_dtcpb"]["stcpb_le_1"], 1)
        self.assertEqual(sus["S3_flow_merge"]["zeek_tuples_split_into_fragments"], 1)
        self.assertEqual(sus["S3_flow_merge"]["zeek_tuples_with_gt1_syn_conn"], 0)
        self.assertEqual(sus["S5_service_join"]["service_lost"], 1)
        timing = sus["S4_timing_ct"]["background"]
        self.assertEqual(timing["synack_median_pre_attack"], 0.0005)
        self.assertFalse(sus["S4_timing_ct"]["pass"])
        self.assertEqual(report["summary"]["features"], 43)
        self.assertIn("psi_background", report["per_feature"]["swin"])


if __name__ == "__main__":
    unittest.main()
