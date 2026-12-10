# Protocol v4, CI 48480883927 (hai cửa sổ dev)

Ghép nguyên văn summary.md của hai lần chạy trong artifact `rag-lab-48480883927` (`v4/` và `v4-confirm/`).

## Cửa sổ 197 (data/fixtures/unsw-v2-demo-val)


- Commit: `ab10157887a3cf3586fb96d53dfa941da39550d2`; KB `rag-lab-kb-v1` (152 card, sha256 `ac76ad19ec91`); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Fixture `data/fixtures/unsw-v2-demo-val` (run_id `demo-unsw-v2-val`). Event: 1000, chấm được 1000, lỗi chấm 0, được flag 277 (dev 141, held-out 136).
- evidence_card_recall, số từ context và chỉ số căn cứ không dùng nhãn; false_technique_rate dùng nhãn, chỉ làm điều kiện chặn.
- Cửa sổ 197 và 142 đã dùng để thiết kế v4: kết quả trên hai cửa sổ này chỉ là dev.

### Kết quả held-out theo variant

| Variant | evidence_card_recall | evidence_card_recall dev | Phủ feature lệch (v3) | Phủ feature theo đuôi (mô tả) | Phủ quan sát | Card technique không căn cứ | Có technique có căn cứ | Playbook phát hiện/phân tích | Technique trên Normal flag nhầm | Từ context TB (p95) | Thẻ explain TB | p50/p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| R9 | 13.1% (153/1172) | 13.5% (158/1167) | 66.7% (272/408) | 0.7% (3/408) | 57.1% (574/1006) | 0.0% (0/300) | 100.0% (127/127) | 85.3% (116/136) | 2/6 | 2181.35 (2567.0) | 2.0 | 0.402/0.488 |
| R10 | 65.0% (762/1172) | 65.5% (765/1167) | 47.1% (192/408) | 47.8% (195/408) | 81.8% (823/1006) | 0.0% (0/300) | 100.0% (127/127) | 85.3% (116/136) | 2/6 | 2493.8 (2932.0) | 6.0 | 0.398/0.486 |
| R11 | 63.4% (743/1172) | 63.3% (739/1167) | 39.2% (160/408) | 52.2% (213/408) | 81.8% (823/1006) | 0.0% (0/300) | 100.0% (127/127) | 85.3% (116/136) | 2/6 | 2491.61 (2932.0) | 5.993 | 0.408/0.483 |

### Verdict so với R9 (luật khai báo trước, held-out)

| Variant | Δ evidence_card_recall (điểm) | Xấu đi > 5 điểm | Unsupported không tệ hơn | p95 ms | Δ từ context TB | Kết luận |
|---|---|---|---|---|---|---|
| R10 | 51.97 | feature_coverage | True | 0.486 | 312.45 | không đạt |
| R11 | 50.35 | feature_coverage | True | 0.483 | 310.26 | không đạt |

### evidence_card_recall held-out theo quan sát (mô tả)

| Quan sát | R9 | R10 | R11 |
|---|---|---|---|
| dns_activity | 0.0% (0/13) | 0.0% (0/13) | 0.0% (0/13) |
| fanout_same_source | 0.0% (0/61) | 82.0% (50/61) | 82.0% (50/61) |
| high_rate_source | 2.5% (3/118) | 100.0% (118/118) | 100.0% (118/118) |
| http_activity | 0.0% (0/21) | 38.1% (8/21) | 33.3% (7/21) |
| http_large_body | 100.0% (4/4) | 100.0% (4/4) | 100.0% (4/4) |
| incomplete_handshake | 0.0% (0/118) | 42.4% (50/118) | 42.4% (50/118) |
| no_response | 48.7% (115/236) | 50.0% (118/236) | 50.0% (118/236) |
| repeated_dst_connections | 0.0% (0/81) | 65.4% (53/81) | 65.4% (53/81) |
| repeated_service_connections | 0.0% (0/12) | 100.0% (12/12) | 100.0% (12/12) |
| short_flow | 0.0% (0/118) | 100.0% (118/118) | 100.0% (118/118) |
| single_packet_probe | 48.7% (115/236) | 100.0% (236/236) | 100.0% (236/236) |
| ttl_anomaly | 11.4% (31/272) | 41.5% (113/272) | 34.9% (95/272) |

### Giới hạn

- Cửa sổ 197 và 142 đã dùng để thiết kế; kết quả trên đó là dev. Xác nhận cần data/fixtures/unsw-v2-confirm2-val (chưa có).
- evidence_card_recall đo thẻ có mặt trong context, không đo model có cite đúng thẻ hay không; cận trên ước tính trên claim cũ là 94% ca cite sai có thẻ đúng trong context.
- R10/R11 đưa thẻ evidence theo cách dựng nên evidence_card_recall của chúng cao theo cấu tạo; ý nghĩa nằm ở chỗ R9 thiếu bao nhiêu và các chỉ số v3 có xấu đi không.
- feature_coverage v3 dùng thứ tự profiler cũ (_deviation_strength), nên có thể bất lợi cho R11 vốn xếp theo tail_rarity; feature_coverage_tail chỉ mô tả.
- tail_rarity chỉ dựa trên 9 mốc decile train; với bins bị gộp (sttl, dttl, trans_depth, ...) độ trải là ước lượng thô.
- Latency đo trên runner CI dùng chung, có nhiễu.

## Cửa sổ 142 (data/fixtures/unsw-v2-confirm-val)


- Commit: `ab10157887a3cf3586fb96d53dfa941da39550d2`; KB `rag-lab-kb-v1` (152 card, sha256 `ac76ad19ec91`); model `v0.2.0_f2_optimized` ngưỡng 0.8500000000000002.
- Fixture `data/fixtures/unsw-v2-confirm-val` (run_id `confirm-unsw-v2-val`). Event: 1000, chấm được 1000, lỗi chấm 0, được flag 110 (dev 37, held-out 73).
- evidence_card_recall, số từ context và chỉ số căn cứ không dùng nhãn; false_technique_rate dùng nhãn, chỉ làm điều kiện chặn.
- Cửa sổ 197 và 142 đã dùng để thiết kế v4: kết quả trên hai cửa sổ này chỉ là dev.

### Kết quả held-out theo variant

| Variant | evidence_card_recall | evidence_card_recall dev | Phủ feature lệch (v3) | Phủ feature theo đuôi (mô tả) | Phủ quan sát | Card technique không căn cứ | Có technique có căn cứ | Playbook phát hiện/phân tích | Technique trên Normal flag nhầm | Từ context TB (p95) | Thẻ explain TB | p50/p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| R9 | 22.0% (106/482) | 16.9% (48/284) | 66.7% (146/219) | 3.6% (8/219) | 62.1% (231/372) | 0.0% (0/113) | 100.0% (58/58) | 64.4% (47/73) | 5/7 | 1888.89 (2579.0) | 2.0 | 0.375/0.464 |
| R10 | 69.7% (336/482) | 63.0% (179/284) | 74.9% (164/219) | 34.7% (76/219) | 81.2% (302/372) | 0.0% (0/113) | 100.0% (58/58) | 64.4% (47/73) | 5/7 | 2165.53 (2970.0) | 5.973 | 0.372/0.462 |
| R11 | 60.0% (289/482) | 56.7% (161/284) | 49.3% (108/219) | 47.0% (103/219) | 81.2% (302/372) | 0.0% (0/113) | 100.0% (58/58) | 64.4% (47/73) | 5/7 | 2153.1 (2970.0) | 5.808 | 0.372/0.472 |

### Verdict so với R9 (luật khai báo trước, held-out)

| Variant | Δ evidence_card_recall (điểm) | Xấu đi > 5 điểm | Unsupported không tệ hơn | p95 ms | Δ từ context TB | Kết luận |
|---|---|---|---|---|---|---|
| R10 | 47.72 | - | True | 0.462 | 276.64 | đạt luật |
| R11 | 37.97 | feature_coverage | True | 0.472 | 264.21 | không đạt |

### evidence_card_recall held-out theo quan sát (mô tả)

| Quan sát | R9 | R10 | R11 |
|---|---|---|---|
| fanout_same_source | 0.0% (0/30) | 63.3% (19/30) | 63.3% (19/30) |
| ftp_activity | 33.3% (1/3) | 100.0% (3/3) | 33.3% (1/3) |
| high_rate_source | 3.5% (1/29) | 100.0% (29/29) | 100.0% (29/29) |
| http_activity | 0.0% (0/45) | 48.9% (22/45) | 33.3% (15/45) |
| http_large_body | 100.0% (10/10) | 100.0% (10/10) | 100.0% (10/10) |
| incomplete_handshake | 0.0% (0/35) | 62.9% (22/35) | 62.9% (22/35) |
| large_download | 16.7% (1/6) | 50.0% (3/6) | 50.0% (3/6) |
| large_upload | 25.0% (1/4) | 50.0% (2/4) | 50.0% (2/4) |
| no_response | 48.6% (34/70) | 50.0% (35/70) | 50.0% (35/70) |
| packet_loss | 0.0% (0/2) | 100.0% (2/2) | 100.0% (2/2) |
| repeated_dst_connections | 0.0% (0/36) | 69.4% (25/36) | 69.4% (25/36) |
| repeated_service_connections | 0.0% (0/8) | 100.0% (8/8) | 100.0% (8/8) |
| short_flow | 0.0% (0/29) | 100.0% (29/29) | 100.0% (29/29) |
| single_packet_probe | 48.3% (28/58) | 100.0% (58/58) | 100.0% (58/58) |
| ttl_anomaly | 39.7% (58/146) | 67.1% (98/146) | 41.1% (60/146) |

### Giới hạn

- Cửa sổ 197 và 142 đã dùng để thiết kế; kết quả trên đó là dev. Xác nhận cần data/fixtures/unsw-v2-confirm2-val (chưa có).
- evidence_card_recall đo thẻ có mặt trong context, không đo model có cite đúng thẻ hay không; cận trên ước tính trên claim cũ là 94% ca cite sai có thẻ đúng trong context.
- R10/R11 đưa thẻ evidence theo cách dựng nên evidence_card_recall của chúng cao theo cấu tạo; ý nghĩa nằm ở chỗ R9 thiếu bao nhiêu và các chỉ số v3 có xấu đi không.
- feature_coverage v3 dùng thứ tự profiler cũ (_deviation_strength), nên có thể bất lợi cho R11 vốn xếp theo tail_rarity; feature_coverage_tail chỉ mô tả.
- tail_rarity chỉ dựa trên 9 mốc decile train; với bins bị gộp (sttl, dttl, trans_depth, ...) độ trải là ước lượng thô.
- Latency đo trên runner CI dùng chung, có nhiễu.
