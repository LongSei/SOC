# RAG lab: protocol v5 (rag-lab-retrieval-v5)

- Commit: `1cfa4f75022809320d559ced62deb864b036c40f`; KB `rag-lab-kb-v1` (152 card, sha256 `8232e7848eeb`, edges_v2 True); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Fixture `data/fixtures/unsw-v2-demo-val`. Event: 1000, chấm được 1000, lỗi chấm 0, được flag 277 (dev 141, held-out 136).
- Fixture này là dev cho v5 (xem design_disclosure); verdict cao nhất là 'ứng viên (dev)'.

## Held-out theo variant

Chỉ số căn cứ theo bảng v1 (t1), bảng v2 (t2), profile của chính variant; ref = profile v1 + bảng v1.

| Variant | Bảng | Card technique không căn cứ | Có technique có căn cứ | Phủ feature lệch | Phủ quan sát | Playbook phát hiện/phân tích |
|---|---|---|---|---|---|---|
| R9 | t1 | 0.0% (0/300) | 100.0% (127/127) | 66.7% (272/408) | 57.1% (574/1006) | 85.3% (116/136) |
| R9 | t2 | 0.0% (0/300) | 100.0% (127/127) | 66.7% (272/408) | 49.8% (501/1006) | 85.3% (116/136) |
| R9 | ref | 0.0% (0/300) | 100.0% (127/127) | 66.7% (272/408) | 57.1% (574/1006) | 85.3% (116/136) |
| R12 | t1 | 0.0% (0/281) | 100.0% (127/127) | 66.7% (272/408) | 53.2% (339/637) | 44.1% (60/136) |
| R12 | t2 | 0.0% (0/281) | 100.0% (127/127) | 66.7% (272/408) | 51.3% (327/637) | 44.1% (60/136) |
| R12 | ref | 0.0% (0/281) | 100.0% (127/127) | 66.7% (272/408) | 47.3% (476/1006) | 44.1% (60/136) |
| R13 | t1 | 0.0% (0/300) | 100.0% (127/127) | 66.7% (272/408) | 43.7% (440/1006) | 85.3% (116/136) |
| R13 | t2 | 0.0% (0/300) | 100.0% (127/127) | 66.7% (272/408) | 43.7% (440/1006) | 85.3% (116/136) |
| R13 | ref | 0.0% (0/300) | 100.0% (127/127) | 66.7% (272/408) | 43.7% (440/1006) | 85.3% (116/136) |
| R14 | t1 | 0.0% (0/281) | 100.0% (127/127) | 66.7% (272/408) | 49.5% (315/637) | 44.1% (60/136) |
| R14 | t2 | 0.0% (0/281) | 100.0% (127/127) | 66.7% (272/408) | 49.5% (315/637) | 44.1% (60/136) |
| R14 | ref | 0.0% (0/281) | 100.0% (127/127) | 66.7% (272/408) | 43.7% (440/1006) | 44.1% (60/136) |

| Variant | Technique trên Normal flag nhầm | p50/p95 ms | Card graph chỉ cạnh weak (bảng riêng) | Technique có căn cứ TB t1/t2 |
|---|---|---|---|---|
| R9 | 2/6 | 0.374/0.46 | 51/241 | 4.2126/3.8583 |
| R12 | 2/6 | 0.343/0.414 | 2/241 | 2.9291/2.9291 |
| R13 | 2/6 | 0.368/0.452 | 5/241 | 4.2126/3.8583 |
| R14 | 2/6 | 0.341/0.415 | 5/241 | 2.9291/2.9291 |

## Verdict (luật khai báo trước, held-out, so với R9)

| Variant | Xấu đi bảng v1 | Xấu đi bảng v2 | False technique | p95 ms | F1-F4 | Kết luận |
|---|---|---|---|---|---|---|
| R12 | response_detection_analysis | response_detection_analysis | đạt (0.0) | 0.414 | F1 đạt, F2 đạt, F3 đạt, F4 đạt | không đề xuất |
| R13 | observation_coverage | observation_coverage | đạt (0.0) | 0.452 | - | không đề xuất |
| R14 | observation_coverage, response_detection_analysis | response_detection_analysis | đạt (0.0) | 0.415 | F1 đạt, F2 đạt, F3 đạt, F4 đạt | không đề xuất |

## Tỷ lệ kích hoạt quan sát trên mọi event replay (n = 1000, không nhãn)

| Observation | v1 | v2 | Flag held-out v1 | Flag held-out v2 |
|---|---|---|---|---|
| no_response | 261 (26.1%) | 261 (26.1%) | 118/136 | 118/136 |
| short_flow | 321 (32.1%) | 321 (32.1%) | 118/136 | 118/136 |
| single_packet_probe | 260 (26.0%) | 260 (26.0%) | 118/136 | 118/136 |
| large_upload | 27 (2.7%) | 27 (2.7%) | 0/136 | 0/136 |
| large_download | 108 (10.8%) | 108 (10.8%) | 0/136 | 0/136 |
| high_rate_source | 281 (28.1%) | 23 (2.3%) | 118/136 | 0/136 |
| repeated_service_connections | 57 (5.7%) | 57 (5.7%) | 12/136 | 12/136 |
| fanout_same_source | 188 (18.8%) | 188 (18.8%) | 50/136 | 50/136 |
| repeated_dst_connections | 225 (22.5%) | 225 (22.5%) | 65/136 | 65/136 |
| ttl_anomaly | 316 (31.6%) | 316 (31.6%) | 136/136 | 136/136 |
| incomplete_handshake | 260 (26.0%) | 0 (0.0%) | 118/136 | 0/136 |
| http_activity | 96 (9.6%) | 96 (9.6%) | 7/136 | 7/136 |
| http_large_body | 83 (8.3%) | 9 (0.9%) | 4/136 | 0/136 |
| ftp_activity | 81 (8.1%) | 81 (8.1%) | 0/136 | 0/136 |
| dns_activity | 187 (18.7%) | 187 (18.7%) | 13/136 | 13/136 |
| same_ip_port | 1 (0.1%) | 1 (0.1%) | 0/136 | 0/136 |
| packet_loss | 135 (13.5%) | 135 (13.5%) | 0/136 | 0/136 |
| missing_ftp_http_fields | 884 (88.4%) | 0 (0.0%) | 129/136 | 0/136 |

Cờ chất lượng dữ liệu v2 (mọi event): {"missing_ftp_http_fields": 884}. Ngưỡng http_large_body v2: res_bdy_len > 50996.0 (p90 dbytes train).

- F1 high_rate_source cùng single_packet_probe: v1 258/281, v2 0/23 -> đạt.
- F2 http_large_body trong flow http_activity: v1 83/96, v2 9/96 (trần 25%) -> đạt.
- F3 missing_ftp_http_fields: observation v1 884, v2 0, cờ dữ liệu v2 884 -> đạt.
- F4 incomplete_handshake với proto khác tcp: v1 260, v2 0 -> đạt.

## Giới hạn

- Cả hai fixture là dev cho v5; số đo chỉ mô tả.
- Event Normal bị flag nhầm ở held-out rất ít, false_technique_rate có mẫu số nhỏ.
- Ngưỡng http_large_body v2 là proxy tất định (p90 dbytes train), không phải quantile có điều kiện của res_bdy_len.
- Chỉ số căn cứ dựa trên bảng cạnh; báo theo cả bảng v1 và v2, nhưng cả hai đều là khai báo của dự án, chưa có người chấm độc lập (đề xuất R4 cần hai người chấm mù và kappa).
- Latency đo trên runner CI dùng chung, có nhiễu.
