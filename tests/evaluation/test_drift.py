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


if __name__ == "__main__":
    unittest.main()
