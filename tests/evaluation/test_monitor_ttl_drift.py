import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from evaluation import monitor_live as ml
from evaluation import monitor_ttl_drift as mtd

ROOT = Path(__file__).resolve().parents[2]


def ttl_frame(n, seed=0, *, attack_share=0.05):
    """Luồng giả kiểu testbed: benign (FIN/CON, 31/29/0), INT 60/0/0, attack INT 254/0/2 và FIN 254/252/1."""
    rng = np.random.default_rng(seed)
    kind = rng.choice(4, size=n, p=[0.90 - attack_share, 0.05, attack_share / 2, 0.05 + attack_share / 2])
    table = {0: ("FIN", 31, 29, 0), 1: ("INT", 60, 0, 0), 2: ("INT", 254, 0, 2), 3: ("FIN", 254, 252, 1)}
    rows = [table[int(k)] for k in kind]
    return pd.DataFrame(rows, columns=["state", "sttl", "dttl", "ct_state_ttl"]).astype(
        {"sttl": float, "dttl": float, "ct_state_ttl": float})


def config_for(train, thresholds):
    return {"support": mtd.Support(mtd.build_support(train)), "thresholds": thresholds, "thresholds_file": "x"}


THRESHOLDS = {"features": {
    "hi_ttl_share": {"direction": "lower", "threshold": None},
    "oos_triple": {"direction": "upper", "threshold": 0.05},
    "oos_state_triple": {"direction": "upper", "threshold": 0.03},
    "psi_sttl": {"direction": "upper", "threshold": 1.0},
    "psi_dttl": {"direction": "upper", "threshold": 1.0},
    "flagged_in_support": {"direction": "lower", "threshold": 0.5}}}


class SupportAndFeatureTests(unittest.TestCase):
    def setUp(self):
        self.train = ttl_frame(5000, 1)
        self.support = mtd.Support(mtd.build_support(self.train))
        self.reference = mtd.ttl_reference(ttl_frame(500, 2))

    def test_support_keys_and_min_count(self):
        doc = mtd.build_support(self.train)
        self.assertIn("31|29|0", doc["triple_counts"])
        self.assertIn("INT|60|0|0", doc["state_triple_counts"])
        rare = pd.concat([self.train, pd.DataFrame([("FIN", 30.0, 28.0, 0.0)] * 3, columns=self.train.columns)])
        support = mtd.Support(mtd.build_support(rare))
        self.assertNotIn("30|28|0", support.triples)  # 3 < min_count 10
        self.assertEqual(mtd.triple_keys(pd.DataFrame({"sttl": [31], "dttl": [None], "ct_state_ttl": [0]})).iloc[0],
                         "31|nan|0")

    def test_null_window_quiet(self):
        w = ttl_frame(250, 3)
        flagged = (w["sttl"] == 254).to_numpy()
        f = mtd.window_features(w, self.support, self.reference, flagged)
        self.assertEqual(f["oos_triple"], 0.0)
        self.assertEqual(f["oos_state_triple"], 0.0)
        self.assertEqual(f["flagged_in_support"], 1.0)
        self.assertFalse(mtd.evaluate(f, THRESHOLDS)["alarm"])

    def test_hop_shift_full_alarms(self):
        w = ttl_frame(250, 4)
        flagged = (w["sttl"] == 254).to_numpy()
        shifted = mtd.perturb(w, "hop", -1, 1.0, np.random.default_rng(0))
        f = mtd.window_features(shifted, self.support, self.reference, flagged)
        self.assertEqual(f["oos_triple"], 1.0)
        self.assertEqual(f["hi_ttl_share"], 0.0)
        self.assertGreater(f["psi_sttl"], 1.0)
        self.assertEqual(f["flagged_in_support"], 0.0)
        e = mtd.evaluate(f, THRESHOLDS)
        self.assertTrue(e["alarm"])
        self.assertIn("oos_triple", e["features"])

    def test_benign_ttl_caught_by_state_triple(self):
        w = ttl_frame(250, 5)
        swapped = mtd.perturb(w, "benign", 0, 1.0, np.random.default_rng(0))
        self.assertTrue((swapped["sttl"] == 31).all() and (swapped["ct_state_ttl"] == 0).all())
        self.assertTrue((swapped["state"] == w["state"]).all())
        f = mtd.window_features(swapped, self.support, self.reference, np.zeros(250, dtype=bool))
        self.assertEqual(f["oos_triple"], 0.0)
        self.assertGreater(f["oos_state_triple"], 0.03)  # INT|31|29|0 chưa từng thấy
        self.assertIsNone(f["flagged_in_support"])
        e = mtd.evaluate(f, THRESHOLDS)
        self.assertIn("oos_state_triple", e["features"])
        self.assertNotIn("oos_triple", e["features"])
        self.assertIn("flagged_in_support", e["insufficient"])
        self.assertNotIn("oos_state_triple", mtd.evaluate(f, THRESHOLDS, mtd.LISTED)["features"])

    def test_perturb_fraction_clip_and_missing(self):
        w = pd.DataFrame({"state": ["FIN"] * 4, "sttl": [0.0, 31.0, np.nan, 254.0], "dttl": [0.0, 29.0, 29.0, 252.0],
                          "ct_state_ttl": [0.0, 0.0, 0.0, 1.0]})
        out = mtd.perturb(w, "hop", -2, 1.0, np.random.default_rng(0))
        self.assertEqual(out["sttl"].iloc[0], 0.0)
        self.assertTrue(np.isnan(out["sttl"].iloc[2]))
        self.assertEqual(out["sttl"].iloc[3], 252.0)
        self.assertEqual(list(out["ct_state_ttl"]), [0.0, 0.0, 0.0, 1.0])
        big = ttl_frame(4000, 6)
        part = mtd.perturb(big, "hop", -1, 0.2, np.random.default_rng(1))
        changed = float((part["sttl"] != big["sttl"]).mean())
        self.assertAlmostEqual(changed, 0.2, delta=0.03)
        names = [p[0] for p in mtd.perturbations()]
        self.assertIn("hop_-1@1", names)
        self.assertIn("benign_ttl@0.2", names)


class LockingTests(unittest.TestCase):
    def test_lock_rules(self):
        null = [{"hi_ttl_share": 0.02 + 0.001 * i, "oos_triple": 0.004 if i == 0 else 0.0, "oos_state_triple": 0.016,
                 "psi_sttl": 0.3, "psi_dttl": 2.0, "flagged_in_support": None if i % 2 else 0.9} for i in range(10)]
        th = mtd.lock_thresholds(null)["features"]
        self.assertEqual(th["oos_triple"]["threshold"], 0.02)      # sàn 0,02
        self.assertEqual(th["oos_state_triple"]["threshold"], 0.025)  # 1,5 x 0,016 = 0,024 -> 0,025
        self.assertEqual(th["psi_sttl"]["threshold"], 0.5)          # sàn 0,5
        self.assertEqual(th["psi_dttl"]["threshold"], 3.0)          # 1,5 x 2,0
        self.assertEqual(th["hi_ttl_share"]["threshold"], 0.01)     # <= E/2 = 0,01
        self.assertEqual(th["flagged_in_support"]["threshold"], 0.65)  # E - 0,25
        self.assertEqual(th["flagged_in_support"]["null_windows_with_value"], 5)

    def test_disabled_when_null_has_zero_or_no_room(self):
        null = [{"hi_ttl_share": 0.0, "oos_triple": 0.0, "oos_state_triple": 0.0, "psi_sttl": 19.0,
                 "psi_dttl": 0.1, "flagged_in_support": 0.2}]
        th = mtd.lock_thresholds(null)["features"]
        self.assertIsNone(th["hi_ttl_share"]["threshold"])
        self.assertIsNone(th["psi_sttl"]["threshold"])
        self.assertIsNone(th["flagged_in_support"]["threshold"])
        f = {"hi_ttl_share": 0.0, "oos_triple": 0.0, "oos_state_triple": 0.0, "psi_sttl": 50.0, "psi_dttl": 0.1,
             "flagged_in_support": 0.0}
        self.assertFalse(mtd.evaluate(f, {"features": th})["alarm"])


class IntegrationTests(unittest.TestCase):
    def test_offline_windows_reference_then_windows(self):
        train = ttl_frame(5000, 7)
        frame = pd.concat([ttl_frame(610, 8), mtd.perturb(ttl_frame(250, 9), "hop", -1, 1.0,
                                                          np.random.default_rng(0))], ignore_index=True)
        nf = np.ones(len(frame), dtype=bool)
        nf[:10] = False
        out = mtd.offline_windows(frame, nf, ~nf, config_for(train, THRESHOLDS), reference_size=500, window=100)
        self.assertEqual(out["reference_end_index"], 509)
        self.assertEqual([w["start_index"] for w in out["windows"]], [510, 610, 710])
        self.assertEqual([w["alarm"] for w in out["windows"]], [False, True, True])
        self.assertIn("oos_triple", out["windows"][1]["features"])
        short = mtd.offline_windows(frame.iloc[:100], nf[:100], ~nf[:100], config_for(train, THRESHOLDS))
        self.assertFalse(short["reference_ready"])

    def test_live_monitor_ttl_block_separate_from_v2(self):
        train = ttl_frame(5000, 10)
        cfg = config_for(train, THRESHOLDS)
        cols = ["sbytes", "state", "sttl", "dttl", "ct_state_ttl", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd"]

        def items(frame, start, shift=0):
            out = []
            for i, r in enumerate(frame.itertuples(index=False)):
                feats = {"sbytes": i % 50, "state": r.state, "sttl": r.sttl + shift if r.sttl else r.sttl,
                         "dttl": r.dttl, "ct_state_ttl": r.ct_state_ttl, "ct_flw_http_mthd": 0, "is_ftp_login": 0,
                         "ct_ftp_cmd": 0}
                state = "brief_ready" if r.sttl == 254 else "not_flagged"
                out.append({"event_id": f"e{start + i}", "state": state, "features": feats})
            return out

        stream = items(ttl_frame(800, 11), 0) + items(ttl_frame(200, 12), 800, shift=-1)
        with_ttl = ml.LiveMonitor(cols, reference_size=400, window=200, ttl=cfg)
        without = ml.LiveMonitor(cols, reference_size=400, window=200)
        a = [r for r in (with_ttl.feed(x) for x in stream) if r]
        b = [r for r in (without.feed(json.loads(json.dumps(x))) for x in stream) if r]
        self.assertTrue(all("ttl_drift" in r for r in a))
        self.assertTrue(all("ttl_drift" not in r for r in b))
        for x, y in zip(a, b):
            self.assertEqual({k: v for k, v in x.items() if k != "ttl_drift"}, y)
        self.assertFalse(a[0]["ttl_drift"]["alarm"])
        self.assertTrue(a[-1]["ttl_drift"]["alarm"])
        self.assertIsNone(ml.LiveMonitor(["sbytes"], ttl=cfg).ttl)  # thiếu cột TTL thì tắt kênh

    def test_is_flagged_states(self):
        self.assertTrue(ml.is_flagged("brief_ready"))
        self.assertTrue(ml.is_flagged("internal_error"))
        for s in ("not_flagged", "processing", "unscored", None):
            self.assertFalse(ml.is_flagged(s))

    def test_ttl_shift_cohort_copy(self):
        from simulator.events import load_replay

        src = ROOT / "data/fixtures/unsw-v2-monitor/control/runtime/replay.jsonl"
        with tempfile.TemporaryDirectory() as tmp:
            info = mtd.ttl_shift_cohort(src, Path(tmp) / "c", "ttl-run", start_index=1000, shift=-1)
            events, manifest, _ = load_replay(Path(tmp) / "c/runtime/replay.jsonl")
        original, _, _ = load_replay(src)
        self.assertEqual(info["switch_event_index"], 1000)
        self.assertEqual(manifest["run_id"], "ttl-run")
        self.assertTrue(all(e["run_id"] == "ttl-run" for e in events))
        for i in (0, 999, 1000, 1999):
            o, n = original[i]["features"], events[i]["features"]
            expect = o["sttl"] if i < 1000 else max(0, o["sttl"] - 1)
            self.assertEqual(n["sttl"], expect)
            self.assertEqual(n["ct_state_ttl"], o["ct_state_ttl"])
            self.assertEqual(n["sbytes"], o["sbytes"])

    def test_live_config_absent_returns_none(self):
        self.assertIsNone(mtd.load_live_config(Path("/nonexistent/t.json"), Path("/nonexistent/s.json")))


if __name__ == "__main__":
    unittest.main()
