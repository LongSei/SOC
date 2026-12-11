import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from evaluation import monitor_calibration as mc
from evaluation import monitor_live as ml
from evaluation import online_pipeline as op

COLUMNS = ["sbytes", "dbytes", "proto", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd"]


def frame(n, seed=0, *, ftp=0.0, scale=1.0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"sbytes": rng.lognormal(5, 1, n) * scale, "dbytes": rng.lognormal(6, 1, n) * scale,
                         "proto": rng.choice(["tcp", "udp"], n),
                         "ct_flw_http_mthd": [ftp] * n, "is_ftp_login": [ftp] * n, "ct_ftp_cmd": [ftp] * n})


class StatsTests(unittest.TestCase):
    def test_wilson_and_smallest_passing(self):
        w = mc.wilson(0, 40)
        self.assertEqual(w["rate"], 0.0)
        self.assertLess(w["high"], 0.1)
        self.assertGreater(w["high"], 0.0)
        self.assertIsNone(mc.wilson(0, 0)["rate"])
        values = [0.1] * 95 + [1.0] * 5
        self.assertEqual(mc.smallest_passing([0.25, 0.5, 1.0, 1.05], values, 0.05), 0.25)
        self.assertEqual(mc.smallest_passing([0.25, 0.5, 1.0, 1.05], values, 0.03), 1.05)
        self.assertIsNone(mc.smallest_passing([0.25], [1.0] * 10, 0.03))

    def test_cluster_bootstrap_bounds(self):
        b = mc.cluster_bootstrap([True, False, False, False] * 10, [i // 4 for i in range(40)], reps=200)
        self.assertLessEqual(b["low"], 0.25)
        self.assertGreaterEqual(b["high"], 0.25)
        self.assertEqual(b["clusters"], 10)

    def test_build_runs_skips_flagged_in_reference(self):
        nf = np.ones(40, dtype=bool)
        nf[1] = False
        runs, dropped = mc.build_runs(nf, reference_size=5, window=3, windows_per_run=2)
        self.assertEqual(list(runs[0]["reference"]), [0, 2, 3, 4, 5])
        self.assertEqual(runs[0]["warmup_flagged"], 1)
        self.assertEqual(list(runs[0]["windows"][0]), [6, 7, 8])
        self.assertEqual(runs[1]["start"], 12)
        self.assertEqual(len(runs), 3)
        self.assertEqual(dropped, 6)


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.ref = mc.reference_state(frame(500, 1))
        self.th = {"variant": "all/global", "drift_threshold": 0.5, "scales": None, "missing_threshold": 0.1,
                   "dq_step": 0.2}

    def test_null_quiet_and_scaled_bytes_alarm_drift_only(self):
        quiet = mc.evaluate(mc.window_stats(self.ref, frame(250, 2), [True] * 250), self.th)
        self.assertFalse(quiet["any_alarm"])
        loud = mc.evaluate(mc.window_stats(self.ref, frame(250, 3, scale=10.0), [True] * 250), self.th)
        self.assertTrue(loud["drift_alarm"])
        self.assertFalse(loud["capture_trace_alarm"])
        self.assertIn(loud["drift_features"][0], ("sbytes", "dbytes"))

    def test_ftp_http_missingness_is_separate_channel(self):
        shifted = frame(250, 4, ftp=np.nan)
        e = mc.evaluate(mc.window_stats(self.ref, shifted, [True] * 250), self.th)
        self.assertTrue(e["capture_trace_alarm"])
        self.assertEqual(set(e["capture_trace_columns"]), set(mc.FTP_HTTP))
        self.assertFalse(e["drift_alarm"])
        self.assertTrue(e["any_alarm"])

    def test_not_flagged_scope_insufficient_and_standardized(self):
        st = mc.window_stats(self.ref, frame(250, 5), [False] * 200 + [True] * 50)
        e = mc.evaluate(st, {**self.th, "variant": "not_flagged/global"})
        self.assertTrue(e["drift_insufficient"])
        self.assertFalse(e["drift_alarm"])
        std = {**self.th, "variant": "all/standardized", "drift_threshold": 2.0,
               "scales": {"sbytes": 0.01, "dbytes": 10.0, "proto": 10.0}}
        stat, values = mc.drift_statistic(st, "all/standardized", std["scales"])
        self.assertAlmostEqual(values["sbytes"], st["psi_all"]["sbytes"] / 0.05)
        self.assertAlmostEqual(stat, max(values.values()))

    def test_transforms(self):
        base = frame(100, 6)
        rng = np.random.default_rng(0)
        enc = mc.transform(base, "encoding", 0.5, rng)
        self.assertTrue(enc["is_ftp_login"].isna().any())
        self.assertTrue((enc["is_ftp_login"].dropna() == 0).all())
        x2 = mc.transform(base, "bytes", 2.0, rng)
        self.assertTrue(np.allclose(x2["sbytes"], base["sbytes"] * 2))
        donor = frame(100, 7, ftp=np.nan)
        mixed = mc.transform(base, "mix", 0.5, np.random.default_rng(1), donor)
        share = mixed["is_ftp_login"].isna().mean()
        self.assertTrue(0.3 < share < 0.7)
        self.assertEqual(list(mixed.columns), list(base.columns))


class CalibrateTests(unittest.TestCase):
    def test_selects_threshold_and_variant_on_va_only(self):
        ref = mc.reference_state(frame(500, 1))
        null = [{"run": f"r{i // 4}", "window": i % 4, "period": "P1", "case": "null", "split": "V_A",
                 "family": "contiguous", "flagged_share": 0.0,
                 "stats": mc.window_stats(ref, frame(250, 100 + i), [True] * 250)} for i in range(40)]
        synth = [{"run": f"r{i}", "window": 0, "period": "P1", "case": name, "split": "V_A", "family": "contiguous",
                  "flagged_share": 0.0,
                  "stats": mc.window_stats(ref, frame(250, 300 + i, scale=8.0, ftp=np.nan if "S3" in name else 0.0),
                                           [True] * 250)}
                 for i, name in enumerate(mc.PRIMARY)]
        cal = mc.calibrate(null, synth)
        sel = cal["selected"]
        self.assertIsNotNone(sel)
        self.assertIn(sel["variant"], mc.VARIANTS)
        fa = np.mean([mc.evaluate(r["stats"], sel)["drift_alarm"] for r in null])
        self.assertLessEqual(fa, mc.ALPHA_DRIFT)
        self.assertEqual(cal["missing_threshold"], 0.05)


class LiveV3Tests(unittest.TestCase):
    def test_live_monitor_adds_v3_block(self):
        th = {"variant": "all/global", "drift_threshold": 5.0, "scales": None, "missing_threshold": 0.1,
              "dq_step": 0.2}
        cols = ["sbytes", "proto", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd"]
        m = ml.LiveMonitor(cols, reference_size=20, window=10, thresholds=th)
        items = [{"event_id": f"e{i}", "state": "not_flagged",
                  "features": {"sbytes": i % 7, "proto": "tcp", "ct_flw_http_mthd": None if i >= 30 else 0,
                               "is_ftp_login": None if i >= 30 else 0, "ct_ftp_cmd": None if i >= 30 else 0}}
                 for i in range(40)]
        reports = [r for r in (m.feed(x) for x in items) if r]
        self.assertEqual(len(reports), 2)
        self.assertFalse(reports[0]["v3"]["capture_trace_alarm"])
        self.assertTrue(reports[1]["v3"]["capture_trace_alarm"])
        self.assertFalse(reports[1]["v3"]["drift_alarm"])
        self.assertEqual(reports[1]["v3"]["not_flagged_events"], 10)

    def test_no_thresholds_keeps_v2_report(self):
        m = ml.LiveMonitor(["sbytes"], reference_size=5, window=5)
        items = [{"event_id": f"e{i}", "state": "not_flagged", "features": {"sbytes": i}} for i in range(10)]
        reports = [r for r in (m.feed(x) for x in items) if r]
        self.assertNotIn("v3", reports[0])


class _FakeAdapter:
    """Không load model thật: đọc model_version/ngưỡng từ metadata.json của bundle như adapter."""

    def __init__(self, bundle, override):
        meta = json.loads((Path(bundle) / "metadata.json").read_text(encoding="utf-8"))
        self.model_version = meta.get("model_version")
        self.threshold = override if override is not None else meta.get("threshold")
        self.threshold_source = "diagnostic_override" if override is not None else "bundle_metadata"


class RegistryTests(unittest.TestCase):
    """Sau khi gộp #188 vào nhánh tích hợp: thiếu/hỏng registry là fail closed (ModelSetupError), không quay về
    ml/bundle như bản #153 ban đầu. Production và shadow vẫn đọc từ registry như #153."""

    def registry(self, doc):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "models.v1.json"
        path.write_text(json.dumps(doc))
        return path

    def committed(self):
        return json.loads(op.REGISTRY.read_text(encoding="utf-8"))

    def test_missing_registry_fails_closed(self):
        with self.assertRaises(op.ModelSetupError):
            op.resolve_models(Path("/nonexistent/models.v1.json"), loader=_FakeAdapter)

    def test_registry_production_and_shadow(self):
        doc = self.committed()
        models = op.resolve_models(self.registry(doc), loader=_FakeAdapter)
        prod = next(m for m in doc["models"] if m["stage"] == "production")
        shadow = next((m for m in doc["models"] if m["stage"] == "shadow"), None)
        self.assertEqual(models["production"]["model_version"], prod["model_version"])
        self.assertEqual(models["production"]["threshold"], float(prod["threshold"]))
        self.assertEqual(models["shadow_entry"], shadow)
        env = op.server_env({"analyst-a": "a", "reader-1": "r", "sim-ingest": "s"}, Path("x.db"), 1,
                            models["production"])
        self.assertEqual(env["SOC_ML_BUNDLE_DIR"], str((op.ROOT / prod["bundle_dir"]).resolve()))
        override = models["production"]["threshold_override"]
        if override is None:
            self.assertNotIn("SOC_ML_THRESHOLD_OVERRIDE", env)
        else:
            self.assertEqual(float(env["SOC_ML_THRESHOLD_OVERRIDE"]), float(prod["threshold"]))

    def test_registry_without_single_production_is_error(self):
        doc = self.committed()
        for m in doc["models"]:
            if m["stage"] == "production":
                m["stage"] = "shadow"
        with self.assertRaises(op.ModelSetupError):
            op.resolve_models(self.registry(doc), loader=_FakeAdapter)

    def test_manifest_mismatch_is_error(self):
        doc = self.committed()
        next(m for m in doc["models"] if m["stage"] == "production")["manifest_sha256"] = "0" * 64
        with self.assertRaisesRegex(op.ModelSetupError, "manifest"):
            op.resolve_models(self.registry(doc), loader=_FakeAdapter)

    def test_production_bundle_override_still_checks_manifest(self):
        doc = self.committed()
        prod = next(m for m in doc["models"] if m["stage"] == "production")
        path = self.registry(doc)
        models = op.resolve_models(path, loader=_FakeAdapter, production_bundle=op.ROOT / prod["bundle_dir"])
        self.assertTrue(models["production"]["bundle_override"])
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        with self.assertRaisesRegex(op.ModelSetupError, "manifest"):
            op.resolve_models(path, loader=_FakeAdapter, production_bundle=Path(empty.name))


class FakeScorer:
    errors = 0

    def not_flagged(self, frame, columns):
        return np.ones(len(frame), dtype=bool)


class RunFamilyTests(unittest.TestCase):
    def test_null_synthetic_and_real_shift_records(self):
        cols = ["sbytes", "dbytes", "dur", "sload", "dload", "sjit", "djit", "sintpkt", "dintpkt", "tcprtt",
                "synack", "ackdat", "smeansz", "dmeansz", "proto", "ct_flw_http_mthd", "is_ftp_login", "ct_ftp_cmd"]

        def block(n, seed, ftp):
            rng = np.random.default_rng(seed)
            data = {c: rng.lognormal(3, 1, n) for c in cols if c not in ("proto",) + mc.FTP_HTTP}
            data["proto"] = rng.choice(["tcp", "udp"], n)
            for c in mc.FTP_HTTP:
                data[c] = [ftp] * n
            return pd.DataFrame(data)[cols]

        blocks = {"P1": block(3200, 1, 0.0), "P2": block(3200, 2, np.nan)}
        flags = {p: np.ones(3200, dtype=bool) for p in blocks}
        recs, meta = mc.run_family(blocks, flags, cols, "V_A", "contiguous", FakeScorer(), True)
        self.assertEqual(meta["P1"]["runs_used"], 2)
        cases = {r["case"] for r in recs}
        self.assertTrue(set(mc.PRIMARY) | set(mc.DOSES) | {"null", "real_P1_to_P2", "real_P2_to_P1"} <= cases)
        null = [r for r in recs if r["case"] == "null"]
        self.assertEqual(len(null), 16)
        real = [r for r in recs if r["case"] == "real_P1_to_P2"]
        self.assertTrue(all(max(r["stats"]["missing_delta"].values()) > 0.9 for r in real))
        th = {"variant": "all/global", "drift_threshold": 1.0, "scales": None, "missing_threshold": 0.1,
              "dq_step": 0.2}
        summary = mc.summarize(recs, th)
        self.assertIn("V_A/contiguous/null", summary)
        self.assertEqual(summary["V_A/contiguous/real_P1_to_P2"]["capture_trace_alarm"]["rate"], 1.0)
        self.assertEqual(len(mc.window_table(recs, th)), 16)


if __name__ == "__main__":
    unittest.main()
