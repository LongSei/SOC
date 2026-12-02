"""Đối soát hash quan sát được (ví dụ trên Windows) với file gốc, theo từng kiểu line ending.

Với mỗi file, tính SHA-256 của bytes gốc, của bản chuẩn hóa LF và của bản CRLF, rồi
xếp hash quan sát vào một trong: raw_match, crlf_variant, lf_variant, no_match.
Chỉ đọc file được liệt kê trong --observed; không đọc nhãn test nếu không được liệt kê.
Chỉ dùng stdlib, đọc theo luồng nên chạy được với file vài trăm MB.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zipfile

CHUNK = 1 << 22


def _hash_stream(stream):
    raw, lf, crlf = hashlib.sha256(), hashlib.sha256(), hashlib.sha256()
    size = 0
    carry = b""
    while True:
        chunk = stream.read(CHUNK)
        if not chunk:
            break
        raw.update(chunk)
        size += len(chunk)
        data = carry + chunk
        # Giữ lại "\r" cuối chunk để không tách đôi một cặp "\r\n".
        carry = b"\r" if data.endswith(b"\r") else b""
        if carry:
            data = data[:-1]
        normalized = data.replace(b"\r\n", b"\n")
        lf.update(normalized)
        crlf.update(normalized.replace(b"\n", b"\r\n"))
    if carry:
        lf.update(carry)
        crlf.update(carry)
    return {"raw_sha256": raw.hexdigest(), "lf_sha256": lf.hexdigest(),
            "crlf_sha256": crlf.hexdigest(), "size_bytes": size}


def hashes_for(source: Path, name: str) -> dict:
    source = Path(source)
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive, archive.open(name) as stream:
            return _hash_stream(stream)
    path = (source / name).resolve()
    if not path.is_relative_to(source.resolve()):
        raise ValueError(f"Path ngoài source: {name}")
    with path.open("rb") as stream:
        return _hash_stream(stream)


def classify(observed: str, computed: dict) -> str:
    if observed == computed["raw_sha256"]:
        return "raw_match"
    if observed == computed["crlf_sha256"]:
        return "crlf_variant"
    if observed == computed["lf_sha256"]:
        return "lf_variant"
    return "no_match"


def reconcile(source: Path, observed: dict) -> dict:
    if not isinstance(observed, dict) or not observed:
        raise ValueError("observed phải là mapping tên file -> sha256")
    rows = []
    for name in sorted(observed):
        value = observed[name]
        if not isinstance(value, str) or len(value) != 64:
            raise ValueError(f"Hash quan sát không hợp lệ: {name}")
        computed = hashes_for(source, name)
        rows.append({"file": name, "observed_sha256": value, **computed,
                     "status": classify(value, computed)})
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {"files": rows, "status_counts": counts}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Thư mục dataset hoặc file zip gốc")
    parser.add_argument("--observed", type=Path, required=True,
                        help="JSON: {'observed': {file: sha256}, 'observed_sources': {...}}")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("Output đã tồn tại; không ghi đè")
    spec = json.loads(args.observed.read_text(encoding="utf-8-sig"))
    report = reconcile(args.source, spec["observed"])
    report = {
        "tool": "data/reconcile_line_endings.py",
        "source_name": args.source.name,
        "source_sha256": _sha256_file(args.source) if args.source.is_file() else None,
        "observed_sources": spec.get("observed_sources", {}),
        **report,
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    print(json.dumps(report["status_counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
