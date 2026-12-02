"""Inventory/verify gói bàn giao D offline; không đọc .env hoặc gọi provider."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def digest(path, *, canonical=False):
    data = path.read_bytes()
    return hashlib.sha256(data.replace(b"\r\n", b"\n") if canonical else data).hexdigest()


def local_path(root, relative):
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts or "\\" in relative or ":" in relative or not relative:
        raise ValueError("Đường dẫn phải tương đối trong repo")
    result = (root / relative).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("Đường dẫn thoát khỏi repo")
    return result


def inventory(root=ROOT):
    root = Path(root).resolve()
    paths = set()
    for pattern in ("llm/*.py", "tests/llm/*.py", "tests/llm/fixtures/**/*.json", "app/ui/brief/*.tsx", "llm/requirements*.txt", "llm/evaluation/*.md", "llm/evaluation/*.json", "llm/history/*.md", "llm/learning/*.md"):
        paths.update(p.relative_to(root).as_posix() for p in root.glob(pattern))
    paths.update([
        "llm/runtime/public-pdfs-reviewed.v1.json", "llm/runtime/legacy-development.v1.json",
        "llm/corpus/sources.reviewed.v1.json", "llm/corpus/source-rights.v1.json",
        "llm/evaluation/event-query-dev.v1.json", "llm/evaluation/public-pdfs-spans.v2.json",
        "llm/evaluation/v0.4.0-D-rubric-lock.md", "llm/evaluation/v0.4.0-D-user-study-protocol.md",
        "llm/reports/v0.3.0-D-live-reviewed/generation-summary.json",
        "llm/reports/v0.3.0-D-live-reviewed/generation-cases.json",
        "llm/reports/v0.3.0-D-pilot-rubric/human-reviews.csv",
        "llm/reports/v0.5.0-D-evaluation/rubric-eval-pilot.json",
        "llm/reports/v0.5.0-D-evaluation/retrieval-dev-eval.json",
        "llm/reports/v0.6.0-D-monitoring/verification.json",
        "llm/corpus/development.md", "app/ui/package.json", "app/ui/package-lock.json",
        "llm/README.md", "llm/RUNBOOK.md", "llm/handoff/v1.0.0/README.md", "llm/handoff/v1.0.0/gallery.json",
        "llm/handoff/v1.0.0/acceptance-matrix.json", "contracts/v1/catalog.yaml", "app/backend/models/contracts.py",
        "docs/decisions.yaml", "shared/policy.v1.yaml", "shared/ownership.v1.yaml",
        "prototype/requirements.lock.txt",
        "llm/reports/v0.5.0-D-evaluation/pilot-reconciliation.v2.json",
        "llm/reports/v0.5.0-D-evaluation/answer-keys.json",
        "llm/reports/v0.5.0-D-evaluation/README.md",
        "llm/handoff/v1.0.0/CURRENT_STATUS.md",
        "llm/handoff/v1.0.0/ARTIFACT_TRANSFER.md",
    ])
    entries = [{"path": name, "sha256": digest(local_path(root, name), canonical=True)} for name in sorted(paths)]
    profile = json.loads((root / "llm/runtime/public-pdfs-reviewed.v1.json").read_text(encoding="utf-8"))
    sources = json.loads((root / "llm/corpus/sources.reviewed.v1.json").read_text(encoding="utf-8"))["sources"]
    rights = {s["document_id"]: s for s in json.loads((root / "llm/corpus/source-rights.v1.json").read_text(encoding="utf-8"))["sources"]}
    source_inventory = []
    for source in sources:
        right = rights[source["document_id"]]
        if source["sha256"] != right["source_sha256"]:
            raise ValueError("Source/rights digest không khớp")
        source_inventory.append({k: source[k] for k in ("document_id", "title", "publisher", "url", "revision", "sha256")})
        source_inventory[-1].update(reuse_status=right["reuse_status"], redistribute_raw_or_build=right["redistribute_raw_or_build"], rights_record="llm/corpus/source-rights.v1.json", guidance_mapping=[{"step_id": g["step_id"], "page": g.get("page"), "reviewed": g.get("reviewed", False)} for g in source.get("guidance", [])])
    return {"format_version": 2, "hash_mode": "lf-normalized-text-sha256", "task_id": "v1.0.0-D", "scope": "review_candidate_not_release", "files": entries,
            "runtime_profile": profile, "sources": source_inventory,
            "external_artifacts": [{"path": "artifacts/corpus/builds/public-pdfs-reviewed-v1/corpus.json", "required_for": "source runtime", "distributed": False}],
            "limits": ["Hashes không chứng minh chất lượng hoặc quyền phân phối", "Không bao gồm .env/key/raw PDF/prompt/user data", "Chưa có final evaluation và peer review"]}


def verify(root, manifest):
    errors, seen = [], set()
    if not isinstance(manifest, dict):
        return ["Manifest sai schema"]
    if manifest.get("format_version") not in (1, 2) or not isinstance(manifest.get("files"), list) or not manifest["files"]:
        return ["Manifest rỗng hoặc sai format"]
    canonical = manifest["format_version"] == 2
    if canonical and manifest.get("hash_mode") != "lf-normalized-text-sha256":
        return ["Hash mode không được hỗ trợ"]
    for entry in manifest["files"]:
        try:
            name, expected = entry["path"], entry["sha256"]
            if not isinstance(name, str) or not isinstance(expected, str) or len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
                raise ValueError("Entry sai schema")
            path = local_path(Path(root), name)
            name = path.relative_to(Path(root).resolve()).as_posix()
            if name in seen:
                raise ValueError("Entry trùng")
            seen.add(name)
            if not path.is_file() or digest(path, canonical=canonical) != expected:
                raise ValueError("File thiếu hoặc hash sai")
        except (KeyError, TypeError, ValueError, OSError):
            errors.append("Entry không hợp lệ, thiếu file hoặc hash không khớp")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "verify"])
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "build":
            body = inventory()
            args.manifest.parent.mkdir(parents=True, exist_ok=True)
            args.manifest.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        else:
            errors = verify(ROOT, json.loads(args.manifest.read_text(encoding="utf-8")))
            if errors:
                print(json.dumps({"status": "fail", "error_count": len(errors)}))
                return 1
        print(json.dumps({"status": "pass", "action": args.action}))
        return 0
    except (ValueError, OSError, KeyError, TypeError):
        print(json.dumps({"status": "fail", "reason": "invalid_or_missing_artifact"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
