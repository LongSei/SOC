import unittest

import numpy as np
import pandas as pd

from evaluation import drift_reference as dr


def gauss(n, d, mean, seed, scale=1.0):
    return np.random.default_rng(seed).normal(mean, scale, size=(n, d))


def flows(n, seed, shift=0.0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "sbytes": rng.lognormal(6 + shift, 1.5, n),
        "dur": rng.exponential(1.0, n),
        "dloss": np.where(rng.random(n) < 0.9, 0, rng.integers(1, 5, n)),
        "is_ftp_login": np.where(rng.random(n) < 0.5, np.nan, rng.integers(0, 2, n)),
        "proto": rng.choice(["tcp", "udp", "arp"], n, p=[0.7, 0.25, 0.05]),
        "service": np.where(rng.random(n) < 0.1, None, "http"),
    })


class SlicedW2Tests(unittest.TestCase):
    def setUp(self):
        self.theta = dr.directions(6, 64, seed=7)

    def test_directions_unit_and_reproducible(self):
        np.testing.assert_allclose(np.linalg.norm(self.theta, axis=0), 1.0)
        np.testing.assert_array_equal(self.theta, dr.directions(6, 64, seed=7))
        self.assertFalse(np.array_equal(self.theta, dr.directions(6, 64, seed=8)))

    def test_sw_self_is_zero_and_shift_is_positive(self):
        X = gauss(500, 6, 0.0, 1)
        self.assertLess(dr.sliced_w2(X, X, self.theta), 1e-12)
        self.assertLess(dr.sliced_w2(X, gauss(500, 6, 0.0, 2), self.theta), 0.2)
        self.assertGreater(dr.sliced_w2(X, gauss(500, 6, 1.0, 3), self.theta), 0.3)

    def test_mixture_with_one_hot_weight_matches_plain_sw(self):
        refs = [gauss(400, 6, m, s) for m, s in ((0, 1), (2, 2))]
        fam = dr.ReferenceFamily(refs, self.theta)
        X = gauss(400, 6, 0.5, 5)
        self.assertAlmostEqual(fam.sw_to_mixture(X, np.array([1.0, 0.0])),
                               dr.sliced_w2(X, refs[0], self.theta), places=10)
        self.assertLess(fam.sw_to_mixture(refs[1], np.array([0.0, 1.0])), 1e-12)


class MixtureWeightTests(unittest.TestCase):
    def setUp(self):
        self.theta = dr.directions(5, 64, seed=11)
        self.means = (-3.0, 0.0, 3.0, 6.0, 9.0)
        self.refs = [gauss(1000, 5, m, 100 + i) for i, m in enumerate(self.means)]
        self.fam = dr.ReferenceFamily(self.refs, self.theta)

    def window(self, weights, seed, n=1000):
        rng = np.random.default_rng(seed)
        counts = rng.multinomial(n, weights)
        return np.vstack([gauss(c, 5, m, seed * 10 + i) for i, (c, m) in enumerate(zip(counts, self.means)) if c])

    def test_weights_on_simplex(self):
        for seed in range(3):
            w = self.fam.fit_weights(gauss(300, 5, 1.0, 50 + seed, scale=3.0))
            self.assertEqual(w.shape, (5,))
            self.assertTrue((w >= 0).all())
            self.assertAlmostEqual(float(w.sum()), 1.0, places=9)

    def test_true_mixture_recovers_weights_and_small_distance(self):
        true = np.array([0.5, 0.0, 0.3, 0.0, 0.2])
        X = self.window(true, seed=21)
        w = self.fam.fit_weights(X)
        self.assertLess(np.abs(w - true).max(), 0.06)
        score, w_cf = self.fam.score_crossfit(X, np.random.default_rng(0))
        self.assertLess(np.abs(w_cf - true).max(), 0.08)
        self.assertLess(score, 0.5 * self.fam.pooled_sw(X))
        outside = gauss(1000, 5, 1.5, 77, scale=0.3)
        self.assertGreater(self.fam.score_crossfit(outside, np.random.default_rng(0))[0], 2 * score)

    def test_crossfit_reproducible_by_seed(self):
        X = self.window(np.full(5, 0.2), seed=31)
        a = self.fam.score_crossfit(X, np.random.default_rng(4))
        b = self.fam.score_crossfit(X, np.random.default_rng(4))
        self.assertEqual(a[0], b[0])
        np.testing.assert_array_equal(a[1], b[1])

    def test_bad_weights_rejected(self):
        with self.assertRaises(ValueError):
            self.fam.sw_to_mixture(self.refs[0], np.array([0.5, 0.5, 0.5, -0.5, 0.0]))


class RepresentationTests(unittest.TestCase):
    def setUp(self):
        self.features = ["sbytes", "dur", "dloss", "is_ftp_login", "proto", "service"]
        self.fit_frame = flows(5000, 1)
        self.rep = dr.Representation(self.features, min_category_count=20).fit(
            self.fit_frame, row_keys=[f"f{i}" for i in range(5000)])

    def test_preprocessing_rules(self):
        p = self.rep.params
        self.assertTrue(p["sbytes"]["log1p"])
        self.assertEqual(p["dloss"]["scale_rule"], "std_iqr0")
        self.assertTrue(p["is_ftp_login"]["missing_indicator"])
        self.assertIn("proto=__other__", self.rep.columns)
        X = self.rep.transform(flows(100, 2))
        self.assertEqual(X.shape, (100, len(self.rep.columns)))
        self.assertTrue(np.isfinite(X).all())

    def test_transform_does_not_refit_on_evaluation_data(self):
        before = {k: dict(v) for k, v in self.rep.params.items()}
        vocab = {k: list(v) for k, v in self.rep.vocab.items()}
        shifted = flows(3000, 3, shift=4.0)
        shifted.loc[:10, "proto"] = "never_seen"
        X = self.rep.transform(shifted)
        self.assertEqual(self.rep.params, before)
        self.assertEqual(self.rep.vocab, vocab)
        self.assertGreater(float(np.median(X[:, self.rep.columns.index("sbytes")])), 2.0)
        self.assertEqual(float(X[:11, self.rep.columns.index("proto=__other__")].min()), 1.0)

    def test_disjoint_guard(self):
        dr.assert_disjoint(["a", "b"], ["c"])
        with self.assertRaises(ValueError):
            dr.assert_disjoint(["a", "b"], ["b", "c"])


class BaselineTests(unittest.TestCase):
    def test_mmd_near_zero_same_and_larger_shift(self):
        ref = gauss(400, 4, 0.0, 1)
        mmd = dr.MMD(ref)
        same, shifted = mmd.score(gauss(400, 4, 0.0, 2)), mmd.score(gauss(400, 4, 0.7, 3))
        self.assertLess(abs(same), 0.01)
        self.assertGreater(shifted, 10 * max(abs(same), 1e-4))

    def test_threshold_rule_and_bootstrap(self):
        cal = np.arange(1, 101, dtype=float)
        tau = dr.threshold_q99(cal)
        self.assertEqual(tau, 100.0)
        self.assertEqual(int(dr.alarms(cal, tau).sum()), 0)
        a, b = np.ones(50), np.zeros(50)
        lo, hi = dr.paired_bootstrap_diff(a, b, np.random.default_rng(0))
        self.assertEqual((lo, hi), (1.0, 1.0))

    def test_psi_scores(self):
        psi = dr.PSI(flows(5000, 1))
        s = psi.scores(flows(1000, 2))
        self.assertEqual(set(s), {"psi_max", "psi_count"})
        self.assertGreater(psi.scores(flows(1000, 3, shift=3.0))["psi_max"], s["psi_max"])


if __name__ == "__main__":
    unittest.main()
