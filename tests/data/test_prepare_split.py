"""Kiểm tra bảo toàn nguồn, leakage, split, missing và overlap; không train model."""
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd
import yaml

from data.prepare_split import (DEFAULT_PROTOCOL, REPO_ROOT, clean_records,
                               deduplicate_raw, extract_metadata, inspect_overlap, normalize_ports,
                               read_sources, sha256, split_rows, write_prepared)
from data.verify_prepared import verify_prepared


class PrepareSplitTests(unittest.TestCase):
    def setUp(self):
        self.protocol = yaml.safe_load(DEFAULT_PROTOCOL.read_text(encoding="utf-8"))
        self.inventory = pd.read_csv(REPO_ROOT / self.protocol["feature_inventory"])

    def records(self, count=200):
        columns = self.inventory.column.tolist()
        raw = pd.DataFrame({c: ["0"] * count for c in columns}, dtype="string[pyarrow]")
        raw["srcip"] = pd.Series([f"192.0.2.{i}" for i in range(count)], dtype="string[pyarrow]")
        raw["label"] = pd.Series([str(i % 2) for i in range(count)], dtype="string[pyarrow]")
        raw["attack_cat"] = pd.Series(["" if i % 2 == 0 else "Backdoors" for i in range(count)], dtype="string[pyarrow]")
        raw["service"] = "-"
        raw["ct_ftp_cmd"] = ""
        sources = pd.DataFrame({"source_file": ["UNSW-NB15_1.csv"] * count,
                                "source_row": np.arange(1, count + 1)})
        return raw, sources

    def test_raw_dedup_keeps_first_and_does_not_merge_changed_ip(self):
        raw, sources = self.records(4)
        raw.loc[1] = raw.loc[0]
        before = raw.copy(deep=True)
        kept, ids = deduplicate_raw(raw, sources)
        self.assertEqual(len(kept), 3)
        self.assertEqual(ids.source_row.tolist(), [1, 3, 4])
        pd.testing.assert_frame_equal(raw, before)

    def test_port_boundaries_hex_invalid_and_missing(self):
        values = pd.Series(["0", "65535", "0XFFFF", "0x10000", "-", "65536", "-2", "80.5", " 80 ", None])
        parsed, notes = normalize_ports(values)
        self.assertEqual(parsed.tolist(), [0, 65535, 65535, -1, -1, -1, -1, -1, 80, -1])
        self.assertTrue(any(n["rule"] == "hex_to_decimal" for n in notes))

    def test_clean_preserves_missing_and_separates_ground_truth(self):
        raw, _ = self.records()
        raw.loc[1, "sport"] = "0x000c"
        raw.loc[2, "dsport"] = "0x20205321"
        before = raw.copy(deep=True)
        features, truth, _, notes = clean_records(raw, self.inventory, self.protocol)
        self.assertEqual(features.shape, (200, 43))
        self.assertFalse(set(self.protocol["exclude_from_model"]) & set(features.columns))
        self.assertTrue(features.ct_ftp_cmd.isna().all())
        self.assertTrue(features.service.eq("-").all())
        self.assertEqual(features.loc[1, "sport"], 12)
        self.assertEqual(features.loc[2, "dsport"], -1)
        self.assertEqual(set(truth.attack_cat), {"Normal", "Backdoor"})
        self.assertEqual(notes["blank_benign_to_Normal"], 100)
        pd.testing.assert_frame_equal(raw, before)

    def test_invalid_binary_label_is_not_truncated_to_zero(self):
        raw, _ = self.records()
        raw.loc[0, "label"] = "0.5"
        with self.assertRaises(ValueError):
            clean_records(raw, self.inventory, self.protocol)

    def test_positive_missing_category_is_not_invented(self):
        raw, _ = self.records()
        raw.loc[1, "attack_cat"] = ""
        with self.assertRaises(ValueError):
            clean_records(raw, self.inventory, self.protocol)

    def test_nonblank_numeric_error_is_not_silently_imputed(self):
        raw, _ = self.records()
        raw.loc[0, "dur"] = "not-a-number"
        with self.assertRaises(ValueError):
            clean_records(raw, self.inventory, self.protocol)

    def test_changed_source_fails_checksum_before_loading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "source.csv").write_text("changed")
            pd.DataFrame([{"file": "source.csv", "sha256": "0" * 64}]).to_csv(root / "manifest.csv", index=False)
            protocol = dict(self.protocol, source_manifest="manifest.csv")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                read_sources(root, protocol, repo_root=root)

    def test_split_is_reproducible_disjoint_complete_and_stratified(self):
        raw, _ = self.records()
        _, truth, _, _ = clean_records(raw, self.inventory, self.protocol)
        splits = split_rows(truth, 42)
        again = split_rows(truth, 42)
        self.assertEqual([len(s) for s in splits.values()], [160, 20, 20])
        self.assertEqual(sorted(np.concatenate(list(splits.values()))), list(range(200)))
        for name, indices in splits.items():
            np.testing.assert_array_equal(indices, again[name])
            self.assertEqual(truth.label.iloc[indices].value_counts().nunique(), 1)

    def test_metadata_preserves_raw_ip_time_proto_ports_without_targets(self):
        raw, sources = self.records()
        raw.loc[0, ["stime", "ltime", "proto", "sport", "dsport"]] = ["00123", "00124", "esp", "-", "0x20205321"]
        kept, ids = deduplicate_raw(raw, sources)
        metadata = extract_metadata(kept, ids)
        self.assertEqual(metadata.loc[0, "stime"], "00123")
        self.assertEqual(metadata.loc[0, "dsport_raw"], "0x20205321")
        self.assertEqual(metadata.loc[0, "proto"], "esp")
        self.assertFalse({"label", "attack_cat"} & set(metadata.columns))
        self.assertEqual(metadata.record_id.tolist(), ids.record_id.tolist())

    def test_port_report_keeps_protocol_context_without_changing_rule(self):
        raw, _ = self.records()
        raw.loc[0, ["proto", "dsport"]] = ["esp", "0x20205321"]
        raw.loc[1, ["proto", "sport"]] = ["icmp", "0x000c"]
        features, _, notes, _ = clean_records(raw, self.inventory, self.protocol)
        self.assertEqual(features.loc[0, "dsport"], -1)
        self.assertEqual(features.loc[1, "sport"], 12)
        self.assertTrue(any(n["proto"] == "esp" and n["rule"] == "sentinel_minus_one" for n in notes))
        self.assertTrue(any(n["proto"] == "icmp" and n["output_value"] == 12 for n in notes))

    def test_projection_overlap_and_label_conflict_are_reported(self):
        raw, sources = self.records()
        kept, _ = deduplicate_raw(raw, sources)
        features, truth, _, _ = clean_records(kept, self.inventory, self.protocol)
        report = inspect_overlap(features, truth, split_rows(truth, 42))
        self.assertEqual(report["unique_feature_groups"], 1)
        self.assertEqual(report["groups_with_conflicting_binary_labels"], 1)
        self.assertFalse(report["benchmark_ready"])
        self.assertFalse(report["split_changed_to_remove_overlap"])
        self.assertEqual(report["pairs"]["train__test"]["shared_feature_groups"], 1)

    def test_exports_align_have_checksums_and_refuse_overwrite(self):
        raw, sources = self.records()
        kept, ids = deduplicate_raw(raw, sources)
        x, y, repairs, notes = clean_records(kept, self.inventory, self.protocol)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "new-run"
            raw.to_csv(Path(tmp) / "UNSW-NB15_1.csv", index=False, header=False)
            report = write_prepared(out, x, y, ids, extract_metadata(kept, ids), split_rows(y, 42), DEFAULT_PROTOCOL,
                                    {"UNSW-NB15_1.csv": sha256(Path(tmp) / "UNSW-NB15_1.csv")}, len(raw), repairs, notes)
            for split in report["splits"]:
                features = pd.read_csv(out / f"{split}_features.csv")
                identity = pd.read_csv(out / f"{split}_ids.csv")
                truth = pd.read_csv(out / f"{split}_ground_truth.csv")
                metadata = pd.read_csv(out / f"{split}_metadata.csv", dtype=str)
                self.assertEqual(features.shape[1], 43)
                self.assertEqual(len(features), len(identity))
                self.assertEqual(identity.record_id.tolist(), truth.record_id.tolist())
                self.assertEqual(identity.record_id.tolist(), metadata.record_id.tolist())
                self.assertNotIn("record_id", features)
                self.assertTrue(features.ct_ftp_cmd.isna().all())
            for name, meta in report["artifacts"].items():
                self.assertEqual(sha256(out / name), meta["sha256"])
            self.assertEqual(json.loads((out / "split_manifest.json").read_text())["seed"], 42)
            self.assertTrue(verify_prepared(out, Path(tmp))["metadata_source_values_verified"])
            with self.assertRaises(FileExistsError):
                write_prepared(out, x, y, ids, extract_metadata(kept, ids), split_rows(y, 42), DEFAULT_PROTOCOL, {}, len(raw), repairs, notes)

    def test_duplicate_split_positions_fail_before_export(self):
        raw, sources = self.records()
        kept, ids = deduplicate_raw(raw, sources)
        x, y, repairs, notes = clean_records(kept, self.inventory, self.protocol)
        splits = split_rows(y, 42)
        splits["test"] = splits["validation"].copy()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "invalid-run"
            with self.assertRaisesRegex(ValueError, "overlap"):
                write_prepared(out, x, y, ids, extract_metadata(kept, ids), splits, DEFAULT_PROTOCOL, {}, len(raw), repairs, notes)
            self.assertFalse(out.exists())

    def test_metadata_reordered_ids_fail_before_export(self):
        raw, sources = self.records()
        kept, ids = deduplicate_raw(raw, sources)
        x, y, repairs, notes = clean_records(kept, self.inventory, self.protocol)
        wrong = extract_metadata(kept, ids).iloc[::-1].reset_index(drop=True)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "invalid-metadata"
            with self.assertRaisesRegex(ValueError, "metadata"):
                write_prepared(out, x, y, ids, wrong, split_rows(y, 42), DEFAULT_PROTOCOL, {}, len(raw), repairs, notes)
            self.assertFalse(out.exists())

    def test_export_verifier_rejects_reordered_metadata_even_with_new_checksum(self):
        raw, sources = self.records()
        kept, ids = deduplicate_raw(raw, sources)
        x, y, repairs, notes = clean_records(kept, self.inventory, self.protocol)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "tampered"
            report = write_prepared(out, x, y, ids, extract_metadata(kept, ids), split_rows(y, 42), DEFAULT_PROTOCOL,
                                    {}, len(raw), repairs, notes)
            path = out / "train_metadata.csv"
            frame = pd.read_csv(path, dtype=str).iloc[::-1]
            frame.to_csv(path, index=False)
            report["artifacts"][path.name]["sha256"] = sha256(path)
            (out / "split_manifest.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "Metadata ID order"):
                verify_prepared(out)


if __name__ == "__main__":
    unittest.main()
