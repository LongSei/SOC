import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import pandas as pd

from data.audit_near_duplicates import DEFAULT_SPEC, load_spec, main, run, text_sha256
from data.prepare_split import sha256

COLUMNS = json.loads(
    (Path(__file__).resolve().parents[2] / "data/reports/unsw-nb15-dataset-v2/split_manifest.json")
    .read_text(encoding="utf-8-sig"))["feature_columns"]


def row(**values):
    base = {column: 0 for column in COLUMNS}
    base.update({"proto": "tcp", "state": "FIN", "service": "-", "dsport": 80, "sttl": 254})
    base.update(values)
    return base


# (features, label, attack_cat) theo split. Mọi dòng khác nhau trên 43 features
# giữa các split; một số chỉ khác sport/stcpb/sttl để key thô hơn gộp lại.
FIXTURE = {
    "train": [
        (row(sport=1), 0, "Normal"),
        (row(sport=2), 0, "Normal"),
        (row(sport=3), 0, "Normal"),
        (row(sport=5, dsport=21, sbytes=900), 1, "Exploits"),
        (row(sport=5, dsport=21, sbytes=900), 1, "Exploits"),
        (row(sport=6, dsport=53, proto="udp", sttl=254), 1, "DoS"),
    ],
    "validation": [
        (row(sport=9), 0, "Normal"),
        (row(sport=11, dsport=443, stcpb=1), 0, "Normal"),
        (row(sport=12, dsport=443, stcpb=2), 0, "Normal"),
        (row(sport=13, dsport=443, stcpb=3), 0, "Normal"),
        (row(sport=14, dsport=443, stcpb=4), 1, "Fuzzers"),
        (row(sport=15, dsport=443, stcpb=5), 1, "Exploits"),
        (row(sport=6, dsport=53, proto="udp", sttl=62), 1, "DoS"),
    ],
    "test": [
        (row(sport=7), None, None),
    ],
}
EXACT_GROUPS = 13  # train 5 + validation 7 + test 1


def write_dataset(root: Path, unique_groups=EXACT_GROUPS):
    root.mkdir(parents=True)
    offset = 0
    for split, rows in FIXTURE.items():
        ids = [f"r{offset + i}" for i in range(len(rows))]
        offset += len(rows)
        pd.DataFrame([r[0] for r in rows], columns=COLUMNS).to_csv(root / f"{split}_features.csv", index=False)
        pd.DataFrame({"record_id": ids, "source_file": "fixture.csv",
                      "source_row": range(len(rows))}).to_csv(root / f"{split}_ids.csv", index=False)
        if split != "test":  # nhãn test cố ý không tồn tại: audit không được cần tới nó
            pd.DataFrame({"record_id": ids, "label": [r[1] for r in rows],
                          "attack_cat": [r[2] for r in rows]}).to_csv(root / f"{split}_ground_truth.csv", index=False)
    artifacts = {path.name: {"sha256": sha256(path)} for path in sorted(root.glob("*.csv"))}
    manifest = {"dataset_version": "2.0.0", "feature_columns": COLUMNS, "artifacts": artifacts,
                "feature_overlap": {"unique_feature_groups": unique_groups}}
    (root / "split_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


class NearDuplicateAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write_dataset(self.root / "dataset")

    def tearDown(self):
        self.tmp.cleanup()

    def audit(self, name="out"):
        return run(self.root / "dataset", self.root / name)

    def test_exact43_reproduces_v2_guarantees_without_test_labels(self):
        report = self.audit()
        self.assertEqual(report["sanity"]["status"], "passed")
        self.assertFalse(report["test_labels_read"])
        self.assertNotIn("test_ground_truth.csv", report["input_sha256"])
        exact = report["keys"]["exact43"]
        self.assertEqual(exact["total_groups"], EXACT_GROUPS)
        self.assertEqual(exact["by_split"]["train"]["rows_in_multi_row_groups"], 2)
        self.assertTrue(all(p["shared_groups"] == 0 for p in exact["cross_split"].values()))
        self.assertEqual(exact["label_purity"]["validation"]["groups_with_both_labels"], 0)
        self.assertTrue((self.root / "out/summary.md").read_text(encoding="utf-8").startswith("# Audit"))

    def test_strict_key_merges_rows_differing_only_in_random_connection_fields(self):
        strict = self.audit()["keys"]["strict"]
        self.assertEqual(strict["columns_used"], 40)
        self.assertEqual(strict["by_split"]["train"]["groups"], 3)
        tv = strict["cross_split"]["train__validation"]
        self.assertEqual(tv["validation_rows_in_shared_groups"], 1)
        self.assertEqual(strict["cross_split"]["train__test"]["test_rows_in_shared_groups"], 1)
        normal = strict["validation_seen_in_train"]["by_label"]["normal"]
        self.assertEqual((normal["key_seen_in_train"], normal["train_majority_same_label"]), (1, 1))
        self.assertEqual(strict["validation_seen_in_train"]["by_label"]["attack"]["key_seen_in_train"], 0)

    def test_label_purity_counts_minority_and_attacks_hidden_in_normal_groups(self):
        purity = self.audit()["keys"]["strict"]["label_purity"]["validation"]
        self.assertEqual(purity["groups_with_both_labels"], 1)
        self.assertEqual(purity["rows_in_groups_with_both_labels"], 5)
        self.assertEqual(purity["minority_label_rows"], 2)
        self.assertEqual(purity["attack_rows_in_normal_majority_groups"], 2)
        self.assertEqual(purity["normal_rows_in_attack_majority_groups"], 0)
        self.assertEqual(purity["attack_groups_with_multiple_attack_cat"], 1)
        self.assertEqual(purity["attack_rows_in_multi_attack_cat_groups"], 2)
        self.assertEqual(purity["by_attack_cat"]["Fuzzers"]["in_normal_majority_groups"], 1)
        self.assertEqual(purity["by_attack_cat"]["DoS"]["in_groups_with_both_labels"], 0)

    def test_dropping_ttl_exposes_attack_seen_in_train(self):
        no_ttl = self.audit()["keys"]["strict_noTTL"]["validation_seen_in_train"]
        self.assertEqual(no_ttl["by_label"]["attack"]["key_seen_in_train"], 1)
        self.assertEqual(no_ttl["attack_by_attack_cat"]["DoS"],
                         {"attack_rows": 1, "key_seen_in_train": 1, "train_majority_attack": 1})

    def test_checksum_mismatch_stops_before_reading(self):
        with (self.root / "dataset/validation_features.csv").open("a") as stream:
            stream.write("\n")
        with self.assertRaisesRegex(ValueError, "Checksum mismatch: validation_features.csv"):
            self.audit()

    def test_existing_output_is_not_overwritten(self):
        (self.root / "out").mkdir()
        with self.assertRaises(FileExistsError):
            self.audit()

    def test_spec_reading_test_labels_is_rejected(self):
        spec = json.loads(DEFAULT_SPEC.read_text(encoding="utf-8"))
        spec["labels"]["read"].append("test")
        path = self.root / "bad.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "never for test"):
            load_spec(path)

    def test_sanity_failure_is_reported_and_exit_code_nonzero(self):
        write_dataset(self.root / "mismatch", unique_groups=EXACT_GROUPS + 1)
        code = main([str(self.root / "mismatch"), "--output-dir", str(self.root / "out2")])
        self.assertEqual(code, 2)
        report = json.loads((self.root / "out2/report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["sanity"]["status"], "failed")


    def test_outputs_are_written_with_lf_on_every_os(self):
        original = Path.write_text
        calls = []

        def spy(path, data, *args, **kwargs):
            calls.append((path.name, kwargs.get("newline")))
            return original(path, data, *args, **kwargs)

        with mock.patch.object(Path, "write_text", autospec=True, side_effect=spy):
            self.audit()
        self.assertEqual(sorted(calls), [("report.json", "\n"), ("summary.md", "\n")])
        for name in ("report.json", "summary.md"):
            self.assertNotIn(b"\r", (self.root / "out" / name).read_bytes())

    def test_code_and_spec_hashes_ignore_crlf_checkout(self):
        lf, crlf = self.root / "lf.txt", self.root / "crlf.txt"
        lf.write_bytes(b"a\nb\n")
        crlf.write_bytes(b"a\r\nb\r\n")
        self.assertEqual(text_sha256(lf), text_sha256(crlf))
        self.assertEqual(text_sha256(crlf), hashlib.sha256(b"a\nb\n").hexdigest())
        report = self.audit()
        self.assertEqual(report["spec_sha256"], text_sha256(DEFAULT_SPEC))

    def test_spec_saved_with_utf8_bom_is_accepted(self):
        path = self.root / "bom.json"
        path.write_bytes(b"\xef\xbb\xbf" + DEFAULT_SPEC.read_bytes())
        self.assertEqual(load_spec(path)["audit_version"], "1.0.0")

if __name__ == "__main__":
    unittest.main()
