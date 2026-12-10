"""Retriever của RAG lab trên KB card (``llm/lab/README.md``).

Thành phần (bật/tắt theo variant config, xem ``llm/lab/variants.py``):

- BM25 trên ``title + text`` của card, cùng tokenizer (``llm.retrieval.bm25_tokens``) và tham số runtime
  (k1=1.5, b=0.75, idf ``log(1 + (N - df + .5) / (df + .5))``). Lab không áp coverage gate hay query-scope guard
  của runtime vì truy vấn sinh từ template, không phải câu hỏi người dùng.
- Dense (tùy chọn): ``Embedder`` cắm được; bản thật dùng fastembed ``TextEmbedding`` ``BAAI/bge-small-en-v1.5``.
- RRF (Cormack, Clarke & Buettcher, SIGIR 2009): ``score = sum 1 / (k + rank)``, k=60, rank bắt đầu từ 1.
- Cross-encoder rerank (tùy chọn): ``Reranker`` cắm được; bản thật fastembed ``TextCrossEncoder``
  ``Xenova/ms-marco-MiniLM-L-6-v2`` (Nogueira & Cho 2019).
- Rerank nhanh (protocol v2, ``rerank_pool``/``rerank_words``/``rerank_batch``): chỉ rerank top-N ứng viên mỗi slot
  trên đoạn rút gọn (tiêu đề + N từ đầu), mọi slot gộp vào một lần gọi ``score_pairs`` nếu reranker có.
- MMR (Carbonell & Goldstein, SIGIR 1998), lambda 0.7, tương đồng cosine embedding hoặc Jaccard token.
- Abstention kiểu CRAG (Yan et al. 2024): slot technique bị bỏ khi điểm cao nhất (rerank nếu có, nếu không là
  điểm fused) nhỏ hơn ngưỡng chọn trên dev.
- Mở rộng đồ thị trên ``kb.graph``: observation -suggests-> technique, technique <-> mitigation.
- Lọc slot theo kind: explain = feature/zeek_field, technique = technique/category, response = playbook/mitigation.
- Direct injection cho explain (ý tưởng eX-NIDS, Houssel et al. 2025): đưa thẳng card feature của các feature lệch
  nhiều nhất, không qua retrieval.
- Ô bằng chứng tất định (protocol v4, R10/R11, ``evidence_slot``): mỗi quan sát đã kích hoạt lấy 1 thẻ feature
  evidence, còn chỗ thì lấy feature lệch, trần ``explain_max`` thẻ. R11 thêm xếp hạng theo ``tail_rarity`` và gộp
  feature cùng nghĩa (``merge_same_meaning``).
- Chỗ dành riêng (protocol v6, R15, ``reserved_deviation_slots``): bằng chứng tối đa ``explain_max - 1`` thẻ, 1 chỗ
  cho feature lệch nhất theo ``tail_rarity`` (vị trí phân vị train) chưa có thẻ và không đồng nghĩa cùng chiều
  (``V6_SAME_MEANING_GROUPS``) với thẻ đã có; không có ứng viên thì trả chỗ cho bằng chứng.

fastembed chỉ được import khi tạo ``FastEmbedEmbedder``/``FastEmbedReranker``. Hàm retrieve chỉ nhận features
(kiểm key cấm) và profile; không có tham số nào cho nhãn.
"""
from __future__ import annotations

import math
import time
from collections import Counter, defaultdict
from typing import Any, Callable, Mapping, Protocol, Sequence

import numpy as np

from llm.lab.profiler import check_features
from llm.lab.queries import baseline_query, observation_query, slot_queries

K1, B = 1.5, 0.75
RRF_K = 60
MMR_LAMBDA = 0.7
DENSE_MODEL = "BAAI/bge-small-en-v1.5"
RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
KINDS = frozenset({"feature", "technique", "mitigation", "playbook", "zeek_field", "category"})
SLOTS = ("explain", "technique", "response")
SLOT_KINDS = {
    "explain": frozenset({"feature", "zeek_field"}),
    "technique": frozenset({"technique", "category"}),
    "response": frozenset({"playbook", "mitigation"}),
}
KIND_SLOT = {kind: slot for slot, kinds in SLOT_KINDS.items() for kind in kinds}


def bm25_tokens(text: str) -> list[str]:
    from llm.retrieval import bm25_tokens as runtime_tokens
    return runtime_tokens(text)


class Embedder(Protocol):
    def embed_queries(self, texts: Sequence[str]) -> np.ndarray: ...

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray: ...


class Reranker(Protocol):
    def score(self, query: str, documents: Sequence[str]) -> list[float]: ...

    # Tùy chọn (protocol v2, ``rerank_batch``): chấm nhiều cặp (query, document) trong một lần gọi model.
    # Reranker không có hàm này thì gọi ``score`` theo từng query.
    # def score_pairs(self, pairs: Sequence[tuple[str, str]]) -> list[float]: ...


def _normalize(matrix: np.ndarray) -> np.ndarray:
    matrix = np.asarray(matrix, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1.0, norms)


class FastEmbedEmbedder:
    def __init__(self, model_name: str = DENSE_MODEL, cache_dir: str | None = None, threads: int | None = None):
        from fastembed import TextEmbedding
        self.model_name = model_name
        self.model = TextEmbedding(model_name=model_name, cache_dir=cache_dir, threads=threads)

    def embed_queries(self, texts):
        return _normalize(np.array(list(self.model.query_embed(list(texts)))))

    def embed_passages(self, texts):
        return _normalize(np.array(list(self.model.passage_embed(list(texts)))))


class FastEmbedReranker:
    def __init__(self, model_name: str = RERANK_MODEL, cache_dir: str | None = None, threads: int | None = None):
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        self.model_name = model_name
        self.model = TextCrossEncoder(model_name=model_name, cache_dir=cache_dir, threads=threads)

    def score(self, query, documents):
        return [float(x) for x in self.model.rerank(query, list(documents))]

    def score_pairs(self, pairs):
        return [float(x) for x in self.model.rerank_pairs(list(pairs))]


def validate_kb(kb: Mapping[str, Any]) -> None:
    cards = kb.get("cards")
    if not isinstance(cards, list) or not cards:
        raise ValueError("KB cần danh sách cards không rỗng")
    seen = set()
    for card in cards:
        for key in ("card_id", "kind", "title", "text"):
            if not isinstance(card.get(key), str):
                raise ValueError(f"Card thiếu trường chuỗi {key}")
        if card["kind"] not in KINDS:
            raise ValueError("Card kind không hợp lệ: " + card["kind"])
        if card["card_id"] in seen:
            raise ValueError("card_id trùng: " + card["card_id"])
        seen.add(card["card_id"])


class LabIndex:
    """Index dựng một lần cho KB: BM25 postings, embedding card (lười), đồ thị."""

    def __init__(self, kb: Mapping[str, Any], embedder: Embedder | None = None, reranker: Reranker | None = None):
        started = time.perf_counter()
        validate_kb(kb)
        self.kb = kb
        self.embedder, self.reranker = embedder, reranker
        self.cards = list(kb["cards"])
        self.ids = [c["card_id"] for c in self.cards]
        self.pos = {cid: i for i, cid in enumerate(self.ids)}
        self.by_id = {c["card_id"]: c for c in self.cards}
        self.kind = [c["kind"] for c in self.cards]
        self.texts = [(c["title"] + "\n" + c["text"]).strip() for c in self.cards]
        self.terms = [Counter(bm25_tokens(t)) for t in self.texts]
        self.token_sets = [frozenset(t) for t in self.terms]
        self.lengths = [sum(t.values()) for t in self.terms]
        self.n = len(self.cards)
        self.average_length = sum(self.lengths) / self.n
        self.df = Counter(term for terms in self.terms for term in terms)
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, terms in enumerate(self.terms):
            for term, frequency in terms.items():
                self.postings[term].append((i, frequency))
        self.category_map = dict(kb.get("category_map", {}))
        self.suggests: dict[str, list[str]] = defaultdict(list)
        self.mitigations: dict[str, set[str]] = defaultdict(set)
        for edge in kb.get("graph", {}).get("edges", []):
            src, dst, rel = edge.get("src", ""), edge.get("dst", ""), edge.get("rel", "")
            if rel == "suggests" and src.startswith("observation:") and dst in self.by_id:
                self.suggests[src.split(":", 1)[1]].append(dst)
            for a, b in ((src, dst), (dst, src)):
                if a in self.by_id and b in self.by_id and self.by_id[a]["kind"] == "technique" \
                        and self.by_id[b]["kind"] == "mitigation":
                    self.mitigations[a].add(b)
        self._embeddings: np.ndarray | None = None
        self._short: dict[int, list[str]] = {}
        self.build_ms = {"bm25_graph": round((time.perf_counter() - started) * 1000, 3)}

    def embeddings(self) -> np.ndarray:
        if self._embeddings is None:
            if self.embedder is None:
                raise RuntimeError("Variant dense cần embedder")
            started = time.perf_counter()
            self._embeddings = _normalize(self.embedder.embed_passages(self.texts))
            self.build_ms["dense_cards"] = round((time.perf_counter() - started) * 1000, 3)
        return self._embeddings

    def bm25_scores(self, query: str) -> dict[int, float]:
        # Cùng công thức llm.retrieval.Retriever.search: query là tập term (không đếm lặp).
        scores: dict[int, float] = defaultdict(float)
        for term in set(bm25_tokens(query)):
            postings = self.postings.get(term)
            if not postings:
                continue
            df = self.df[term]
            idf = math.log(1 + (self.n - df + .5) / (df + .5))
            for i, frequency in postings:
                length = self.lengths[i]
                scores[i] += idf * frequency * 2.5 / (frequency + 1.5 * (.25 + .75 * length / max(self.average_length, 1)))
        return scores

    def _allowed(self, i: int, kinds: frozenset | None, exclude: set) -> bool:
        return (kinds is None or self.kind[i] in kinds) and self.ids[i] not in exclude

    def bm25_rank(self, query: str, kinds: frozenset | None = None, k: int | None = None,
                  exclude: set | None = None) -> list[tuple[str, float]]:
        exclude = exclude or set()
        hits = [(self.ids[i], s) for i, s in self.bm25_scores(query).items()
                if s > 0 and self._allowed(i, kinds, exclude)]
        hits.sort(key=lambda item: (-item[1], item[0]))
        return hits if k is None else hits[:k]

    def dense_rank(self, query: str, kinds: frozenset | None = None, k: int | None = None,
                   exclude: set | None = None) -> list[tuple[str, float]]:
        exclude = exclude or set()
        matrix = self.embeddings()
        q = _normalize(self.embedder.embed_queries([query]))[0]
        sims = matrix @ q
        hits = [(self.ids[i], float(sims[i])) for i in range(self.n) if self._allowed(i, kinds, exclude)]
        hits.sort(key=lambda item: (-item[1], item[0]))
        return hits if k is None else hits[:k]

    def short_texts(self, words: int) -> list[str]:
        """Đoạn rút gọn cho rerank nhanh: tiêu đề + ``words`` từ đầu của text (dựng một lần, ngoài latency)."""
        if words not in self._short:
            self._short[words] = [(c["title"] + "\n" + " ".join(c["text"].split()[:words])).strip()
                                  for c in self.cards]
        return self._short[words]

    def similarity(self, a: str, b: str) -> float:
        i, j = self.pos[a], self.pos[b]
        if self._embeddings is not None:
            return float(self._embeddings[i] @ self._embeddings[j])
        return jaccard(self.token_sets[i], self.token_sets[j])


def jaccard(a, b) -> float:
    a, b = set(a), set(b)
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def rrf(rankings: Sequence[Sequence[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, card_id in enumerate(ranking, start=1):
            scores[card_id] += 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def mmr(candidates: Sequence[tuple[str, float]], k: int, lam: float,
        similarity: Callable[[str, str], float]) -> list[str]:
    """Chọn k card: argmax lam * rel - (1 - lam) * max sim với card đã chọn; rel chuẩn hóa min-max."""
    if k <= 0 or not candidates:
        return []
    values = [s for _, s in candidates]
    low, high = min(values), max(values)
    rel = {cid: (1.0 if high == low else (s - low) / (high - low)) for cid, s in candidates}
    order = [cid for cid, _ in candidates]
    selected: list[str] = []
    remaining = list(order)
    while remaining and len(selected) < k:
        best, best_value = None, -math.inf
        for cid in remaining:
            penalty = max((similarity(cid, s) for s in selected), default=0.0)
            value = lam * rel[cid] - (1 - lam) * penalty
            if value > best_value + 1e-12:
                best, best_value = cid, value
        selected.append(best)
        remaining.remove(best)
    return selected


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def _slot_candidates(index: LabIndex, query: str, kinds: frozenset, cfg: Mapping[str, Any], exclude: set,
                     timings: dict) -> list[tuple[str, float]]:
    pool = int(cfg.get("pool", 20))
    t = time.perf_counter()
    bm25 = index.bm25_rank(query, kinds, pool, exclude)
    timings["bm25"] += _ms(t)
    ranked = bm25
    if cfg.get("dense"):
        t = time.perf_counter()
        dense = index.dense_rank(query, kinds, pool, exclude)
        timings["dense"] += _ms(t)
        t = time.perf_counter()
        ranked = rrf([[c for c, _ in bm25], [c for c, _ in dense]], k=int(cfg.get("rrf_k", RRF_K)))[:pool]
        timings["fusion"] += _ms(t)
    if cfg.get("rerank") and cfg.get("rerank_pool"):
        ranked = ranked[:int(cfg["rerank_pool"])]
    return ranked


def _rerank_texts(index: LabIndex, cfg: Mapping[str, Any]) -> list[str]:
    return index.short_texts(int(cfg["rerank_words"])) if cfg.get("rerank_words") else index.texts


def _rerank_many(index: LabIndex, jobs: Mapping[str, tuple[str, list[tuple[str, float]]]], cfg: Mapping[str, Any],
                 timings: dict) -> dict[str, list[tuple[str, float]]]:
    """Rerank mọi ô; ``rerank_batch`` gộp mọi cặp vào một lần gọi ``score_pairs`` nếu reranker có."""
    if index.reranker is None:
        raise RuntimeError("Variant rerank cần reranker")
    texts = _rerank_texts(index, cfg)
    t = time.perf_counter()
    scored: dict[str, list[float]] = {}
    jobs = {slot: job for slot, job in jobs.items() if job[1]}
    if cfg.get("rerank_batch") and hasattr(index.reranker, "score_pairs") and jobs:
        pairs, owners = [], []
        for slot, (query, ranked) in jobs.items():
            for card_id, _ in ranked:
                pairs.append((query, texts[index.pos[card_id]]))
                owners.append(slot)
        flat = index.reranker.score_pairs(pairs)
        for slot, value in zip(owners, flat):
            scored.setdefault(slot, []).append(float(value))
    else:
        for slot, (query, ranked) in jobs.items():
            scored[slot] = [float(v) for v in index.reranker.score(query, [texts[index.pos[c]] for c, _ in ranked])]
    timings["rerank"] += _ms(t)
    return {slot: sorted(zip([c for c, _ in ranked], scored[slot]), key=lambda item: (-item[1], item[0]))
            for slot, (_, ranked) in jobs.items()}


def _slot_finish(index: LabIndex, ranked: list[tuple[str, float]], need: int, cfg: Mapping[str, Any],
                 timings: dict) -> tuple[list[str], float | None]:
    top = ranked[0][1] if ranked else None
    if cfg.get("mmr"):
        t = time.perf_counter()
        chosen = mmr(ranked, need, float(cfg.get("mmr_lambda", MMR_LAMBDA)), index.similarity)
        timings["mmr"] += _ms(t)
    else:
        chosen = [c for c, _ in ranked[:need]]
    return chosen, top


def _slot_pipeline(index: LabIndex, query: str, kinds: frozenset, need: int, cfg: Mapping[str, Any],
                   exclude: set, timings: dict) -> tuple[list[str], float | None]:
    ranked = _slot_candidates(index, query, kinds, cfg, exclude, timings)
    if cfg.get("rerank") and ranked:
        ranked = _rerank_many(index, {"_": (query, ranked)}, cfg, timings)["_"]
    return _slot_finish(index, ranked, need, cfg, timings)


def card_technique_ids(card: Mapping[str, Any]) -> set[str]:
    ids = set(card.get("tags", {}).get("techniques", []) or [])
    if card["card_id"].startswith("technique:"):
        ids.add(card["card_id"].split(":", 1)[1])
    return ids


def supported_technique_ids(profile: Mapping[str, Any], index: "LabIndex") -> set[str]:
    """Technique có căn cứ cho event: đích của cạnh observation -suggests-> technique khai báo trong KB, từ các
    observation có thật của event (protocol v3)."""
    return {dst.split(":", 1)[1] for o in profile.get("observations", []) for dst in index.suggests.get(o["name"], [])}


def is_supported_card(card_id: str, supported: set[str], index: "LabIndex") -> bool:
    """Chỉ card kind technique: đúng id được gợi ý, hoặc là technique cha của sub-technique được gợi ý.
    Card category khẳng định lớp dataset, không phải bằng chứng của event, nên không bao giờ có căn cứ."""
    card = index.by_id.get(card_id)
    if card is None or card["kind"] != "technique":
        return False
    tid = card_id.split(":", 1)[1]
    return any(s == tid or s.startswith(tid + ".") for s in supported)


# Protocol v4 (R11): nhóm feature cùng nghĩa (cùng đại lượng, khác đơn vị/cách đếm).
SAME_MEANING_GROUPS = {
    "dst_volume": ("dbytes", "dpkts", "dload", "dmeansz"),
    "src_volume": ("sbytes", "spkts", "sload", "smeansz"),
    "tcp_rtt": ("tcprtt", "synack", "ackdat"),
}
FEATURE_GROUP = {f: g for g, members in SAME_MEANING_GROUPS.items() for f in members}
DEFAULT_EXPLAIN_MAX = 6


def evidence_observations(profile: Mapping[str, Any], skip: Any) -> list[Mapping[str, Any]]:
    skip = set(skip or ())
    return [o for o in profile.get("observations", []) if o.get("name") not in skip]


def ranked_deviating(profile: Mapping[str, Any], order: str = "profile") -> list[Mapping[str, Any]]:
    """Feature lệch theo thứ tự profiler (``profile``) hoặc ``tail_rarity`` giảm dần, hòa theo tên (``tail``)."""
    items = list(profile.get("deviating_features", []))
    if order == "profile":
        return items
    if order != "tail":
        raise ValueError("deviation_score không hỗ trợ: " + str(order))
    if any("tail_rarity" not in d for d in items):
        raise ValueError("deviation_score 'tail' cần profile(..., with_tail_rarity=True)")
    return sorted(items, key=lambda d: (-float(d["tail_rarity"]), d["feature"]))


def _redundant(feature: str, chosen: list[str], observations: list[Mapping[str, Any]]) -> bool:
    have = {c.split(":", 1)[1] for c in chosen}
    group = FEATURE_GROUP.get(feature)
    if group is not None and any(FEATURE_GROUP.get(f) == group for f in have):
        return True
    for o in observations:
        evidence = list(o.get("evidence", {}) or {})
        if feature in evidence and any(f != feature and f in have for f in evidence):
            return True
    return False


# Protocol v6 (R15): nhóm đồng nghĩa khai báo trước; đồng nghĩa chỉ khi cùng nhóm VÀ cùng chiều lệch trong profile.
V6_SAME_MEANING_GROUPS = {
    "dst_volume": ("dbytes", "dpkts", "dload"),
    "src_volume": ("sbytes", "spkts", "sload"),
}
V6_FEATURE_GROUP = {f: g for g, members in V6_SAME_MEANING_GROUPS.items() for f in members}
LOW_BANDS = frozenset({"<=p10"})
HIGH_BANDS = frozenset({">p90", ">max_edge"})


def deviation_direction(band: Any) -> str | None:
    """'low' cho '<=p10', 'high' cho '>p90'/'>max_edge', None cho band không lệch hoặc không có."""
    if band in LOW_BANDS:
        return "low"
    if band in HIGH_BANDS:
        return "high"
    return None


def profile_bands(profile: Mapping[str, Any]) -> dict[str, str]:
    """Band theo profile: band trong deviating_features, nếu không có thì percentile_band của quan sát (v6)."""
    bands: dict[str, str] = {}
    for o in profile.get("observations", []):
        for feature, b in (o.get("percentile_band") or {}).items():
            bands.setdefault(feature, b)
    for d in profile.get("deviating_features", []):
        if d.get("band") is not None:
            bands[d["feature"]] = d["band"]
    return bands


def same_meaning(x: str, y: str, bands: Mapping[str, str]) -> bool:
    """Protocol v6: x, y đồng nghĩa khi khác nhau, cùng nhóm V6_SAME_MEANING_GROUPS và cùng chiều lệch."""
    if x == y:
        return False
    group = V6_FEATURE_GROUP.get(x)
    if group is None or V6_FEATURE_GROUP.get(y) != group:
        return False
    dx = deviation_direction(bands.get(x))
    return dx is not None and dx == deviation_direction(bands.get(y))


def _evidence_fill(observations: list[Mapping[str, Any]], index: "LabIndex", chosen: list[str], limit: int,
                   start: int = 0) -> int:
    """Bước bằng chứng: từ quan sát thứ ``start``, mỗi quan sát lấy 1 thẻ evidence chưa có, đến khi ô có ``limit``
    thẻ. Trả vị trí quan sát kế tiếp chưa xét."""
    i = start
    while i < len(observations) and len(chosen) < limit:
        o = observations[i]
        i += 1
        for feature in o.get("evidence", {}) or {}:
            card_id = "feature:" + feature
            if card_id in index.by_id and card_id not in chosen:
                chosen.append(card_id)
                break
    return i


def _reserved_pick(profile: Mapping[str, Any], index: "LabIndex", chosen: list[str],
                   cfg: Mapping[str, Any]) -> str | None:
    """Chỗ dành riêng R15: feature lệch đầu tiên theo ``reserved_deviation_score`` có thẻ, chưa có trong ô và không
    đồng nghĩa (``reserved_same_meaning``) với feature đã có thẻ trong ô."""
    bands = profile_bands(profile)
    have = [c.split(":", 1)[1] for c in chosen]
    check = bool(cfg.get("reserved_same_meaning", True))
    for item in ranked_deviating(profile, cfg.get("reserved_deviation_score", "tail")):
        card_id = "feature:" + item["feature"]
        if card_id not in index.by_id or card_id in chosen:
            continue
        if check and any(same_meaning(item["feature"], f, bands) for f in have):
            continue
        return card_id
    return None


def evidence_slot(profile: Mapping[str, Any], index: "LabIndex", cfg: Mapping[str, Any]) -> list[str]:
    """Ô explain của R10/R11 (protocol v4) và R15 (protocol v6); xem ``evidence_slot_detail``."""
    return evidence_slot_detail(profile, index, cfg)[0]


def evidence_slot_detail(profile: Mapping[str, Any], index: "LabIndex",
                         cfg: Mapping[str, Any]) -> tuple[list[str], dict | None]:
    """Ô explain tất định, không truy hồi. Trả (thẻ, thông tin chỗ dành riêng hoặc None khi variant không dùng).

    1. Mỗi quan sát đã kích hoạt (trừ ``evidence_skip_observations``) theo thứ tự profiler lấy thẻ feature evidence
       đầu tiên KB có và chưa có trong ô; mọi thẻ evidence đã có thì không thêm (khử trùng). Với
       ``reserved_deviation_slots`` = r (R15) bước này dừng ở ``explain_max - r`` thẻ, rồi mỗi chỗ dành riêng lấy
       ``_reserved_pick``; chỗ không có ứng viên được trả lại cho bước bằng chứng.
    2. Còn chỗ thì lấy thẻ của feature lệch theo ``deviation_score``; ``merge_same_meaning`` bỏ feature cùng nhóm
       nghĩa với thẻ đã có hoặc cùng evidence của một quan sát đã có thẻ.
    Trần ``explain_max`` thẻ.
    """
    cap = int(cfg.get("explain_max", DEFAULT_EXPLAIN_MAX))
    observations = evidence_observations(profile, cfg.get("evidence_skip_observations"))
    chosen: list[str] = []
    reserved = max(0, min(int(cfg.get("reserved_deviation_slots", 0) or 0), cap))
    position = _evidence_fill(observations, index, chosen, cap - reserved)
    info = None
    if reserved:
        picked = []
        for _ in range(reserved):
            card_id = _reserved_pick(profile, index, chosen, cfg)
            if card_id is None:
                break
            chosen.append(card_id)
            picked.append(card_id)
        released = reserved - len(picked)
        if released:
            position = _evidence_fill(observations, index, chosen, cap, position)
        info = {"picked": picked, "released": released}
    merge = bool(cfg.get("merge_same_meaning"))
    for item in ranked_deviating(profile, cfg.get("deviation_score", "profile")):
        if len(chosen) >= cap:
            break
        card_id = "feature:" + item["feature"]
        if card_id not in index.by_id or card_id in chosen:
            continue
        if merge and _redundant(item["feature"], chosen, observations):
            continue
        chosen.append(card_id)
    return chosen, info


def _flat(slots: Mapping[str, list[str]]) -> list[str]:
    out = []
    for slot in SLOTS:
        for card_id in slots[slot]:
            if card_id not in out:
                out.append(card_id)
    return out


def apply_abstention(result: dict, threshold: float | None) -> dict:
    """Áp cổng CRAG lên kết quả chưa gate. Bỏ slot technique và mitigation do đồ thị thêm từ technique đó."""
    out = {**result, "slots": {s: list(v) for s, v in result["slots"].items()}}
    out["abstain_threshold"] = threshold
    if threshold is None:
        out["abstained"] = False
        return out
    score = result.get("abstain_score")
    abstained = score is None or score < threshold
    out["abstained"] = abstained
    if abstained:
        out["slots"]["technique"] = []
        added = set(result.get("graph_added", {}).get("response", []))
        out["slots"]["response"] = [c for c in out["slots"]["response"] if c not in added]
    out["flat"] = _flat(out["slots"])
    return out


def retrieve(event_features: Mapping[str, Any], profile: Mapping[str, Any], kb: Any,
             variant_config: Mapping[str, Any], *, index: LabIndex | None = None) -> dict:
    """Trả ``{"slots", "abstained", "flat", "timings_ms", ...}`` theo README.

    ``kb`` là dict KB hoặc ``LabIndex``. Nếu variant có ``abstain`` và ``abstain_threshold`` khác None thì cổng
    được áp ngay; evaluate chạy với ngưỡng None rồi áp ``apply_abstention`` sau khi chọn ngưỡng trên dev (kết
    quả giống hệt, có test).
    """
    started = time.perf_counter()
    check_features(event_features)
    if index is None:
        index = kb if isinstance(kb, LabIndex) else LabIndex(kb)
    cfg = variant_config
    timings = defaultdict(float)
    t = time.perf_counter()
    kind = cfg["query"]
    if kind == "runtime":
        queries = {"flat": baseline_query(event_features)}
    elif kind == "observation":
        queries = {"flat": observation_query(profile)}
    elif kind == "slots":
        queries = slot_queries(profile, cfg.get("technique_query", "terms"))
    else:
        raise ValueError("query không hỗ trợ: " + str(kind))
    timings["query"] += _ms(t)

    slots = {slot: [] for slot in SLOTS}
    tops: dict[str, float | None] = {}
    reserved_info = None
    if cfg["mode"] == "flat":
        t = time.perf_counter()
        flat = [c for c, _ in index.bm25_rank(queries["flat"], None, int(cfg.get("k", 3)))]
        timings["bm25"] += _ms(t)
        for card_id in flat:
            slots[KIND_SLOT[index.by_id[card_id]["kind"]]].append(card_id)
    elif cfg["mode"] == "slots":
        per_slot = int(cfg.get("per_slot", 2))
        injected: dict[str, list[str]] = {}
        for slot in SLOTS:
            chosen: list[str] = []
            if slot == "explain" and cfg.get("evidence_slot"):
                chosen, reserved_info = evidence_slot_detail(profile, index, cfg)
            elif slot == "explain" and cfg.get("direct_injection"):
                for item in profile.get("deviating_features", []):
                    card_id = "feature:" + item["feature"]
                    if card_id in index.by_id and card_id not in chosen and len(chosen) < per_slot:
                        chosen.append(card_id)
            injected[slot] = chosen
        if cfg.get("rerank_batch"):
            # Protocol v2: lấy ứng viên mọi ô, rerank một lần, rồi chọn theo ô.
            candidates = {slot: _slot_candidates(index, queries[slot], SLOT_KINDS[slot], cfg, set(injected[slot]),
                                                 timings)
                          for slot in SLOTS if per_slot - len(injected[slot]) > 0}
            if cfg.get("rerank"):
                reranked = _rerank_many(index, {s: (queries[s], r) for s, r in candidates.items()}, cfg, timings)
                candidates = {s: reranked.get(s, r) for s, r in candidates.items()}
            for slot in SLOTS:
                need = per_slot - len(injected[slot])
                extra, top = _slot_finish(index, candidates[slot], need, cfg, timings) if need > 0 else ([], None)
                slots[slot] = injected[slot] + extra
                tops[slot] = top
        else:
            for slot in SLOTS:
                chosen = injected[slot]
                need = per_slot - len(chosen)
                extra, top = _slot_pipeline(index, queries[slot], SLOT_KINDS[slot], need, cfg, set(chosen),
                                            timings) if need > 0 else ([], None)
                slots[slot] = chosen + extra
                tops[slot] = top
    else:
        raise ValueError("mode không hỗ trợ: " + str(cfg["mode"]))

    grounding_removed: list[str] = []
    if cfg.get("grounding_filter"):
        # Protocol v3 (R8/R9): chỉ giữ card technique có căn cứ từ observation của event.
        t = time.perf_counter()
        supported = supported_technique_ids(profile, index)
        kept = [c for c in slots["technique"] if is_supported_card(c, supported, index)]
        grounding_removed = [c for c in slots["technique"] if c not in kept]
        slots["technique"] = kept
        timings["grounding"] += _ms(t)

    graph_added = {"technique": [], "response": []}
    if cfg.get("graph"):
        t = time.perf_counter()
        limit = int(cfg.get("graph_max", 2))
        counts = Counter(dst for o in profile.get("observations", []) for dst in index.suggests.get(o["name"], []))
        for card_id, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
            if len(graph_added["technique"]) >= limit:
                break
            if card_id not in slots["technique"]:
                graph_added["technique"].append(card_id)
        slots["technique"] = slots["technique"] + graph_added["technique"]
        linked = sorted({m for c in slots["technique"] for m in index.mitigations.get(c, ())})
        graph_added["response"] = [m for m in linked if m not in slots["response"]][:limit]
        slots["response"] = slots["response"] + graph_added["response"]
        timings["graph"] += _ms(t)

    result = {
        "variant": cfg.get("id"),
        "queries": queries,
        "slots": slots,
        "flat": _flat(slots),
        "abstained": False,
        "abstain_score": tops.get("technique") if cfg.get("abstain") else None,
        "slot_top_scores": tops,
        "graph_added": graph_added,
    }
    if reserved_info is not None:
        result["reserved_slot"] = reserved_info
    if cfg.get("grounding_filter"):
        result["grounding_removed"] = grounding_removed
        result["abstained"] = not slots["technique"]
    if cfg.get("abstain"):
        result = apply_abstention(result, cfg.get("abstain_threshold"))
    timings["total"] = _ms(started)
    result["timings_ms"] = {key: round(value, 3) for key, value in timings.items()}
    return result
