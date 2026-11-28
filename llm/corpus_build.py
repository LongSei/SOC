"""Build corpus local có provenance; không tải mạng, gọi LLM hoặc ghi state C."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
from importlib.metadata import version
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
from zipfile import ZipFile

BUILD_VERSION = "source-word-chunks-v1"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Non-finite JSON")))


@dataclass(frozen=True)
class Section:
    text: str
    section: str
    page: int | None = None


class TextHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.ignored = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored += 1
        if tag in {"p", "div", "li", "h1", "h2", "h3", "br", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.ignored = max(0, self.ignored - 1)
        if tag in {"p", "div", "li", "h1", "h2", "h3", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def extract(path: Path) -> list[Section]:
    """Page là chỉ số PDF vật lý 1-based; không đoán số trang in trên tài liệu."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ValueError("PDF cần môi trường riêng có llm/requirements-corpus.txt") from exc
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise ValueError("Encrypted PDF is not supported")
        result = []
        for number, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            result.append(Section(text.replace("\r\n", "\n"), "PDF page", number))
        return result
    if suffix == ".docx":
        with ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        text = "\n\n".join("".join(n.text or "" for n in paragraph.findall(".//w:t", ns))
                             for paragraph in root.findall(".//w:p", ns))
        return [Section(text, "DOCX paragraphs; page unknown")]
    if suffix not in {".md", ".txt", ".html", ".htm"}:
        raise ValueError("Supported sources: PDF, DOCX, Markdown, TXT, HTML")
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    if suffix in {".html", ".htm"}:
        parser = TextHTML()
        parser.feed(text)
        return [Section("".join(parser.parts), "HTML text; page unknown")]
    if suffix != ".md":
        return [Section(text, "Plain text")]
    result, title, lines = [], "Introduction", []
    for line in text.splitlines(keepends=True):
        match = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if match:
            if "".join(lines).strip():
                result.append(Section("".join(lines), title))
            title, lines = match.group(1), []
        else:
            lines.append(line)
    if "".join(lines).strip():
        result.append(Section("".join(lines), title))
    return result


def validate_source(source):
    required = ("document_id", "title", "publisher", "url", "revision", "retrieved_at", "path", "sha256")
    if any(not isinstance(source.get(key), str) or not source[key].strip() for key in required):
        raise ValueError("Source metadata fields must be nonempty strings")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", source["document_id"]):
        raise ValueError("Invalid document_id")
    url = urlparse(source["url"])
    if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
        raise ValueError("Source URL must be HTTP(S) without credentials")
    if not re.fullmatch(r"[a-f0-9]{64}", source["sha256"]):
        raise ValueError("Source sha256 must be pinned")


def chunk_sections(source, sections, max_words, overlap_words):
    result = []
    for section_number, section in enumerate(sections):
        words = list(re.finditer(r"\S+", section.text))
        start = 0
        while start < len(words):
            end = min(start + max_words, len(words))
            # Prefer paragraph/sentence boundary near the latter half of the window.
            if end < len(words):
                for cut in range(end, start + max(max_words // 2, overlap_words + 1), -1):
                    after = section.text[words[cut - 1].end():words[cut].start()]
                    if "\n\n" in after or re.search(r"[.!?][\"')]*$", words[cut - 1].group()):
                        end = cut
                        break
            char_start, char_end = words[start].start(), words[end - 1].end()
            text = section.text[char_start:char_end]
            location = dict(section_number=section_number, section=section.section, page=section.page,
                            char_start=char_start, char_end=char_end)
            chunk_hash = digest(dict(source_sha256=source["sha256"], location=location, text=text))
            chunk = dict(source_id=source["document_id"] + "#" + chunk_hash[:20],
                         document_id=source["document_id"], title=source["title"], publisher=source["publisher"],
                         url=source["url"], revision=source["revision"], source_sha256=source["sha256"],
                         text=text, text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                         word_count=end - start, **location, guidance=[])
            result.append(chunk)
            if end == len(words):
                break
            start = end - overlap_words
    return result


def build(manifest_path, output_dir, *, max_words=400, overlap_words=60):
    if type(max_words) is not int or type(overlap_words) is not int or not 20 <= max_words <= 2000 or not 0 <= overlap_words < max_words // 2:
        raise ValueError("Require 20..2000 max_words and 0 <= overlap_words < max_words/2")
    manifest_path, output_dir = Path(manifest_path).resolve(), Path(output_dir)
    if output_dir.exists():
        raise FileExistsError("Use a new corpus build directory")
    manifest = read_json(manifest_path)
    sources = manifest.get("sources", [])
    if not sources or len({s.get("document_id") for s in sources}) != len(sources):
        raise ValueError("Require sources with unique document_id")
    chunks, documents, extracted, extraction = [], [], [], []
    for source in sorted(sources, key=lambda s: s["document_id"]):
        validate_source(source)
        path = (manifest_path.parent / source["path"]).resolve()
        if hashlib.sha256(path.read_bytes()).hexdigest() != source["sha256"]:
            raise ValueError("Source checksum mismatch: " + source["document_id"])
        sections = extract(path)
        extraction.append(dict(document_id=source["document_id"], format=path.suffix.lower(),
                               extractor="pypdf:" + version("pypdf") if path.suffix.lower() == ".pdf" else "stdlib:" + BUILD_VERSION,
                               sections=len(sections), empty_sections=sum(not s.text.strip() for s in sections)))
        document_chunks = chunk_sections(source, sections, max_words, overlap_words)
        if not document_chunks:
            raise ValueError("Source has no extracted text; OCR/manual extraction needed: " + source["document_id"])
        seen_steps = set()
        for step in source.get("guidance", []):
            if not isinstance(step, dict) or not all(isinstance(step.get(key), str) and step[key].strip()
                                                  for key in ("step_id", "instruction", "source_quote", "conditions")):
                raise ValueError("Guidance requires step_id/instruction/source_quote/conditions")
            if step["step_id"] in seen_steps or any(c in step["instruction"] + step["conditions"] for c in "[]"):
                raise ValueError("Duplicate step or reserved citation characters")
            seen_steps.add(step["step_id"])
            matches = [c for c in document_chunks if step["source_quote"] in c["text"]
                       and (step.get("page") is None or step["page"] == c["page"])]
            if not matches:
                raise ValueError("Guidance quote must occur in a chunk; inspect chunk boundaries: " + step["step_id"])
            if step.get("reviewed") is True:
                if not isinstance(step.get("reviewed_by"), str) or not step["reviewed_by"].strip():
                    raise ValueError("Reviewed guidance needs actual reviewer name")
                for chunk in matches:
                    chunk["guidance"].append(step)
        chunks.extend(document_chunks)
        documents.append({key: value for key, value in source.items() if key not in {"path", "guidance"}})
        extracted.extend(dict(document_id=source["document_id"], section_number=i,
                              section=s.section, page=s.page, text=s.text) for i, s in enumerate(sections))
    body = dict(format_version=1, build_version=BUILD_VERSION,
                manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(), extraction=extraction,
                config=dict(unit="whitespace_words", max_words=max_words, overlap_words=overlap_words),
                documents=documents, chunks=chunks,
                limitations=["Extraction needs visual spot-check; page is physical PDF page or null.",
                             "Reviewed flag records supplied metadata, not independent proof of review.",
                             "Source provenance is not semantic entailment or benchmark acceptance."])
    body["corpus_sha256"] = digest(body)
    output_dir.mkdir(parents=True, exist_ok=False)
    (output_dir / "corpus.json").write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "extracted.json").write_text(json.dumps(extracted, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return body


def load_build(path):
    body = read_json(path)
    expected = body.get("corpus_sha256")
    if body.get("format_version") != 1 or not expected or digest({k: v for k, v in body.items() if k != "corpus_sha256"}) != expected:
        raise ValueError("Corpus build version/checksum mismatch")
    chunks = body.get("chunks", [])
    if not chunks or len({c["source_id"] for c in chunks}) != len(chunks):
        raise ValueError("Corpus chunk IDs missing/duplicate")
    for chunk in chunks:
        if not chunk["text"].strip() or hashlib.sha256(chunk["text"].encode()).hexdigest() != chunk["text_sha256"]:
            raise ValueError("Chunk text checksum mismatch")
    return body


def main():
    parser = argparse.ArgumentParser(description="Build corpus có nguồn, chunks và guidance đã review")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--max-words", type=int, default=400)
    parser.add_argument("--overlap-words", type=int, default=60)
    args = parser.parse_args()
    body = build(args.manifest, args.output_dir, max_words=args.max_words, overlap_words=args.overlap_words)
    print(json.dumps(dict(corpus_sha256=body["corpus_sha256"], documents=len(body["documents"]),
                          chunks=len(body["chunks"]), reviewed_steps=sum(len(c["guidance"]) for c in body["chunks"]))))


if __name__ == "__main__":
    main()
