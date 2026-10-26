import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from data.prepare_grouped import grouped_split
from data.prepare_split import split_rows, sha256
from data.load_dataset import load_split


class GroupedSplitTests(unittest.TestCase):
    def fixture(self):
        sizes = np.array([5] * 40 + [1] * 200)
        groups = np.repeat(np.arange(len(sizes)), sizes)
        x = pd.DataFrame({"group_signal": groups, **{f"f{i}": np.zeros(len(groups)) for i in range(42)}})
        y = pd.DataFrame({"label": groups % 2})
        return x, y

    def test_exact_class_quotas_coverage_and_disjoint_groups(self):
        x, y = self.fixture()
        result = grouped_split(x, y, 42)
        reference = split_rows(y, 42)
        self.assertEqual(sorted(np.concatenate(list(result.values()))), list(range(len(x))))
        for name, indices in result.items():
            self.assertEqual(y.label.iloc[indices].value_counts().to_dict(), y.label.iloc[reference[name]].value_counts().to_dict())
        names = list(result)
        for i, left in enumerate(names):
            for right in names[i + 1:]:
                self.assertFalse(set(x.group_signal.iloc[result[left]]) & set(x.group_signal.iloc[result[right]]))

    def test_seed_reproduces_same_group_membership_and_order(self):
        x, y = self.fixture()
        a, b = grouped_split(x, y, 42), grouped_split(x, y, 42)
        for name in a:
            np.testing.assert_array_equal(a[name], b[name])

    def test_conflicting_binary_labels_fail_instead_of_inventing_target(self):
        x, y = self.fixture()
        y.loc[1, "label"] = 1
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            grouped_split(x, y, 42)

    def test_group_too_large_fails_without_breaking_group(self):
        x = pd.DataFrame({"same": [0] * 40})
        y = pd.DataFrame({"label": [0] * 40})
        with self.assertRaisesRegex(ValueError, "cannot satisfy"):
            grouped_split(x, y, 42)

    def test_b_loader_blocks_test_targets(self):
        with self.assertRaisesRegex(ValueError, "evaluator"):
            load_split(Path("unused"), "test", with_labels=True)

    def test_b_loader_keeps_metadata_and_categories_outside_model_features(self):
        x, y = self.fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ids = pd.DataFrame({"record_id": [f"row-{i}" for i in range(len(x))]})
            targets = pd.DataFrame({"record_id": ids.record_id, "label": y.label, "attack_cat": "fixture"})
            for suffix, frame in [("features", x), ("ids", ids), ("ground_truth", targets)]:
                frame.to_csv(root / f"train_{suffix}.csv", index=False)
            manifest = {"dataset_version": "2.0.0", "feature_columns": list(x.columns), "artifacts": {
                p.name: {"sha256": sha256(p)} for p in root.glob("*.csv")}}
            (root / "split_manifest.json").write_text(json.dumps(manifest))
            loaded, target, loaded_ids = load_split(root, "train", with_labels=True)
            self.assertEqual(loaded.shape[1], 43)
            self.assertNotIn("record_id", loaded)
            self.assertNotIn("attack_cat", loaded)
            self.assertEqual(target.tolist(), y.label.tolist())
            self.assertEqual(loaded_ids.record_id.tolist(), ids.record_id.tolist())


if __name__ == "__main__":
    unittest.main()
