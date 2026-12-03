import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "ml/experiments/threshold_sweep_b2.py"

spec = importlib.util.spec_from_file_location("threshold_sweep_b2_under_test", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ThresholdSweepManifestHashTests(unittest.TestCase):
    def test_lf_and_crlf_manifest_bytes_have_same_normalized_hash(self):
        lf = b"alpha\nbeta\n"
        crlf = b"alpha\r\nbeta\r\n"
        expected = hashlib.sha256(lf).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            lf_path = Path(tmp) / "manifest-lf.json"
            crlf_path = Path(tmp) / "manifest-crlf.json"
            lf_path.write_bytes(lf)
            crlf_path.write_bytes(crlf)

            self.assertEqual(
                module.sha256_file_lf_normalized(lf_path), expected
            )
            self.assertEqual(
                module.sha256_file_lf_normalized(crlf_path), expected
            )

    def test_raw_file_hash_remains_byte_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            lf_path = Path(tmp) / "manifest-lf.json"
            crlf_path = Path(tmp) / "manifest-crlf.json"
            lf_path.write_bytes(b"alpha\n")
            crlf_path.write_bytes(b"alpha\r\n")

            self.assertNotEqual(
                module.sha256_file(lf_path),
                module.sha256_file(crlf_path),
            )

    def test_source_digest_must_match_canonical_digest(self):
        canonical = "a" * 64
        self.assertTrue(
            module.manifest_hash_matches_canonical(canonical, canonical)
        )
        self.assertTrue(
            module.manifest_hash_matches_canonical(canonical.upper(), canonical)
        )
        self.assertFalse(
            module.manifest_hash_matches_canonical("922495" + "0" * 58, canonical)
        )
        self.assertFalse(module.manifest_hash_matches_canonical(None, canonical))

    def test_all_seeds_must_match(self):
        canonical = "b" * 64
        self.assertTrue(
            module.all_source_manifest_hashes_match_canonical(
                [canonical, canonical, canonical], canonical
            )
        )
        self.assertFalse(
            module.all_source_manifest_hashes_match_canonical(
                [canonical, "922495" + "0" * 58, canonical], canonical
            )
        )
        self.assertFalse(
            module.all_source_manifest_hashes_match_canonical([], canonical)
        )


if __name__ == "__main__":
    unittest.main()
