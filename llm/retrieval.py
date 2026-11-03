"""Retrieval từ khóa local, không gọi API hoặc thay đổi application state."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from app.backend.models.contracts import BriefJob
from llm.input_validation import load_job, validate_job

DEFAULT_CORPUS = Path(__file__).parent / "corpus" / "development.md"
INDEX_VERSION = "keyword-overlap-v1"


def tokens(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return set(re.findall(r"[^\W_]+(?:_[^\W_]+)*", normalized))


@dataclass(frozen=True)
class Passage:
    source_id: str
    text: str


@dataclass(frozen=True)
class RetrievedPassage:
    source_id: str
    text: str
    score: int


class Retriever:
    def __init__(self, corpus_path: str | Path = DEFAULT_CORPUS):
        path = Path(corpus_path)
        raw = path.read_bytes()
        self.corpus_version = "dev-sha256:" + hashlib.sha256(raw).hexdigest()
        self.index_version = INDEX_VERSION
        self.passages: list[Passage] = []
        seen: set[str] = set()
        # Một heading cấp 2 là một đoạn; phần đầu mô tả provenance không index.
        # Text passages nhất quán LF/CRLF; corpus version vẫn hash bytes gốc.
        text = raw.decode("utf-8").replace("\r\n", "\n")
        for section in re.split(r"(?m)^## ", text)[1:]:
            heading, _, body = section.partition("\n")
            anchor = heading.strip()
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", anchor):
                raise ValueError("Corpus cần heading ID ASCII ổn định.")
            source_id = f"{path.name}#{anchor}"
            if source_id in seen or not body.strip():
                raise ValueError("Corpus có ID trùng hoặc đoạn rỗng.")
            seen.add(source_id)
            self.passages.append(Passage(source_id, body.strip()))

    def search(self, query: str, k: int = 3) -> list[RetrievedPassage]:
        if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= 10:
            raise ValueError("k phải là số nguyên từ 1 đến 10.")
        query_tokens = tokens(query)
        hits = []
        for passage in self.passages:
            score = len(query_tokens & tokens(passage.text))
            if score:
                hits.append(RetrievedPassage(passage.source_id, passage.text, score))
        # Điểm là số token trùng, không phải xác suất hoặc confidence.
        return sorted(hits, key=lambda item: (-item.score, item.source_id))[:k]

    def for_job(self, job: BriefJob, k: int = 3) -> list[RetrievedPassage]:
        checked = validate_job(job.model_dump())
        features = checked.allowed_evidence.get("features", {})
        if not isinstance(features, dict):
            raise ValueError("Evidence features phải là dictionary.")
        # Chỉ dùng tên feature cho truy vấn ban đầu: không dùng ID hay priority
        # để suy ra tài liệu/đáp án. Giá trị đầy đủ chỉ dùng ở bước evidence.
        return self.search(" ".join(features.keys()), k=k)


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrieval development, không gọi Gemini")
    parser.add_argument("--job", required=True)
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    parser.add_argument("--k", type=int, default=3)
    args = parser.parse_args()
    retriever = Retriever(args.corpus)
    hits = retriever.for_job(load_job(args.job), k=args.k)
    print(json.dumps({
        "status": "retrieved" if hits else "insufficient_evidence",
        "corpus_version": retriever.corpus_version,
        "index_version": retriever.index_version,
        "passages": [asdict(hit) for hit in hits],
    }, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
