import csv
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("final_ml", ROOT / "evaluation/final_ml.py")
final_ml = importlib.util.module_from_spec(spec)
spec.loader.exec_module(final_ml)

# 4 attack (2 Fuzzers rare), 6 benign. t_R=0.5, t_H=0.9.
ROWS = [
    ("a1", 1, "Exploits", 0.95), ("a2", 1, "Fuzzers", 0.70), ("a3", 1, "Fuzzers", 0.40),
    ("a4", 1, "DoS", None),
    ("b1", 0, "Normal", 0.10), ("b2", 0, "Normal", 0.60), ("b3", 0, "Normal", 0.92),
    ("b4", 0, "Normal", 0.20), ("b5", 0, "Normal", 0.30), ("b6", 0, "Normal", 0.05),
]


def write_csv(path, header, rows, crlf=False):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\r\n" if crlf else "\n")
        w.writerow(header)
        w.writerows(rows)


class FinalMlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        write_csv(self.data / "test_ids.csv", ["record_id", "source_file", "source_row"],
                  [(r[0], "x.csv", i) for i, r in enumerate(ROWS)])
        write_csv(self.data / "test_ground_truth.csv", ["record_id", "label", "attack_cat"],
                  [(r[0], r[1], r[2]) for r in ROWS], crlf=True)   # Windows checkout
        (self.data / "split_manifest.json").write_text('{"x": 1}\n', encoding="utf-8")
        self.scores = {}
        for seed in ("42", "43"):
            p = self.root / f"scores-{seed}.csv"
            write_csv(p, ["record_id", "score"], [(r[0], r[3]) for r in ROWS if r[3] is not None])
            self.scores[seed] = p
        self.protocol = self.root / "protocol.json"
        self.write_protocol()

    def write_protocol(self, **override):
        body = {
            "protocol_version": "soc-final-ml-tiered-v1", "status": "frozen",
            "t_R": 0.5, "t_H": 0.9, "seeds": ["42", "43"], "rare_attack_categories": ["Fuzzers"],
            "targets": {"t_R_recall_min": 0.5, "t_H_recall_min": 0.25, "t_H_fpr_max": 0.2},
            "split_manifest_sha256": final_ml.text_sha256(self.data / "split_manifest.json"),
            "test_ids_sha256": final_ml.text_sha256(self.data / "test_ids.csv"),
            # LF hash of a CRLF file: must still match.
            "test_ground_truth_sha256": final_ml.hashlib.sha256(
                (self.data / "test_ground_truth.csv").read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        }
        body.update(override)
        self.protocol.write_text(json.dumps(body), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_eval(self, name="out"):
        return final_ml.run(self.protocol, self.data, self.scores, self.root / name)

    def test_metrics_keep_missing_in_denominator(self):
        r = self.run_eval()["per_seed"]["42"]
        self.assertEqual((r["N"], r["attack_support"], r["benign_support"], r["missing_scores"]), (10, 4, 6, 1))
        self.assertEqual((r["at_t_R"]["TP"], r["at_t_R"]["FP"]), (2, 2))      # a1,a2 ; b2,b3
        self.assertAlmostEqual(r["at_t_R"]["recall"], 0.5)                     # missing a4 counts as miss
        self.assertEqual((r["at_t_H"]["TP"], r["at_t_H"]["FP"]), (1, 1))      # a1 ; b3
        self.assertAlmostEqual(r["at_t_H"]["fpr"], 1 / 6)
        fz = r["per_attack_category"]["Fuzzers"]
        self.assertEqual((fz["support"], fz["recall_at_t_R"], fz["recall_at_t_H"], fz["rare"]), (2, 0.5, 0.0, True))
        self.assertEqual(r["verdicts"], {"t_R_recall": True, "t_H_recall": True, "t_H_fpr": True,
                                         "no_missing_scores": False})

    def test_refuses_overwrite_and_unfrozen_protocol(self):
        self.run_eval()
        with self.assertRaises(FileExistsError):
            self.run_eval()
        self.write_protocol(status="proposed")
        with self.assertRaises(ValueError):
            self.run_eval("other")

    def test_rejects_hash_mismatch_and_conflicting_duplicates(self):
        self.write_protocol(test_ids_sha256="0" * 64)
        with self.assertRaises(ValueError):
            self.run_eval("h")
        self.write_protocol()
        with self.scores["42"].open("a", encoding="utf-8") as f:
            f.write("a1,0.10\n")
        with self.assertRaises(ValueError):
            self.run_eval("d")

    def test_orphans_counted_not_scored_and_seed_set_enforced(self):
        with self.scores["43"].open("a", encoding="utf-8") as f:
            f.write("zz,0.99\na1,0.95\n")
        r = self.run_eval()["per_seed"]["43"]
        self.assertEqual((r["score_file_counts"]["orphans"], r["score_file_counts"]["exact_duplicates"]), (1, 1))
        with self.assertRaises(ValueError):
            final_ml.run(self.protocol, self.data, {"42": self.scores["42"]}, self.root / "s")

    def test_wilson_bounds(self):
        lo, hi = final_ml.wilson(4540, 5017)
        self.assertAlmostEqual(lo, 0.896494, places=5)
        self.assertAlmostEqual(hi, 0.912733, places=5)
        self.assertEqual(final_ml.wilson(0, 0), [None, None])


if __name__ == "__main__":
    unittest.main()
