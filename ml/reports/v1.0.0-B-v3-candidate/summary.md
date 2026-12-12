# Candidate V3 bỏ TTL: kết quả theo luật khai báo trước (đề xuất, chờ B duyệt)

Protocol `ml/experiments/v1.0.0-B-v3-candidate.prereg.json` (sha256 `2e65a4355d113fbc59686c8b8c4490c3085dd2ba838875b706db054d02a3462f`), commit `bd154eda9a288070f12f70ce631cc6740eb60e8f`. Chỉ train và validation; không mở test. V_B đã dùng để chọn V3 ở #204: số V_B là tái lập sau khi chọn, không phải xác nhận độc lập.

## Kết luận theo luật: **đề xuất đưa V3 seed 42 vào stage shadow cạnh shadow DEC04; production vẫn bị chặn (R6) vì chưa có xác nhận sạch**

| Điều kiện | Giá trị | Ngưỡng | Đạt |
|---|---|---|---|
| L1 dRecall V3-V0 (5 seed mới, CI cụm 95%) | -0.136 điểm [-0.225; -0.053] | cận dưới >= -0.50 | đạt |
| L2 dFPR V3-V0 (5 seed mới, CI cụm 95%) | +0.045 điểm [+0.024; +0.069] | cận trên <= +0.15 | đạt |
| L3 alert V_B (tổng 5 seed) V3/V0 | 31818/31631 = 1.0059 | <= 1.1 | đạt |
| L4 recall V_B của bundle seed 42 (qua adapter) | 99.721% | >= 0.995 | đạt |
| L5 TTL +-1 và TTL benign không đổi số đếm V3 (6 seed + bundle) | xem bảng bất biến | không đổi | đạt |

## Theo seed (V_B, mỗi seed dùng t_R riêng chọn trên V_A)

| Seed | t_R V0 | t_R V3 | Recall V0 | Recall V3 | FPR V0 | FPR V3 | Alert V0 | Alert V3 | dRecall (điểm) | dFPR (điểm) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 42 | 0.683783 | 0.723979 | 99.841% | 99.721% | 1.322% | 1.391% | 6302 | 6363 | -0.120 | +0.069 |
| 101 | 0.648038 | 0.724973 | 99.880% | 99.721% | 1.366% | 1.384% | 6347 | 6357 | -0.159 | +0.018 |
| 102 | 0.650687 | 0.714756 | 99.841% | 99.721% | 1.362% | 1.378% | 6341 | 6351 | -0.120 | +0.016 |
| 103 | 0.651901 | 0.717398 | 99.920% | 99.641% | 1.357% | 1.401% | 6340 | 6369 | -0.279 | +0.044 |
| 104 | 0.675409 | 0.734217 | 99.781% | 99.581% | 1.343% | 1.360% | 6319 | 6326 | -0.199 | +0.017 |
| 105 | 0.695348 | 0.698100 | 99.781% | 99.860% | 1.307% | 1.437% | 6284 | 6415 | +0.080 | +0.130 |

CI cụm time15 của trung bình hiệu V3 - V0 theo nhóm seed (điểm %):

| Nhóm | Seed | dRecall | CI 95% | dFPR | CI 95% |
|---|---|---:|---|---:|---|
| primary | 101,102,103,104,105 | -0.136 | [-0.225; -0.053] | +0.045 | [+0.024; +0.069] |
| seed42 | 42 | -0.120 | [-0.292; +0.041] | +0.069 | [+0.045; +0.094] |
| all6 | 42,101,102,103,104,105 | -0.133 | [-0.222; -0.046] | +0.049 | [+0.028; +0.072] |

## Bất biến TTL của V3 (V_B)

| Seed | Nhiễu | Recall | FPR | Alert | Chênh score lớn nhất | Số đếm không đổi |
|---|---|---:|---:|---:|---:|---|
| 42 | không nhiễu | 99.721% | 1.391% | 6363 | - | - |
| 42 | hop_shift_both_-1 | 99.721% | 1.391% | 6363 | 0 | có |
| 42 | hop_shift_both_+1 | 99.721% | 1.391% | 6363 | 0 | có |
| 42 | benign_swap_fixed | 99.721% | 1.391% | 6363 | 0 | có |
| 101 | không nhiễu | 99.721% | 1.384% | 6357 | - | - |
| 101 | hop_shift_both_-1 | 99.721% | 1.384% | 6357 | 0 | có |
| 101 | hop_shift_both_+1 | 99.721% | 1.384% | 6357 | 0 | có |
| 101 | benign_swap_fixed | 99.721% | 1.384% | 6357 | 0 | có |
| 102 | không nhiễu | 99.721% | 1.378% | 6351 | - | - |
| 102 | hop_shift_both_-1 | 99.721% | 1.378% | 6351 | 0 | có |
| 102 | hop_shift_both_+1 | 99.721% | 1.378% | 6351 | 0 | có |
| 102 | benign_swap_fixed | 99.721% | 1.378% | 6351 | 0 | có |
| 103 | không nhiễu | 99.641% | 1.401% | 6369 | - | - |
| 103 | hop_shift_both_-1 | 99.641% | 1.401% | 6369 | 0 | có |
| 103 | hop_shift_both_+1 | 99.641% | 1.401% | 6369 | 0 | có |
| 103 | benign_swap_fixed | 99.641% | 1.401% | 6369 | 0 | có |
| 104 | không nhiễu | 99.581% | 1.360% | 6326 | - | - |
| 104 | hop_shift_both_-1 | 99.581% | 1.360% | 6326 | 0 | có |
| 104 | hop_shift_both_+1 | 99.581% | 1.360% | 6326 | 0 | có |
| 104 | benign_swap_fixed | 99.581% | 1.360% | 6326 | 0 | có |
| 105 | không nhiễu | 99.860% | 1.437% | 6415 | - | - |
| 105 | hop_shift_both_-1 | 99.860% | 1.437% | 6415 | 0 | có |
| 105 | hop_shift_both_+1 | 99.860% | 1.437% | 6415 | 0 | có |
| 105 | benign_swap_fixed | 99.860% | 1.437% | 6415 | 0 | có |

## Bundle V3 seed 42

- model_version `v1.0.0-B-v3-nottl-seed-42`, ngưỡng 0.7239787995642257 (bundle_metadata), Event 43 feature, model 40 feature.
- manifest.json sha256 `d91683202b73daffd8cfcbb45c1fda5c60064707632ace14e99d0411ad6912b3`.
- Score qua adapter so với model trong lần chạy: chênh lớn nhất 0; predict() một Event: success (score khớp: True).
- V_B tại ngưỡng: TP 5003, FN 14, FP 1360, recall 99.721%, FPR 1.391%.
- Nhiễu TTL qua adapter (43 feature Event): hop_shift_both_-1 chênh score 0, hop_shift_both_+1 chênh score 0, benign_swap_fixed chênh score 0.

## CV theo khối thời gian trên train + V_A (mô tả, không thuộc luật, không dùng V_B)

| Fold | Đợt | Dòng giữ lại (attack) | Fit (attack) | Chọn ngưỡng (attack) | t_R V0 | t_R V3 | Recall V0 | Recall V3 | FPR V0 | FPR V3 | Alert V0 | Alert V3 |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | P1 | 289898 (12118) | 1358757 (68270) | 85145 (4273) | 0.6925 | 0.7111 | 99.50% | 99.13% | 1.060% | 1.129% | 15003 | 15149 |
| 2 | P1 | 289898 (0) | 1342978 (79714) | 83894 (4947) | 0.6282 | 0.6665 | - | - | 0.000% | 0.049% | 1 | 142 |
| 3 | P1 | 289899 (0) | 1358508 (79714) | 85019 (4947) | 0.6415 | 0.6691 | - | - | 0.000% | 0.010% | 0 | 29 |
| 4 | P2 | 293653 (24477) | 1350166 (54195) | 84547 (3375) | 0.6514 | 0.6839 | 99.54% | 99.62% | 2.466% | 2.569% | 31003 | 31299 |
| 5 | P2 | 293653 (24257) | 1332736 (53383) | 83531 (3319) | 0.6378 | 0.6983 | 99.77% | 99.53% | 2.542% | 2.563% | 31048 | 31047 |
| 6 | P2 | 293654 (23809) | 1350428 (54654) | 84611 (3363) | 0.6617 | 0.6661 | 99.29% | 99.56% | 2.533% | 2.639% | 30477 | 30825 |

Gộp các fold: recall V0 99.530% (84263/84661), V3 99.506% (84243/84661); FPR V0 1.397%, V3 1.455%; alert V0 107532, V3 108491. dRecall -0.024 [-0.160; +0.121], dFPR +0.059 [+0.044; +0.076] (điểm, CI cụm time15).

Độ ổn định t_R qua fold: V0 min 0.6282, max 0.6925; V3 min 0.6661, max 0.7111.

## Kiểm tái lập

- t_R V0 seed 42: 0.6837831378644441 (kỳ vọng 0.6837831378644441, khớp: True).
- t_R V3 seed 42: 0.7239787995642257 (kỳ vọng 0.7239787995642257, khớp: True).
- V0 seed 42 tại t_R DEC04 trên V_B: {'TP': 5009, 'FN': 8, 'FP': 1350} (khớp: True).
- V0 seed 42 so với bundle DEC04: chênh score lớn nhất 0.

Đếm: {"train_rows": 1647531, "train_attacks": 79714, "validation_rows": 205941, "by_set": {"V_B": {"rows": 102817, "attacks": 5017}, "V_B_P1": {"rows": 51104, "attacks": 714}, "V_B_P2": {"rows": 51713, "attacks": 4303}, "V_A": {"rows": 103124, "attacks": 4947}}}
