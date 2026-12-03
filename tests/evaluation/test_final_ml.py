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
# STIME xếp batch N=4: [a1,b1,a2,b2] [b3,a3,b4,a4] [b5,b6] (b5/b6 hòa stime → theo record_id).
STIME = {"a1": 1, "b1": 2, "a2": 3, "b2": 4, "b3": 5, "a3": 6, "b4": 7, "a4": 8, "b5": 9, "b6": 9}
# Đối chứng: batch 0 kém hơn baseline, batch 1 tốt hơn.
COMPARATOR = {"a1": 0.1, "b1": 0.9, "a2": 0.8, "b2": 0.2, "b3": 0.5, "a3": 0.99, "b4": 0.4,
              "a4": 0.98, "b5": 0.3, "b6": 0.2}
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
        write_csv(self.data / "test_metadata.csv", ["record_id", "srcip", "stime"],
                  [(r[0], "10.0.0.1", STIME[r[0]]) for r in reversed(ROWS)])   # thứ tự file không quan trọng
        self.scores, self.comparator = {}, {}
        for seed in ("42", "43"):
            p = self.root / f"scores-{seed}.csv"
            write_csv(p, ["record_id", "score"], [(r[0], r[3]) for r in ROWS if r[3] is not None])
            self.scores[seed] = p
            c = self.root / f"comparator-{seed}.csv"
            write_csv(c, ["record_id", "score"], sorted(COMPARATOR.items()))
            self.comparator[seed] = c
        self.protocol = self.root / "protocol.json"
        self.write_protocol()

    def write_protocol(self, **override):
        body = {
            "protocol_version": "soc-final-ml-tiered-v2", "status": "frozen",
            "t_R": 0.5, "t_H": 0.9, "seeds": ["42", "43"], "rare_attack_categories": ["Fuzzers"],
            "targets": {"t_R_recall_min": 0.5, "t_H_recall_min": 0.25, "t_H_fpr_max": 0.2},
            "review_budget": {"K": 2, "sensitivity": [1]},
            "ranking": {"batch_size_N": 4},
            "test_metadata_sha256": final_ml.text_sha256(self.data / "test_metadata.csv"),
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

    def run_eval(self, name="out", comparator=True):
        return final_ml.run(self.protocol, self.data, self.scores, self.root / name,
                            self.comparator if comparator else None)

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

    def test_batches_follow_stime_then_record_id_and_keep_incomplete(self):
        stime = final_ml.read_stime(self.data / "test_metadata.csv", [r[0] for r in ROWS])
        batches = final_ml.make_batches([r[0] for r in ROWS], stime, 4)
        self.assertEqual(batches, [["a1", "b1", "a2", "b2"], ["b3", "a3", "b4", "a4"], ["b5", "b6"]])

    def test_recall_and_precision_at_k_follow_p01(self):
        report = self.run_eval()
        g = report["per_seed"]["42"]["ranking"]
        s = g["system_at_t_R"]
        # batch0: a1,a2 trong top 2; batch1: chỉ b3 qua gate (dưới K); batch2: không attack.
        self.assertEqual([r["attacks_in_top_k"] for r in g["system_per_batch"]], [2, 0, 0])
        self.assertEqual([r["recall_at_k"] for r in g["system_per_batch"]], [1.0, 0.0, None])
        self.assertEqual([r["alerts"] for r in g["system_per_batch"]], [3, 1, 0])
        self.assertEqual((s["attacks_in_top_k"], s["attacks"], s["batches"], s["batches_with_attack"]), (2, 4, 3, 2))
        self.assertAlmostEqual(s["recall_at_k"], 0.5)                 # a4 thiếu score vẫn ở mẫu số
        self.assertAlmostEqual(s["precision_at_k"], 2 / 6)            # ngân sách K cả khi thiếu alert
        self.assertAlmostEqual(s["precision_on_shown"], 2 / 3)
        self.assertEqual((s["batches_below_K_alerts"], s["undetermined"]), (2, 1))
        self.assertAlmostEqual(g["system_sensitivity"]["1"]["recall_at_k"], 0.25)
        # Xếp toàn batch: batch1 lấy được a3 (0.40) → gate đổi top K ở 1 batch.
        self.assertEqual(g["baseline_ranking_only"]["attacks_in_top_k"], 3)
        self.assertEqual(g["batches_where_gate_changed_top_k"], 1)
        rc = g["random_order_control"]["2"]
        self.assertAlmostEqual(rc["expected_attacks_in_top_k"], 2.0)  # 2*2/4 + 2*2/4 + 2*0/2
        self.assertEqual(g["comparator_ranking_only"]["attacks_in_top_k"], 3)
        self.assertEqual(g["comparison"], {"baseline_wins": 1, "ties": 0, "baseline_losses": 1,
                                           "attacks_in_top_k_difference": 0})
        self.assertEqual(report["outcome_status"], "reported_with_comparator")
        self.assertIn("Recall@K", (self.root / "out" / "summary.md").read_text(encoding="utf-8"))

    def test_missing_comparator_is_reported_incomplete(self):
        report = self.run_eval(comparator=False)
        self.assertEqual(report["outcome_status"], "incomplete_missing_comparator")
        self.assertIsNone(report["per_seed"]["43"]["ranking"]["comparison"])
        with self.assertRaises(ValueError):
            final_ml.run(self.protocol, self.data, self.scores, self.root / "c", {"42": self.comparator["42"]})

    def test_metadata_must_match_hash_and_ids(self):
        self.write_protocol(test_metadata_sha256="0" * 64)
        with self.assertRaises(ValueError):
            self.run_eval("m1")
        write_csv(self.data / "test_metadata.csv", ["record_id", "stime"],
                  [(r[0], STIME[r[0]]) for r in ROWS[:-1]])
        self.write_protocol()
        with self.assertRaises(ValueError):
            self.run_eval("m2")

    def test_protocol_requires_ranking_block(self):
        self.write_protocol(ranking={})
        with self.assertRaises(ValueError):
            self.run_eval("r")

    def test_wilson_bounds(self):
        lo, hi = final_ml.wilson(4540, 5017)
        self.assertAlmostEqual(lo, 0.896494, places=5)
        self.assertAlmostEqual(hi, 0.912733, places=5)
        self.assertEqual(final_ml.wilson(0, 0), [None, None])


if __name__ == "__main__":
    unittest.main()
