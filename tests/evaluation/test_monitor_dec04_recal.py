import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from evaluation import monitor_calibration as mc
from evaluation import monitor_dec04_recal as rc
from evaluation import monitor_ttl_drift as mtd
from evaluation import online_monitor as om

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "data/protocols/monitor-dec04-recal.v1.json"
NUMERIC = list(mc.NOISE_COLUMNS)
COLUMNS = NUMERIC + ["proto", "state", "sttl", "dttl", "ct_state_ttl"] + list(mc.FTP_HTTP)


def validation_frame(n=8000, seed=0):
    """Validation giả: nửa đầu đợt P1, nửa sau P2 (P2 thiếu ba cột FTP/HTTP), TTL kiểu testbed."""
    rng = np.random.default_rng(seed)
    data = {c: rng.lognormal(3, 1, n) for c in NUMERIC}
    data["proto"] = rng.choice(["tcp", "udp"], n)
    kind = rng.choice(4, size=n, p=[0.85, 0.05, 0.025, 0.075])
    table = {0: ("FIN", 31, 29, 0), 1: ("INT", 60, 0, 0), 2: ("INT", 254, 0, 2), 3: ("FIN", 254, 252, 1)}
    rows = [table[int(k)] for k in kind]
    data["state"] = [r[0] for r in rows]
    for i, c in enumerate(("sttl", "dttl", "ct_state_ttl"), start=1):
        data[c] = [float(r[i]) for r in rows]
    half = n // 2
    for c in mc.FTP_HTTP:
        data[c] = [0.0] * half + [np.nan] * (n - half)
    frame = pd.DataFrame(data)[COLUMNS]
    frame["_record_id"] = [f"r{i}" for i in range(n)]
    frame["_stime"] = [mc.PERIOD_BOUNDARY - 100000 + i for i in range(half)] + \
                      [mc.PERIOD_BOUNDARY + i for i in range(n - half)]
    return frame


class FakeAdapter:
    threshold = rc.DEC04["threshold"]
    aliases = {}

    def predict_proba_df(self, data):
        return pd.Series(np.where(pd.to_numeric(data["sttl"]) >= 254, 0.9, 0.1))


class FakeScorer(mc.StateScorer):
    def __init__(self):  # noqa: D107 - không phân giải registry
        self.adapter = FakeAdapter()
        self.info = {"model_version": "fake", "threshold": FakeAdapter.threshold, "manifest_sha256": "0" * 64}
        self.errors = 0


def summaries(v3_rates, ttl_rates):
    """Tóm tắt tối giản đủ cho luật chấp nhận."""
    v3 = {f"V_B/contiguous/{k}": {"any_alarm": {"rate": r, "n": 264}} for k, r in v3_rates.items()}
    ttl = {f"V_B/{k}": {"ttl_drift_alarm": {"rate": r, "n": 264}} for k, r in ttl_rates.items()}
    return v3, ttl


class ProtocolAndBundleTests(unittest.TestCase):
    def test_protocol_declares_dec04_and_keeps_old_rules(self):
        doc = json.loads(PROTOCOL.read_text(encoding="utf-8"))
        self.assertEqual(doc["status"], "declared_before_run")
        self.assertEqual(doc["state_model"]["manifest_sha256"], rc.DEC04["manifest_sha256"])
        self.assertEqual(doc["state_model"]["threshold"], rc.DEC04["threshold"])
        self.assertIn(">= 0,95", doc["acceptance_declared_now"]["R6"])
        for name, prev in doc["previous"].items():
            for key in ("thresholds", "report"):
                self.assertEqual(om.sha256(ROOT / prev[key]), prev[f"{key}_sha256"], f"{name}/{key} đã bị sửa")
        self.assertEqual(om.sha256(rc.SUPPORT), rc.SUPPORT_SHA256)

    def test_bundle_must_be_dec04_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "manifest.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                rc.verify_bundle(Path(tmp))
            with self.assertRaises(ValueError):
                rc.Dec04Scorer(Path(tmp))

    def test_ttl_perturbations_add_minus10_without_changing_default(self):
        names = {n for n, *_ in mtd.perturbations(rc.TTL_HOPS)}
        self.assertTrue({"hop_-10@1", "hop_-1@0.2", "benign_ttl@1", "hop_+1@0.5"} <= names)
        self.assertNotIn("hop_-10@1", {n for n, *_ in mtd.perturbations()})


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.old = rc.old_results(json.loads(rc.OLD_V3_REPORT.read_text("utf-8")),
                                  json.loads(rc.OLD_TTL_REPORT.read_text("utf-8")))

    def test_old_results_read_from_committed_reports(self):
        self.assertAlmostEqual(self.old["v3"]["null"], 0.007576)
        self.assertAlmostEqual(self.old["v3"]["S2_bytes_x2"], 0.69697)
        self.assertAlmostEqual(self.old["v3"]["S4_scale_noise_0.5"], 0.007576)
        self.assertEqual(self.old["ttl"]["hop_-1@1"], 1.0)
        self.assertAlmostEqual(self.old["ttl"]["benign_ttl@1"], 0.44697)
        self.assertEqual(self.old["ttl"]["null"], 0.0)
        self.assertTrue(all(v is not None for ch in self.old.values() for v in ch.values()))

    def _rates(self, **override):
        v3 = {**{k: self.old["v3"][k] for k in rc.R7_V3}, "null": 0.01}
        ttl = {**{k: self.old["ttl"][k] for k in rc.R7_TTL}, "null": 0.0}
        for k, v in override.items():
            (v3 if k in v3 else ttl)[k] = v
        return summaries(v3, ttl)

    def test_same_as_old_adopts_but_keeps_old_failures(self):
        v3, ttl = self._rates()
        acc = rc.acceptance(v3, ttl, self.old)
        self.assertTrue(acc["R7_sensitivity_drop_le_0.05"])
        self.assertFalse(acc["R3_v3_S1_S4_detect_ge_0.80"])  # S2, S4 cũ không đạt; không hạ mức
        self.assertFalse(acc["R6_ttl_benign_full_ge_0.95"])
        self.assertTrue(acc["adopt_new_thresholds"])

    def test_sensitivity_drop_over_005_blocks_adoption(self):
        v3, ttl = self._rates(**{"hop_-2@0.5": 0.94})
        acc = rc.acceptance(v3, ttl, self.old)
        self.assertFalse(acc["R7_sensitivity_drop_le_0.05"])
        self.assertFalse(acc["adopt_new_thresholds"])
        bad = [c for c in acc["r7_cases"] if not c["ok"]]
        self.assertEqual([c["case"] for c in bad], ["hop_-2@0.5"])
        v3, ttl = self._rates(**{"hop_-2@0.5": 0.95})
        self.assertTrue(rc.acceptance(v3, ttl, self.old)["R7_sensitivity_drop_le_0.05"])

    def test_false_alarm_rules_block_adoption(self):
        v3, ttl = self._rates(null=0.06)
        acc = rc.acceptance(v3, ttl, self.old)
        self.assertFalse(acc["R1_v3_null_any_alarm_le_0.05"])
        self.assertFalse(acc["adopt_new_thresholds"])
        v3, ttl = self._rates()
        ttl["V_B/null"]["ttl_drift_alarm"]["rate"] = 0.02
        self.assertFalse(rc.acceptance(v3, ttl, self.old)["R2_ttl_null_alarm_le_0.01"])
        self.assertFalse(rc.acceptance(None, ttl, self.old)["adopt_new_thresholds"])


class RecalibrateTests(unittest.TestCase):
    def test_end_to_end_locks_on_va_before_vb(self):
        val = validation_frame()
        support = mtd.build_support(val[COLUMNS])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "a"
            report = rc.recalibrate(val, COLUMNS, FakeScorer(), support, out, "test", expected_rows=None)
            for name in (rc.NEW_V3_FILE, rc.NEW_TTL_FILE, "recal-report.json", "null-windows.csv", "summary.md"):
                self.assertTrue((out / name).is_file(), name)
            for name, digest in report["frozen_threshold_files_sha256"].items():
                self.assertEqual(om.sha256(out / name), digest)
            self.assertFalse(report["labels_read"])
            self.assertEqual(report["splits_loaded"], ["validation"])
            self.assertIn("V_B/hop_-10@1", report["ttl_summary"])
            self.assertIn("V_B/null", report["ttl_summary"])
            self.assertIsNotNone(report["thresholds"]["v3"]["new"])
            self.assertIn("V_B/contiguous/S4_scale_noise_0.5", report["v3_summary"])
            self.assertEqual(len(report["acceptance"]["r7_cases"]), len(rc.R7_V3) + len(rc.R7_TTL))
            table = pd.read_csv(out / "null-windows.csv")
            self.assertEqual(set(table["split"]), {"V_A", "V_B"})
            self.assertIn("ttl_drift_alarm", table.columns)
            self.assertIn("any_alarm", table.columns)
            text = (out / "summary.md").read_text(encoding="utf-8")
            self.assertIn("R7_sensitivity_drop_le_0.05", text)
            self.assertNotIn(chr(0x2014), text)
            # Đổi mạnh V_B không được làm đổi ngưỡng đã khóa trên V_A.
            changed = val.copy()
            vb = mc.parity(changed["_record_id"]) == 1
            changed.loc[vb, "sbytes"] = changed.loc[vb, "sbytes"] * 50
            changed.loc[vb, "sttl"] = 100.0
            again = rc.recalibrate(changed, COLUMNS, FakeScorer(), support, Path(tmp) / "b", "test",
                                   expected_rows=None)
            self.assertEqual(again["thresholds"], report["thresholds"])
            self.assertEqual(again["frozen_threshold_files_sha256"], report["frozen_threshold_files_sha256"])
            with self.assertRaises(FileExistsError):
                rc.recalibrate(val, COLUMNS, FakeScorer(), support, out, "test", expected_rows=None)

    def test_row_count_guard(self):
        val = validation_frame(4000)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                rc.recalibrate(val, COLUMNS, FakeScorer(), mtd.build_support(val[COLUMNS]), Path(tmp) / "x")


if __name__ == "__main__":
    unittest.main()
