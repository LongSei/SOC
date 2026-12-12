# v1.0.0-A: case và ngân sách review, đánh giá offline (#191)

Phạm vi: chỉ validation, DEC04 (HGB baseline 43 feature seed 42). Không mở test, không train, không chấm lại model: score lấy từ file validation có sẵn của B, như #175. Không đổi contract, model, policy hay app.

- Protocol khai báo trước: `data/protocols/case-review-budget-offline.v1.json` (commit `b1ed154`, trước commit tool và trước lần chạy).
- Tool: `evaluation/case_review_budget.py`; test: `tests/evaluation/test_case_review_budget.py`.
- Kết quả trong thư mục này do lần chạy ở commit `a5960b0` sinh ra:
  - `case-review-budget.json`: số liệu đầy đủ, gồm mọi eta trong lưới và bảng từng chu kỳ;
  - `tables.md`: bảng do tool sinh.
- Output không chứa IP hay khóa host, chỉ có số đếm tổng hợp.

## Thiết kế (tóm tắt protocol)

- **Chu kỳ ngân sách 15 phút.** Validation chỉ phủ khoảng 25 giờ: P1 từ 2015-01-22 11:50 đến 01-23 00:25 UTC, P2 từ 2015-02-18 00:23 đến 12:21 UTC. Chu kỳ theo ngày cho 2 chu kỳ, theo giờ cho 27 chu kỳ. Đơn vị chọn theo độ dài dữ liệu, trước khi xem score hay nhãn.
- **Case.** Case chính `src_5m` là srcip cộng cửa sổ cố định 5 phút. Case độ nhạy `pair_5m` là cặp (srcip, dstip) cộng 5 phút. Mỗi case nằm trọn trong một chu kỳ. Thứ tự review trong chu kỳ: score lớn nhất của case giảm dần. B case đầu là "trong ngân sách".
- **Chia chuỗi.** Calibration là 25 chu kỳ đầu của P1. E1 là 26 chu kỳ P1 còn lại. E2 là 49 chu kỳ P2. Phần đánh giá là E1 rồi E2.
- **Mức B.** Lấy phân vị 50/75/90 của số case mỗi chu kỳ tại t_R trên calibration, làm tròn lên, tối thiểu 1.
- **Phương pháp.**
  - `fixed_tR`: ngưỡng cố định t_R, dùng để so sánh.
  - `fixed_tH` và `no_budget_tR`: chỉ để tham khảo.
  - Hai bộ điều chỉnh online: `add` cập nhật cộng theo (n_k - B)/B; `mul` cập nhật nhân trên odds của ngưỡng theo (n_k+1)/(B+1).
  - Ngưỡng điều khiển bị kẹp trong [t_R, t_H].
- **Chọn bước.** Eta chọn trên calibration và không dùng nhãn: nhỏ nhất trung bình |n_k - B|; khi hòa, chọn eta nhỏ hơn.
- **Khởi động.** Lạnh: bắt đầu phần đánh giá từ t_R. Ấm: bắt đầu từ ngưỡng đạt được cuối calibration.
- **Giới hạn an toàn.** Tập alert lưu trữ cố định (score >= t_R). Ngân sách chỉ quyết định thứ tự review. Case ngoài ngân sách và alert dưới ngưỡng điều khiển vẫn lưu và xem được.

Mẫu số: 205941 flow, 9964 attack, 195977 benign, 12661 alert tại t_R. Chu kỳ: calibration 25, E1 26, E2 49. Mọi flow đều thuộc một chu kỳ.

## Kết quả chính

### 1. Phần P1 sau (E1) không có alert

Trong validation, mọi flow attack của P1 nằm trong khoảng 2 giờ đầu (11:45 đến 13:45 UTC, chu kỳ 0-8). Các chu kỳ này đều thuộc calibration. E1 có 0 alert và 0 flow attack, nên mọi phương pháp cho kết quả giống nhau trên E1. **Phần đánh giá thực chất chỉ là E2 (P2).** Đây là đặc điểm của dữ liệu: protocol chia theo số chu kỳ, nên điều này chỉ thấy sau khi chạy. Hệ quả:

- calibration có 16/25 chu kỳ không có case, nên phân vị 50 bằng 0 và B = 1;
- E1 yên lặng làm ngưỡng của khởi động ấm giảm dần về gần t_R trước khi vào P2, nên khởi động lạnh và ấm cho kết quả gần như trùng nhau trên E2.

### 2. Số case gần như không giảm khi tăng ngưỡng

Kết quả trên chu kỳ đánh giá, không dùng nhãn, khi đi từ t_R lên t_H:

| Case | Alert | Case | Giảm case | Bước phẳng (case không giảm khi alert giảm) |
|---|---|---|---|---|
| src_5m | 10928 -> 8258 (-24,4%) | 562 -> 559 | -0,5% | 31/34 bước |
| pair_5m | 10928 -> 8258 (-24,4%) | 3154 -> 3037 | -3,7% | 13/34 bước |

- Gom theo cửa sổ cố định nên số case không bao giờ tăng khi tăng ngưỡng: 0 bước có chu kỳ tăng case.
- Số case cũng **không giảm đều**. Với `src_5m`, gần như mọi chu kỳ P2 có đúng 12 case, tức 4 host tấn công nhân 3 cửa sổ 5 phút, ở mọi ngưỡng từ t_R đến t_H. Nâng ngưỡng chỉ bỏ bớt flow trong case, không bỏ case.
- Vì vậy ngưỡng gần như không phải là cần điều khiển số case trên testbed này.

### 3. Ngưỡng cố định và bộ điều khiển (E2, eta đã chọn, khởi động lạnh)

| Case | B | Phương pháp | Chu kỳ > B | Recall case tấn công trong ngân sách | Flow attack ngoài ngân sách (quá NS / dưới ngưỡng ĐK / không alert) | Ngưỡng TB | Đợt phát hiện, trễ trung vị / p90 (phút) |
|---|---|---|---|---|---|---|---|
| src_5m | không NS | no_budget_tR | 0/49 | 556/557 (99,8%) | 12/8576 (0 / 0 / 12) | 0,617 | 8/9, 7,0 / 8,1 |
| src_5m | 1 | fixed_tR | 49/49 | 48/557 (8,6%) | 6288/8576 (6276 / 0 / 12) | 0,617 | 6/9, 29,2 / 120,3 |
| src_5m | 1 | add eta 0,002 | 49/49 | 48/557 (8,6%) | 6338/8576 (5781 / 545 / 12) | 0,882 | 6/9, 29,2 / 120,3 |
| src_5m | 1 | mul eta 0,05 | 49/49 | 48/557 (8,6%) | 6331/8576 (5875 / 444 / 12) | 0,872 | 6/9, 29,2 / 120,3 |
| src_5m | 12 | fixed_tR, add, mul | 0/49 | 556/557 (99,8%) | 12/8576 (0 / 0 / 12) | 0,617 | 8/9, 7,0 / 8,1 |
| pair_5m | 60 | fixed_tR | 43/49 | 2754/3085 (89,3%) | 829/8576 (817 / 0 / 12) | 0,617 | 1305/1357, 7,9 / 14,0 |
| pair_5m | 60 | add eta 0,002 | 43/49 | 2754/3085 (89,3%) | 829/8576 (817 / 0 / 12) | 0,623 | 1305/1357, 7,9 / 14,0 |
| pair_5m | 60 | mul eta 1,0 | 40/49 | 2750/3085 (89,1%) | 1097/8576 (624 / 461 / 12) | 0,867 | 1303/1357, 7,9 / 14,0 |
| pair_5m | 72 | fixed_tR, add, mul | 6/49 | 3057/3085 (99,1%) | 68/8576 (56 / 0 / 12) | 0,617 | 1355/1357, 7,6 / 13,6 |

Bảng đủ (E1, E2, gộp, mọi mức B, cả `fixed_tH`, khởi động lạnh và ấm) nằm trong `tables.md`. Kết quả với mọi eta trong lưới nằm trong `case-review-budget.json`.

Đọc bảng:

- **Bộ điều khiển không giảm số chu kỳ vượt B**, trừ một trường hợp: `pair_5m` B = 60 với `mul`, giảm từ 43 xuống 40 chu kỳ. Đổi lại, recall theo case giảm 4 case và có thêm 461 flow attack nằm dưới ngưỡng điều khiển.
- **Khi B quá chặt (B = 1), bộ điều khiển chạy lên t_H và ở đó** suốt P2 nhưng vẫn vượt B ở 49/49 chu kỳ.
  - Recall theo case trong ngân sách bằng `fixed_tR`, vì case xếp đầu là case có score lớn nhất, và case này không đổi khi nâng ngưỡng.
  - Bộ điều khiển chỉ đẩy thêm 444-735 flow attack xuống dưới ngưỡng điều khiển (tùy eta). Các flow này vẫn là alert lưu trữ.
- **Khi B đủ rộng (src B = 12, pair B = 72), bộ điều khiển đứng yên ở t_R** và trùng `fixed_tR`.
- **Ở testbed này, recall theo case do mức B quyết định, không do ngưỡng.** Với `src_5m`: không giới hạn ngân sách thì 556/557; B = 1 thì 48/557; B = 12 thì 556/557.
- **Trên calibration, mọi eta cho cùng sai lệch |n_k - B| với `src_5m`.** Do quy tắc hòa, eta chọn là giá trị nhỏ nhất. Với `pair_5m`, eta lớn nhất thắng ở B = 1 (`add` 0,01, `mul` 1,0) và ở B = 60 với `mul`, nhưng chênh lệch rất nhỏ (21,52 so với 21,96; 43,60 so với 43,64).

### 4. Kịch bản tăng vọt

Chu kỳ tăng vọt là chu kỳ có ít nhất 233 flow attack (phân vị 90 trên phần đánh giá). Có 8 chu kỳ tăng vọt và 8 chu kỳ ngay sau, trong đó 2 chu kỳ trùng.

- **Không cấu hình nào làm mất case tấn công trong ngân sách so với `fixed_tR`.** Điều này đúng ở mọi mức B, cả hai bộ điều khiển, cả lạnh và ấm. Không cấu hình nào thêm được case tấn công so với `fixed_tR`.
- **Bộ điều khiển có nâng ngưỡng trong các chu kỳ tăng vọt.** Ngưỡng trung bình là 0,886-0,950 với `src_5m` B = 1, `pair_5m` B = 1 và `pair_5m` B = 60 `mul`. Khi đó 43-164 flow attack của các chu kỳ này nằm dưới ngưỡng điều khiển. Các flow này vẫn là alert lưu trữ, nhưng không nằm trong case của hàng review.
- Tóm lại, trên testbed này, nâng ngưỡng khi tăng vọt không làm mất case tấn công trong ngân sách nhưng cũng không đem lại lợi ích gì. Nó chỉ làm case trong hàng review chứa ít flow hơn.

### 5. Kết luận cho quyết định

- Với dữ liệu này, **chưa có bằng chứng bộ điều chỉnh ngưỡng online tốt hơn ngưỡng cố định t_R kèm thứ tự review theo score.** Lý do là số case gần như không phụ thuộc ngưỡng trong [t_R, t_H].
- Nếu đưa case vào sản phẩm, phương án ít rủi ro hơn theo số liệu này là:
  - giữ t_R cố định;
  - gom theo host và cửa sổ;
  - xếp case theo score;
  - báo số case vượt B cho người vận hành, thay vì tự nâng ngưỡng.
- Đây là đọc số liệu, không phải quyết định. Quyết định cần review của B (ngưỡng) và C (case trong sản phẩm).

## Giới hạn

1. **E1 không có alert**, nên phần đánh giá thực chất chỉ có P2 (49 chu kỳ, khoảng 12 giờ). Calibration chỉ có 9 chu kỳ có case.
2. **Testbed chỉ có 4 IP tấn công** (#175). Số case `src_5m` mỗi chu kỳ bị chặn ở 12, và hầu hết FP cũng đến từ các host này. Mạng thật có nhiều nguồn hơn, nên số case có thể phụ thuộc ngưỡng nhiều hơn.
3. **Validation là mẫu khoảng 10% flow** sau dedup, không liên tục theo thời gian. Số flow mỗi case và mỗi chu kỳ thưa hơn luồng thật.
4. **Mức B lấy từ phân vị của calibration.** Calibration có nhiều chu kỳ trống, nên các mức B cách nhau rất xa: src 1 và 12; pair 1, 60 và 72.
5. **Host chỉ dùng offline trong evaluator.** Event v1 không có host, nên sản phẩm chưa gom được (xem đề xuất lớp 3 trong `handoffs/v1.0.0/v1.0.0-A-alert-grouping-proposal.md`).
6. **Một seed, một model (DEC04).** Không có khoảng tin cậy cho các chỉ số theo case.

## Tái lập

```sh
python -m evaluation.case_review_budget --raw-root RAW --output-dir evaluation/reports/v1.0.0-A-case-review-budget
```

`RAW` là thư mục 4 file raw UNSW-NB15. Tool kiểm sha256 của raw theo manifest và của score/ids/ground truth trước khi chạy. Lần chạy mất khoảng 90 giây trên máy cục bộ, chỉ đọc và đếm bằng pandas/numpy.
