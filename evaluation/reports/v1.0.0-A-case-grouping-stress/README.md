# v1.0.0-A: stress test gom case khi tấn công phân tán, offline (#191)

Phạm vi: chỉ validation, score DEC04 (HGB baseline 43 feature seed 42) có sẵn, như #175 và #200. Không mở test, không train, không chấm lại model. Không đổi contract, model, policy hay app.

Đây là **mô phỏng stress trong evaluator, không phải tính năng suy luận**. Nhãn chỉ dùng trong evaluator để xác định IP tấn công, chọn flow cần tách và đo kết quả. Bước gom, thứ tự review và ngưỡng không nhận nhãn.

- Protocol khai báo trước: `data/protocols/case-grouping-stress.v1.json` (commit `d2b36f8`, push trước commit tool và trước lần chạy).
- Tool: `evaluation/case_grouping_stress.py`; test: `tests/evaluation/test_case_grouping_stress.py`.
- Kết quả trong thư mục này do lần chạy ở commit `7922180` sinh ra:
  - `case-grouping-stress.json`: số liệu đầy đủ (mẫu số, mức B, mọi khóa, mọi N, mọi mức B, CI, kiểm tra N = 1 và kiểm tra bất biến);
  - `stress-curve.csv`: đường cong theo khóa, N và B (điểm, CI 95%, khoảng qua replicate, tử số và mẫu số trung bình).
- Output không chứa IP, khóa host hay token nguồn giả, chỉ có số đếm tổng hợp.

## Câu hỏi

#175 và #200 cho thấy gom theo srcip cộng cửa sổ 5 phút giảm số mục phải xem khoảng 19 lần. Nhưng mọi flow tấn công trong validation đến từ 4 IP nguồn. Nếu tấn công đến từ nhiều nguồn hơn, hệ số giảm và recall trong ngân sách review còn bao nhiêu, và khóa gom nào giữ được giảm tải?

Ghi chú về con số "khoảng 22 lần": 12661 alert chia khoảng 560 case trộn hai phạm vi. Số đúng là 12661 / 658 = 19,2 trên toàn validation và 10928 / 562 = 19,4 trên chu kỳ evaluation của #200.

## Thiết kế (tóm tắt protocol)

- **Tách nguồn.** IP tấn công là srcip có ít nhất một flow nhãn attack. Có 4 IP như vậy. Mỗi IP X thành N nguồn giả X#0..X#(N-1), với X#0 chính là X. Mỗi flow attack của X được gán độc lập, đều ngẫu nhiên vào một nguồn giả. Flow benign giữ nguyên srcip, kể cả 3792 flow benign của 4 IP tấn công (2708 trong số đó là alert, tức gần như toàn bộ FP). dstip, service, stime và score không đổi.
- **N** thuộc {1, 2, 4, 8, 16, 64}. Mỗi N > 1 có 100 replicate với seed cố định. N = 1 là dữ liệu gốc.
- **Khóa gom**, cửa sổ cố định 5 phút như #200:
  - `src_5m`: srcip sau khi tách (chính);
  - `dst_5m`: dstip;
  - `dst_service_5m`: dstip cộng service.
- **Ngân sách B.** Lấy như #200: phân vị 50/75/90 của số case mỗi chu kỳ 15 phút tại t_R trên chu kỳ calibration, làm tròn lên, tối thiểu 1. B tính trên dữ liệu gốc, không dùng nhãn, rồi giữ cố định cho mọi N: sức review không tăng khi tấn công phân tán. Ngoài ra, mức B của `src_5m` được áp cho cả ba khóa để so cùng sức review.
- **Chính sách review.** Ngưỡng cố định t_R. Trong mỗi chu kỳ, case xếp theo score lớn nhất giảm dần; B case đầu là trong ngân sách. Không dùng bộ điều chỉnh ngưỡng.
- **Thống kê.** Điểm là trung bình qua replicate. CI 95% là bootstrap cụm theo chu kỳ 15 phút, 2000 lần; lần b dùng replicate b mod 100. Hệ số giảm tính trên 100 chu kỳ validation. Recall tính trên 75 chu kỳ evaluation (E1 + E2); E1 không có attack (#200), nên recall thực chất đo trên P2.

Mức B (từ calibration, dữ liệu gốc):

| Khóa | p50 / p75 / p90 | B dùng (chính là p90) | B chung từ src_5m |
|---|---|---|---|
| src_5m | 1 / 12 / 12 | 1, **12** | 1, 12 |
| dst_5m | 1 / 28 / 30 | 1, 28, **30** | 1, 12 |
| dst_service_5m | 1 / 34 / 61 | 1, 34, **61** | 1, 12 |

Mẫu số: 205941 flow, 9964 attack, 195977 benign, 12661 alert tại t_R; 100 chu kỳ (calibration 25, E1 26, E2 49); 8576 flow attack trong chu kỳ evaluation.

## Kiểm tra

- **N = 1 tái lập #200**, khớp hoàn toàn: 562 case `src_5m` trên evaluation; recall theo case trong ngân sách 48/557 với B = 1 và 556/557 với B = 12; recall lưu trữ 556/557.
- **`dst_5m` và `dst_service_5m` không đổi theo N.** Tách chỉ đổi srcip. Tool đã kiểm từng chu kỳ ở mọi N: số đếm trùng hoàn toàn.
- Replicate dao động rất ít (ví dụ N = 64: hệ số giảm 1,52 đến 1,54). CI chủ yếu do dao động giữa các chu kỳ.

## Kết quả

### 1. Hệ số giảm (alert / case), toàn validation, 12661 alert

| N | src_5m: hệ số [CI 95%] | src_5m: số case (TB) | dst_5m | dst_service_5m |
|---|---|---|---|---|
| 1 | 19,24 [17,56; 20,88] | 658 | 7,99 [7,33; 8,62] | 3,78 [3,47; 4,06] |
| 2 | 9,77 [8,96; 10,57] | 1295 | 7,99 [7,33; 8,62] | 3,78 [3,47; 4,06] |
| 4 | 5,24 [4,83; 5,65] | 2417 | 7,99 | 3,78 |
| 8 | 3,19 [2,95; 3,43] | 3970 | 7,99 | 3,78 |
| 16 | 2,24 [2,10; 2,40] | 5640 | 7,99 | 3,78 |
| 64 | 1,53 [1,46; 1,60] | 8282 | 7,99 | 3,78 |

Số case của `dst_5m` là 1584 và của `dst_service_5m` là 3353, ở mọi N.

- Hệ số giảm của `src_5m` giảm gần theo 1/N.
- Ở N = 2, `src_5m` vẫn giảm tải nhiều hơn `dst_5m` (9,77 so với 7,99, CI không chồng nhau).
- Từ N = 4, `src_5m` thua `dst_5m` (5,24 so với 7,99, CI tách hẳn).
- Từ N = 8, `src_5m` thua cả `dst_service_5m` (3,19 [2,95; 3,43] so với 3,78 [3,47; 4,06]).
- Ở N = 64, gom theo srcip gần như không còn giảm tải: 1,53 alert mỗi case.

### 2. Recall theo case tấn công trong ngân sách (evaluation, B cố định)

Mức B chính (p90) của từng khóa. Trong ngoặc là số case tấn công trong ngân sách / số case tấn công tham chiếu (trung bình qua replicate).

| N | src_5m, B = 12 | dst_5m, B = 30 | dst_service_5m, B = 61 |
|---|---|---|---|
| 1 | 99,8% [99,3; 100,0] (556/557) | 99,9% [99,7; 100,0] (1337/1338) | 94,9% [93,5; 96,4] (2730/2876) |
| 2 | 52,0% [50,6; 53,7] (572/1099) | không đổi | không đổi |
| 4 | 28,2% [27,1; 29,6] (576/2040) | không đổi | không đổi |
| 8 | 17,4% [16,6; 18,3] (576/3317) | không đổi | không đổi |
| 16 | 12,3% [11,7; 13,2] (576/4670) | không đổi | không đổi |
| 64 | 8,4% [7,8; 9,2] (576/6821) | không đổi | không đổi |

Mẫu số case của `src_5m` tăng theo N, vì mỗi nguồn giả tạo case riêng. Chỉ số có mẫu số không đổi là phần flow attack nằm trong case trong ngân sách, trên 8576 flow attack:

| N | src_5m, B = 12 | dst_5m, B = 30 | dst_service_5m, B = 61 |
|---|---|---|---|
| 1 | 99,9% [99,8; 99,9] | 99,9% [99,8; 99,9] | 95,0% [93,3; 96,4] |
| 2 | 69,5% [66,2; 72,6] | không đổi | không đổi |
| 4 | 51,6% [46,6; 56,3] | không đổi | không đổi |
| 8 | 37,9% [32,6; 43,2] | không đổi | không đổi |
| 16 | 26,4% [22,6; 30,3] | không đổi | không đổi |
| 64 | 13,2% [12,2; 14,3] | không đổi | không đổi |

Số chu kỳ evaluation vượt B với `src_5m` B = 12: 0/75 ở N = 1, khoảng 47 ở N = 2, 48 ở N >= 8. Không có ngân sách, recall lưu trữ của `src_5m` vẫn 99,8% đến 99,9% ở mọi N: không mất alert, chỉ không kịp xem.

Cùng sức review B = 12 cho cả ba khóa (mức chung):

| N | src_5m: case / flow | dst_5m: case / flow | dst_service_5m: case / flow |
|---|---|---|---|
| 1 | 99,8% / 99,9% | 42,7% / 64,3% | 20,0% / 40,4% |
| 4 | 28,2% / 51,6% | 42,7% / 64,3% | 20,0% / 40,4% |
| 8 | 17,4% / 37,9% | 42,7% / 64,3% | 20,0% / 40,4% |
| 64 | 8,4% / 13,2% | 42,7% / 64,3% | 20,0% / 40,4% |

B = 1 cho kết quả thấp ở mọi khóa (case 0,7% đến 8,6%). Bảng đủ có trong `stress-curve.csv`.

## Đọc kết quả

1. **Hệ số giảm khoảng 19 lần của `src_5m` phụ thuộc hoàn toàn vào việc chỉ có 4 nguồn tấn công.** Khi tách nguồn, hệ số giảm gần theo 1/N. Với B cố định từ dữ liệu gốc (12 case mỗi chu kỳ, đúng bằng 4 host nhân 3 cửa sổ), recall theo case trong ngân sách còn khoảng 52% ở N = 2 và dưới 20% từ N = 8.
2. **Khóa theo đích (`dst_5m`, `dst_service_5m`) giữ nguyên giảm tải khi tách nguồn.** Đây là kết quả theo cấu trúc, vì mô phỏng chỉ rải nguồn. Giá phải trả ở N = 1: hệ số giảm thấp hơn (8,0 và 3,8 so với 19,2) và cần B lớn hơn (30 và 61 so với 12) để giữ recall cao.
3. **Không có khóa nào tốt nhất ở mọi N.** Khi số nguồn ít (N = 1 và 2), srcip tốt hơn dstip cả về hệ số giảm lẫn recall cùng B = 12. Từ N = 4, dstip tốt hơn srcip ở cả hai chỉ số. dstip cộng service chia nhỏ case hơn dstip nên giảm tải kém hơn dstip ở mọi N trong mô phỏng này.
4. **Ngưỡng hay bộ điều chỉnh không cứu được.** #200 đã cho thấy số case gần như không phụ thuộc ngưỡng trong [t_R, t_H]. Khi tấn công phân tán, số case tăng do số nguồn, không do score.

Mục 3 và 4 là diễn giải sau khi xem kết quả, không phải luật khai báo trước. Không gán đạt hay không đạt.

## Trường host mà Event v1 chưa có (liên quan discussion #197)

Event v1 (`contracts/v1/catalog.yaml`, schema fixture `data/fixtures/unsw-v2-development/runtime/event.schema.json`) có `features.service` và `replay_timestamp`. Event v1 không có srcip, dstip hay thời điểm gốc của flow (catalog ghi IP/port/original_timestamp "chỉ có khi nguồn cung cấp").

| Khóa | Cần thêm vào Event | Đã có |
|---|---|---|
| src_5m | khóa host nguồn (ví dụ `src_host_key` ẩn danh) và thời điểm gốc | không |
| dst_5m | khóa host đích (ví dụ `dst_host_key` ẩn danh) và thời điểm gốc | không |
| dst_service_5m | khóa host đích và thời điểm gốc | `features.service` |

- **Cả ba khóa đều cần trường host mà Event v1 chưa có.** Không khóa nào chạy được trong sản phẩm nếu contract không đổi.
- Theo số liệu này, nếu chỉ thêm một khóa host thì khóa host đích bền hơn trước tấn công phân tán nguồn. Khóa nguồn cho giảm tải lớn hơn khi số nguồn ít.
- Nếu thêm cả hai khóa, có thể báo cả hai cách gom. Đây là gợi ý cho thảo luận, không phải quyết định.
- Contract thuộc C. PR này không sửa `contracts/`.

## Giới hạn

1. **Chỉ rải nguồn.** Tấn công phân tán thật có thể rải cả đích (quét nhiều host). Khi đó `dst_5m` và `dst_service_5m` cũng mất giảm tải. Mô phỏng này không đo trường hợp đó.
2. **Gán từng flow độc lập là trường hợp xấu nhất cho srcip.** Botnet thật thường giữ phiên theo nguồn. Kết quả thật nằm giữa N = 1 và đường cong này.
3. **FP giữ nguồn gốc.** Flow benign của 4 IP tấn công (gồm 2708/2709 FP) không được tách, nên phần FP vẫn dồn vào 4 IP. Mạng thật có FP phân tán hơn.
4. **Mức B thừa hưởng cấu trúc 4 IP.** B lấy từ calibration của dữ liệu gốc; `src_5m` B = 12 bằng 4 host nhân 3 cửa sổ. Calibration có nhiều chu kỳ trống, nên p50 cho B = 1 ở cả ba khóa.
5. **Dữ liệu.** Validation là mẫu khoảng 10% flow sau dedup. Recall đo thực chất trên P2 (49 chu kỳ, khoảng 12 giờ). Một model (DEC04), một ngưỡng t_R.

## Tái lập

```sh
python -m evaluation.case_grouping_stress --raw-root RAW --output-dir evaluation/reports/v1.0.0-A-case-grouping-stress
```

`RAW` là thư mục 4 file raw UNSW-NB15. Tool kiểm sha256 của raw theo manifest và của score/ids/ground truth trước khi chạy. Lần chạy mất khoảng 32 giây trên máy cục bộ (khoảng 22 giây CPU), chỉ đọc và đếm bằng pandas/numpy. Trước lần chạy chính có một lần chạy thử 2 replicate để ước tính thời gian; kết quả chạy thử không commit.
