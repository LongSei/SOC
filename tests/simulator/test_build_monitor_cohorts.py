import csv
import json
from pathlib import Path
import tempfile
import unittest

from simulator.build_monitor_cohorts import PERIOD_BOUNDARY, build, middle_block
from simulator.events import file_sha256, load_replay

ROOT = Path(__file__).resolve().parents[2]


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


class MonitorCohortTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dataset = self.root / "dataset"
        self.dataset.mkdir()
        with (ROOT / "data/reports/unsw-nb15-audit-v1/feature_inventory.csv").open() as stream:
            columns = [r["column"] for r in csv.DictReader(stream)
                       if r["column"] not in {"srcip", "dstip", "stime", "ltime", "label", "attack_cat"}]
        frames = {"features": [], "ids": [], "metadata": [], "ground_truth": []}
        # 40 dòng P1 (stime trước mốc, ô FTP trống) và 30 dòng P2 (sau mốc, ô FTP = 0); ghi xáo thứ tự.
        stimes = [PERIOD_BOUNDARY - 1000 + i for i in range(40)] + [PERIOD_BOUNDARY + i for i in range(30)]
        for k, stime in reversed(list(enumerate(stimes))):
            p2 = stime >= PERIOD_BOUNDARY
            row = {c: "0" for c in columns}
            row.update(proto="tcp", service="-", state="FIN", sbytes=str(k),
                       ct_ftp_cmd="0" if p2 else "", is_ftp_login="0" if p2 else "", ct_flw_http_mthd="0" if p2 else "")
            frames["features"].append(row)
            frames["ids"].append({"record_id": f"r-{k:03d}", "source_file": "f.csv", "source_row": k + 1})
            frames["metadata"].append({"record_id": f"r-{k:03d}", "srcip": "192.0.2.1", "stime": str(stime)})
            frames["ground_truth"].append({"record_id": f"r-{k:03d}", "label": int(k % 7 == 0),
                                           "attack_cat": "DoS" if k % 7 == 0 else "Normal"})
        for suffix, rows in frames.items():
            write_csv(self.dataset / f"validation_{suffix}.csv", rows)
        manifest = {"dataset_version": "2.0.0", "input_contract_ready": True, "feature_columns": columns,
                    "artifacts": {p.name: {"sha256": file_sha256(p)} for p in self.dataset.glob("*.csv")}}
        (self.dataset / "split_manifest.json").write_text(json.dumps(manifest))

    def test_middle_blocks_switch_point_and_no_labels_in_runtime(self):
        out = self.root / "cohorts"
        summary = build(self.dataset, out, p1_block=20, p2_block=10, shift_p1=10)
        self.assertEqual(summary["selection"]["p1_block_start"], 10)
        self.assertEqual(summary["selection"]["p2_block_start"], 10)
        control, cm, _ = load_replay(out / "control/runtime/replay.jsonl")
        shift, sm, _ = load_replay(out / "shift/runtime/replay.jsonl")
        self.assertEqual([e["features"]["sbytes"] for e in control], list(range(10, 30)))
        self.assertEqual([e["features"]["sbytes"] for e in shift], list(range(10, 20)) + list(range(50, 60)))
        self.assertEqual(sm["switch_event_index"], 10)
        self.assertIsNone(cm["switch_event_index"])
        self.assertIsNone(shift[9]["features"]["ct_ftp_cmd"])
        self.assertEqual(shift[10]["features"]["ct_ftp_cmd"], 0)
        self.assertEqual({e["run_id"] for e in control}, {"monitor-control"})
        self.assertEqual({e["run_id"] for e in shift}, {"monitor-shift"})
        for e in control + shift:
            self.assertFalse({"label", "attack_cat", "stime", "srcip"} & set(e["features"]))
        with (out / "shift/evaluator/ground_truth.csv").open() as stream:
            truth = list(csv.DictReader(stream))
        self.assertEqual([t["period"] for t in truth], ["P1"] * 10 + ["P2"] * 10)
        self.assertEqual(sm["ground_truth_sha256"], file_sha256(out / "shift/evaluator/ground_truth.csv"))

    def test_refuses_overwrite_short_period_and_checksum_mismatch(self):
        out = self.root / "x"
        out.mkdir()
        with self.assertRaises(FileExistsError):
            build(self.dataset, out, p1_block=20, p2_block=10, shift_p1=10)
        with self.assertRaises(ValueError):
            build(self.dataset, self.root / "y", p1_block=20, p2_block=31, shift_p1=10)
        with self.assertRaises(ValueError):
            build(self.dataset, self.root / "z", p1_block=20, p2_block=10, shift_p1=21)
        with (self.dataset / "validation_features.csv").open("a") as stream:
            stream.write("\n")
        with self.assertRaises(ValueError):
            build(self.dataset, self.root / "w", p1_block=20, p2_block=10, shift_p1=10)

    def test_middle_block(self):
        self.assertEqual(middle_block(list(range(10)), 4), [3, 4, 5, 6])
        with self.assertRaises(ValueError):
            middle_block([1, 2], 3)


if __name__ == "__main__":
    unittest.main()
