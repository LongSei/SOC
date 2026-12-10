# RAG lab: so sánh variant retrieval (rag-lab-retrieval-v1)

- Commit: `34e7a0069882cb2161f387b8c8b06606f1feed4c`; KB `rag-lab-kb-v1` (152 card, sha256 `ac76ad19ec91`); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Event: 1000, chấm được 1000, lỗi chấm 0, được flag 277 (dev 141, held-out 136).
- Ngưỡng abstention (chọn trên dev): 3.245354175567627.

## Kết quả held-out theo variant

| Variant | Kỹ thuật | technique_hit | false_technique_rate | slot_coverage | sensitivity | p50/p95 ms | lỗi | technique_hit dev |
|---|---|---|---|---|---|---|---|---|
| V0 | baseline runtime | 59.2% (61/103) | 100.0% (6/6) | 0.0% | 0.7215 | 0.432/0.481 | 0 | 42.7% |
| V1 | observation query (HyDE dạng template) | 0.0% (0/103) | 0.0% (0/6) | 0.0% | 0.8077 | 0.668/0.741 | 0 | 0.0% |
| V2 | slot queries | 55.3% (57/103) | 100.0% (6/6) | 100.0% | 0.5353 | 0.684/0.792 | 0 | 43.7% |
| V2d | direct feature-card injection (explain) | 55.3% (57/103) | 100.0% (6/6) | 100.0% | 0.6456 | 0.438/0.514 | 0 | 43.7% |
| V3 | dense + RRF | 56.3% (58/103) | 100.0% (6/6) | 100.0% | 0.6309 | 28.692/34.39 | 0 | 36.9% |
| V4 | cross-encoder rerank + MMR | 57.3% (59/103) | 100.0% (6/6) | 100.0% | 0.8552 | 2664.175/2787.2 | 0 | 38.8% |
| V5 | abstention (CRAG) | 55.3% (57/103) | 33.3% (2/6) | 83.8% | 0.7655 | 2662.934/2785.203 | 0 | 37.9% |
| V6 | graph expansion | 56.3% (58/103) | 33.3% (2/6) | 83.8% | 0.7004 | 2659.15/2782.249 | 0 | 39.8% |
| V7 | category hint từ model Tier-2 | not_run: chưa có bundle Tier-2 trên main, loader không chạy được | | | | | | |

## Verdict theo kỹ thuật (luật khai báo trước, held-out)

| Variant | So với | Δ technique_hit (điểm) | Δ sensitivity (giảm) | Δ false_technique (điểm) | p95 ms | Kết luận |
|---|---|---|---|---|---|---|
| V1 | V0 | -59.22 | -0.0862 | -100.0 | 0.741 | không đề xuất |
| V2 | V1 | 55.34 | 0.2724 | 100.0 | 0.792 | không đề xuất |
| V2d | V2 | 0.0 | -0.1103 | 0.0 | 0.514 | không đề xuất |
| V3 | V2d | 0.97 | 0.0147 | 0.0 | 34.39 | không đề xuất |
| V4 | V3 | 0.97 | -0.2243 | 0.0 | 2787.2 | không đề xuất |
| V5 | V4 | -1.94 | 0.0897 | -66.67 | 2785.203 | không đề xuất |
| V6 | V5 | 0.97 | 0.0651 | 0.0 | 2782.249 | không đề xuất |
| V7 | V6 | - | - | - | - | chưa chạy |

## technique_hit held-out theo category

| Category | n | V0 | V1 | V2 | V2d | V3 | V4 | V5 | V6 |
|---|---|---|---|---|---|---|---|---|---|
| Analysis | 19 | 19/19 | 0/19 | 19/19 | 19/19 | 19/19 | 19/19 | 19/19 | 19/19 |
| Backdoor | 11 | 0/11 | 0/11 | 0/11 | 0/11 | 0/11 | 0/11 | 0/11 | 0/11 |
| DoS | 17 | 3/17 | 0/17 | 0/17 | 0/17 | 11/17 | 16/17 | 15/17 | 15/17 |
| Exploits | 17 | 0/17 | 0/17 | 2/17 | 2/17 | 2/17 | 2/17 | 2/17 | 2/17 |
| Fuzzers | 17 | 17/17 | 0/17 | 14/17 | 14/17 | 5/17 | 0/17 | 0/17 | 1/17 |
| Reconnaissance | 22 | 22/22 | 0/22 | 22/22 | 22/22 | 21/22 | 22/22 | 21/22 | 21/22 |

Attack held-out loại khỏi mẫu số technique_hit (category map rỗng/không có): 27 {"Generic": 27}.

## Giới hạn

- Corpus lab khác corpus runtime: thiếu playbook CISA vì cisa.gov chặn tải tự động; trường Zeek lấy từ HTML.
- Fixture validation đã dùng chọn model và ngưỡng ML.
- Kiểm tra kỹ thuật dựa trên luật (category_map khai báo trước), không phải đánh giá của người hay chất lượng brief.
- Latency đo trên runner CI dùng chung, có nhiễu.
- Số đo mô tả trên một fixture nhỏ; mẫu số theo category nhỏ, không có khoảng tin cậy.
