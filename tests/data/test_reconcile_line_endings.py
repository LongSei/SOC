import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("reconcile", ROOT / "data/reconcile_line_endings.py")
reconcile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reconcile)

LF = b"record_id,label\n1,0\n2,1\n"
CRLF = LF.replace(b"\n", b"\r\n")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ReconcileLineEndingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "a.csv").write_bytes(LF)
        (self.root / "b.csv").write_bytes(CRLF)

    def tearDown(self):
        self.tmp.cleanup()

    def test_classifies_each_variant(self):
        report = reconcile.reconcile(self.root, {
            "a.csv": sha(CRLF),          # Windows checkout of an LF file
            "b.csv": sha(LF),            # LF checkout of a CRLF file
        })
        status = {row["file"]: row["status"] for row in report["files"]}
        self.assertEqual(status, {"a.csv": "crlf_variant", "b.csv": "lf_variant"})
        report = reconcile.reconcile(self.root, {"a.csv": sha(LF), "b.csv": "0" * 64})
        status = {row["file"]: row["status"] for row in report["files"]}
        self.assertEqual(status, {"a.csv": "raw_match", "b.csv": "no_match"})

    def test_hashes_match_whole_file_transforms_across_chunk_boundaries(self):
        data = b"x" * 9 + b"\r\n" + b"y\n" * 5 + b"z"
        old = reconcile.CHUNK
        try:
            for size in range(1, 8):
                reconcile.CHUNK = size
                (self.root / "c.csv").write_bytes(data)
                got = reconcile.hashes_for(self.root, "c.csv")
                lf = data.replace(b"\r\n", b"\n")
                self.assertEqual(got["raw_sha256"], sha(data))
                self.assertEqual(got["lf_sha256"], sha(lf))
                self.assertEqual(got["crlf_sha256"], sha(lf.replace(b"\n", b"\r\n")))
        finally:
            reconcile.CHUNK = old

    def test_reads_members_from_zip(self):
        archive = self.root / "pkg.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("a.csv", LF)
        report = reconcile.reconcile(archive, {"a.csv": sha(CRLF)})
        self.assertEqual(report["files"][0]["status"], "crlf_variant")

    def test_rejects_traversal_and_bad_input(self):
        with self.assertRaises(ValueError):
            reconcile.reconcile(self.root, {"../x.csv": "0" * 64})
        with self.assertRaises(ValueError):
            reconcile.reconcile(self.root, {"a.csv": "short"})
        with self.assertRaises(ValueError):
            reconcile.reconcile(self.root, {})

    def test_cli_refuses_overwrite_and_writes_lf(self):
        observed = self.root / "observed.json"
        observed.write_text(json.dumps({"observed": {"a.csv": sha(CRLF)}}), encoding="utf-8")
        out = self.root / "out.json"
        self.assertEqual(reconcile.main(["--source", str(self.root), "--observed", str(observed),
                                         "--output", str(out)]), 0)
        self.assertNotIn(b"\r\n", out.read_bytes())
        with self.assertRaises(SystemExit):
            reconcile.main(["--source", str(self.root), "--observed", str(observed), "--output", str(out)])


if __name__ == "__main__":
    unittest.main()
