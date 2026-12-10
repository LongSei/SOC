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

# --- Protocol v2 (llm/lab/protocol.v2.json): mỗi kỹ thuật thêm MỘT MÌNH vào nền theo ô R1 (add-one), so với cả
# variant gốc và R0. Không đổi cấu hình V0-V7 để kết quả v1 tái lập được.
_R_BASE = {"query": "slots", "mode": "slots", "per_slot": 2, "pool": 20, "direct_injection": True}
_FAST_RERANK = {"rerank": True, "rerank_pool": 10, "rerank_words": 80, "rerank_batch": True,
                "mmr": True, "mmr_lambda": 0.7}

VARIANTS.update({
    "R0": {
        "id": "R0", "extends": None, "protocol": "v2", "technique": "baseline runtime",
        "query": "runtime", "mode": "flat", "k": 3,
        "paper": "BM25 (Robertson & Zaragoza 2009), đúng tokenizer/tham số runtime llm/retrieval.py",
        "note": "Giống V0.",
    },
    "R1": {
        "id": "R1", "extends": "R0", "protocol": "v2", "technique": "nền theo ô (slot queries + feature card)",
        **_R_BASE,
        "paper": "Query decomposition (Press et al., Findings EMNLP 2023) + eX-NIDS (Houssel et al. 2025)",
        "note": "Giống V2d: ba truy vấn theo ô, ô explain lấy thẳng card feature lệch nhiều nhất.",
    },
    "R2": {
        "id": "R2", "extends": "R1", "protocol": "v2", "technique": "HyDE trong ô technique",
        **_R_BASE, "technique_query": "hyde",
        "paper": "Gao et al., ACL 2023 (HyDE), dạng template, chỉ áp cho ô technique",
        "note": "Sửa V1: câu mô tả quan sát kiểu tài liệu giả định chỉ dùng cho truy vấn ô technique, vẫn lọc kind.",
    },
    "R3": {
        "id": "R3", "extends": "R1", "protocol": "v2", "technique": "dense + RRF",
        **_R_BASE, "dense": True, "rrf_k": 60,
        "paper": "Cormack, Clarke & Buettcher, SIGIR 2009 (RRF, k=60); BGE small (Xiao et al. 2023)",
        "note": "BM25 và dense BAAI/bge-small-en-v1.5 hợp nhất bằng RRF.",
    },
    "R4": {
        "id": "R4", "extends": "R1", "protocol": "v2", "technique": "cross-encoder rerank nhanh + MMR",
        **_R_BASE, **_FAST_RERANK,
        "paper": "Nogueira & Cho 2019 (cross-encoder rerank); Carbonell & Goldstein, SIGIR 1998 (MMR)",
        "note": "Rerank top-10 mỗi ô trên đoạn rút gọn (tiêu đề + 80 từ đầu), mọi ô trong một lần gọi.",
    },
    "R5": {
        "id": "R5", "extends": "R4", "protocol": "v2", "technique": "abstention (CRAG)",
        **_R_BASE, **_FAST_RERANK, "abstain": True, "abstain_threshold": None,
        "paper": "Yan et al. 2024, Corrective Retrieval Augmented Generation (CRAG)",
        "note": "Bỏ ô technique khi điểm rerank cao nhất < ngưỡng chọn trên dev cho chính variant này.",
    },
    "R6": {
        "id": "R6", "extends": "R1", "protocol": "v2", "technique": "graph expansion",
        **_R_BASE, "graph": True, "graph_max": 2,
        "paper": "Mở rộng theo đồ thị tri thức kiểu GraphRAG (Edge et al. 2024) trên quan hệ ATT&CK",
        "note": "Thêm technique gợi ý từ observation và mitigation nối với technique.",
    },
    "R7": {
        "id": "R7", "extends": "R1", "protocol": "v2", "technique": "full stack (R2+R3+R4+R5+R6)",
        **_R_BASE, **_FAST_RERANK, "technique_query": "hyde", "dense": True, "rrf_k": 60,
        "abstain": True, "abstain_threshold": None, "graph": True, "graph_max": 2,
        "paper": "Kết hợp mọi kỹ thuật trên, khai báo trước khi chạy",
        "note": "Ngưỡng abstention chọn riêng trên dev cho R7.",
    },
})

# --- Protocol v3 (llm/lab/protocol.v3.json): cùng R0-R7, đo theo L01-L05 (căn cứ, độ phủ, bước xử lý) không dùng
# category; thêm bộ lọc căn cứ.
VARIANTS.update({
    "R8": {
        "id": "R8", "extends": "R1", "protocol": "v3", "technique": "lọc căn cứ ô technique",
        **_R_BASE, "grounding_filter": True,
        "paper": "Kiểm căn cứ trước khi sinh kiểu CRAG (Yan et al. 2024) và attribution (ALCE, Gao et al. 2023), dùng "
                 "cạnh observation->technique khai báo trước thay cho bộ đánh giá học máy",
        "note": "Bỏ card technique không nối được với observation có thật của event; card category luôn bị bỏ.",
    },
    "R9": {
        "id": "R9", "extends": "R6", "protocol": "v3", "technique": "graph expansion + lọc căn cứ",
        **_R_BASE, "graph": True, "graph_max": 2, "grounding_filter": True,
        "paper": "R6 + R8",
        "note": "Lọc card retrieval không căn cứ rồi bổ sung technique được gợi ý qua đồ thị.",
    },
})

# --- Protocol v4 (llm/lab/protocol.v4.json): ô bằng chứng tất định trong ô explain, so với R9.
_EVIDENCE = {"evidence_slot": True, "explain_max": 6, "evidence_skip_observations": ["missing_ftp_http_fields"]}
VARIANTS.update({
    "R10": {
        "id": "R10", "extends": "R9", "protocol": "v4", "technique": "R9 + ô bằng chứng tất định",
        **_R_BASE, "graph": True, "graph_max": 2, "grounding_filter": True, **_EVIDENCE,
        "paper": "Attribution/ALCE (Gao et al. 2023) và Attribute First (Slobodkin et al. 2024): đưa nguồn bằng chứng "
                 "của từng nhận định vào context trước khi sinh; eX-NIDS (Houssel et al. 2025) cho thẻ feature",
        "note": "Mỗi quan sát đã kích hoạt (trừ missing_ftp_http_fields) lấy 1 thẻ feature evidence, khử trùng; còn "
                "chỗ thì lấy feature lệch theo thứ tự profiler; trần 6 thẻ ô explain.",
    },
    "R11": {
        "id": "R11", "extends": "R10", "protocol": "v4",
        "technique": "R10 + điểm lệch theo đuôi phân vị train + gộp feature cùng nghĩa",
        **_R_BASE, "graph": True, "graph_max": 2, "grounding_filter": True, **_EVIDENCE,
        "deviation_score": "tail", "merge_same_meaning": True,
        "paper": "R10 + xếp hạng theo xác suất đuôi ước lượng từ phân vị train (không phụ thuộc thang đo)",
        "note": "Feature lệch xếp theo tail_rarity; bỏ feature cùng nhóm nghĩa hoặc cùng evidence của quan sát đã có thẻ.",
    },
})

# --- Protocol v6 (llm/lab/protocol.v6.json): R10 + 1 chỗ dành cho feature lệch nhất theo vị trí phân vị train, khử
# đồng nghĩa. Không đổi R0-R11. Số R12-R14 đã dùng ở protocol v5 (PR #143) nên variant mới là R15.
VARIANTS.update({
    "R15": {
        "id": "R15", "extends": "R10", "protocol": "v6",
        "technique": "R10 + 1 chỗ dành cho feature lệch nhất (vị trí phân vị train) + khử đồng nghĩa",
        **_R_BASE, "graph": True, "graph_max": 2, "grounding_filter": True, **_EVIDENCE,
        "reserved_deviation_slots": 1, "reserved_deviation_score": "tail", "reserved_same_meaning": True,
        "paper": "R10 + xếp hạng không phụ thuộc thang theo phân vị train (tail_rarity của v4) cho đúng 1 chỗ dành riêng",
        "note": "Bằng chứng tối đa 5 thẻ; 1 chỗ cho feature lệch nhất chưa có thẻ và không đồng nghĩa cùng chiều với thẻ "
                "đã có; không có ứng viên thì trả chỗ cho bằng chứng; lấp chỗ trống như R10.",
    },
})

DEFAULT_ORDER = ("V0", "V1", "V2", "V2d", "V3", "V4", "V5", "V6", "V7")
V3_ORDER = ("R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9")
V2_ORDER = ("R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7")
V4_ORDER = ("R9", "R10", "R11")
V6_ORDER = ("R9", "R10", "R15")
NEEDS_TAIL_RARITY = frozenset(v for v, c in VARIANTS.items()
                              if "tail" in (c.get("deviation_score"), c.get("reserved_deviation_score")))
NEEDS_DENSE = frozenset(v for v, c in VARIANTS.items() if c.get("dense"))
NEEDS_RERANK = frozenset(v for v, c in VARIANTS.items() if c.get("rerank"))


def get(variant_id: str) -> dict:
    if variant_id not in VARIANTS:
        raise KeyError("Variant không tồn tại: " + variant_id)
    return deepcopy(VARIANTS[variant_id])


def load_tier2_category_hint():
    """Loader cho V7. Chưa có bundle Tier-2 nào được chốt trên main, nên luôn trả None (V7 ghi not_run)."""
    return None
