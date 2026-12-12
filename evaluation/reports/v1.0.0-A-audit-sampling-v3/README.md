# Lấy mẫu kiểm tra v3: tầng novelty và tầng bất đồng model, stress test trộn flow tổng hợp

Protocol `data/protocols/audit-sampling.v3.json`, khai báo và push ở commit `6a3e698` trước khi chấm score và chạy mô phỏng. Đây là **nghiên cứu khám phá về hiệu quả lấy mẫu**: V_B đã ảnh hưởng tới thiết kế (kết quả v1, v2 trên V_B và phân phối score V0 của flow ns-3 đã được xem), nên số trên V_B không phải xác nhận độc lập. Flow ns-3 là **stress test tổng hợp**; độ trung thực của extractor testbed chưa được kiểm. Liên quan #192, PR #206 (v2), #155 (novelty), #203 (testbed ns-3), #208 (V3).

## Đầu vào và cách chạy

- Score cho 205.941 flow validation và 8.190 flow ns-3 (6.972 attack, 1.218 benign nền) chấm trên máy thuê ở commit `6a3e698`: s_v0 (DEC04), s_v3 (bundle V3 seed 42, 40 feature, không TTL), nov (IsolationForest fit lại trên 1.567.817 dòng Normal của train, đúng cấu hình #155). Ba kiểm tái lập đều đạt: nov trên validation trùng artifact #155 (chênh lớn nhất 0), s_v0 trên validation trùng score đã commit (chênh 3,3e-16), s_v0 trên ns-3 trùng `scores.jsonl` của testbed (chênh 0). Dataset v2 dựng lại khớp 8/8 hash train và validation; test_* bị xóa trước khi chạy. Chi tiết: `scoring-report.json`.
- Mô phỏng trên laptop (khoảng 80 giây): 2.000 chuỗi độc lập cho mỗi ô, seed 20261213 cộng chỉ số chuỗi. Mọi số trong `audit-sampling-v3.json`.
- Tầng (rời nhau, theo thứ tự ưu tiên) cho flow không bị V0 flag: **D** bất đồng |s_v0 - s_v3| >= 0,01026; **N** novelty nov >= 0,6052; rồi low, mid, high theo score V0 như v2. Hai ngưỡng là quantile 0,995 trên flow không flag của V_A, đóng băng.
- Quần thể trộn: mỗi kỳ = V_B (102.817 flow) + 1.000 flow benign nền ns-3 (mọi kỳ); từ kỳ khởi phát thêm 89 flow attack ns-3 (R = 0,981 như S3 v2). Flow chèn được chấm và định tuyến alert trước khi lấy mẫu; attack bị flag vào mẫu số recall (ở t_R không flow attack ns-3 nào bị flag).
- Chuỗi kỳ: 5 kỳ khỏe rồi 5 kỳ tụt; phân bổ chốt trước mỗi kỳ từ số đếm (và mẫu kiểm, với Neyman) của kỳ trước. Power chính = tỷ lệ chuỗi báo động ở **kỳ khởi phát**. Kỳ khỏe: 30 kỳ.
- Thiết kế: `v2` (chỉ tầng score), `v3_fixed` (D, N mỗi tầng 25% ngân sách), `v3_neyman` (chính; Neyman trễ một kỳ, sàn = v3_fixed cho D, N, high và một nửa cho low, mid). Ước lượng HT, CI Korn-Graubard 95% như v2; cận recall A / (A + M).

## Kết luận theo luật khai báo trước

**Mục tiêu chính: trượt.** Ở ngân sách 1.000, v3_neyman báo động ở 73,8% chuỗi (CI 95% 71,8-75,7%), dưới mục tiêu cận dưới 90%. Ngân sách nhỏ nhất đạt mục tiêu là 1.500 (power 1,000, cận dưới 0,998) với khoảng 1.538 flow kiểm thực tế, vượt mốc 1.000. Phần so với v2 đạt: ở cùng ngân sách 1.000, v2 chỉ báo động ở 6,0% chuỗi; hiệu +0,68 (Newcombe 95% [0,655; 0,699]).

| Điều kiện (ngân sách 1.000, v3_neyman) | Giá trị | Luật | Kết quả |
|---|---:|---|---|
| P1 power kỳ khởi phát S3 | 0,738 [0,718; 0,757], 1.025 flow kiểm | cận dưới >= 0,90 với <= 1.000 flow | **trượt** (n_90 = 1.500, khoảng 1.538 flow) |
| P2 hơn v2 cùng ngân sách | +0,678 [+0,655; +0,699] | cận dưới > 0 | **đạt** |
| G1 báo động sai mỗi kỳ (30 kỳ khỏe) | 0 / 60.000 kỳ-chuỗi, cận trên 0,0018 | <= 0,05 | **đạt** |
| G2 power gần ngưỡng (S2, ngưỡng 0,85) | 0,9945 [0,990; 0,997] | cận dưới >= 0,90 | **đạt** |
| G3 độ phủ CI recall | cận dưới 0,996 (S3), 0,998 (S2), 0,998 (khỏe) | >= 0,94 | **đạt** |
| Đề xuất train lại sai trên 30 kỳ | 0 / 2.000 chuỗi, cận trên 0,0018 | (chỉ báo) | |

## Bảng 1: power ở kỳ khởi phát theo ngân sách (V_B trộn ns-3, analyst đúng)

Ô: power / số flow kiểm thực tế trung bình. Ngân sách tính trên số đếm dự báo (kỳ trước), nên số flow thực tế có thể vượt ngân sách khi kỳ có flow chưa dự báo (attack chèn, hay flow mới không flag khi ngưỡng đổi trong S2).

| Ngân sách | v2 S3 | v3_fixed S3 | **v3_neyman S3** | v2 S2 | v3_neyman S2 | v2 S3c | v3_neyman S3c |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 250 | 0,035 / 252 | 0,011 / 257 | 0,015 / 257 | 0,485 / 479 | 0,000 / 330 | 0,030 | 0,026 |
| 500 | 0,024 / 505 | 0,029 / 512 | 0,029 / 514 | 1,000 / 957 | 0,051 / 660 | 0,022 | 0,040 |
| 750 | 0,035 / 757 | 0,191 / 769 | 0,184 / 770 | 1,000 / 1.436 | 0,717 / 991 | 0,043 | 0,048 |
| 900 | 0,057 / 909 | 0,551 / 924 | 0,500 / 922 | 1,000 / 1.722 | 0,967 / 1.188 | 0,052 | 0,065 |
| **1.000** | **0,060 / 1.010** | 0,739 / 1.025 | **0,738 / 1.025** | 1,000 / 1.883 | 0,995 / 1.321 | 0,067 | 0,057 |
| 1.500 | 0,183 / 1.514 | 1,000 / 1.539 | 1,000 / 1.538 | 1,000 / 2.385 | 1,000 / 1.981 | 0,140 | 0,101 |
| 2.000 | 0,466 / 2.016 | 1,000 / 2.050 | 1,000 / 2.051 | 1,000 / 2.883 | 1,000 / 2.635 | 0,265 | 0,179 |
| 3.000 | 0,932 / 3.023 | 1,000 / 3.070 | 1,000 / 3.069 | 1,000 / 3.887 | 1,000 / 3.880 | 0,603 | 0,297 |
| 5.000 | 1,000 / 5.038 | 1,000 / 5.075 | 1,000 / 5.072 | 1,000 / 5.886 | 1,000 / 5.886 | 0,992 | 0,567 |

S3: attack ns-3, R = 0,981 (recall thật khoảng 98,1%). S2: từ kỳ khởi phát ngưỡng thành 0,85 (95 attack bỏ sót dồn ở vùng gần ngưỡng). S3c (trường hợp xấu, chỉ báo): attack chèn chỉ lấy từ flow ns-3 không vào D hay N. S3 phụ R = 0,95: v3_neyman đạt 0,990 ở ngân sách 500 (536 flow), v2 cần 900 (0,943, 923 flow). Ở kỳ khỏe, mọi thiết kế và mọi ngân sách có 0 báo động sai.

Độ giàu attack trong mẫu kiểm ở kỳ khởi phát S3, ngân sách 1.000: v3_neyman 2,75%, v3_fixed 2,76%, v2 1,70%. Trung bình v3_neyman tìm thấy khoảng 28 attack (22 ở D, 6 ở N), v2 khoảng 17; ngưỡng báo động tương ứng khoảng 25 attack bỏ sót (TP x (1/0,995 - 1)).

## Bảng 2: novelty và bất đồng theo nguồn (mô tả, không mô phỏng)

Tỷ lệ trên flow không bị V0 flag tại t_R; cột cuối là tầng của flow theo phân hoạch v3.

| Nguồn | Flow | Bị flag | Không flag | Novelty | Bất đồng | Tầng D / N / low / mid / high |
|---|---:|---:|---:|---:|---:|---|
| V_A (chọn ngưỡng) | 96.822 không flag | | 96.822 | 0,50% | 0,50% | 485 / 440 / 95.501 / 396 / 0 |
| V_B benign | 97.800 | 1.350 | 96.450 | 0,49% | 0,47% | 453 / 438 / 95.229 / 327 / 3 |
| V_B attack | 5.017 | 5.009 | 8 | 3/8 | 8/8 | 8 / 0 / 0 / 0 / 0 |
| ns-3 benign nền | 1.218 | 809 | 409 | 10,0% | 87,0% | 356 / 2 / 13 / 33 / 5 |
| ns-3 attack | 6.972 | 0 | 6.972 | 62,3% | 65,9% | 4.595 / 796 / 1.153 / 427 / 1 |

Theo kịch bản ns-3 (novelty / bất đồng): syn_flood 96,1% / 83,8%; http_fuzz 74,3% / 71,1%; port_scan 2,7% / 35,5%; attacker_other 8/8 / 8/8. Có 3.548 flow ns-3 attack và 39 flow ns-3 benign thỏa cả hai điều kiện (xếp vào D).

## Bảng 3: số flow kiểm mỗi ngày ở 1 triệu flow/ngày (chạy trực tiếp, không ngoại suy)

V_B phóng to 9,73 lần (khoảng 943.500 flow không flag, 866 attack ns-3 chèn ở S3, 9.726 flow benign ns-3 mỗi kỳ). n_90 = ngân sách nhỏ nhất trong lưới (1.000, 2.000, 3.000, 5.000, 7.500, 10.000, 15.000, 20.000) có cận dưới power >= 0,90 ở kỳ khởi phát; ngoặc là số flow kiểm thực tế.

| Thiết kế | S3 (ns-3) | S2 (gần ngưỡng) | Báo động sai khỏe (mọi ngân sách) |
|---|---:|---:|---:|
| v2 | 15.000 (15.123) | 3.000 (5.742) | 0 |
| v3_fixed | 7.500 (7.698) | 5.000 (6.599) | 0 |
| **v3_neyman** | **7.500 (7.694)** | **5.000 (6.599)** | 0 |

Lưới thô: giữa 5.000 (power S3 0,589) và 7.500 (0,981). Ở 1 triệu flow/ngày, v3_neyman cần khoảng 7.700 flow kiểm/ngày để bắt cả hai kịch bản trong lưới này; v2 cần khoảng 15.100.

## Bảng 4: độ nhạy

| Thay đổi (ngân sách 1.000 trừ khi ghi khác) | v2 | v3_fixed | v3_neyman |
|---|---:|---:|---:|
| Hai analyst nhiễu: power S3 | 0,040 | 0,319 | 0,289 |
| Hai analyst nhiễu: power S2 | 1,000 | 0,870 | 0,849 |
| Hai analyst nhiễu: báo động sai mỗi kỳ | 0 | 0 | 0 |
| Hai analyst nhiễu, ngân sách 1.500: power S3 | 0,103 | 0,979 | 0,964 |
| 10.000 flow benign ns-3 mỗi kỳ: power S3 | 0,055 (2.547 flow) | 0,045 | 0,045 |
| 10.000 flow benign ns-3, ngân sách 3.000: power S3 | 0,829 (3.422 flow) | 0,703 | 0,645 |

Với 10.000 flow benign nền mỗi kỳ, v2 kiểm vượt ngân sách (khoảng 2.540 flow ở ngân sách 1.000) vì luật v2 kiểm hết tầng high, nơi nhiều flow benign ns-3 rơi vào.

## Bảng 5: theo chuỗi kỳ (S3, ngân sách 1.000)

| Thiết kế | Power kỳ 1 / 2 / 3 / 4 / 5 sau khởi phát | Đã báo động trong 1 / 2 / 3 / 5 kỳ | Đề xuất train lại trong 5 kỳ |
|---|---|---|---:|
| v2 | 0,060 / 0,058 / 0,059 / 0,052 / 0,055 | 0,060 / 0,115 / 0,166 / 0,253 | 0,013 |
| v3_fixed | 0,739 / 0,637 / 0,630 / 0,644 / 0,624 | 0,739 / 0,903 / 0,962 / 0,995 | 0,799 |
| v3_neyman | 0,738 / 0,587 / 0,604 / 0,608 / 0,608 | 0,738 / 0,901 / 0,962 / 0,995 | 0,764 |

Power giảm sau kỳ khởi phát vì sàn 25% của tầng D tính trên số flow dự báo: khi kỳ trước có thêm attack ns-3 ở D, pi của D giảm (0,33 xuống 0,31).

## Khoảng thay thế (chỉ khám phá)

Korn-Graubard không kẹp cỡ mẫu hiệu dụng tại n **không qua** kiểm độ phủ khai báo trước: cận dưới độ phủ 0,654 (nhiều positive hiếm, S3 R = 0,95) và 0,780 (thích nghi, các kỳ sau khởi phát), dưới 0,94; hai kiểm còn lại đạt (0 positive 0,998; tập trung 0,946). Power S3 của nó ở ngân sách 1.000 là 0,991 nhưng không dùng được vì độ phủ thấp. Báo động chính giữ Korn-Graubard v2.

## Diễn giải (viết sau khi chạy; không đổi luật hay số)

1. **Tầng vùng lạ giúp nhiều ở cùng ngân sách, nhưng chưa đủ ở 1.000 flow.** Cùng khoảng 1.000 flow kiểm, power với tấn công score thấp kiểu ns-3 tăng từ 6,0% (v2) lên 73,8%; số flow cần để đạt 90% giảm từ khoảng 3.000 xuống khoảng 1.500 trên V_B, và từ khoảng 15.100 xuống khoảng 7.700 ở 1 triệu flow/ngày. Mục tiêu khai báo (<= 1.000 flow) vẫn trượt.

2. **Phần lớn tác dụng đến từ tầng bất đồng, và tầng này nhận ra testbed.** 66% attack ns-3 và 87% benign ns-3 không flag rơi vào D, so với 0,47% benign V_B. V0 dùng TTL còn V3 không, nên khác biệt TTL của testbed tạo bất đồng ở cả flow benign. Novelty cũng cao hơn ở ns-3 benign (10%) so với V_B benign (0,49%). Vì vậy kết quả không cho biết tầng này bắt tấn công mới thật hay chỉ bắt traffic khác nguồn dữ liệu train.

3. **Khi benign lạ nhiều, lợi thế mất.** Với 10.000 flow benign ns-3 mỗi kỳ (khoảng 10% traffic), tầng D và N bị benign lấp đầy, power v3 ở ngân sách 1.000 còn 4,5%, không hơn v2. Khi attack không vào D hay N (S3c), v3 kém v2 (ngân sách 5.000: 0,567 so với 0,992) vì một nửa ngân sách đã dành cho hai tầng này.

4. **Neyman trễ một kỳ không thêm gì ở đây.** v3_neyman gần như trùng v3_fixed (S3 1.000: 0,738 so với 0,739; các kỳ sau thấp hơn một chút). Với positive hiếm, prior Jeffreys làm S_h gần đều giữa các tầng, nên phần ngân sách Neyman chủ yếu dồn vào tầng low lớn; sàn giữ D, N, high.

5. **Giá phải trả ở gần ngưỡng.** v2 bắt S2 từ ngân sách 500; v3 cần khoảng 900-1.000 (1.188-1.321 flow thực tế) vì tầng high chỉ còn phần ngân sách còn lại. Ở ngân sách 1.000, rào chắn S2 vẫn đạt (0,995). Với hai analyst nhiễu, S2 của v3 ở ngân sách 1.000 xuống 0,85.

6. **Báo động sai không đổi.** 0 báo động sai trong 60.000 kỳ-chuỗi khỏe ở mọi thiết kế và ngân sách, 0 đề xuất train lại sai trên 30 kỳ; độ phủ CI chính >= 0,996.

## Câu được nói / câu không được nói

Mục tiêu chính trượt, nên câu khai báo trước cho trường hợp đạt **không được dùng**.

Được nói:

- "Trong stress test tổng hợp trộn flow testbed ns-3, kiểm dày ở vùng lạ (tầng bất đồng giữa hai model và tầng novelty) tăng power với tấn công score thấp từ 6% lên 74% ở cùng khoảng 1.000 flow kiểm trên khoảng 100.000 flow không flag, và giảm số flow cần để đạt 90% từ khoảng 3.000 xuống khoảng 1.500."
- "Ở 1 triệu flow/ngày, cùng stress test cần khoảng 7.700 flow kiểm/ngày với tầng vùng lạ, so với khoảng 15.100 khi chỉ phân tầng theo score."
- "Không thêm báo động sai: 0 trong 60.000 kỳ-chuỗi khỏe."
- "Tầng bất đồng và novelty nhận ra cả traffic testbed benign; khi traffic lạ benign nhiều, lợi thế mất."

Không được nói:

- "Kênh bắt được tấn công score thấp với <= 1.000 flow kiểm" (trượt: 74%).
- "Đã chứng minh phát hiện tin cậy tấn công mới ngoài thực tế."
- "Recall >= 99,5% trên traffic production." Không có báo động không có nghĩa là recall đạt mục tiêu.
- "Kết quả V_B là xác nhận độc lập."
- "Novelty hay bất đồng phát hiện tấn công." Tầng này phát hiện khác biệt so với dữ liệu train, gồm cả benign của testbed.
- "Neyman trễ một kỳ cải thiện kênh." Trong thí nghiệm này không cải thiện.

## Giới hạn

- V_B đã ảnh hưởng thiết kế; kết quả là khám phá. Testbed ns-3 là OOD, độ trung thực extractor chưa kiểm.
- Mỗi kỳ dùng lại cùng tổng thể V_B; chỉ flow chèn và lựa chọn mẫu thay đổi. 1 triệu flow/ngày là V_B phóng to tuyến tính.
- Nhãn alert giả định đúng; nhãn âm sai của analyst (attack bị cả hai người nói benign) không được phát hiện bởi hai người; mô hình nhiễu là giả định.
- Ngưỡng tầng D phụ thuộc V3; nếu V3 thay đổi (train lại) thì phải chọn lại ngưỡng trên dữ liệu mới.
- Thông tin mô tả nhận sau khi khai báo protocol (không dùng để chọn gì): trên ns-3, V0 và V3 đều bắt 0/6.972 attack; FPR nền 66,4% (V0) và 49,8% (V3).

## File và chạy lại

- `audit-sampling-v3.json`: ngưỡng tầng, tổng thể theo ô, bảng nguồn, kết luận (`verdicts`), mọi ô V_B (`grid_V_B`), độ nhạy benign (`benign_heavy`), 1 triệu flow (`volume_1m`), hash input.
- `scoring-report.json`: hash bundle và input, kiểm tái lập, môi trường máy thuê.
- Chấm score: `evaluation/audit_v3_remote.sh` trên máy thuê (khoảng 1,5 phút chấm sau khi dựng dataset). Mô phỏng: `python -m evaluation.audit_channel_v3 simulate --scores-dir <thư mục score> --ns3-ground-truth <testbed>/fixed/events/ground_truth.jsonl --output-dir evaluation/reports/v1.0.0-A-audit-sampling-v3` (tool dừng nếu hash lệch protocol).
- Phân bổ kỳ sau trong sản phẩm: `python -m evaluation.audit_channel_v3 plan --period period.json --budget 1000 --output plan.json`.
