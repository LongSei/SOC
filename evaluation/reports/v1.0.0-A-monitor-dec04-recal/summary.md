# Hiệu chỉnh lại ngưỡng monitor theo DEC04 (monitor-dec04-recal.v1)

Protocol `data/protocols/monitor-dec04-recal.v1.json` (sha256 `da2d2a3424e58544eaec613b3681f5746acafc0e61d598af39df4fe5970c8d55`), commit `2efd6e9a54dc8f3e7e7e205c840f45a376fbc57c`. Model trạng thái `v0.2.0-baseline-seed-42`, t_R 0.617296224162088, manifest `0a74d868dcfa...`. Chỉ nạp validation; không đọc nhãn, không dùng train hay test.

Số dòng: V_A 103124, V_B 102817. Tỷ lệ flagged: V_A 0.061111, V_B 0.061848. Lỗi chấm: 0.

## Luật chấp nhận (khai báo trước)

| Luật | Kết quả |
|---|---|
| R1_v3_null_any_alarm_le_0.05 | đạt |
| R2_ttl_null_alarm_le_0.01 | đạt |
| R3_v3_S1_S4_detect_ge_0.80 | không đạt |
| R4_v3_real_P1_to_P2_ge_0.80 | đạt |
| R5_ttl_hop_minus1_full_ge_0.95 | đạt |
| R6_ttl_benign_full_ge_0.95 | không đạt |
| R7_sensitivity_drop_le_0.05 | đạt |

Đề xuất dùng ngưỡng mới (R1, R2, R4, R5, R7): **có**.

## Ngưỡng cũ (ml/bundle, 0,85) và mới (DEC04)

| Kênh | Tham số | Cũ | Mới |
|---|---|---|---|
| v3 | variant | not_flagged/global | not_flagged/global |
| v3 | drift_threshold | 2.35 | 2.35 |
| v3 | missing_threshold | 0.15 | 0.15 |
| v3 | dq_step | 0.2 | 0.2 |
| ttl_drift | hi_ttl_share (lower) | tắt | tắt |
| ttl_drift | oos_triple (upper) | 0.02 | 0.02 |
| ttl_drift | oos_state_triple (upper) | 0.02 | 0.02 |
| ttl_drift | psi_sttl (upper) | 0.5 | 0.5 |
| ttl_drift | psi_dttl (upper) | 1.75 | 2.45 |
| ttl_drift | flagged_in_support (lower) | 0.75 | 0.75 |

## Báo động giả trên cửa sổ null V_B

| Kênh | Ngưỡng mới, cửa sổ DEC04 | Ngưỡng cũ, cửa sổ DEC04 (mô tả) | Kết quả cũ (ml/bundle) | Mức |
|---|---|---|---:|---:|
| v3 any_alarm | 3/264 (0.0114) [0.0039; 0.0329] | 3/264 (0.0114) [0.0039; 0.0329] | 0.0076 | 0,05 |
| ttl_drift | 0/264 (0) [0; 0.0143] | 1/264 (0.0038) [0.0007; 0.0211] | 0 | 0,01 |

## Độ nhạy trên V_B (R7: giảm tối đa 0,05 so với kết quả cũ)

| Kênh | Biến đổi | Mới [Wilson 95%] | Cũ | Chênh | R7 |
|---|---|---|---:|---:|---|
| v3 | S1_mix_other_period_50 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| v3 | S2_bytes_x2 | 183/264 (0.6932) [0.6351; 0.7457] | 0.697 | -0.0038 | đạt |
| v3 | S3_ftp_http_encoding_50 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| v3 | S4_scale_noise_0.5 | 5/264 (0.0189) [0.0081; 0.0436] | 0.0076 | 0.0114 | đạt |
| v3 | real_P1_to_P2 | 132/132 (1) [0.9717; 1] | 1 | 0 | đạt |
| ttl | hop_-1@1 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| ttl | hop_-1@0.5 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| ttl | hop_-1@0.2 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| ttl | hop_-2@1 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| ttl | hop_-2@0.5 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| ttl | hop_-2@0.2 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| ttl | hop_-5@1 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| ttl | hop_-5@0.5 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| ttl | hop_-5@0.2 | 264/264 (1) [0.9857; 1] | 1 | 0 | đạt |
| ttl | benign_ttl@1 | 116/264 (0.4394) [0.3808; 0.4997] | 0.447 | -0.0076 | đạt |
| ttl | benign_ttl@0.5 | 99/264 (0.375) [0.3188; 0.4348] | 0.3674 | 0.0076 | đạt |
| ttl | benign_ttl@0.2 | 42/264 (0.1591) [0.1199; 0.2081] | 0.1742 | -0.0152 | đạt |

## Mô tả thêm (không thuộc luật)

| Kênh | Biến đổi | Mới [Wilson 95%] |
|---|---|---|
| v3 | S1_mix_other_period_10 | 13/264 (0.0492) [0.029; 0.0824] |
| v3 | S1_mix_other_period_25 | 264/264 (1) [0.9857; 1] |
| v3 | S2_bytes_x1.25 | 15/264 (0.0568) [0.0347; 0.0916] |
| v3 | S2_bytes_x1.5 | 17/264 (0.0644) [0.0406; 0.1007] |
| v3 | S2_bytes_x3 | 225/264 (0.8523) [0.8044; 0.89] |
| v3 | S3_ftp_http_encoding_10 | 9/264 (0.0341) [0.018; 0.0635] |
| v3 | S3_ftp_http_encoding_25 | 264/264 (1) [0.9857; 1] |
| v3 | S4_scale_noise_0.25 | 3/264 (0.0114) [0.0039; 0.0329] |
| v3 | S4_scale_noise_1.0 | 38/264 (0.1439) [0.1067; 0.1914] |
| v3 | real_P2_to_P1 | 132/132 (1) [0.9717; 1] |
| ttl_drift | hop_+1@1 | 174/264 (0.6591) [0.6; 0.7136] |
| ttl_drift | hop_+1@0.5 | 158/264 (0.5985) [0.5383; 0.6558] |
| ttl_drift | hop_+1@0.2 | 111/264 (0.4205) [0.3625; 0.4807] |
| ttl_drift | hop_-10@1 | 264/264 (1) [0.9857; 1] |
| ttl_drift | hop_-10@0.5 | 264/264 (1) [0.9857; 1] |
| ttl_drift | hop_-10@0.2 | 264/264 (1) [0.9857; 1] |
