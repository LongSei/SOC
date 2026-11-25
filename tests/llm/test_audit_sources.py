import json
from pathlib import Path

import pytest

from llm.audit_sources import audit_sources


@pytest.fixture
def inventory(source_manifest, tmp_path):
    manifest = json.loads(source_manifest.read_text())
    manifest["sources"][0]["url"] = "https://docs.zeek.org/test-reference.html"
    source_manifest.write_text(json.dumps(manifest), encoding="utf-8")
    rights = dict(version=1, reviewed_at="2026-11-19", sources=[dict(
        document_id="test-source", source_sha256=manifest["sources"][0]["sha256"],
        rights_basis="Synthetic fixture", attribution="Test publisher, test revision, test URL",
        reuse_status="synthetic-only", redistribute_raw_or_build=False,
        evidence_urls=["https://docs.zeek.org/test-license"], local_notice=None,
        limitations="Not approval for a real source.")])
    path = tmp_path / "rights.json"
    path.write_text(json.dumps(rights), encoding="utf-8")
    return source_manifest, path


def test_inventory_separates_review_from_rights_and_checks_actual_bytes(inventory):
    report = audit_sources(*inventory, verify_files=True)
    assert report["status"] == "inventory_checked" and report["sources"][0]["source_bytes_verified"]
    assert report["common_benchmark_status"] == "blocked_DEC03"
    assert report["independent_approval"] is False
    assert "path" not in report["sources"][0]
    (inventory[0].parent / "source.md").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        audit_sources(*inventory, verify_files=True)


@pytest.mark.parametrize("change", ["stale-hash", "missing-source", "duplicate-source", "no-attribution"])
def test_inventory_cannot_claim_review_for_different_or_unattributed_source(inventory, change):
    manifest, path = inventory
    rights = json.loads(path.read_text())
    if change == "stale-hash":
        rights["sources"][0]["source_sha256"] = "0" * 64
    elif change == "missing-source":
        rights["sources"] = []
    elif change == "duplicate-source":
        rights["sources"].append(rights["sources"][0])
    else:
        rights["sources"][0]["attribution"] = ""
    path.write_text(json.dumps(rights), encoding="utf-8")
    with pytest.raises(ValueError):
        audit_sources(manifest, path)


def test_checked_in_inventory_covers_pinned_manifest_without_assuming_local_pdfs():
    report = audit_sources(Path("llm/corpus/sources.reviewed.v1.json"), Path("llm/corpus/source-rights.v1.json"))
    assert len(report["sources"]) == 3
    assert not any(row["source_bytes_verified"] for row in report["sources"])
    assert not any(row["redistribute_raw_or_build"] for row in report["sources"])
