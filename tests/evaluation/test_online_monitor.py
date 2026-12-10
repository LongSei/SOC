import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from evaluation import online_monitor as om
from evaluation.drift import Reference
from simulator.events import canonical_bytes, load_replay

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl"


def train_frame(n=4000, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "proto": rng.choice(["tcp", "udp", "arp"], n, p=[0.6, 0.3, 0.1]),
        "sbytes": rng.integers(0, 5000, n).astype(float),
        "dbytes": rng.exponential(300, n),
        "ct_flw_http_mthd": np.where(rng.random(n) < 0.5, np.nan, rng.integers(0, 3, n)),
    })


class ReferenceTests(unittest.TestCase):
    def test_bins_and_expected_match_offline_drift_reference_and_survive_json(self):
        train = train_frame()
        frozen = om.FrozenReference(json.loads(json.dumps(om.FrozenReference.build(train).data)))
        offline = Reference(train)
        for col in train.columns:
            np.testing.assert_allclose(frozen.expected[col], offline.expected[col])
            np.testing.assert_allclose(frozen.distribution(train[col].iloc[:300], col),
                                       offline.distribution(train[col].iloc[:300], col))
        self.assertAlmostEqual(frozen.train_missing_rate["ct_flw_http_mthd"], float(train.ct_flw_http_mthd.isna().mean()), 5)

    def test_windows_ok_on_same_distribution_alarm_on_scaled_and_skip_sparse_missingness(self):
        train = train_frame()
        ref = om.FrozenReference.build(train)
        same = om.drift_windows(train_frame(1000, seed=1), ref)
        self.assertEqual([w["status"] for w in same], ["ok"] * 4)
        shifted = train_frame(1000, seed=2)
        shifted["sbytes"] *= 20
        windows = om.drift_windows(shifted, ref)
        self.assertTrue(all(w["status"] == "alarm" and "sbytes" in w["alarm_features"] for w in windows))
        sparse = train_frame(250, seed=3)
        sparse.loc[sparse.index[:200], "ct_flw_http_mthd"] = np.nan
        sparse["proto"] = None
        w = om.drift_windows(sparse, ref)[0]
        self.assertIn("ct_flw_http_mthd", w["skipped_low_observed"])
        self.assertIn("proto", w["data_quality_columns"])

    def test_missingness_step_against_previous_window(self):
        ref = om.FrozenReference.build(train_frame())
        frame = train_frame(500, seed=4)
        frame.loc[frame.index[250:], "ct_flw_http_mthd"] = np.nan
        windows = om.drift_windows(frame, ref)
        self.assertEqual(windows[0]["missingness_shift"], [])
        self.assertEqual(windows[1]["missingness_shift"], ["ct_flw_http_mthd"])


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.events, _, _ = load_replay(DEMO)

    def test_shift_cohort_scales_columns_changes_run_and_stays_loadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "s"
            om.shift_cohort(DEMO, out, "shift-run")
            shifted, manifest, _ = load_replay(out / "runtime/replay.jsonl")
            self.assertEqual(manifest["run_id"], "shift-run")
            for a, b in zip(self.events, shifted):
                self.assertEqual(b["event_id"], a["event_id"])
                for col in om.SHIFT_COLUMNS:
                    self.assertEqual(b["features"][col], a["features"][col] * om.SHIFT_FACTOR)
                self.assertEqual(b["features"]["proto"], a["features"]["proto"])
            with self.assertRaises(FileExistsError):
                om.shift_cohort(DEMO, out, "again")

    def test_accepted_events_keeps_2xx_in_order_and_rejects_payload_mismatch(self):
        events = self.events[:3]
        sha = [hashlib.sha256(canonical_bytes(e)).hexdigest() for e in events]
        report = {"events": [{"run_id": e["run_id"], "event_id": e["event_id"], "payload_sha256": h, "http_status": s}
                             for e, h, s in zip(events, sha, (200, 422, 201))]}
        self.assertEqual([e["event_id"] for e in om.accepted_events(events, report)],
                         [events[0]["event_id"], events[2]["event_id"]])
        report["events"][0]["payload_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            om.accepted_events(events, report)

    def test_monitor_input_refuses_label_fields(self):
        event = json.loads(json.dumps(self.events[0]))
        event["features"]["label"] = 1
        with self.assertRaises(ValueError):
            om.feature_frame([event], ["proto"])


class ParityShadowEvaluatorTests(unittest.TestCase):
    def ok(self, score, binary):
        return {"status": "success", "score": score, "binary_prediction": binary}

    def test_parity(self):
        served = [self.ok(0.9, 1), self.ok(0.1, 0), {"status": "error"}, None]
        self.assertTrue(om.parity(served, [self.ok(0.9, 1), self.ok(0.1, 0), {"status": "error"}, {}])["passed"])
        bad = om.parity(served, [self.ok(0.9 + 1e-6, 1), self.ok(0.1, 1), {}, {}])
        self.assertFalse(bad["passed"])
        self.assertEqual(bad["binary_mismatch"], 1)
        self.assertFalse(om.parity([None], [{}])["passed"])

    def test_shadow_table_and_rank_correlation(self):
        served = [self.ok(0.9, 1), self.ok(0.8, 1), self.ok(0.2, 0), self.ok(0.1, 0)]
        cand = [self.ok(0.7, 1), self.ok(0.3, 0), self.ok(0.6, 1), self.ok(0.05, 0)]
        s = om.shadow(served, cand)
        self.assertEqual(s["agreement"], {"both_flag": 1, "production_only": 1, "candidate_only": 1, "neither": 1})
        self.assertEqual((s["production_flagged"], s["candidate_flagged"], s["agreement_rate"]), (2, 2, 0.5))
        self.assertIsNotNone(s["spearman_score"])

    def test_confusion_counts_missing_prediction_as_negative_without_shrinking_denominator(self):
        labels = {"a": 1, "b": 1, "c": 0, "d": 0}
        m = om.confusion(labels, {"a": 1, "b": None, "c": 1})
        self.assertEqual((m["events"], m["tp"], m["fn"], m["fp"], m["tn"]), (4, 1, 1, 1, 1))
        self.assertEqual(m["no_prediction_counted_as_negative"], 2)
        self.assertEqual((m["precision"], m["recall"]), (0.5, 0.5))

    def test_operational_kpis(self):
        traces = [{"state": "not_flagged", "prediction": {"status": "success"}},
                  {"state": "brief_ready", "prediction": {"status": "success"}},
                  {"state": "unscored", "prediction": {"status": "error"}},
                  {"state": "not_flagged", "prediction": {"status": "error"}}]
        alerts = [{"alert_id": "x", "priority": "Medium", "brief_status": "ready", "created_at_ms": 1000},
                  {"alert_id": "y", "priority": "Unscored", "brief_status": "failed", "created_at_ms": 1000}]
        k = om.operational_kpis(4, traces, alerts, {"x": 4000, "y": None}, {"x": ["acknowledge", "false_positive"]})
        self.assertEqual(k["prediction_error_but_not_flagged"], 1)
        self.assertEqual((k["unscored_rate"], k["flag_rate"], k["brief_failure_rate"]), (0.25, 0.25, 0.5))
        self.assertEqual(k["time_to_first_action_ms"], {"n": 1, "median": 3000, "p90": 3000})
        self.assertEqual(k["analyst_false_positive_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()


class SummaryTests(unittest.TestCase):
    def test_summary_renders_both_cohorts_and_comparison(self):
        ref = om.FrozenReference.build(train_frame())
        frame = train_frame(500, seed=5)
        shifted = frame.copy()
        shifted["sbytes"] *= 20
        kpis = om.operational_kpis(0, [], [], {}, {})
        cohort = lambda f, run: {"run_id": run, "sent": 500, "accepted": 500, "kpis": kpis,
                                 "drift_windows": om.drift_windows(f, ref), "parity": {"passed": True},
                                 "shadow": {"status": "candidate_unavailable"}}
        report = {"commit": "abc", "production": {"model_version": "p", "threshold": 0.85},
                  "candidate": {"status": "candidate_unavailable"},
                  "cohorts": {"demo": {**cohort(frame, "d"), "evaluation": {"production_served": {"tp": 1}}},
                              "shifted": cohort(shifted, "s")},
                  "acceptance": {"x": True}}
        text = om.summary_markdown(report)
        self.assertIn("## Cohort `shifted`", text)
        self.assertIn("demo so với shifted", text)
        self.assertNotIn("\u2014", text)
