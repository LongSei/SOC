"""Retrieval từ khóa local, không gọi API hoặc thay đổi application state."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from collections import Counter
from copy import deepcopy
from pathlib import Path
import re
import unicodedata

from app.backend.models.contracts import BriefJob
from llm.input_validation import load_job, validate_job
from llm.query_scope import QUERY_SCOPE_VERSION, unsupported_query_reason

DEFAULT_CORPUS = Path(__file__).parent / "corpus" / "development.md"
INDEX_VERSION = "keyword-overlap-v2:" + QUERY_SCOPE_VERSION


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
    score: float
    metadata: dict | None = None
    guidance: tuple[dict, ...] = ()


STOP_WORDS = frozenset("a an and are as at be by for from in is it of on or that the this to with".split())


def bm25_tokens(text):
    return [word for word in re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())
            if word not in STOP_WORDS]


def query_for_features(features):
    """Observations → vocabulary, không đoán loại tấn công hoặc dùng routing IDs/score."""
    parts = []
    proto = features.get("proto")
    if isinstance(proto, str) and proto in {"tcp", "udp", "icmp", "esp"}:
        parts.extend([proto, "network traffic connection analysis"])
    service = features.get("service")
    if isinstance(service, str) and service in {"http", "https", "dns", "ftp", "ftp-data", "smtp", "ssh", "ssl", "dhcp", "snmp"}:
        parts.extend([service, "service logs investigation"])
    def number(name):
        value = features.get(name)
        return value if type(value) in {int, float} and 0 <= value <= 1e300 and math.isfinite(value) else None
    if any(number(key) is not None for key in ("sbytes", "dbytes")):
        parts.append("network traffic bytes evidence analysis")
        left, right = number("sbytes"), number("dbytes")
        if left is not None and right is not None and max(left, right) > 0 and max(left, right) >= 10 * max(min(left, right), 1):
            parts.append("asymmetric traffic validate context")
    if any(number(key) is not None for key in ("spkts", "dpkts")):
        parts.append("packets network evidence")
    if any(number(key) is not None for key in ("ct_dst_src_ltm", "ct_srv_src", "ct_srv_dst")):
        parts.append("connections logs correlation investigation")
    if parts:
        parts.append("incident detection analysis verification evidence triage")
    return " ".join(parts)


class Retriever:
    def __init__(self, corpus_path: str | Path | None = None, *, min_query_coverage: float | None = None):
        if corpus_path is None:
            if min_query_coverage is not None:
                raise ValueError("Runtime coverage phải được pin trong retrieval profile.")
            from llm.runtime_config import runtime_retriever
            self.__dict__.update(vars(runtime_retriever()))
            return
        path = Path(corpus_path)
        configured = min_query_coverage if min_query_coverage is not None else 0.0
        if isinstance(configured, bool) or not isinstance(configured, (int, float)) or not math.isfinite(configured) or not 0 <= configured <= 1:
            raise ValueError("min_query_coverage phải hữu hạn trong [0,1]")
        self.min_query_coverage = float(configured)
        self.k = 3
        self.runtime_profile_id = None  # Constructor có path là công cụ/DI, không phải runtime profile.
        self.built = path.suffix.lower() == ".json"
        self._chunks = {}
        self._documents = {}
        self.disclaimer = "Corpus development chưa được duyệt, không phải playbook chung. "
        if self.built:
            from llm.corpus_build import load_build, digest
            body = load_build(path)
            self.corpus_version = "source-sha256:" + body["corpus_sha256"]
            self.index_version = "bm25-v1:" + digest(dict(corpus=self.corpus_version, k1=1.5, b=0.75,
                                                          tokenizer="nfkc-word-stop-en-v1",
                                                          query_scope=QUERY_SCOPE_VERSION,
                                                          min_query_coverage=self.min_query_coverage))[:16]
            self._chunks = {c["source_id"]: c for c in body["chunks"]}
            self._documents = {document["document_id"]: document for document in body["documents"]}
            self.passages = [Passage(c["source_id"], c["text"]) for c in body["chunks"]]
            self._terms = {p.source_id: Counter(bm25_tokens(p.text)) for p in self.passages}
            self._df = Counter(term for terms in self._terms.values() for term in terms)
            self._average_length = sum(sum(t.values()) for t in self._terms.values()) / len(self.passages)
            self.disclaimer = "Corpus nguồn đã pin phiên bản; chưa thay playbook chung hoặc review ngữ nghĩa. "
            return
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

    def search(self, query: str, k: int | None = None) -> list[RetrievedPassage]:
        k = self.k if k is None else k
        if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= 10:
            raise ValueError("k phải là số nguyên từ 1 đến 10.")
        if not isinstance(query, str):
            raise ValueError("Query phải là chuỗi")
        if unsupported_query_reason(query) is not None:
            return []
        if self.built:
            query_terms = set(bm25_tokens(query))
            coverage = sum(term in self._df for term in query_terms) / len(query_terms) if query_terms else 0.0
            if coverage < self.min_query_coverage:
                return []
            hits = []
            for passage in self.passages:
                terms = self._terms[passage.source_id]
                length, score = sum(terms.values()), 0.0
                for term in query_terms:
                    frequency = terms.get(term, 0)
                    if frequency:
                        idf = math.log(1 + (len(self.passages) - self._df[term] + .5) / (self._df[term] + .5))
                        score += idf * frequency * 2.5 / (frequency + 1.5 * (.25 + .75 * length / max(self._average_length, 1)))
                if score > 0:
                    chunk = self._chunks[passage.source_id]
                    meta = {key: chunk[key] for key in ("document_id", "title", "url", "revision", "section", "page", "char_start", "char_end", "source_sha256")}
                    document = self._documents[chunk["document_id"]]
                    meta.update(document_role=document.get("document_role", "unspecified"),
                                usage_limits=document.get("usage_limits", "Reference text is not Event evidence."))
                    hits.append(RetrievedPassage(passage.source_id, passage.text, score, meta, tuple(deepcopy(chunk["guidance"]))))
            return sorted(hits, key=lambda item: (-item.score, item.source_id))[:k]
        query_tokens = tokens(query)
        hits = []
        for passage in self.passages:
            score = len(query_tokens & tokens(passage.text))
            if score:
                hits.append(RetrievedPassage(passage.source_id, passage.text, score))
        # Điểm là số token trùng, không phải xác suất hoặc confidence.
        return sorted(hits, key=lambda item: (-item.score, item.source_id))[:k]

    def for_job(self, job: BriefJob, k: int | None = None) -> list[RetrievedPassage]:
        checked = validate_job(job.model_dump())
        features = checked.allowed_evidence.get("features", {})
        if not isinstance(features, dict):
            raise ValueError("Evidence features phải là dictionary.")
        if self.built:
            return self.search(query_for_features(features), k=k)
        # Chỉ dùng tên feature cho truy vấn ban đầu: không dùng ID hay priority
        # để suy ra tài liệu/đáp án. Giá trị đầy đủ chỉ dùng ở bước evidence.
        return self.search(" ".join(features.keys()), k=k)

    def resolve(self, source_id):
        """C có thể dùng resolver này để cung cấp source viewer; không gọi HTTP."""
        if self.built:
            if source_id not in self._chunks:
                raise KeyError("Unknown source_id")
            # JSON copy để caller không thể mutate index/guidance trong worker.
            chunk = self._chunks[source_id]
            return json.loads(json.dumps(dict(chunk, document=self._documents[chunk["document_id"]])))
        for passage in self.passages:
            if passage.source_id == source_id:
                return asdict(passage)
        raise KeyError("Unknown source_id")


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrieval development, không gọi Gemini")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--job")
    inputs.add_argument("--query")
    inputs.add_argument("--resolve", help="Đọc chunk, URL, section/page và provenance theo source_id")
    parser.add_argument("--corpus", default=None, help="Corpus build JSON hoặc legacy Markdown; mặc định D_CORPUS_PATH")
    parser.add_argument("--k", type=int, default=3)
    parser.add_argument("--min-query-coverage", type=float, default=None)
    args = parser.parse_args()
    retriever = Retriever(args.corpus, min_query_coverage=args.min_query_coverage)
    if args.resolve:
        print(json.dumps(retriever.resolve(args.resolve), ensure_ascii=False, indent=2))
        return
    hits = retriever.for_job(load_job(args.job), k=args.k) if args.job else retriever.search(args.query, k=args.k)
    print(json.dumps({
        "status": "retrieved" if hits else "insufficient_evidence",
        "corpus_version": retriever.corpus_version,
        "index_version": retriever.index_version,
        "passages": [asdict(hit) for hit in hits],
    }, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
