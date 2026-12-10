import csv
import json
from pathlib import Path
import tempfile
import unittest

from simulator.build_demo_cohort import build, choose, window_stats
from simulator.events import file_sha256, load_replay

ROOT = Path(__file__).resolve().parents[2]


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


class DemoCohortTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dataset = self.root / "dataset"
        self.dataset.mkdir()
        with (ROOT / "data/reports/unsw-nb15-audit-v1/feature_inventory.csv").open() as stream:
            self.columns = [r["column"] for r in csv.DictReader(stream)
                            if r["column"] not in {"srcip", "dstip", "stime", "ltime", "label", "attack_cat"}]
        # 40 dòng, xáo thứ tự stime; cửa sổ 10: cửa sổ 2 (stime 20-29) có 3 loại tấn công.
        cats = {20: "DoS", 21: "Exploits", 22: "Fuzzers", 5: "DoS", 6: "DoS", 33: "Generic", 34: "Generic"}
        frames = {"features": [], "ids": [], "metadata": [], "ground_truth": []}
        for i in reversed(range(40)):
            row = {c: "0" for c in self.columns}
            row.update(proto="tcp", service="-", state="FIN", dur="0.5", sbytes=str(i), ct_ftp_cmd="")
            frames["features"].append(row)
            frames["ids"].append({"record_id": f"r-{i:03d}", "source_file": "f.csv", "source_row": i + 1})
            frames["metadata"].append({"record_id": f"r-{i:03d}", "srcip": "192.0.2.1", "stime": str(1000 + i)})
            frames["ground_truth"].append({"record_id": f"r-{i:03d}", "label": int(i in cats),
                                           "attack_cat": cats.get(i, "Normal")})
        for suffix, rows in frames.items():
            write_csv(self.dataset / f"validation_{suffix}.csv", rows)
        manifest = {"dataset_version": "2.0.0", "input_contract_ready": True, "feature_columns": self.columns,
                    "artifacts": {p.name: {"sha256": file_sha256(p)} for p in self.dataset.glob("*.csv")}}
        (self.dataset / "split_manifest.json").write_text(json.dumps(manifest))

    def test_picks_most_diverse_window_in_time_order_and_separates_truth(self):
        out = self.root / "cohort"
        summary = build(self.dataset, out, window=10)
        self.assertEqual(summary["chosen_window"], 2)
        self.assertEqual(summary["attacks_by_category"], {"DoS": 1, "Exploits": 1, "Fuzzers": 1})
        events, manifest, _ = load_replay(out / "runtime/replay.jsonl")
        self.assertEqual([e["features"]["sbytes"] for e in events], list(range(20, 30)))
        self.assertTrue(all("label" not in e["features"] for e in events))
        self.assertIsNone(events[0]["features"]["ct_ftp_cmd"])
        self.assertEqual(file_sha256(out / "runtime/event.schema.json"),
                         file_sha256(ROOT / "data/fixtures/unsw-v2-development/runtime/event.schema.json"))
        with (out / "evaluator/ground_truth.csv").open() as stream:
            truth = list(csv.DictReader(stream))
        self.assertEqual([t["event_id"] for t in truth], [e["event_id"] for e in events])
        self.assertEqual(sum(t["label"] == "1" for t in truth), 3)
        self.assertEqual(manifest["ground_truth_sha256"], file_sha256(out / "evaluator/ground_truth.csv"))

    def test_refuses_test_split_overwrite_and_checksum_mismatch(self):
        with self.assertRaises(ValueError):
            build(self.dataset, self.root / "x", split="test", window=10)
        out = self.root / "cohort"
        out.mkdir()
        with self.assertRaises(FileExistsError):
            build(self.dataset, out, window=10)
        with (self.dataset / "validation_features.csv").open("a") as stream:
            stream.write("\n")
        with self.assertRaises(ValueError):
            build(self.dataset, self.root / "y", window=10)

    def test_selection_tie_breaks(self):
        truth = [{"label": "1", "attack_cat": c} for c in ("A", "B", "A", "A", "B", "A")]
        stats = window_stats(truth, list(range(6)), 2)
        self.assertEqual([s["distinct_attack_categories"] for s in stats], [2, 1, 2])
        self.assertEqual(choose(stats)["window"], 0)


if __name__ == "__main__":
    unittest.main()
