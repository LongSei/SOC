# Protocol v6, CI 48484994158 (hai cửa sổ dev)

Ghép nguyên văn summary.md của hai lần chạy trong artifact `rag-lab-48484994158` (`v6/` và `v6-dev142/`).

## Cửa sổ 197 (data/fixtures/unsw-v2-demo-val)


- Commit: `8b8cedf884e92651d498ca908888c3ed3714d8f7`; KB `rag-lab-kb-v1` (152 card, sha256 `ac76ad19ec91`); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Fixture `data/fixtures/unsw-v2-demo-val` (run_id `demo-unsw-v2-val`). Event: 1000, chấm được 1000, lỗi chấm 0, được flag 277 (dev 141, held-out 136).
- Chỉ số trong luật không dùng nhãn; false_technique_rate dùng nhãn, chỉ mô tả.
- Cửa sổ 197 và 142 đã dùng để thiết kế: kết quả trên hai cửa sổ này chỉ là dev.

### Kết quả held-out theo variant

| Variant | evidence_card_recall | evidence_card_recall dev | Phủ feature lệch (v3) | Phủ theo nhóm đồng nghĩa (phụ) | Phủ theo đuôi (mô tả) | Phủ quan sát | Card technique không căn cứ | Có technique có căn cứ | Playbook phát hiện/phân tích | Technique trên Normal flag nhầm | Từ context TB (p95) | Thẻ explain TB | p50/p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| R9 | 13.1% (153/1172) | 13.5% (158/1167) | 66.7% (272/408) | 67.4% (275/408) | 0.7% (3/408) | 57.1% (574/1006) | 0.0% (0/300) | 100.0% (127/127) | 85.3% (116/136) | 2/6 | 2181.35 (2567.0) | 2.0 | 0.403/0.482 |
| R10 | 65.0% (762/1172) | 65.5% (765/1167) | 47.1% (192/408) | 76.0% (310/408) | 47.8% (195/408) | 81.8% (823/1006) | 0.0% (0/300) | 100.0% (127/127) | 85.3% (116/136) | 2/6 | 2493.8 (2932.0) | 6.0 | 0.4/0.484 |
| R15 | 60.4% (708/1172) | 61.0% (712/1167) | 46.8% (191/408) | 75.7% (309/408) | 74.5% (304/408) | 84.8% (853/1006) | 0.0% (0/300) | 100.0% (127/127) | 85.3% (116/136) | 2/6 | 2477.59 (2935.0) | 6.0 | 0.41/0.489 |

### Verdict R15 (luật khai báo trước, held-out, mốc R9)

| Variant | evidence_card_recall (>= 65%) | Δ phủ feature v3 (điểm, >= -2) | Card không căn cứ (= 0) | p95 ms (<= 1) | Δ từ context TB (<= 350) | Điều kiện trượt | Kết luận |
|---|---|---|---|---|---|---|---|
| R15 | 60.4% | -19.86 | 0 | 0.489 | 296.24 | evidence_card_recall, feature_coverage | không đạt |

### Chỗ dành riêng của R15 (held-out, mô tả)

- Event có chỗ dành riêng: 136; thêm được thẻ: 136; trả chỗ cho bằng chứng: 0.
- Feature được chọn: sttl 57, ct_state_ttl 49, ackdat 18, ct_src_dport_ltm 7, ct_dst_sport_ltm 3, ct_dst_src_ltm 1, smeansz 1.

### evidence_card_recall held-out theo quan sát (mô tả)

| Quan sát | R9 | R10 | R15 |
|---|---|---|---|
| dns_activity | 0.0% (0/13) | 0.0% (0/13) | 0.0% (0/13) |
| fanout_same_source | 0.0% (0/61) | 82.0% (50/61) | 73.8% (45/61) |
| high_rate_source | 2.5% (3/118) | 100.0% (118/118) | 100.0% (118/118) |
| http_activity | 0.0% (0/21) | 38.1% (8/21) | 33.3% (7/21) |
| http_large_body | 100.0% (4/4) | 100.0% (4/4) | 100.0% (4/4) |
| incomplete_handshake | 0.0% (0/118) | 42.4% (50/118) | 0.0% (0/118) |
| no_response | 48.7% (115/236) | 50.0% (118/236) | 50.0% (118/236) |
| repeated_dst_connections | 0.0% (0/81) | 65.4% (53/81) | 30.9% (25/81) |
| repeated_service_connections | 0.0% (0/12) | 100.0% (12/12) | 100.0% (12/12) |
| short_flow | 0.0% (0/118) | 100.0% (118/118) | 100.0% (118/118) |
| single_packet_probe | 48.7% (115/236) | 100.0% (236/236) | 100.0% (236/236) |
| ttl_anomaly | 11.4% (31/272) | 41.5% (113/272) | 52.6% (143/272) |

### Giới hạn

- Cửa sổ 197 và 142 đã dùng để thiết kế; kết quả trên đó là dev. Xác nhận cần cửa sổ 7 (data/fixtures/unsw-v2-confirm2-val, PR #142), không chạy trong task này.
- R15 giữ 1 chỗ nên ở event có từ 6 quan sát trở lên bước bằng chứng chỉ còn 5 chỗ; evidence_card_recall của R15 có thể thấp hơn R10 (65,0% ở held-out 197), sát ngưỡng 65%, trừ khi chỗ dành riêng rơi vào feature evidence của quan sát bị cắt.
- feature_coverage v3 xếp theo _deviation_strength cũ, nên không ghi nhận việc thay dload bằng dbytes đồng nghĩa; feature_coverage_same_meaning chỉ là chỉ số phụ, không đổi verdict.
- evidence_card_recall đo thẻ có mặt trong context, không đo model có cite đúng thẻ hay không.
- deviation_position chỉ dựa trên 9 mốc decile train; với bins bị gộp (sttl, dttl, trans_depth, ...) độ trải là ước lượng thô.
- Held-out nhỏ (khoảng 136 và 73 event được flag), một lần chạy, không có khoảng tin cậy.
- Latency đo trên runner CI dùng chung, có nhiễu.

## Cửa sổ 142 (data/fixtures/unsw-v2-confirm-val)


- Commit: `8b8cedf884e92651d498ca908888c3ed3714d8f7`; KB `rag-lab-kb-v1` (152 card, sha256 `ac76ad19ec91`); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Fixture `data/fixtures/unsw-v2-confirm-val` (run_id `confirm-unsw-v2-val`). Event: 1000, chấm được 1000, lỗi chấm 0, được flag 110 (dev 37, held-out 73).
- Chỉ số trong luật không dùng nhãn; false_technique_rate dùng nhãn, chỉ mô tả.
- Cửa sổ 197 và 142 đã dùng để thiết kế: kết quả trên hai cửa sổ này chỉ là dev.

### Kết quả held-out theo variant

| Variant | evidence_card_recall | evidence_card_recall dev | Phủ feature lệch (v3) | Phủ theo nhóm đồng nghĩa (phụ) | Phủ theo đuôi (mô tả) | Phủ quan sát | Card technique không căn cứ | Có technique có căn cứ | Playbook phát hiện/phân tích | Technique trên Normal flag nhầm | Từ context TB (p95) | Thẻ explain TB | p50/p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| R9 | 22.0% (106/482) | 16.9% (48/284) | 66.7% (146/219) | 67.1% (147/219) | 3.6% (8/219) | 62.1% (231/372) | 0.0% (0/113) | 100.0% (58/58) | 64.4% (47/73) | 5/7 | 1888.89 (2579.0) | 2.0 | 0.379/0.479 |
| R10 | 69.7% (336/482) | 63.0% (179/284) | 74.9% (164/219) | 90.9% (199/219) | 34.7% (76/219) | 81.2% (302/372) | 0.0% (0/113) | 100.0% (58/58) | 64.4% (47/73) | 5/7 | 2165.53 (2970.0) | 5.973 | 0.371/0.46 |
| R15 | 61.2% (295/482) | 56.0% (159/284) | 73.5% (161/219) | 89.5% (196/219) | 63.9% (140/219) | 81.7% (304/372) | 0.0% (0/113) | 100.0% (58/58) | 64.4% (47/73) | 5/7 | 2158.51 (2930.0) | 5.973 | 0.376/0.469 |

### Verdict R15 (luật khai báo trước, held-out, mốc R9)

| Variant | evidence_card_recall (>= 65%) | Δ phủ feature v3 (điểm, >= -2) | Card không căn cứ (= 0) | p95 ms (<= 1) | Δ từ context TB (<= 350) | Điều kiện trượt | Kết luận |
|---|---|---|---|---|---|---|---|
| R15 | 61.2% | 6.85 | 0 | 0.469 | 269.62 | evidence_card_recall | không đạt |

### Chỗ dành riêng của R15 (held-out, mô tả)

- Event có chỗ dành riêng: 73; thêm được thẻ: 73; trả chỗ cho bằng chứng: 0.
- Feature được chọn: ackdat 36, ct_state_ttl 15, ct_dst_sport_ltm 11, sintpkt 6, smeansz 2, sttl 2, synack 1.

### evidence_card_recall held-out theo quan sát (mô tả)

| Quan sát | R9 | R10 | R15 |
|---|---|---|---|
| fanout_same_source | 0.0% (0/30) | 63.3% (19/30) | 63.3% (19/30) |
| ftp_activity | 33.3% (1/3) | 100.0% (3/3) | 66.7% (2/3) |
| high_rate_source | 3.5% (1/29) | 100.0% (29/29) | 100.0% (29/29) |
| http_activity | 0.0% (0/45) | 48.9% (22/45) | 35.6% (16/45) |
| http_large_body | 100.0% (10/10) | 100.0% (10/10) | 100.0% (10/10) |
| incomplete_handshake | 0.0% (0/35) | 62.9% (22/35) | 0.0% (0/35) |
| large_download | 16.7% (1/6) | 50.0% (3/6) | 50.0% (3/6) |
| large_upload | 25.0% (1/4) | 50.0% (2/4) | 50.0% (2/4) |
| no_response | 48.6% (34/70) | 50.0% (35/70) | 50.0% (35/70) |
| packet_loss | 0.0% (0/2) | 100.0% (2/2) | 100.0% (2/2) |
| repeated_dst_connections | 0.0% (0/36) | 69.4% (25/36) | 33.3% (12/36) |
| repeated_service_connections | 0.0% (0/8) | 100.0% (8/8) | 100.0% (8/8) |
| short_flow | 0.0% (0/29) | 100.0% (29/29) | 100.0% (29/29) |
| single_packet_probe | 48.3% (28/58) | 100.0% (58/58) | 100.0% (58/58) |
| ttl_anomaly | 39.7% (58/146) | 67.1% (98/146) | 67.8% (99/146) |

### Giới hạn

- Cửa sổ 197 và 142 đã dùng để thiết kế; kết quả trên đó là dev. Xác nhận cần cửa sổ 7 (data/fixtures/unsw-v2-confirm2-val, PR #142), không chạy trong task này.
- R15 giữ 1 chỗ nên ở event có từ 6 quan sát trở lên bước bằng chứng chỉ còn 5 chỗ; evidence_card_recall của R15 có thể thấp hơn R10 (65,0% ở held-out 197), sát ngưỡng 65%, trừ khi chỗ dành riêng rơi vào feature evidence của quan sát bị cắt.
- feature_coverage v3 xếp theo _deviation_strength cũ, nên không ghi nhận việc thay dload bằng dbytes đồng nghĩa; feature_coverage_same_meaning chỉ là chỉ số phụ, không đổi verdict.
- evidence_card_recall đo thẻ có mặt trong context, không đo model có cite đúng thẻ hay không.
- deviation_position chỉ dựa trên 9 mốc decile train; với bins bị gộp (sttl, dttl, trans_depth, ...) độ trải là ước lượng thô.
- Held-out nhỏ (khoảng 136 và 73 event được flag), một lần chạy, không có khoảng tin cậy.
- Latency đo trên runner CI dùng chung, có nhiễu.
