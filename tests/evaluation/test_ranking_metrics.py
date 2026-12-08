import csv
import json
from pathlib import Path
import tempfile
import unittest

from evaluation import ranking_metrics as rm

# Batch N=4 theo stime: [a1,b1,a2,b2] [b3,a3,b4,a4] [b5,b6]. t_R=0.5, t_H=0.9; a4 thiếu score.
STIME = {"a1": 1, "b1": 2, "a2": 3, "b2": 4, "b3": 5, "a3": 6, "b4": 7, "a4": 8, "b5": 9, "b6": 9}
ROWS = [
    ("a1", 1, "Exploits", 0.95), ("a2", 1, "Fuzzers", 0.70), ("a3", 1, "Fuzzers", 0.40),
    ("a4", 1, "DoS", None),
    ("b1", 0, "Normal", 0.10), ("b2", 0, "Normal", 0.60), ("b3", 0, "Normal", 0.92),
    ("b4", 0, "Normal", 0.20), ("b5", 0, "Normal", 0.30), ("b6", 0, "Normal", 0.05),
]
COMPARATOR = {"a1": 0.1, "b1": 0.9, "a2": 0.8, "b2": 0.2, "b3": 0.5, "a3": 0.99, "b4": 0.4,
              "a4": 0.98, "b5": 0.3, "b6": 0.2}


def write_csv(path, header, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


class RankingMetricsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        for split in ("validation", "test"):
            write_csv(self.data / f"{split}_ids.csv", ["record_id", "source_file", "source_row"],
                      [(r[0], "x.csv", i) for i, r in enumerate(ROWS)])
            write_csv(self.data / f"{split}_ground_truth.csv", ["record_id", "label", "attack_cat"],
                      [(r[0], r[1], r[2]) for r in ROWS])
            write_csv(self.data / f"{split}_metadata.csv", ["record_id", "stime"],
                      [(r[0], STIME[r[0]]) for r in reversed(ROWS)])
        self.scores = self.root / "scores.csv"
        write_csv(self.scores, ["record_id", "score"], [(r[0], r[3]) for r in ROWS if r[3] is not None])
        self.comparator = self.root / "comparator.csv"
        write_csv(self.comparator, ["record_id", "score"], sorted(COMPARATOR.items()))

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, name="out", split="validation", **kw):
        kw.setdefault("t_r", 0.5)
        kw.setdefault("t_h", 0.9)
        kw.setdefault("batch_size", 4)
        return rm.run(self.data, split, {"42": self.scores}, self.root / name, **kw)

    def test_per_batch_values(self):
        rows = self.run_tool()["per_seed"]["42"]["per_batch"]
        b0, b1, b2 = rows
        # Batch 0: thứ tự a1, a2, b2, b1 -> AP 1; cần 2 attack, xem 2 event, không FP xen giữa.
        self.assertEqual((b0["ap_full_batch"], b0["depth_90_full_batch"], b0["excess_90_full_batch"]), (1.0, 2, 0))
        self.assertEqual((b0["alerts_t_R"], b0["tp_t_R"], b0["fp_t_R"]), (3, 2, 1))
        self.assertEqual((b0["excess_90_t_R"], b0["unreachable_90_t_R"], b0["excess_last_detected_t_R"]), (0, False, 0))
        self.assertEqual((b0["alerts_t_H"], b0["fp_t_H"]), (1, 0))
        # Batch 1: a4 thiếu score vẫn trong mẫu số; b3 đứng đầu -> AP 0,25; không thể đạt 90%.
        self.assertEqual(b1["ap_full_batch"], 0.25)
        self.assertIsNone(b1["depth_90_full_batch"])
        self.assertEqual((b1["fp_t_R"], b1["tp_t_R"], b1["unreachable_90_t_R"], b1["undetermined"]), (1, 0, True, 1))
        self.assertEqual(b1["fp_t_H"], 1)
        # Batch 2: không attack -> AP N/A, không alert.
        self.assertIsNone(b2["ap_full_batch"])
        self.assertEqual((b2["attacks"], b2["fp_t_R"], b2["n"]), (0, 0, 2))

    def test_pooled_keeps_unreachable_batches_visible(self):
        r = self.run_tool()
        p = r["per_seed"]["42"]["pooled"]
        self.assertEqual((p["batches"], p["batches_with_attack"], p["attacks"], p["undetermined"]), (3, 2, 4, 1))
        self.assertEqual(p["ap_full_batch"], {"macro_mean_over_batches_with_attack": 0.625, "min": 0.25})
        self.assertEqual(p["fp_t_R_per_batch"], {"batches": 3, "total": 2, "mean": 2 / 3, "median": 1, "p90": 1, "max": 1})
        self.assertEqual(p["fp_t_R_per_batch_without_attack"]["total"], 0)
        self.assertEqual(p["batches_unreachable_90_t_R"], 1)
        self.assertEqual(p["excess_90_t_R"]["batches"], 1)
        self.assertEqual(p["fp_t_H_per_batch"]["total"], 1)
        cats = r["per_seed"]["42"]["per_attack_category"]
        self.assertEqual(cats["Fuzzers"]["recall_at_t_R"], 0.5)
        self.assertTrue(cats["Fuzzers"]["rare"] is False)   # rare chỉ theo danh sách truyền vào
        summary = (self.root / "out" / "summary.md").read_text(encoding="utf-8")
        self.assertIn("không đạt", summary)
        saved = json.loads((self.root / "out" / "ranking-metrics.json").read_text(encoding="utf-8"))
        self.assertFalse(saved["post_hoc"])

    def test_comparator_uses_threshold_free_metrics(self):
        r = self.run_tool(comparator_paths={"42": self.comparator})
        c = r["per_seed"]["42"]["comparison"]
        # Batch 0: baseline AP 1 > 0,5; batch 1: 0,25 < 1. FP xen giữa: batch 0 thắng (0 < 2), batch 1 bỏ qua (N/A).
        self.assertEqual(c["ap_full_batch"], {"baseline_wins": 1, "ties": 0, "baseline_losses": 1})
        self.assertEqual(c["excess_90_full_batch"], {"baseline_wins": 1, "ties": 0, "baseline_losses": 0})
        self.assertNotIn("fp_t_R_per_batch", r["per_seed"]["42"]["comparator"]["pooled"])

    def test_without_thresholds_reports_only_ranking(self):
        r = self.run_tool(t_r=None, t_h=None)
        s = r["per_seed"]["42"]
        self.assertNotIn("fp_t_R", s["per_batch"][0])
        self.assertNotIn("per_attack_category", s)
        self.assertEqual(s["pooled"]["ap_full_batch"]["min"], 0.25)

    def test_test_split_requires_post_hoc_flag_and_matching_hashes(self):
        with self.assertRaisesRegex(ValueError, "post-hoc"):
            self.run_tool(split="test")
        protocol = self.root / "protocol.json"
        protocol.write_text(json.dumps({"test_ids_sha256": "0" * 64, "test_ground_truth_sha256": "0" * 64,
                                        "test_metadata_sha256": "0" * 64}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Hash test"):
            self.run_tool(split="test", allow_test_post_hoc=True, protocol_path=protocol)
        files = rm.split_files(self.data, "test")
        protocol.write_text(json.dumps({f"test_{k}_sha256": rm.final_ml.text_sha256(p) for k, p in files.items()}),
                            encoding="utf-8")
        r = self.run_tool("ok", split="test", allow_test_post_hoc=True, protocol_path=protocol)
        self.assertEqual((r["post_hoc"], r["protocol_hash_check"]), (True, "matches_protocol"))

    def test_rejects_bad_inputs_and_overwrite(self):
        self.run_tool()
        with self.assertRaises(FileExistsError):
            self.run_tool()
        with self.assertRaisesRegex(ValueError, "t_R"):
            self.run_tool("x1", t_r=None)
        with self.assertRaisesRegex(ValueError, "t_R < t_H"):
            self.run_tool("x2", t_r=0.9, t_h=0.5)
        with self.assertRaisesRegex(ValueError, "seed"):
            self.run_tool("x3", comparator_paths={"43": self.comparator})

    def test_cli(self):
        code = rm.main(["--dataset-root", str(self.data), "--split", "validation", "--scores", f"42={self.scores}",
                        "--t-r", "0.5", "--t-h", "0.9", "--batch-size", "4", "--output-dir", str(self.root / "cli")])
        self.assertEqual(code, 0)
        self.assertTrue((self.root / "cli" / "summary.md").exists())


if __name__ == "__main__":
    unittest.main()
