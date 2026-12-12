# Candidate V3 bỏ TTL: 6 seed, CV theo khối thời gian, bundle seed 42 (đề xuất, chờ B duyệt)

Vùng B. A làm thay theo cho phép của người dùng; Minh (B) duyệt kết luận, C xem bundle và phần vận hành. Không sửa
registry, model production, ngưỡng DEC04 hay policy. Không mở final test.

- Protocol khai báo trước: `ml/experiments/v1.0.0-B-v3-candidate.prereg.json` (commit `eb94271`, push trước khi
  chạy; sha256 `2e65a4355d113fbc59686c8b8c4490c3085dd2ba838875b706db054d02a3462f`).
- Code chạy: commit `bd154eda9a288070f12f70ce631cc6740eb60e8f`, `ml/experiments/v3_candidate/v3_candidate.py` (import
  hàm train/chấm của #204, không sửa file của #204).
- Dataset v2 dựng lại trên máy thuê: 8/8 artifact train/validation khớp hash (`rebuild-hash-check.json`); `test_*` bị
  xóa ngay sau khi dựng. 19 test chạy trên máy thuê trước thí nghiệm đều qua.
- Số liệu đầy đủ: `summary.md` (sinh tự động), `v3-candidate.json`, `cv-folds.csv`; phụ lục ns-3: `ns3-appendix.json`;
  nhật ký: `run-log.txt`. Không commit score từng dòng.

## Điều cần biết trước khi đọc số

V3 được chọn ở #204 bằng một luật đọc V_B. Vì vậy mọi số V_B dưới đây là **tái lập sau khi chọn**, không phải xác
nhận độc lập. Seed 101-105 là seed mới, nhưng các dòng V_B là các dòng đã xem. CV theo khối thời gian không dùng V_B,
nhưng vẫn là UNSW-NB15. Không có số nào ở đây là dữ liệu chưa thấy.

## Kết quả theo luật: **đạt L1-L5, đề xuất đưa V3 seed 42 vào stage shadow cạnh shadow DEC04**

Production vẫn bị chặn (R6) vì chưa có xác nhận sạch. Đổi registry là việc của PR khác, có người duyệt.

| Điều kiện (khai báo trước) | Kết quả | Ngưỡng | Đạt |
|---|---|---|---|
| L1 dRecall V3 - V0 trên V_B, trung bình 5 seed mới, CI cụm 15 phút 95% | -0,136 điểm [-0,225; -0,053] | cận dưới >= -0,50 | đạt |
| L2 dFPR V3 - V0, như trên | +0,045 điểm [+0,024; +0,069] | cận trên <= +0,15 | đạt |
| L3 tổng alert V_B qua 5 seed mới, V3 / V0 | 31.818 / 31.631 = 1,006 | <= 1,10 | đạt |
| L4 recall V_B của bundle V3 seed 42 qua `PredictionAdapter` | 99,721% (5003/5017) | >= 0,995 (R3) | đạt |
| L5 TTL +-1 và TTL benign (31/29/0): số đếm V3 không đổi | không đổi ở cả 6 seed; qua adapter chênh score 0 | không đổi | đạt |

Đọc kết quả:

1. **V3 kém V0 một chút về recall và FPR, nhưng trong biên đã khai báo.** Hiệu recall âm có ý nghĩa thống kê (CI
   không chứa 0): trung bình V3 bỏ sót thêm khoảng 7 attack trên 5017 attack của V_B. FPR tăng khoảng 0,045 điểm, tức
   khoảng 44 alert sai thêm trên 97.800 benign. Số alert gần như không đổi (+0,6%).
2. **Bất biến TTL theo cấu trúc, kiểm trên đường chạy thật.** Bundle nhận Event 43 feature như runtime hiện tại,
   nhưng model chỉ dùng 40 feature. Dịch TTL +-1 hay đổi TTL sang giá trị benign cho chênh score đúng 0. Ở #204, V0
   chỉ còn recall 0,22% khi TTL đổi sang giá trị benign; V3 giữ nguyên.
3. **Theo seed:** recall V3 từ 99,58% đến 99,86%, V0 từ 99,78% đến 99,92% (6 seed). Seed 105 là seed duy nhất V3 có
   recall cao hơn V0 (dFPR +0,130 điểm, cao nhất). Recall V3 seed 42 trên V_B ∩ P1 là 99,44% (710/714), trên P2 là
   99,77%.
4. **Kiểm tái lập khớp #204:** t_R V0 seed 42 = 0,6837831378644441 và t_R V3 seed 42 = 0,7239787995642257 (đúng giá
   trị theo seed của #204); V0 seed 42 tại t_R DEC04 cho TP 5009 / FN 8 / FP 1350; score V0 seed 42 trùng bundle DEC04
   (chênh 0).

| Seed | t_R V0 | t_R V3 | Recall V0 | Recall V3 | FPR V0 | FPR V3 | Alert V0 | Alert V3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 42 (bundle, đối chiếu) | 0,6838 | 0,7240 | 99,841% | 99,721% | 1,322% | 1,391% | 6302 | 6363 |
| 101 | 0,6480 | 0,7250 | 99,880% | 99,721% | 1,366% | 1,384% | 6347 | 6357 |
| 102 | 0,6507 | 0,7148 | 99,841% | 99,721% | 1,362% | 1,378% | 6341 | 6351 |
| 103 | 0,6519 | 0,7174 | 99,920% | 99,641% | 1,357% | 1,401% | 6340 | 6369 |
| 104 | 0,6754 | 0,7342 | 99,781% | 99,581% | 1,343% | 1,360% | 6319 | 6326 |
| 105 | 0,6953 | 0,6981 | 99,781% | 99,860% | 1,307% | 1,437% | 6284 | 6415 |

Mỗi seed dùng t_R riêng chọn trên V_A (ngưỡng lớn nhất giữ recall V_A >= 0,998). Khác DEC04 ở chỗ không lấy min qua
seed: mỗi seed là một lần lặp lại trọn pipeline, như protocol đã khai báo.

## CV theo khối thời gian trên train + V_A (mô tả, không thuộc luật)

6 fold: mỗi đợt P1, P2 chia 3 khối thời gian liền nhau bằng số dòng. Mỗi fold fit lại Preprocessor và model (seed
101) trên dòng train ngoài khối, chọn t_R trên dòng V_A ngoài khối, loại dòng cách khối dưới 15 phút và dòng trùng
bộ 43 feature với khối.

| Fold | Đợt | Attack trong khối | t_R V0 | t_R V3 | Recall V0 | Recall V3 | FPR V0 | FPR V3 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | P1 | 12.118 | 0,6925 | 0,7111 | 99,50% | 99,13% | 1,060% | 1,129% |
| 2 | P1 | 0 | 0,6282 | 0,6665 | - | - | 0,000% | 0,049% |
| 3 | P1 | 0 | 0,6415 | 0,6691 | - | - | 0,000% | 0,010% |
| 4 | P2 | 24.477 | 0,6514 | 0,6839 | 99,54% | 99,62% | 2,466% | 2,569% |
| 5 | P2 | 24.257 | 0,6378 | 0,6983 | 99,77% | 99,53% | 2,542% | 2,563% |
| 6 | P2 | 23.809 | 0,6617 | 0,6661 | 99,29% | 99,56% | 2,533% | 2,639% |

Gộp các fold: recall V0 99,530%, V3 99,506%; dRecall -0,024 điểm [-0,160; +0,121], dFPR +0,059 điểm [+0,044;
+0,076]. Hiệu V3 - V0 theo thời gian cùng chiều và cùng cỡ với V_B; không có fold nào V3 sập.

Điều không đẹp cần nói rõ: recall trên khối giữ lại của **cả V0 và V3** thấp hơn 0,995 ở vài fold (thấp nhất 99,13%
ở V3 fold 1). Ngưỡng chọn trên khối thời gian khác không giữ được mục tiêu recall khi dữ liệu chuyển theo thời gian;
đây là vấn đề chung của recipe DEC04 (như #126), không riêng V3. t_R dao động 0,63-0,69 (V0) và 0,67-0,71 (V3) qua
fold. Hai khối cuối của P1 không có attack (tấn công của P1 tập trung ở đầu đợt), nên chỉ đo được FPR ở đó.

## Bundle V3 seed 42

Đường dẫn: `ml/reports/v1.0.0-B-v3-candidate/bundles/v3/seed-42/` (manifest.json, metadata.json, model.joblib,
preprocessor.joblib, training_receipt.json; định dạng như bundle DEC04).

- `model_version`: `v1.0.0-B-v3-nottl-seed-42`; manifest.json sha256
  `d91683202b73daffd8cfcbb45c1fda5c60064707632ace14e99d0411ad6912b3`.
- `event_feature_columns` 43 cột (Event hiện tại, adapter kiểm schema chặt), `model_feature_columns` 40 cột,
  `excluded_from_model_features` = sttl, dttl, ct_state_ttl. Preprocessor fit trên 43 cột của train; ma trận 40 cột
  của nó trùng từng giá trị với ma trận lúc train (đã kiểm khi xuất).
- `metadata.threshold` = 0,7239787995642257 (t_R V3 seed 42 trên V_A). Bằng chứng cho R3: file `metadata.json`,
  pointer `/evaluation/at_threshold/V_B` (có `threshold` và `recall` = 0,99721), ghi rõ V_B là tái lập sau khi chọn.
- Kiểm khi xuất: load qua `PredictionAdapter` (hash khớp), score trên validation trùng score trong lần chạy (chênh 0),
  `predict()` một Event trả `success`.
- Audit feature parity (`ml/feature_parity.py`, test CI `tests/ml/test_feature_parity.py`) tự tìm mọi bundle trong
  `ml/reports/*/bundles/*/seed-*`. Để bundle này qua audit: thêm `CANDIDATE_EXCLUSION_REASONS` (lý do cho sttl, dttl,
  ct_state_ttl, tách khỏi danh sách lý do của production), cho audit đọc `excluded_from_model_features` khi manifest
  không có `unused_A_features`, và thêm entry bundle mới vào `ml/reports/v1.0.0-B-feature-parity/feature-parity.json`
  (các entry cũ giữ nguyên). Mọi kiểm của audit đạt cho bundle V3.
- Recall theo attack_cat trên V_B (TP/support): Analysis 108/112, Backdoor 109/109, DoS 295/295, Exploits 1390/1393,
  Fuzzers 1094/1100, Generic 1271/1271, Reconnaissance 661/662, Shellcode 65/65, Worms 10/10.

## Phụ lục ns-3 (chỉ mô tả, không thuộc luật)

Chấm bằng `simulator/attack_testbed/score_events.py` (branch v1.0/a-ns3-attack-testbed) trên 8.190 flow của lần chạy
testbed 2026-12-12 (6.972 flow tấn công, 1.218 flow nền):

| Bundle | Ngưỡng | Recall tấn công | FPR trên nền |
|---|---:|---:|---:|
| DEC04 seed 42 | 0,6173 | 0% (0/6972) | 66,4% (809/1218) |
| V3 seed 42 | 0,7240 | 0% (0/6972) | 49,8% (607/1218) |

Cả hai model không bắt được tấn công nào của testbed và báo động nhiều trên traffic nền. Độ trung thực của testbed
chưa được kiểm, nên số này không nói gì về khả năng tổng quát hóa của V0 hay V3; nó chỉ cho thấy không được suy từ
kết quả UNSW-NB15 sang mạng khác.

## Giới hạn

- V_B không độc lập (đã dùng ở #204). Luật đạt nghĩa là V3 không kém V0 quá biên đã khai báo trên dữ liệu đã xem;
  không phải bằng chứng trên dữ liệu chưa thấy.
- CI bootstrap cụm giữ ngưỡng cố định (V_A không lấy mẫu lại), nên chưa tính dao động do chọn ngưỡng; độ dao động t_R
  qua seed và qua fold ở trên cho thấy phần đó.
- Bất biến TTL là theo cấu trúc (model không nhận TTL). Nó không chứng minh model không học dấu vết testbed khác của
  UNSW-NB15 qua các feature còn lại.
- ns-3 chưa kiểm độ trung thực, chỉ mô tả.

## Được nói và không được nói

- Được nói: bỏ TTL loại được đường tắt làm sập recall khi TTL đổi sang giá trị benign (V0 0,22% so với V3 99,74% ở
  #204), trong khi vẫn đạt các ngưỡng không kém hơn đã khai báo và đủ điều kiện đi shadow.
- Không được nói: V3 đã được xác nhận trên dữ liệu chưa thấy; V3 sẵn sàng production; V3 tổng quát hóa OOD hay trên
  ns-3.
