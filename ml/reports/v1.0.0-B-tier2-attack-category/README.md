# Validation report của classifier tầng 2 (attack category), v1.0.0-B

Thư mục này bổ sung bằng chứng cho mục 5 của review PR #122: các số liệu Tier-2 (macro-F1 V_A/V_B, recall từng lớp, đường cong chọn lọc theo điểm top-1) trước đây chưa có artifact trong repo. Thư mục chỉ chứa kết quả tổng hợp. Không có model, không có predictions theo từng event.

## 1. Lần chạy

| Mục | Giá trị |
|---|---|
| Run id (thư mục output) | `20261210T054641051618Z` |
| Thời điểm tạo report (`created_at_utc`) | `2026-12-10T05:46:41.151064Z` |
| Nơi chạy | Máy thuê Linux (CPU); dataset UNSW-NB15 v2 dựng lại từ raw, 6 CSV train/validation khớp sha256 ghi trong training receipt của Tier-1 |
| Mục đích ban đầu | Lần chạy phục vụ PR #139 (conformal Tier-2); report này dùng lại đúng output của lần chạy đó |
| `model_version` | `v1.0.0-B-tier2-attack-category-seed-42` |
| Tier-1 phụ thuộc | `v0.2.0-baseline-seed-42`, `t_R = 0.617296224162088` (frozen, không đổi) |
| `status` trong report | `validation_experiment_not_accepted` |
| `final_test_accessed` | `false` |
| `deployment_eligible` | `false` |

Môi trường (đọc từ `training_receipt.json` của lần chạy, file này không chép vào repo, xem mục 5):

| Thành phần | Phiên bản |
|---|---|
| Python | 3.11.10 |
| Platform | `Linux-6.8.0-138-generic-x86_64-with-glibc2.35` |
| numpy | 2.2.6 |
| pandas | 2.3.0 |
| scikit-learn | 1.9.1 |
| scipy | 1.15.3 |
| joblib | 1.5.3 |
| threadpoolctl | 3.6.0 |

## 2. Phiên bản code đã chạy

`training_configuration.git_commit` trong receipt là `"unknown"` (lệnh `git rev-parse HEAD` không chạy được trên máy chạy) và `working_tree_status` là `"unknown"` (giá trị cố định ở phiên bản code này). Vì vậy phiên bản code được xác định bằng `source_sha256` mà receipt ghi cho 6 file nguồn. Mỗi giá trị được so với sha256 nội dung file tại từng commit trong lịch sử của PR #122, #123 và #139.

| File | `source_sha256` trong receipt | Commit có nội dung khớp |
|---|---|---|
| `ml/attack_category.py` | `da75074175aa0680240c157a242c5cb3b0aff2a106f5dbb4fcba2df1a7adaada` | chỉ `61700a7` |
| `ml/train_attack_category.py` | `48ee7b704b0d422966c50ff70bab60a475405abf7c33b796d430a52206f67e78` | mọi commit từ `79d13c3` đến trước `f007589` (gồm `6ab3e5e`, `61700a7`, `30e1da7`); khác `f007589` |
| `ml/features.py` | `4850b04483166e7ea8c32cb2ade762fa273f2c05ee723d8d7e18fe7797b1a9a2` | giống tại `61700a7`, `f007589` và `main` |
| `ml/preprocess.py` | `5bebd6e459c37c3256369cebeab1a97342445b4629e934acba68d801ea48aa22` | giống tại `61700a7`, `f007589` và `main` |
| `ml/adapter.py` | `929991efa1694098250092dc55ebde526f7ae32bd59f7d8db7b425df5502b852` | giống tại `61700a7`, `f007589` và `main` |
| `data/load_dataset.py` | `f6b4e7520781556cd54c1099671188c964f4dac0571d0a4438899de2e6bbbae9` | giống tại `61700a7`, `f007589` và `main` |

Kết luận: cả 6 file khớp đồng thời với commit `61700a7` ("feat(ml): tập category conformal (LAC/APS) opt-in cho Tier-2 ...", branch `v1.0/b-tier2-conformal`, PR #139). Commit này là con của `6ab3e5e` (PR #123). Nó không nằm trên đường lịch sử của head PR #123 hiện tại `f007589`; hai commit là nhánh anh em từ `6ab3e5e`.

Giới hạn: receipt chỉ băm 6 file trên. Các file khác được import khi huấn luyện (ví dụ `ml/schema.py`) không có hash trong receipt; nội dung các file này không khác nhau giữa `61700a7` và `f007589`.

## 3. Ảnh hưởng tới head `f007589` của PR #123

So sánh `61700a7` với `f007589` trên 2 file khác nhau (4 file còn lại giống hệt):

**`ml/train_attack_category.py`**: chỉ thêm hàm `git_working_tree_status()` và ghi `working_tree_status`, `working_tree_changes` vào `training_receipt.json`. Phần đọc dữ liệu, chia V_A/V_B, huấn luyện, chấm điểm và các trường của `validation-report.json` không đổi. Report không chứa `git_commit` hay `working_tree_status`.

**`ml/attack_category.py`**: các hàm script huấn luyện import (`FORBIDDEN_FEATURES`, `SCORE_TYPE`, `build_category_model`, `classification_metrics`, `sha256_file`, `top1_predictions`, `validation_cohort`) và hàm `_wilson` giống từng dòng giữa hai commit. Khác biệt nằm ở:
- import `ml.category_conformal` và `predict_set()` có ở `61700a7` (phần conformal của PR #139), không có ở `f007589`; `ml.category_conformal` chỉ khai báo hằng số và hàm, không có tác dụng phụ khi import;
- lớp runtime `AttackCategoryAdapter`: `f007589` kiểm `t_R` khớp với bundle và tự gọi Tier-1 để chặn (gate) thay vì nhận `tier1_binary_prediction` từ caller.

Script huấn luyện không dùng `AttackCategoryAdapter` hay `predict_set()`; nó gọi trực tiếp `PredictionAdapter` của Tier-1 với `threshold_override = t_R`. Vì vậy các khác biệt trên không đổi model, cohort hay số liệu trong `validation-report.json`. Chạy lại script ở `f007589` với cùng dữ liệu và seed 42 được kỳ vọng cho cùng số liệu; chỉ `created_at_utc` và các trường provenance của receipt khác. Kỳ vọng này dựa trên đọc diff, chưa được xác nhận bằng một lần chạy lại.

Logic huấn luyện/đánh giá cũng giống giữa `79d13c3` (commit PR #122 dùng khi viết mô tả) và `61700a7`: script huấn luyện có cùng hash, phần module-level của `ml/attack_category.py` chỉ thêm `REQUIRED_CHECKSUMMED_ARTIFACTS`, `_bundle_query_threshold` (dùng khi nạp bundle) và import conformal.

## 4. Số liệu chính

Số đọc trực tiếp từ `validation-report.json` (làm tròn 4 chữ số, dấu chấm thập phân như trong JSON). Quy tắc chia: `int(sha256(record_id.encode('utf-8')).hexdigest(), 16) % 2`, chẵn là V_A, lẻ là V_B. V_A dùng để chọn, V_B chỉ để xác nhận. Final test không được truy cập.

### 4.1. Cỡ mẫu và Tier-1

| | V_A | V_B |
|---|---|---|
| Số dòng | 103124 | 102817 |
| Attack / benign | 4947 / 98177 | 5017 / 97800 |
| Tier-1 TP / FN / FP / TN | 4943 / 4 / 1359 / 96818 | 5009 / 8 / 1350 / 96450 |
| Tier-1 recall / FPR | 0.9992 / 0.0138 | 0.9984 / 0.0138 |
| Số dòng chuyển sang Tier-2 | 6302 | 6359 |
| Benign FP của Tier-1 bị chuyển sang Tier-2 | 1359 (21.6% số dòng tới Tier-2) | 1350 (21.2%) |

Category dự đoán cho benign FP chỉ là đoán của model, không có ground truth category.

### 4.2. Category trên attack thật

| | V_A | V_B |
|---|---|---|
| Accuracy, mọi attack thật (offline) | 0.8045 (n=4947) | 0.8009 (n=5017) |
| Macro-F1, mọi attack thật (offline) | 0.6814 | 0.6765 |
| Accuracy, attack được Tier-1 bắt (TP) | 0.8046 (n=4943) | 0.8008 (n=5009) |
| Macro-F1, attack được Tier-1 bắt (TP) | 0.6815 | 0.6755 |
| Đúng category đầu cuối / mọi attack | 3977/4947 = 0.8039 | 4011/5017 = 0.7995 |
| Attack bị Tier-1 bỏ sót (không có category) | 4 | 8 |

### 4.3. Recall từng lớp (mọi attack thật, Wilson 95%)

| Lớp | V_A n | V_A recall [Wilson 95%] | V_A precision | V_B n | V_B recall [Wilson 95%] | V_B precision |
|---|---|---|---|---|---|---|
| Analysis | 111 | 0.5495 [0.4569; 0.6389] | 0.2111 | 112 | 0.5446 [0.4525; 0.6339] | 0.2027 |
| Backdoor | 95 | 0.6211 [0.5206; 0.7121] | 0.1545 | 109 | 0.6972 [0.6055; 0.7756] | 0.1801 |
| DoS | 316 | 0.3987 [0.3463; 0.4536] | 0.4437 | 295 | 0.4068 [0.3523; 0.4637] | 0.4396 |
| Exploits | 1397 | 0.7523 [0.7290; 0.7742] | 0.9006 | 1393 | 0.7430 [0.7194; 0.7653] | 0.8922 |
| Fuzzers | 1033 | 0.9032 [0.8836; 0.9198] | 0.9894 | 1100 | 0.8945 [0.8750; 0.9113] | 0.9899 |
| Generic | 1243 | 0.8882 [0.8694; 0.9045] | 0.9848 | 1271 | 0.8749 [0.8556; 0.8920] | 0.9823 |
| Reconnaissance | 681 | 0.8502 [0.8215; 0.8751] | 0.8591 | 662 | 0.8444 [0.8148; 0.8700] | 0.8748 |
| Shellcode | 57 | 0.9649 [0.8808; 0.9903] | 0.8088 | 65 | 0.9385 [0.8522; 0.9758] | 0.7922 |
| Worms | 14 | 0.8571 [0.6006; 0.9599] | 0.6316 | 10 | 1.0000 [0.7225; 1.0000] | 0.5263 |

Số dự đoán sai rơi vào Backdoor / Analysis / DoS: V_A 323 / 228 / 158, V_B 346 / 240 / 153 (từ confusion matrix trong report; hàng là lớp thật).

### 4.4. Đường cong chọn lọc theo điểm top-1 (chỉ V_A)

Điểm là `uncalibrated_predict_proba`, không phải xác suất đã hiệu chuẩn. V_B không có đường cong (theo thiết kế, V_B chỉ xác nhận).

| `min_top1_score` | Attack TP được giữ | Coverage trên TP | Selective accuracy [Wilson 95%] | Benign FP vẫn được giữ |
|---|---|---|---|---|
| 0.00 | 4943 | 1.0000 | 0.8046 [0.7933; 0.8154] | 1359/1359 (1.0000) |
| 0.25 | 4943 | 1.0000 | 0.8046 [0.7933; 0.8154] | 1359/1359 (1.0000) |
| 0.50 | 4154 | 0.8404 | 0.9117 [0.9026; 0.9199] | 1339/1359 (0.9853) |
| 0.60 | 3824 | 0.7736 | 0.9477 [0.9402; 0.9543] | 1324/1359 (0.9742) |
| 0.70 | 3545 | 0.7172 | 0.9693 [0.9630; 0.9744] | 1314/1359 (0.9669) |
| 0.80 | 3163 | 0.6399 | 0.9855 [0.9807; 0.9891] | 1296/1359 (0.9536) |
| 0.90 | 2710 | 0.5483 | 0.9937 [0.9900; 0.9961] | 1261/1359 (0.9279) |
| 0.95 | 2463 | 0.4983 | 0.9976 [0.9947; 0.9989] | 1171/1359 (0.8617) |
| 0.99 | 2055 | 0.4157 | 0.9995 [0.9972; 0.9999] | 839/1359 (0.6174) |

Ngưỡng category query vẫn chưa chọn: `selective_threshold_selection.selected_threshold = null`, `status = pending_team_target_and_V_A_review` ("No agreed minimum selective accuracy/coverage target was supplied; no threshold is invented."). `category_query_threshold` trong metadata/manifest cũng là `null`. Report này không chọn ngưỡng.

## 5. Đối chiếu với mô tả PR #122

Mô tả hiện tại của PR #122 (và hai bản sửa trước trong lịch sử) không còn bảng số mục 2.2 đến 3.2; chỉ còn các nhận xét định tính. Vì vậy chỉ đối chiếu được các nhận xét đó:

| Nhận xét trong mô tả #122 | Report | Kết quả |
|---|---|---|
| Worms chỉ có 14 mẫu ở V_A và 10 mẫu ở V_B | support 14 và 10 | Khớp |
| Macro-F1 V_A và V_B tương đối gần nhau | 0.6814 và 0.6765 (chênh 0.0049) | Khớp |
| DoS recall khoảng 40% trên cả hai tập | 0.3987 và 0.4068 | Khớp |
| Analysis recall khoảng 54-55% | 0.5495 và 0.5446 | Khớp |
| Backdoor recall còn thấp và khác nhau giữa V_A, V_B | 0.6211 và 0.6972; hai khoảng Wilson chồng nhau | Khớp về hướng; chênh lệch nằm trong khoảng không chắc chắn của n=95/109. Precision Backdoor thấp hơn nhiều (0.15 đến 0.18) |
| Một số lớp bị nhầm sang Backdoor, Analysis và DoS | Ba lớp nhận nhiều dự đoán sai nhất | Khớp |
| Chỉ dựa vào top-1 score chưa đủ loại benign FP do Tier-1 chuyển sang | Ở ngưỡng 0.99 vẫn còn 839/1359 benign FP | Khớp |

Không đối chiếu được số cụ thể (giá trị macro-F1, accuracy, recall chính xác) mà mô tả gốc có thể đã ghi vì phần bảng không còn trong mô tả.

## 6. File trong thư mục và file không chép

| File | sha256 | Ghi chú |
|---|---|---|
| `validation-report.json` | `73c359e23f1c924f3e975e7c00ef0e4024072da1177f4866ad5d1238275632f8` | Chép nguyên byte từ output lần chạy |
| `bundle-metadata/manifest.json` | `69eb29d33ec9a7a9bb178096e2d47ecf1f42c08829dec3b81addad4b3c11c42f` | Chép nguyên byte từ `bundle/manifest.json` |
| `bundle-metadata/metadata.json` | `8dd9d93c35dc183d77c5754f0e457838f03e2c8e497302ceeb1ef362a6fdbca9` | Chép nguyên byte từ `bundle/metadata.json`; khớp hash ghi trong manifest |

`bundle-metadata/` chỉ để đọc, không phải bundle nạp được (thiếu `model.joblib`).

Không chép vào repo:

| File | sha256 | Kích thước (byte) | Lý do |
|---|---|---|---|
| `bundle/model.joblib` | `b362250af92df7956e4abc0e59706b10e4c5af0bad524bb297f37f13867997f3` | 1353056 | Model, không commit; hash khớp `manifest.json` |
| `bundle/training_receipt.json` | `36539282c251e6d15fee1abbe797de64e88deaf792fedccb3b6acdd22a889876` | 37060 | Chứa đường dẫn tuyệt đối trên máy thuê; hash khớp `manifest.json` |
| `validation-predictions.csv` | `31c7d8c163181e6499ee18e425a75aaa339da73d21e2ded431c066d405165f9d` | 16841776 | Predictions từng event, không commit |

Ba file này được lưu ngoài repo cùng thư mục output của lần chạy.
