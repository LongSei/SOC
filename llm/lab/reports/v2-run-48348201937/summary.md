# RAG lab: so sánh variant retrieval (rag-lab-retrieval-v2)

- Commit: `03005d1c99db30826cd4a963acd7c7cb7c2eb53f`; KB `rag-lab-kb-v1` (152 card, sha256 `ac76ad19ec91`); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Event: 1000, chấm được 1000, lỗi chấm 0, được flag 277 (dev 141, held-out 136).
- Ngưỡng abstention (chọn trên dev, riêng từng variant): R5 2.3988213539123535, R7 -4.3221235275268555.

## Mốc tham chiếu (dùng nhãn, chỉ để đọc kết quả)

| Split | Attack tính điểm | Trùng hệt feature với nhóm khác | Câu trả lời cố định tốt nhất | Trần theo profile | Số nhóm profile |
|---|---|---|---|---|---|
| dev | 103 | 86 (83.5%) | 23.3% `category:Exploits` | 40.8% | 30 |
| held_out | 103 | 87 (84.5%) | 21.4% `category:Reconnaissance` | 40.8% | 28 |

Trên mọi event được flag: 174/206 attack tính điểm có vector feature giống hệt event thuộc nhóm khác {"Analysis": 29, "Backdoor": 29, "DoS": 29, "Exploits": 29, "Fuzzers": 29, "Reconnaissance": 29}. Không hàm nào của features phân biệt được category của các event này.

## Kết quả held-out theo variant

| Variant | Kỹ thuật | specific_hit | technique_hit | false_technique_rate | slot_coverage | sensitivity | p50/p95 ms | lỗi | specific_hit dev |
|---|---|---|---|---|---|---|---|---|---|
| R0 | baseline runtime | 18.9% | 59.2% (61/103) | 100.0% (6/6) | 0.0% | 0.7215 | 0.686/0.804 | 0 | 13.6% |
| R1 | nền theo ô (slot queries + feature card) | 18.4% | 55.3% (57/103) | 100.0% (6/6) | 100.0% | 0.6456 | 0.994/1.186 | 0 | 14.3% |
| R2 | HyDE trong ô technique | 17.4% | 42.7% (44/103) | 100.0% (6/6) | 100.0% | 0.678 | 1.563/1.995 | 0 | 14.6% |
| R3 | dense + RRF | 18.9% | 56.3% (58/103) | 100.0% (6/6) | 100.0% | 0.6309 | 89.635/124.547 | 0 | 12.3% |
| R4 | cross-encoder rerank nhanh + MMR | 18.5% | 55.3% (57/103) | 100.0% (6/6) | 100.0% | 0.8411 | 764.504/835.812 | 0 | 13.1% |
| R5 | abstention (CRAG) | 17.7% | 53.4% (55/103) | 16.7% (1/6) | 90.4% | 0.8323 | 710.92/785.232 | 0 | 12.5% |
| R6 | graph expansion | 19.0% | 66.0% (68/103) | 100.0% (6/6) | 100.0% | 0.6584 | 1.171/1.377 | 0 | 14.0% |
| R7 | full stack (R2+R3+R4+R5+R6) | 16.1% | 75.7% (78/103) | 33.3% (2/6) | 93.4% | 0.657 | 1346.656/1682.369 | 0 | 13.0% |

## Verdict theo kỹ thuật (luật khai báo trước, held-out)

| Variant | So với | Δ specific_hit (điểm) | Δ so với R0 (điểm) | Δ false_technique (điểm) | p95 ms | Hơn câu trả lời cố định | Kết luận |
|---|---|---|---|---|---|---|---|
| R1 | R0 | -0.56 | -0.56 | 0.0 | 1.186 | False | không đề xuất |
| R2 | R1 | -0.98 | -1.54 | 0.0 | 1.995 | False | không đề xuất |
| R3 | R1 | 0.56 | 0.0 | 0.0 | 124.547 | False | không đề xuất |
| R4 | R1 | 0.11 | -0.45 | 0.0 | 835.812 | False | không đề xuất |
| R5 | R4 | -0.81 | -1.26 | -83.33 | 785.232 | False | không đề xuất |
| R6 | R1 | 0.63 | 0.07 | 0.0 | 1.377 | False | không đề xuất |
| R7 | R1 | -2.3 | -2.86 | -66.67 | 1682.369 | False | không đề xuất |

## technique_hit held-out theo category

| Category | n | R0 | R1 | R2 | R3 | R4 | R5 | R6 | R7 |
|---|---|---|---|---|---|---|---|---|---|
| Analysis | 19 | 19/19 | 19/19 | 12/19 | 19/19 | 19/19 | 19/19 | 19/19 | 19/19 |
| Backdoor | 11 | 0/11 | 0/11 | 0/11 | 0/11 | 0/11 | 0/11 | 0/11 | 0/11 |
| DoS | 17 | 3/17 | 0/17 | 14/17 | 11/17 | 15/17 | 14/17 | 11/17 | 15/17 |
| Exploits | 17 | 0/17 | 2/17 | 2/17 | 2/17 | 2/17 | 2/17 | 2/17 | 6/17 |
| Fuzzers | 17 | 17/17 | 14/17 | 2/17 | 5/17 | 0/17 | 0/17 | 14/17 | 16/17 |
| Reconnaissance | 22 | 22/22 | 22/22 | 14/22 | 21/22 | 21/22 | 20/22 | 22/22 | 22/22 |

Attack held-out loại khỏi mẫu số technique_hit (category map rỗng/không có): 27 {"Generic": 27}.

## Giới hạn

- Corpus lab khác corpus runtime: thiếu playbook CISA vì cisa.gov chặn tải tự động; trường Zeek lấy từ HTML.
- Fixture validation đã dùng chọn model và ngưỡng ML, và held-out đã được xem ở dạng tổng hợp khi thiết kế v2.
- Kiểm tra kỹ thuật dựa trên luật (category_map khai báo trước, không đổi so với v1), không phải đánh giá của người hay chất lượng brief.
- Event Normal được flag ở held-out rất ít (6 ở lần 1), nên một event đổi kết quả là hơn 10 điểm false_technique_rate.
- Latency đo trên runner CI dùng chung, có nhiễu.
- Số đo mô tả trên một fixture nhỏ; mẫu số theo category nhỏ, không có khoảng tin cậy.
