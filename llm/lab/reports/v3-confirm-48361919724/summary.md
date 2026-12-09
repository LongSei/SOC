# RAG lab: so sánh variant retrieval (rag-lab-retrieval-v3)

- Commit: `2de61b0deb39d26fa065625cd3770f6d900d8f34`; KB `rag-lab-kb-v1` (152 card, sha256 `ac76ad19ec91`); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Event: 1000, chấm được 1000, lỗi chấm 0, được flag 110 (dev 37, held-out 73).
- Ngưỡng abstention (chọn trên dev, riêng từng variant): R5 2.4053120613098145, R7 -4.3221235275268555.
- Chỉ số căn cứ/độ phủ/bước xử lý không dùng nhãn; chỉ false_technique_rate (flow Normal bị flag nhầm) dùng nhãn và chỉ làm điều kiện chặn.

## Kết quả held-out theo variant

| Variant | Kỹ thuật | Card technique không căn cứ | Event có card không căn cứ | Có technique có căn cứ | Phủ feature lệch | Phủ quan sát | Playbook phát hiện/phân tích | Technique trên Normal flag nhầm | p50/p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| R0 | baseline runtime | 77.7% (146/188) | 100.0% (73/73) | 63.8% (37/58) | 0.0% (0/219) | 18.6% (69/372) | 0.0% (0/73) | 7/7 | 0.618/0.702 |
| R1 | nền theo ô (slot queries + feature card) | 74.7% (109/146) | 100.0% (73/73) | 63.8% (37/58) | 66.7% (146/219) | 38.4% (143/372) | 64.4% (47/73) | 7/7 | 0.905/1.11 |
| R2 | HyDE trong ô technique | 52.7% (77/146) | 76.7% (56/73) | 89.7% (52/58) | 66.7% (146/219) | 51.3% (191/372) | 64.4% (47/73) | 7/7 | 1.29/1.852 |
| R3 | dense + RRF | 50.7% (74/146) | 76.7% (56/73) | 94.8% (55/58) | 66.7% (146/219) | 46.5% (173/372) | 43.8% (32/73) | 7/7 | 56.111/103.205 |
| R4 | cross-encoder rerank nhanh + MMR | 40.4% (59/146) | 52.0% (38/73) | 89.7% (52/58) | 66.7% (146/219) | 46.8% (174/372) | 89.0% (65/73) | 7/7 | 664.691/760.957 |
| R5 | abstention (CRAG) | 15.7% (16/102) | 21.9% (16/73) | 87.9% (51/58) | 66.7% (146/219) | 46.5% (173/372) | 89.0% (65/73) | 3/7 | 620.846/719.669 |
| R6 | graph expansion | 49.1% (109/222) | 100.0% (73/73) | 100.0% (58/58) | 66.7% (146/219) | 62.1% (231/372) | 64.4% (47/73) | 7/7 | 1.12/1.438 |
| R7 | full stack (R2+R3+R4+R5+R6) | 39.1% (81/207) | 78.1% (57/73) | 98.3% (57/58) | 66.7% (146/219) | 66.1% (246/372) | 97.3% (71/73) | 5/7 | 930.267/1498.675 |
| R8 | lọc căn cứ ô technique | 0.0% (0/37) | 0.0% (0/73) | 63.8% (37/58) | 66.7% (146/219) | 38.4% (143/372) | 64.4% (47/73) | 4/7 | 1.097/1.391 |
| R9 | graph expansion + lọc căn cứ | 0.0% (0/113) | 0.0% (0/73) | 100.0% (58/58) | 66.7% (146/219) | 62.1% (231/372) | 64.4% (47/73) | 5/7 | 0.929/1.23 |

## Verdict theo kỹ thuật (luật khai báo trước, held-out)

| Variant | So với | Cải thiện | Xấu đi so với gốc | Xấu đi so với R0 | p95 ms | Kết luận |
|---|---|---|---|---|---|---|
| R1 | R0 | feature_coverage, observation_coverage, response_detection_analysis | - | - | 1.11 | ứng viên áp dụng |
| R2 | R1 | unsupported_technique_rate, supported_technique_recall, observation_coverage | - | - | 1.852 | ứng viên áp dụng |
| R3 | R1 | unsupported_technique_rate, supported_technique_recall | response_detection_analysis | - | 103.205 | không đề xuất |
| R4 | R1 | unsupported_technique_rate, supported_technique_recall, response_detection_analysis | - | - | 760.957 | không đề xuất |
| R5 | R4 | unsupported_technique_rate | - | - | 719.669 | không đề xuất |
| R6 | R1 | unsupported_technique_rate, supported_technique_recall, observation_coverage | - | - | 1.438 | ứng viên áp dụng |
| R7 | R1 | unsupported_technique_rate, supported_technique_recall, observation_coverage, response_detection_analysis | - | - | 1498.675 | không đề xuất |
| R8 | R1 | unsupported_technique_rate | - | - | 1.391 | ứng viên áp dụng |
| R9 | R6 | unsupported_technique_rate | - | - | 1.23 | ứng viên áp dụng |

Bối cảnh: 42/87 attack được flag có vector feature giống hệt event thuộc nhóm khác, nên brief không được khẳng định một nhóm/kỹ thuật duy nhất cho các flow này.

## Giới hạn

- Corpus lab khác corpus runtime: thiếu playbook CISA vì cisa.gov chặn tải tự động; trường Zeek lấy từ HTML. Hit@k chính thức (L05) dùng gold trên corpus runtime nên không so trực tiếp được.
- Chỉ số v3 là proxy tự động cho L01, L02, L04 ở mức retrieval, không thay chấm brief theo rubric.
- Căn cứ dựa trên bảng observation->technique khai báo trước (llm/lab/kb/observation_techniques.json); bảng sai thì chỉ số sai theo.
- Fixture validation đã dùng chọn model và ngưỡng ML; event Normal được flag ở held-out rất ít (6).
- Latency đo trên runner CI dùng chung, có nhiễu.
