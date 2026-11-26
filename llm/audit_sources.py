"""Đối soát inventory/quyền dùng với manifest đã pin; offline, không sửa corpus."""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path

from llm.corpus_build import read_json, validate_source
from llm.source_references import source_url


def audit_sources(manifest_path, rights_path, *, verify_files=False):
    manifest_path, rights_path = Path(manifest_path), Path(rights_path)
    manifest, rights = read_json(manifest_path), read_json(rights_path)
    if rights.get("version") != 1:
        raise ValueError("Unsupported rights inventory version")
    date.fromisoformat(rights["reviewed_at"])
    sources, entries = manifest["sources"], rights["sources"]
    if (not sources or len({s["document_id"] for s in sources}) != len(sources)
            or len({s["document_id"] for s in entries}) != len(entries)
            or {s["document_id"] for s in sources} != {s["document_id"] for s in entries}):
        raise ValueError("Source/rights inventory IDs missing or duplicate")
    by_id = {s["document_id"]: s for s in entries}
    rows = []
    for source in sources:
        validate_source(source)
        entry = by_id[source["document_id"]]
        if entry["source_sha256"] != source["sha256"]:
            raise ValueError("Rights inventory snapshot mismatch")
        if not source_url(source["url"]):
            raise ValueError("Source publisher URL is outside allowlist")
        for name in ("rights_basis", "attribution", "reuse_status", "limitations"):
            if not isinstance(entry.get(name), str) or not entry[name].strip():
                raise ValueError("Missing rights/attribution/limitations")
        if not entry.get("evidence_urls") or not all(url.startswith("https://") for url in entry["evidence_urls"]):
            raise ValueError("Missing rights evidence URLs")
        if type(entry.get("redistribute_raw_or_build")) is not bool:
            raise ValueError("Redistribution decision must be explicit")
        row = dict(document_id=source["document_id"], title=source["title"], publisher=source["publisher"],
                   revision=source["revision"], retrieved_at=source["retrieved_at"], url=source["url"],
                   source_sha256=source["sha256"], source_bytes_verified=False,
                   reuse_status=entry["reuse_status"], redistribute_raw_or_build=entry["redistribute_raw_or_build"],
                   attribution=entry["attribution"], guidance_reviewed=sum(s.get("reviewed") is True for s in source.get("guidance", [])))
        if verify_files:
            path = manifest_path.parent / source["path"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != source["sha256"]:
                raise ValueError("Local source checksum mismatch")
            if entry.get("local_notice"):
                from pypdf import PdfReader
                notice = entry["local_notice"]
                text = PdfReader(path).pages[notice["page"] - 1].extract_text() or ""
                if " ".join(notice["text"].split()) not in " ".join(text.split()):
                    raise ValueError("Rights notice not found in pinned local PDF")
            row["source_bytes_verified"] = True
        rows.append(row)
    return dict(task_id="v0.2.0-D", status="inventory_checked", sources=rows,
                manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                rights_inventory_sha256=hashlib.sha256(rights_path.read_bytes()).hexdigest(),
                common_benchmark_status="blocked_DEC03", independent_approval=False,
                limitations=["Inventory check không cấp quyền mới hoặc xác nhận common corpus.",
                             "CISA copyright clearance cho tái phân phối còn thiếu; không phân phối raw/build."])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("llm/corpus/sources.reviewed.v1.json"))
    parser.add_argument("--rights", type=Path, default=Path("llm/corpus/source-rights.v1.json"))
    parser.add_argument("--verify-files", action="store_true")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = audit_sources(args.manifest, args.rights, verify_files=args.verify_files)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(dict(status=result["status"], sources=len(result["sources"]), output=str(args.output))))


if __name__ == "__main__":
    main()
