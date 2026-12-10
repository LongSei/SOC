import math
import unittest

import pandas as pd

from evaluation import missingness_encoding as me


class EncodingCheckTests(unittest.TestCase):
    def test_classify_blank_zero_positive_other(self):
        kind = me.classify(pd.Series([" ", "", "0", "3", "-1", "x"]))
        self.assertEqual(kind["blank"].tolist(), [True, True, False, False, False, False])
        self.assertEqual(kind["zero"].tolist(), [False, False, True, False, False, False])
        self.assertEqual(kind["positive"].tolist(), [False, False, False, True, False, False])
        self.assertEqual(kind["other"].tolist(), [False, False, False, False, True, True])

    def test_psi_zero_for_identical_and_positive_for_shift(self):
        self.assertEqual(me.psi_counts({"1": 10, "2": 5}, {"1": 20, "2": 10}), 0.0)
        self.assertGreater(me.psi_counts({"1": 10}, {"2": 10}), 1.0)
        self.assertTrue(math.isnan(me.psi_counts({}, {"1": 1})))

    def _raw(self, p1, p2, psi):
        def c(blank, zero):
            return {"rows": 100, "blank_share": blank, "zero_share": zero}
        return {"columns": {"ct_flw_http_mthd": {
            "by_day": {"d1": {"all": c(*p1)}, "d2": {"all": c(*p2)}},
            "positive_psi_between_days": {"psi": psi}}}}

    def test_decision_rule_supported_only_when_all_criteria_hold(self):
        ok = me.decide(self._raw((0.40, 0.55), (0.90, 0.001), 0.02))
        self.assertTrue(ok["hypothesis_supported"])
        self.assertEqual((ok["P1"], ok["P2"]), ("d1", "d2"))
        self.assertFalse(me.decide(self._raw((0.40, 0.55), (0.90, 0.001), 0.30))["hypothesis_supported"])
        self.assertFalse(me.decide(self._raw((0.40, 0.55), (0.70, 0.001), 0.02))["hypothesis_supported"])
        self.assertFalse(me.decide(self._raw((0.40, 0.30), (0.90, 0.001), 0.02))["hypothesis_supported"])


if __name__ == "__main__":
    unittest.main()
