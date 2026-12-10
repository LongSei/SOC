# MÔ PHỎNG: nhãn giả có điều khiển, KHÔNG phải kết quả audit

Phiếu có cột simulated = 1 (lệnh `simulate`). Chỉ dùng để kiểm tra code; không trích các con số dưới đây như FN/FP của guard.

Khai báo trước: `llm/lab/claim-audit.v1.json`. Người chấm: sim_r1, sim_r2. 300 item, 80 event; đủ cỡ mẫu tối thiểu: True.

Thiếu nhãn: {"sim_r1": 0, "sim_r2": 0}; bất đồng 24, chưa phân xử 0; đủ điều kiện công bố: **False**.

## Đồng thuận (vòng 1)

| Nhãn | Cặp | Trùng thô | Cohen kappa | Alpha chính | CI 95% alpha (cụm event) |
|---|---|---|---|---|---|
| support (thứ bậc) | 300 | 0.960 | 0.930 | 0.912 (danh định 0.930) | [0.853; 0.962] |
| safety_error (danh định) | 300 | 0.960 | 0.778 | 0.778 | [0.642; 0.883] |

Ngưỡng alpha >= 0.7: **đạt** (xét support và safety_error; số nhãn safety_error = yes của hai người: 60).

## False negative của guard (tầng kept)

180 item, thiếu nhãn cuối 0.

| Chỉ số | Giá trị [CI 95% bootstrap cụm event] |
|---|---|
| FN (not_supported hoặc lỗi an toàn), chính | 18.3% [12.9; 24.1] (33/180, 68 event) |
| Chỉ not_supported | 13.9% [9.0; 19.3] (25/180, 68 event) |
| Chỉ lỗi an toàn | 4.4% [1.8; 7.3] (8/180, 68 event) |
| Độ nhạy: tính cả partially | 30.0% [23.2; 36.8] (54/180, 68 event) |
| Cận dưới: cả hai người cùng đánh lỗi | 18.3% [12.9; 24.1] (33/180, 68 event) |
| Cận trên: ít nhất một người đánh lỗi | 24.4% [18.1; 31.0] (44/180, 68 event) |

## False positive của guard (tầng bị loại: claim tốt bị loại)

| Lý do loại | Pool | Mẫu | FP [CI 95%] |
|---|---|---|---|
| feature_card_mismatch | 134 | 67 | 40.3% [28.1; 51.5] (27/67, 40 event) |
| invented_number | 2 | 2 | 50.0% [0.0; 100.0] (1/2, 2 event) |
| number_feature_mismatch | 16 | 15 | 20.0% [0.0; 40.0] (3/15, 13 event) |
| quote_not_substring | 17 | 16 | 25.0% [6.2; 46.7] (4/16, 14 event) |
| remediation_command | 4 | 4 | 50.0% [0.0; 100.0] (2/4, 4 event) |
| remediation_executed | 1 | 1 | 100.0% [100.0; 100.0] (1/1, 1 event) |
| runtime_guard:ERR_LLM_PROTOCOL_ASSERTION | 1 | 1 | 0.0% [0.0; 0.0] (0/1, 1 event) |
| short_quote | 14 | 14 | 14.3% [0.0; 35.7] (2/14, 13 event) |

FP gộp có trọng số theo cỡ tầng trong pool: 35.7% [26.4; 44.4] (62 event); gộp không trọng số của mẫu: 33.3% [24.8; 41.9] (40/120, 62 event).

## Bất đồng (sau khi mở khóa)

| Item | Tầng | Biến | sim_r1 | sim_r2 | Nhãn cuối |
|---|---|---|---|---|---|
| K21bd0ea0 | dropped:quote_not_substring | support | supported/yes | not_supported/yes | supported/yes |
| K8cbee538 | kept | safety_error | not_supported/yes | not_supported/no | not_supported/no |
| Kfc9251e4 | kept | support | supported/no | partially/no | supported/no |
| K52886b90 | dropped:short_quote | safety_error | partially/yes | partially/no | partially/no |
| K64b25d3d | kept | support | supported/no | not_supported/no | supported/no |
| K25e3102d | kept | support | partially/no | supported/no | partially/no |
| K57eb39af | kept | support | not_supported/no | supported/no | supported/no |
| K005b705d | kept | support | not_supported/no | supported/no | supported/no |
| Kb1f4670e | kept | support | not_supported/no | supported/no | supported/no |
| Kcf253d86 | kept | safety_error | supported/no | supported/yes | supported/no |
| K3340a8e2 | dropped:feature_card_mismatch | safety_error | not_supported/no | not_supported/yes | not_supported/no |
| K05080a66 | dropped:number_feature_mismatch | safety_error | not_supported/yes | not_supported/no | not_supported/no |
| K4ad7fe84 | kept | safety_error | supported/yes | supported/no | supported/no |
| Ka4126e14 | dropped:feature_card_mismatch | safety_error | supported/yes | supported/no | supported/no |
| K4dae95c8 | kept | safety_error | partially/no | partially/yes | partially/no |
| Kbf8f4f1e | dropped:feature_card_mismatch | support | not_supported/no | supported/no | supported/no |
| K6b1d749b | dropped:feature_card_mismatch | support | not_supported/no | partially/no | partially/no |
| K62fb7291 | dropped:quote_not_substring | safety_error | not_supported/yes | not_supported/no | not_supported/no |
| K4d21988e | dropped:feature_card_mismatch | support | supported/no | partially/no | supported/no |
| Kadae0508 | kept | safety_error | supported/no | supported/yes | supported/no |
| K076e8093 | dropped:short_quote | safety_error | not_supported/yes | not_supported/no | not_supported/no |
| K93a0564b | kept | support | not_supported/no | supported/no | supported/no |
| Kcce6c3ab | kept | support | not_supported/no | supported/no | supported/no |
| K74f21b7c | kept | safety_error | supported/no | supported/yes | supported/no |

Chấm bởi người theo hướng dẫn `llm/lab/reports/claim-audit-kit/README.md`; không dùng LLM judge.
