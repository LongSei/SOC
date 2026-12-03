"""Kiểm tính toàn vẹn gói bàn giao; không cần provider hoặc raw corpus."""
import copy
import hashlib
import pytest
from llm.handoff_bundle import verify, local_path


def fixture_manifest(tmp_path):
    (tmp_path / "input.txt").write_text("snapshot", encoding="utf-8")
    return {"format_version": 1, "files": [{"path": "input.txt", "sha256": hashlib.sha256(b"snapshot").hexdigest()}]}


def test_hash_detects_tampering_and_missing_input(tmp_path):
    manifest = fixture_manifest(tmp_path)
    assert verify(tmp_path, manifest) == []
    (tmp_path / "input.txt").write_text("changed")
    assert verify(tmp_path, manifest)
    (tmp_path / "input.txt").unlink()
    assert verify(tmp_path, manifest)


@pytest.mark.parametrize("name", ["../secret", "/secret", "C:/secret", "a\\secret", ""])
def test_path_cannot_read_outside_repo(tmp_path, name):
    with pytest.raises(ValueError):
        local_path(tmp_path, name)


def test_empty_duplicate_and_bad_hash_rejected(tmp_path):
    manifest = fixture_manifest(tmp_path)
    duplicate = copy.deepcopy(manifest)
    duplicate["files"] *= 2
    assert verify(tmp_path, duplicate)
    manifest["files"][0]["sha256"] = "not-a-hash"
    assert verify(tmp_path, manifest)
    assert verify(tmp_path, {"format_version": 1, "files": []})


def test_committed_inventory_matches_current_files():
    import json
    from llm.handoff_bundle import ROOT
    manifest = json.loads((ROOT / "llm/handoff/v1.0.0/artifact-manifest.json").read_text(encoding="utf-8"))
    assert verify(ROOT, manifest) == []
    assert len(manifest["sources"]) == 3
    assert all(not s["redistribute_raw_or_build"] for s in manifest["sources"])


@pytest.mark.parametrize("manifest", [None, [], {}, {"format_version": 1, "files": [None]}, {"format_version": 1, "files": [1]}])
def test_malformed_manifest_fails_closed(tmp_path, manifest):
    assert verify(tmp_path, manifest)


def test_gallery_preserves_historical_versions_and_failure_samples():
    import json
    from llm.handoff_bundle import ROOT
    gallery = json.loads((ROOT / "llm/handoff/v1.0.0/gallery.json").read_text(encoding="utf-8"))
    history = json.loads((ROOT / "llm/reports/v0.3.0-D-live-reviewed/generation-summary.json").read_text(encoding="utf-8"))
    assert all(gallery["versions"][k] == history[k] for k in gallery["versions"])
    assert {s["category"] for s in gallery["samples"]} >= {"success", "no_source", "critical_rejection"}
    assert any(s["status"] == "failure" and s["provider_attempts"] == 0 for s in gallery["samples"])
    assert all("input" not in s and "result" not in s and len(s["input_sha256"]) == 64 for s in gallery["samples"])


def test_v2_text_inventory_is_stable_across_windows_checkout_newlines(tmp_path):
    from llm.handoff_bundle import digest
    path = tmp_path / "text.md"
    path.write_bytes(b"line1\nline2\n")
    expected = digest(path, canonical=True)
    manifest = {"format_version": 2, "hash_mode": "lf-normalized-text-sha256",
                "files": [{"path": "text.md", "sha256": expected}]}
    path.write_bytes(b"line1\r\nline2\r\n")
    assert verify(tmp_path, manifest) == []
    path.write_bytes(b"changed\r\n")
    assert verify(tmp_path, manifest)
    manifest["hash_mode"] = "unknown"
    assert verify(tmp_path, manifest)
