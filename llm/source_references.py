"""Chiếu citation từ snapshot đang chạy; không đọc path/URL do client cung cấp."""
import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


SOURCE_HOSTS = frozenset({"www.cisa.gov", "cisa.gov", "doi.org", "nvlpubs.nist.gov", "docs.zeek.org"})


class ReferenceVersionMismatch(ValueError):
    pass


def source_url(value, page=None):
    """Chỉ mở nguồn HTTPS thuộc publisher allowlist; không fetch phía server."""
    if not isinstance(value, str) or any(ord(c) <= 32 for c in value) or "\\" in value:
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.hostname not in SOURCE_HOSTS
                or parsed.username or parsed.password or parsed.port not in (None, 443)):
            return None
    except ValueError:
        return None
    fragment = f"page={page}" if type(page) is int and page > 0 and parsed.path.lower().endswith(".pdf") else parsed.fragment
    return urlunsplit(parsed._replace(fragment=fragment))


def resolve_reference(retriever, source_id, corpus_version, index_version=None):
    if corpus_version != retriever.corpus_version or (index_version is not None and index_version != retriever.index_version):
        raise ReferenceVersionMismatch("SOURCE_VERSION_MISMATCH")
    source = retriever.resolve(source_id)
    document = source.get("document", {})
    rights = json.loads((Path(__file__).parent / "corpus/source-rights.v1.json").read_text(encoding="utf-8"))
    notice = next((entry for entry in rights["sources"] if entry["document_id"] == source.get("document_id")
                   and entry["source_sha256"] == source.get("source_sha256")), {})
    # Chỉ chiếu trường cần đọc; không trả raw path, reviewer hay hướng dẫn không dùng.
    return {
        "source_id": source["source_id"], "text": source["text"],
        "title": source.get("title", source_id), "publisher": source.get("publisher"),
        "revision": source.get("revision"), "section": source.get("section"),
        "page": source.get("page"), "source_sha256": source.get("source_sha256"),
        "url": source_url(source.get("url"), source.get("page")),
        "usage_limits": document.get("usage_limits", retriever.disclaimer),
        "attribution": notice.get("attribution"),
        "license_url": "https://creativecommons.org/licenses/by/4.0/" if notice.get("reuse_status", "").startswith("cc-by-4.0-") else None,
        "corpus_version": retriever.corpus_version, "index_version": retriever.index_version,
    }
