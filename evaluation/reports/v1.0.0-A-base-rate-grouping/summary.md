# v1.0.0-A: precision theo tỷ lệ attack và gom alert offline (lớp 1)

Phạm vi: chỉ validation, DEC04 (HGB baseline 43 feature seed 42), ngưỡng t_R = 0,617296224162088, alert khi score >= t_R. Không mở test. Không train, không chấm lại model: score lấy từ file validation có sẵn của B (`ml/reports/v0.4.0-B-error-analysis-fixed/validation/scores/baseline/seed-42.csv`). Protocol khai báo trước: `data/protocols/base-rate-precision.v1.json` và `data/protocols/alert-grouping-offline.v1.json` (commit protocol trước commit tool và trước lần chạy).

Bảng chi tiết do tool sinh: `base-rate-precision.md`, `alert-grouping.md`; số liệu: `base-rate-precision.json/.csv`, `alert-grouping.json/.csv`, `fp-host-curve.csv`. Output không chứa IP: mỗi /24 thành nhãn `S-n`, dải tấn công công bố trong tài liệu dataset (175.45.176.0/24) thành `S-atk`.

## A. Kiểm điều kiện nối dòng về IP và thời gian

Kết quả: **nối được từng dòng**, không ghép xấp xỉ.

1. Bốn file raw `UNSW-NB15_1..4.csv` có `srcip` (cột 1), `dstip` (cột 3), `stime` (cột 29) theo `NUSW-NB15_features.csv`. Hai file `UNSW_NB15_training-set.csv` và `UNSW_NB15_testing-set.csv` không có các cột này.
2. `validation_ids.csv` có `source_file` và `source_row` (số thứ tự dòng 1-based trong raw không header, như `data/prepare_split.py`). Dataset v2 cũng ghi `validation_metadata.csv` có `srcip`, `dstip`, `stime`.
3. Kiểm trước khi khai báo protocol: 4 raw khớp sha256 trong `data/manifests/unsw-nb15-kaggle-v1/file_manifest.csv`; `validation_ids.csv` và `validation_ground_truth.csv` khớp sha256 trong `data/reports/unsw-nb15-dataset-v2/split_manifest.json`; `id_order_sha256` khớp; 205941/205941 dòng nối được; label raw trùng ground truth 205941/205941; `attack_cat` trùng sau chuẩn hóa `Backdoors` thành `Backdoor` (23 dòng).
4. Tool kiểm lại sha256 raw và input mỗi lần chạy, và dừng nếu có dòng không nối được.

## B. Precision theo tỷ lệ attack (V_B, nửa xác nhận)

Đây là **ngoại suy toán học**: giữ TPR và FPR đo trên validation cố định, chỉ đổi tỷ lệ attack pi. Mạng thật có FPR khác. Khoảng precision ghép cận TPR/FPR (bảo thủ, không phải CI đồng thời). CI cụm là bao của hai sơ đồ chính K5 (#159: time15, session); với FPR gộp, CI cụm rộng khoảng 3 lần CI Wilson (design effect 7-10 theo K5).

Mẫu số V_B: 5017 attack, 97800 benign; TP 5009, FP 1350. TPR 99,84% (Wilson [99,69%; 99,92%], CI cụm [99,72%; 99,94%]). FPR 1,380% (Wilson [1,309%; 1,455%], CI cụm [1,160%; 1,608%]). Số tự đếm trùng điểm K5 (chênh lệch 0).

| pi | Precision | CI cụm | FP / 1 alert đúng (CI cụm) | FP/ngày nếu 1 triệu flow (CI cụm) |
|---|---|---|---|---|
| 4,88% (quan sát) | 78,8% | [76,1%; 81,6%] | 0,27 [0,23; 0,31] | 13 130 [11 032; 15 293] |
| 10% | 88,9% | [87,3%; 90,5%] | 0,12 [0,10; 0,15] | 12 423 [10 438; 14 470] |
| 5% | 79,2% | [76,6%; 81,9%] | 0,26 [0,22; 0,31] | 13 113 [11 018; 15 274] |
| 1% | 42,2% | [38,5%; 46,5%] | 1,37 [1,15; 1,60] | 13 666 [11 482; 15 917] |
| 0,5% | 26,7% | [23,8%; 30,2%] | 2,75 [2,31; 3,21] | 13 735 [11 540; 15 997] |
| 0,1% | 6,75% | [5,85%; 7,94%] | 13,8 [11,6; 16,1] | 13 790 [11 586; 16 062] |
| 0,01% | 0,72% | [0,62%; 0,85%] | 138 [116; 161] | 13 802 [11 597; 16 076] |

Theo đợt ghi (V_B):

| Đợt | FPR (CI cụm) | Precision pi 1% | pi 0,1% | pi 0,01% | FP/ngày pi 0,1% |
|---|---|---|---|---|---|
| P1 (714 attack, 50390 benign, FP 162) | 0,321% [0,109%; 0,595%] | 75,9% [62,8%; 90,3%] | 23,7% [14,3%; 48,0%] | 3,0% [1,7%; 8,4%] | 3 212 [1 085; 5 939] |
| P2 (4303 attack, 47410 benign, FP 1188) | 2,506% [2,129%; 2,885%] | 28,7% [25,9%; 32,2%] | 3,83% [3,34%; 4,49%] | 0,40% [0,34%; 0,47%] | 25 033 [21 264; 28 825] |

Recall P1/P2 không có CI cụm trong K5, nên khoảng theo đợt dùng Wilson cho TPR và CI cụm cho FPR. V_A (nửa chọn t_R) và validation_all có trong `base-rate-precision.md`, chỉ để tham khảo; số gần như trùng V_B.

Đọc bảng: ở pi 0,1%, cứ 1 alert đúng có khoảng 14 alert sai; ở 0,01% là khoảng 138. FP/ngày gần như không đổi theo pi (khoảng 13 800 trên 1 triệu flow) vì do FPR quyết định.

## C. Gom alert offline theo host (validation_all)

Mẫu số: 205941 flow, 9964 attack, 195977 benign; 12661 alert = 9952 TP + 2709 FP. Bước gom chỉ dùng `srcip`, `dstip`, `stime`; nhãn chỉ dùng sau đó để đo.

Kiểu gom chính (bảng đủ 12 kiểu trong `alert-grouping.md`):

| Khóa | Cửa sổ | Nhóm | Alert/nhóm TB (median, p90) | Toàn attack: nhóm (alert) | Toàn FP: nhóm (alert) | Lẫn: nhóm (alert; TP/FP) |
|---|---|---|---|---|---|---|
| srcip | 5 phút | 658 | 19,2 (14; 35) | 277 (3478) | 7 (11) | 374 (9172; 6474/2698) |
| srcip | không | 5 | 2532 (3164; 3548) | 0 (0) | 1 (1) | 4 (12660; 9952/2708) |
| dstip | 5 phút | 1584 | 8,0 (4; 17) | 1113 (6219) | 16 (37) | 455 (6405; 3733/2672) |
| cặp | 1 phút | 5963 | 2,1 (1; 4) | 5004 (8836) | 514 (1416) | 445 (2409; 1116/1293) |
| cặp | 15 phút | 2018 | 6,3 (3; 12) | 1592 (7171) | 24 (52) | 402 (5438; 2781/2657) |
| cặp | không | 44 | 288 (276; 512) | 0 (0) | 4 (4) | 40 (12657; 9952/2705) |

### FP theo host (quan trọng nhất)

- **2708/2709 FP có srcip trong S-atk (175.45.176.0/24)**, cùng 4 host phát ra toàn bộ 9952 TP. FP còn lại: 1 flow.
- Mô tả thêm sau khi xem kết quả (không khai báo trước): flow nhãn benign có srcip ngoài S-atk là 192185, chỉ 1 bị gắn alert (0,0005%). Flow nhãn benign có srcip trong S-atk là 3792, 2708 bị gắn alert (71,4%; P1 344/530, P2 2364/3262). Chưa xác định đây là nhiễu nhãn hay lưu lượng nền của máy tấn công.
- Không có host benign nào chứa phần lớn FP. Danh sách loại trừ theo host không tách được FP khỏi TP:

| Khóa | Top-k | FP bỏ được | TP mất | Recall còn lại |
|---|---|---|---|---|
| srcip | 1 | 721/2709 (26,6%) | 2526/9952 | 74,53% |
| srcip | 2 | 1429/2709 (52,8%) | 4318/9952 | 56,54% |
| dstip | 5 | 1587/2709 (58,6%) | 4546/9952 | 54,26% |
| dstip | 10 | 2705/2709 (99,9%) | 9952/9952 | 0% |
| cặp | 10 | 1119/2709 (41,3%) | 2305/9952 | 76,75% |
| cặp | 20 | 1901/2709 (70,2%) | 4512/9952 | 54,60% |

- k nhỏ nhất phủ 50/80/90/95/99% FP: srcip 2/4/4/4/4; dstip 5/8/9/10/10; cặp 13/25/31/35/39 (trên 44 cặp có alert, 40 cặp có cả FP và TP).
- Holdout (mô tả): chọn top-10 cặp trên V_A, đo trên V_B: bỏ 540/1350 FP (40,0%), mất 1152/5009 TP. Chọn trên P1, đo trên P2: top-10 cặp bỏ 584/2364 FP (24,7%), mất 2598/8564 TP.

### Giới hạn bắt buộc

1. Testbed chỉ có 4 IP tấn công (đều trong 175.45.176.0/24). Vì vậy tỷ lệ gom phía attack lạc quan giả: gom theo srcip không cửa sổ dồn 12661 alert vào 5 nhóm. Mạng thật có nhiều nguồn hơn.
2. IP chỉ dùng offline trong evaluator; không vào feature, preprocessing hay suy luận. Event v1 không có IP, nên sản phẩm chưa gom được.
3. Validation là mẫu khoảng 10% flow sau dedup, chia theo nhóm feature, không liên tục theo thời gian; nhóm theo cửa sổ thưa hơn luồng thật.
4. FPR 1,38% của DEC04 trên testbed gần như toàn bộ đến từ flow nhãn benign của máy tấn công. Đây là đặc điểm của testbed, không phải FPR trên host benign; FPR trên mạng thật chưa đo. Điều này cùng chiều với giới hạn TTL (#158): model dựa vào artefact của testbed.
5. Danh sách loại trừ chọn và đo trên cùng dữ liệu là lạc quan; holdout V_A sang V_B vẫn cùng host, cùng thời gian.

## Tái lập

```sh
python -m evaluation.base_rate_precision --raw-root RAW --cluster-ci K5_JSON --output-dir evaluation/reports/v1.0.0-A-base-rate-grouping
python -m evaluation.alert_grouping --raw-root RAW --output-dir evaluation/reports/v1.0.0-A-base-rate-grouping
```

`RAW` là thư mục 4 file raw UNSW-NB15 (kiểm sha256 theo manifest). `K5_JSON` là `evaluation/reports/v1.0.0-A-dec04-cluster-ci/dec04-cluster-ci.json` của #159 (sha256 0fc55391...). Chạy trên máy cục bộ, khoảng 30 giây, chỉ đọc và đếm bằng pandas. Code commit ghi trong từng JSON.
