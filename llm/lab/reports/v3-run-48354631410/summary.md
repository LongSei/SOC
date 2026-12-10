# RAG lab: so sánh variant retrieval (rag-lab-retrieval-v3)

- Commit: `8474c7f6ae242a709142779f87ac87c6f007b3ee`; KB `rag-lab-kb-v1` (152 card, sha256 `ac76ad19ec91`); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Event: 1000, chấm được 1000, lỗi chấm 0, được flag 277 (dev 141, held-out 136).
- Ngưỡng abstention (chọn trên dev, riêng từng variant): R5 2.3988213539123535, R7 -4.3221235275268555.
- Chỉ số căn cứ/độ phủ/bước xử lý không dùng nhãn; chỉ false_technique_rate (flow Normal bị flag nhầm) dùng nhãn và chỉ làm điều kiện chặn.

## Kết quả held-out theo variant

| Variant | Kỹ thuật | Card technique không căn cứ | Event có card không căn cứ | Có technique có căn cứ | Phủ feature lệch | Phủ quan sát | Playbook phát hiện/phân tích | Technique trên Normal flag nhầm | p50/p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| R0 | baseline runtime | 55.7% (170/305) | 100.0% (136/136) | 94.5% (120/127) | 0.0% (0/408) | 26.1% (263/1006) | 0.0% (0/136) | 6/6 | 0.586/0.683 |
| R1 | nền theo ô (slot queries + feature card) | 78.3% (213/272) | 98.5% (134/136) | 44.9% (57/127) | 66.7% (272/408) | 31.0% (312/1006) | 85.3% (116/136) | 6/6 | 0.97/1.164 |
| R2 | HyDE trong ô technique | 35.7% (97/272) | 63.2% (86/136) | 98.4% (125/127) | 66.7% (272/408) | 44.8% (451/1006) | 85.3% (116/136) | 6/6 | 1.667/1.885 |
| R3 | dense + RRF | 40.4% (110/272) | 73.5% (100/136) | 99.2% (126/127) | 66.7% (272/408) | 35.8% (360/1006) | 11.0% (15/136) | 6/6 | 80.287/104.76 |
| R4 | cross-encoder rerank nhanh + MMR | 10.7% (29/272) | 13.2% (18/136) | 98.4% (125/127) | 66.7% (272/408) | 39.3% (395/1006) | 98.5% (134/136) | 6/6 | 692.952/749.401 |
| R5 | abstention (CRAG) | 2.4% (6/246) | 4.4% (6/136) | 96.9% (123/127) | 66.7% (272/408) | 39.1% (393/1006) | 98.5% (134/136) | 1/6 | 654.839/721.513 |
| R6 | graph expansion | 41.5% (213/513) | 98.5% (134/136) | 100.0% (127/127) | 66.7% (272/408) | 57.1% (574/1006) | 85.3% (116/136) | 6/6 | 1.172/1.392 |
| R7 | full stack (R2+R3+R4+R5+R6) | 32.1% (161/502) | 93.4% (127/136) | 100.0% (127/127) | 66.7% (272/408) | 61.6% (620/1006) | 98.5% (134/136) | 2/6 | 1246.121/1536.758 |
| R8 | lọc căn cứ ô technique | 0.0% (0/59) | 0.0% (0/136) | 44.9% (57/127) | 66.7% (272/408) | 31.0% (312/1006) | 85.3% (116/136) | 1/6 | 1.165/1.374 |
| R9 | graph expansion + lọc căn cứ | 0.0% (0/300) | 0.0% (0/136) | 100.0% (127/127) | 66.7% (272/408) | 57.1% (574/1006) | 85.3% (116/136) | 2/6 | 1.01/1.212 |

## Verdict theo kỹ thuật (luật khai báo trước, held-out)

| Variant | So với | Cải thiện | Xấu đi so với gốc | Xấu đi so với R0 | p95 ms | Kết luận |
|---|---|---|---|---|---|---|
| R1 | R0 | feature_coverage, response_detection_analysis | unsupported_technique_rate, supported_technique_recall | unsupported_technique_rate, supported_technique_recall | 1.164 | không đề xuất |
| R2 | R1 | unsupported_technique_rate, supported_technique_recall, observation_coverage | - | - | 1.885 | ứng viên áp dụng |
| R3 | R1 | unsupported_technique_rate, supported_technique_recall | response_detection_analysis | - | 104.76 | không đề xuất |
| R4 | R1 | unsupported_technique_rate, supported_technique_recall, response_detection_analysis | - | - | 749.401 | không đề xuất |
| R5 | R4 | - | - | - | 721.513 | không đề xuất |
| R6 | R1 | unsupported_technique_rate, supported_technique_recall, observation_coverage | - | - | 1.392 | ứng viên áp dụng |
| R7 | R1 | unsupported_technique_rate, supported_technique_recall, observation_coverage, response_detection_analysis | - | - | 1536.758 | không đề xuất |
| R8 | R1 | unsupported_technique_rate | - | supported_technique_recall | 1.374 | không đề xuất |
| R9 | R6 | unsupported_technique_rate | - | - | 1.212 | ứng viên áp dụng |

Bối cảnh: 174/206 attack được flag có vector feature giống hệt event thuộc nhóm khác, nên brief không được khẳng định một nhóm/kỹ thuật duy nhất cho các flow này.

## Giới hạn

- Corpus lab khác corpus runtime: thiếu playbook CISA vì cisa.gov chặn tải tự động; trường Zeek lấy từ HTML. Hit@k chính thức (L05) dùng gold trên corpus runtime nên không so trực tiếp được.
- Chỉ số v3 là proxy tự động cho L01, L02, L04 ở mức retrieval, không thay chấm brief theo rubric.
- Căn cứ dựa trên bảng observation->technique khai báo trước (llm/lab/kb/observation_techniques.json); bảng sai thì chỉ số sai theo.
- Fixture validation đã dùng chọn model và ngưỡng ML; event Normal được flag ở held-out rất ít (6).
- Latency đo trên runner CI dùng chung, có nhiễu.
