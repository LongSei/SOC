"""Variant retrieval của RAG lab. Mỗi variant mở rộng đúng một variant trước (``extends``) bằng một kỹ thuật.

Luật đề xuất áp dụng (``llm/lab/protocol.v1.json``) so variant với variant nó mở rộng trên held-out.
"""
from __future__ import annotations

from copy import deepcopy

_BASE_SLOTS = {"mode": "slots", "per_slot": 2, "pool": 20}

VARIANTS = {
    "V0": {
        "id": "V0", "extends": None, "technique": "baseline runtime",
        "query": "runtime", "mode": "flat", "k": 3,
        "paper": "BM25 (Robertson & Zaragoza 2009), đúng tokenizer/tham số runtime llm/retrieval.py",
        "note": "Truy vấn query_for_features của runtime, top-3 phẳng trên toàn KB.",
    },
    "V1": {
        "id": "V1", "extends": "V0", "technique": "observation query (HyDE dạng template)",
        "query": "observation", "mode": "flat", "k": 3,
        "paper": "Gao et al., ACL 2023, Precise Zero-Shot Dense Retrieval without Relevance Labels (HyDE)",
        "note": "Đoạn ghi chú giả định dựng từ quan sát profiler và feature lệch; không dùng LLM.",
    },
    "V2": {
        "id": "V2", "extends": "V1", "technique": "slot queries",
        "query": "slots", **_BASE_SLOTS,
        "paper": "Query decomposition (Press et al., Findings EMNLP 2023, Self-Ask), dạng template theo slot",
        "note": "Ba truy vấn explain/technique/response, mỗi slot lọc theo kind, 2 card mỗi slot.",
    },
    "V2d": {
        "id": "V2d", "extends": "V2", "technique": "direct feature-card injection (explain)",
        "query": "slots", **_BASE_SLOTS, "direct_injection": True,
        "paper": "Houssel et al. 2025, eX-NIDS: explainable NIDS với LLM, đưa thẳng ngữ cảnh feature vào prompt",
        "note": "Slot explain lấy thẳng card feature của các feature lệch nhiều nhất, phần thiếu mới retrieval.",
    },
    "V3": {
        "id": "V3", "extends": "V2d", "technique": "dense + RRF",
        "query": "slots", **_BASE_SLOTS, "direct_injection": True, "dense": True, "rrf_k": 60,
        "paper": "Cormack, Clarke & Buettcher, SIGIR 2009 (RRF, k=60); BGE small (Xiao et al. 2023, C-Pack)",
        "note": "BM25 và dense BAAI/bge-small-en-v1.5 (fastembed), hợp nhất bằng RRF.",
    },
    "V4": {
        "id": "V4", "extends": "V3", "technique": "cross-encoder rerank + MMR",
        "query": "slots", **_BASE_SLOTS, "direct_injection": True, "dense": True, "rrf_k": 60,
        "rerank": True, "mmr": True, "mmr_lambda": 0.7,
        "paper": "Nogueira & Cho 2019 (BERT cross-encoder rerank); Carbonell & Goldstein, SIGIR 1998 (MMR)",
        "note": "Rerank top-20 bằng Xenova/ms-marco-MiniLM-L-6-v2, chọn bằng MMR lambda 0.7.",
    },
    "V5": {
        "id": "V5", "extends": "V4", "technique": "abstention (CRAG)",
        "query": "slots", **_BASE_SLOTS, "direct_injection": True, "dense": True, "rrf_k": 60,
        "rerank": True, "mmr": True, "mmr_lambda": 0.7, "abstain": True, "abstain_threshold": None,
        "paper": "Yan et al. 2024, Corrective Retrieval Augmented Generation (CRAG)",
        "note": "Bỏ slot technique khi điểm rerank cao nhất < ngưỡng chọn trên dev theo protocol.",
    },
    "V6": {
        "id": "V6", "extends": "V5", "technique": "graph expansion",
        "query": "slots", **_BASE_SLOTS, "direct_injection": True, "dense": True, "rrf_k": 60,
        "rerank": True, "mmr": True, "mmr_lambda": 0.7, "abstain": True, "abstain_threshold": None,
        "graph": True, "graph_max": 2,
        "paper": "Mở rộng theo đồ thị tri thức kiểu GraphRAG (Edge et al. 2024) trên quan hệ ATT&CK",
        "note": "Thêm technique gợi ý từ observation (suggests) và mitigation nối với technique; tôn trọng abstention.",
    },
    "V7": {
        "id": "V7", "extends": "V6", "technique": "category hint từ model Tier-2",
        "query": "slots", **_BASE_SLOTS, "requires": "tier2_bundle", "declared_only": True,
        "paper": "Gợi ý nhóm tấn công từ model phân loại đa lớp (Tier-2) làm bộ lọc slot technique",
        "note": "Chỉ khai báo: bundle Tier-2 chưa có trên main nên ghi not_run trừ khi loader chạy được.",
    },
}

DEFAULT_ORDER = ("V0", "V1", "V2", "V2d", "V3", "V4", "V5", "V6", "V7")
NEEDS_DENSE = frozenset(v for v, c in VARIANTS.items() if c.get("dense"))
NEEDS_RERANK = frozenset(v for v, c in VARIANTS.items() if c.get("rerank"))


def get(variant_id: str) -> dict:
    if variant_id not in VARIANTS:
        raise KeyError("Variant không tồn tại: " + variant_id)
    return deepcopy(VARIANTS[variant_id])


def load_tier2_category_hint():
    """Loader cho V7. Chưa có bundle Tier-2 nào được chốt trên main, nên luôn trả None (V7 ghi not_run)."""
    return None
