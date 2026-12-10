# RAG lab: protocol v5 (rag-lab-retrieval-v5)

- Commit: `1cfa4f75022809320d559ced62deb864b036c40f`; KB `rag-lab-kb-v1` (152 card, sha256 `8232e7848eeb`, edges_v2 True); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Fixture `data/fixtures/unsw-v2-confirm-val`. Event: 1000, chấm được 1000, lỗi chấm 0, được flag 110 (dev 37, held-out 73).
- Fixture này là dev cho v5 (xem design_disclosure); verdict cao nhất là 'ứng viên (dev)'.

## Held-out theo variant

Chỉ số căn cứ theo bảng v1 (t1), bảng v2 (t2), profile của chính variant; ref = profile v1 + bảng v1.

| Variant | Bảng | Card technique không căn cứ | Có technique có căn cứ | Phủ feature lệch | Phủ quan sát | Playbook phát hiện/phân tích |
|---|---|---|---|---|---|---|
| R9 | t1 | 0.0% (0/113) | 100.0% (58/58) | 66.7% (146/219) | 62.1% (231/372) | 64.4% (47/73) |
| R9 | t2 | 2.6% (3/113) | 100.0% (55/55) | 66.7% (146/219) | 56.2% (209/372) | 64.4% (47/73) |
| R9 | ref | 0.0% (0/113) | 100.0% (58/58) | 66.7% (146/219) | 62.1% (231/372) | 64.4% (47/73) |
| R12 | t1 | 0.0% (0/113) | 100.0% (58/58) | 66.7% (146/219) | 66.9% (162/242) | 46.6% (34/73) |
| R12 | t2 | 2.6% (3/113) | 100.0% (55/55) | 66.7% (146/219) | 63.2% (153/242) | 46.6% (34/73) |
| R12 | ref | 0.0% (0/113) | 100.0% (58/58) | 66.7% (146/219) | 56.2% (209/372) | 46.6% (34/73) |
| R13 | t1 | 0.0% (0/110) | 94.8% (55/58) | 66.7% (146/219) | 54.3% (202/372) | 64.4% (47/73) |
| R13 | t2 | 0.0% (0/110) | 100.0% (55/55) | 66.7% (146/219) | 52.7% (196/372) | 64.4% (47/73) |
| R13 | ref | 0.0% (0/110) | 94.8% (55/58) | 66.7% (146/219) | 54.3% (202/372) | 64.4% (47/73) |
| R14 | t1 | 0.0% (0/110) | 94.8% (55/58) | 66.7% (146/219) | 64.9% (157/242) | 46.6% (34/73) |
| R14 | t2 | 0.0% (0/110) | 100.0% (55/55) | 66.7% (146/219) | 62.4% (151/242) | 46.6% (34/73) |
| R14 | ref | 0.0% (0/110) | 94.8% (55/58) | 66.7% (146/219) | 54.3% (202/372) | 46.6% (34/73) |

| Variant | Technique trên Normal flag nhầm | p50/p95 ms | Card graph chỉ cạnh weak (bảng riêng) | Technique có căn cứ TB t1/t2 |
|---|---|---|---|---|
| R9 | 5/7 | 0.364/0.421 | 15/76 | 3.1897/3.0545 |
| R12 | 5/7 | 0.321/0.397 | 4/76 | 2.4483/2.5273 |
| R13 | 5/7 | 0.347/0.421 | 11/75 | 3.1897/3.0545 |
| R14 | 5/7 | 0.315/0.391 | 11/75 | 2.4483/2.5273 |

## Verdict (luật khai báo trước, held-out, so với R9)

| Variant | Xấu đi bảng v1 | Xấu đi bảng v2 | False technique | p95 ms | F1-F4 | Kết luận |
|---|---|---|---|---|---|---|
| R12 | response_detection_analysis | response_detection_analysis | đạt (0.0) | 0.397 | F1 đạt, F2 đạt, F3 đạt, F4 đạt | không đề xuất |
| R13 | supported_technique_recall, observation_coverage | - | đạt (0.0) | 0.421 | - | không đề xuất |
| R14 | supported_technique_recall, response_detection_analysis | response_detection_analysis | đạt (0.0) | 0.391 | F1 đạt, F2 đạt, F3 đạt, F4 đạt | không đề xuất |

## Tỷ lệ kích hoạt quan sát trên mọi event replay (n = 1000, không nhãn)

| Observation | v1 | v2 | Flag held-out v1 | Flag held-out v2 |
|---|---|---|---|---|
| no_response | 64 (6.4%) | 64 (6.4%) | 35/73 | 35/73 |
| short_flow | 116 (11.6%) | 116 (11.6%) | 29/73 | 29/73 |
| single_packet_probe | 56 (5.6%) | 56 (5.6%) | 29/73 | 29/73 |
| large_upload | 25 (2.5%) | 25 (2.5%) | 2/73 | 2/73 |
| large_download | 100 (10.0%) | 100 (10.0%) | 3/73 | 3/73 |
| high_rate_source | 107 (10.7%) | 55 (5.5%) | 29/73 | 0/73 |
| repeated_service_connections | 111 (11.1%) | 111 (11.1%) | 8/73 | 8/73 |
| fanout_same_source | 62 (6.2%) | 62 (6.2%) | 19/73 | 19/73 |
| repeated_dst_connections | 105 (10.5%) | 105 (10.5%) | 25/73 | 25/73 |
| ttl_anomaly | 134 (13.4%) | 134 (13.4%) | 73/73 | 73/73 |
| incomplete_handshake | 62 (6.2%) | 0 (0.0%) | 35/73 | 0/73 |
| http_activity | 106 (10.6%) | 106 (10.6%) | 15/73 | 15/73 |
| http_large_body | 95 (9.5%) | 4 (0.4%) | 10/73 | 1/73 |
| ftp_activity | 69 (6.9%) | 69 (6.9%) | 1/73 | 1/73 |
| dns_activity | 153 (15.3%) | 153 (15.3%) | 0/73 | 0/73 |
| same_ip_port | 4 (0.4%) | 4 (0.4%) | 0/73 | 0/73 |
| packet_loss | 159 (15.9%) | 159 (15.9%) | 2/73 | 2/73 |
| missing_ftp_http_fields | 876 (87.6%) | 0 (0.0%) | 57/73 | 0/73 |

Cờ chất lượng dữ liệu v2 (mọi event): {"missing_ftp_http_fields": 876}. Ngưỡng http_large_body v2: res_bdy_len > 50996.0 (p90 dbytes train).

- F1 high_rate_source cùng single_packet_probe: v1 52/107, v2 0/55 -> đạt.
- F2 http_large_body trong flow http_activity: v1 95/106, v2 4/106 (trần 25%) -> đạt.
- F3 missing_ftp_http_fields: observation v1 876, v2 0, cờ dữ liệu v2 876 -> đạt.
- F4 incomplete_handshake với proto khác tcp: v1 62, v2 0 -> đạt.

## Giới hạn

- Cả hai fixture là dev cho v5; số đo chỉ mô tả.
- Event Normal bị flag nhầm ở held-out rất ít, false_technique_rate có mẫu số nhỏ.
- Ngưỡng http_large_body v2 là proxy tất định (p90 dbytes train), không phải quantile có điều kiện của res_bdy_len.
- Chỉ số căn cứ dựa trên bảng cạnh; báo theo cả bảng v1 và v2, nhưng cả hai đều là khai báo của dự án, chưa có người chấm độc lập (đề xuất R4 cần hai người chấm mù và kappa).
- Latency đo trên runner CI dùng chung, có nhiễu.
