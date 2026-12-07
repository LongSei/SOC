import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from evaluation import drift


def frame(n, seed, shift=0.0, udp=0.2):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "sbytes": rng.lognormal(6 + shift, 1, n),
        "proto": np.where(rng.random(n) < udp, "udp", "tcp"),
        "service": np.where(rng.random(n) < 0.1, None, "http"),
    })


class DriftTests(unittest.TestCase):
    def setUp(self):
        self.ref = drift.Reference(frame(20000, 1))

    def test_same_distribution_is_ok(self):
        self.assertEqual(drift.summarize(self.ref.psi(frame(20000, 2)))["status"], "ok")

    def test_numeric_and_categorical_shift_alarm(self):
        s = drift.summarize(self.ref.psi(frame(20000, 3, shift=1.5)))
        self.assertEqual((s["status"], s["max_feature"]), ("alarm", "sbytes"))
        s = drift.summarize(self.ref.psi(frame(20000, 4, udp=0.8)))
        self.assertEqual((s["status"], s["max_feature"]), ("alarm", "proto"))

    def test_missingness_is_its_own_bin(self):
        f = frame(20000, 5)
        f["service"] = None
        s = drift.summarize(self.ref.psi(f))
        self.assertEqual((s["status"], s["max_feature"]), ("alarm", "service"))

    def test_levels(self):
        self.assertEqual([drift.level(v) for v in (0.05, 0.1, 0.3)], ["ok", "warn", "alarm"])


def with_missing(n, seed, nan_rate, shift=0.0):
    """Frame có cột thiếu theo giai đoạn ghi như UNSW (is_ftp_login, ct_ftp_cmd)."""
    rng = np.random.default_rng(seed)
    f = frame(n, seed)
    f["dur"] = rng.lognormal(-2, 1, n)
    for col in ("is_ftp_login", "ct_ftp_cmd", "ct_flw_http_mthd"):
        v = rng.poisson(1 + shift, n).astype(float)
        v[rng.random(n) < nan_rate] = np.nan
        f[col] = v
    return f


class MissingnessMonitorTests(unittest.TestCase):
    def setUp(self):
        self.ref = drift.Reference(with_missing(20000, 1, 0.5))
        self.observed = list(drift.MISSINGNESS_FEATURES)

    def test_missingness_regime_change_is_not_feature_drift(self):
        window = with_missing(10000, 2, 0.0)
        self.assertEqual(drift.summarize(self.ref.psi(window))["status"], "alarm")   # hành vi cũ: báo nhầm
        self.assertEqual(drift.summarize(self.ref.psi(window, observed_only=self.observed))["status"], "ok")

    def test_value_shift_in_missingness_column_still_alarms(self):
        s = drift.summarize(self.ref.psi(with_missing(10000, 3, 0.0, shift=3), observed_only=self.observed))
        self.assertEqual(s["status"], "alarm")
        self.assertIn(s["max_feature"], self.observed)

    def test_fully_missing_column_is_skipped_not_alarmed(self):
        psi = self.ref.psi(with_missing(10000, 4, 1.0), observed_only=self.observed)
        self.assertFalse(set(self.observed) & set(psi))
        self.assertEqual(drift.summarize(psi)["status"], "ok")

    def test_sparse_observed_values_are_skipped_and_reported(self):
        window = with_missing(10000, 5, 0.98, shift=3)   # ~200 giá trị mỗi cột, dưới MIN_OBSERVED
        self.assertFalse(set(self.observed) & set(self.ref.psi(window, observed_only=self.observed)))
        psi = self.ref.psi(window, observed_only=self.observed, min_observed=100)
        self.assertEqual(drift.summarize({k: psi[k] for k in self.observed})["status"], "alarm")

    def test_missingness_step(self):
        a = {"is_ftp_login": 0.0, "ct_ftp_cmd": 0.0}
        self.assertEqual(drift.missingness_step(None, a), {"shift": False, "max_abs_change": None, "columns": []})
        self.assertFalse(drift.missingness_step(a, {"is_ftp_login": 0.1, "ct_ftp_cmd": 0.19})["shift"])
        step = drift.missingness_step(a, {"is_ftp_login": 0.98, "ct_ftp_cmd": 0.05})
        self.assertEqual((step["shift"], step["columns"], step["max_abs_change"]), (True, ["is_ftp_login"], 0.98))

    def test_run_separates_missingness_from_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with_missing(20000, 10, 0.5).to_csv(root / "train_features.csv", index=False)
            # Theo stime: 2.000 event đầu không thiếu, 2.000 event sau thiếu 98%.
            parts = {"validation": pd.concat([with_missing(1000, 11, 0.0), with_missing(1000, 12, 0.98)]),
                     "test": pd.concat([with_missing(1000, 13, 0.0), with_missing(1000, 14, 0.98)])}
            stime = {"validation": np.r_[np.arange(0, 2000, 2), np.arange(4000, 6000, 2)],
                     "test": np.r_[np.arange(1, 2000, 2), np.arange(4001, 6000, 2)]}
            for split, f in parts.items():
                f.to_csv(root / f"{split}_features.csv", index=False)
                pd.DataFrame({"record_id": [f"{split}-{i}" for i in range(len(f))], "stime": stime[split]}).to_csv(
                    root / f"{split}_metadata.csv", index=False)
            r = drift.run(root, root / "out", window=1000)
            w = r["window"]
            self.assertEqual(w["status_counts"]["alarm"], 4)   # monitor cũ: mọi cửa sổ báo động
            self.assertEqual(w["monitor_v2"]["missingness_shift_windows"], [2])
            self.assertEqual(w["monitor_v2"]["feature_drift_status_counts"]["alarm"], 0)
            self.assertEqual(w["monitor_v2"]["windows_with_observed_psi_skipped"], [2, 3])
            self.assertTrue(r["scenarios"]["all_passed"])
            self.assertTrue(r["scenarios"]["all_passed_monitor_v2"])
            saved = json.loads((root / "out" / "drift-report.json").read_text(encoding="utf-8"))
            self.assertFalse(saved["labels_read"])
            self.assertIn("Monitor v2", (root / "out" / "summary.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
