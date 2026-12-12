# Lấy mẫu kiểm tra luồng không bị flag: mô phỏng trên validation

Protocol `data/protocols/audit-sampling.v1.json` (sha256 `8ee30c723cfa7c357376b95ecc13fe8876b0dbbe333f7daae031ff6e9b52d485`), khai báo và push ở commit `0a8868b` trước khi chạy. Tool `evaluation/audit_sampling.py`, số liệu chạy ở commit `5d84928f1819cacdf3fe64f368b06e2a96973abd` (ghi trong `audit-sampling.json`). Liên quan #192.

Đầu vào: score DEC04 có sẵn (HGB baseline seed 42) trên validation, `validation_ids.csv`, `validation_ground_truth.csv` (hash khớp protocol). Không train, không chấm lại model, không đọc test. Nhãn chỉ đóng vai câu trả lời của analyst cho flow được chọn kiểm và làm giá trị thật để đo sai số. 2.000 replicate mỗi ô, seed 192 cộng chỉ số ô; 288 ô (2 tổng thể x 3 ngưỡng x 3 kịch bản analyst x 2 thiết kế x 8 tỷ lệ). Chạy mất khoảng 4 giây trên laptop.

Cách đọc: `r` là tỷ lệ kiểm trên flow không flag; SRS là ngẫu nhiên đơn giản; STRAT phân tầng theo score (low < 0,001; mid [0,001; 0,1); high [0,1; ngưỡng)), kiểm dày hơn gần ngưỡng. "Recall Hajek TB" là trung bình qua replicate của ước lượng Hajek. Độ rộng CI là median độ rộng CI 95% Korn-Graubard của recall.

## Kết luận theo luật khai báo trước: **không đạt ở mọi tỷ lệ khai báo, cho cả SRS và STRAT**

Luật (V_B, t_R, analyst đúng, Hajek + Korn-Graubard): tỷ lệ nhỏ nhất đạt cả C1 (độ phủ >= 0,93), C2 (RMSE recall <= 0,0025), C3 (median độ rộng CI recall <= 0,005). C1 đạt ở mọi tỷ lệ. C3 không đạt ở tỷ lệ nào, kể cả r = 0,1 (khoảng 9.600 flow kiểm trên 96.458 flow không flag). Không đổi tiêu chí.

Tổng thể chính V_B tại t_R: 5.017 attack, 97.800 benign; 6.359 alert (TP 5.009, FP 1.350); 96.458 flow không flag, trong đó có 8 attack bị bỏ sót. Recall thật 99,84%, FPR thật 1,380%.

| r | Flow kiểm (kỳ vọng) | SRS: recall Hajek TB | SRS: RMSE | SRS: độ rộng CI | SRS: độ phủ | SRS C1/C2/C3 | STRAT: recall Hajek TB | STRAT: RMSE | STRAT: độ rộng CI | STRAT: độ phủ | STRAT C1/C2/C3 |
|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---|
| 0,0005 | 48 | 99,993% | 0,0019 | 0,5875 | 1,000 | đạt/đạt/không | 99,851% | 0,0025 | 0,6164 | 1,000 | đạt/không/không |
| 0,001 | 96 | 99,984% | 0,0022 | 0,4206 | 1,000 | đạt/đạt/không | 99,845% | 0,0017 | 0,4378 | 1,000 | đạt/đạt/không |
| 0,0025 | 241 | 99,969% | 0,0026 | 0,2270 | 1,000 | đạt/không/không | 99,841% | 0,0009 | 0,2291 | 1,000 | đạt/đạt/không |
| 0,005 | 482 | 99,942% | 0,0032 | 0,1280 | 1,000 | đạt/không/không | 99,840% | 0,0005 | 0,1295 | 1,000 | đạt/đạt/không |
| 0,01 | 965 | 99,904% | 0,0036 | 0,0687 | 1,000 | đạt/không/không | 99,841% | 0,0000 | 0,0830 | 1,000 | đạt/đạt/không |
| 0,02 | 1929 | 99,870% | 0,0036 | 0,0356 | 0,974 | đạt/không/không | 99,841% | 0,0000 | 0,0419 | 1,000 | đạt/đạt/không |
| 0,05 | 4823 | 99,841% | 0,0026 | 0,0147 | 0,992 | đạt/không/không | 99,841% | 0,0000 | 0,0176 | 1,000 | đạt/đạt/không |
| 0,1 | 9646 | 99,840% | 0,0017 | 0,0101 | 0,996 | đạt/đạt/không | 99,841% | 0,0000 | 0,0091 | 1,000 | đạt/đạt/không |

## Diễn giải (viết sau khi chạy; không đổi số liệu, tiêu chí hay thiết kế)

1. **Recall từ nhãn alert luôn bằng 100%.** Nếu chỉ dùng nhãn analyst trên alert, recall là 100% ở cả ba ngưỡng, kể cả khi recall thật chỉ 90,63% (bảng 2). Đây là độ lệch mà issue #192 mô tả, giờ có số: lệch 0,16 điểm tại t_R, 1,89 điểm tại 0,85 và 9,37 điểm tại 0,95.

2. **Trọng số nghịch đảo xác suất chọn sửa được độ lệch; bỏ trọng số thì sai nặng.** HT không chệch ở cả 96/96 ô có analyst đúng (|bias FN| trong 3 sai số chuẩn Monte Carlo). Với STRAT, nếu lấy tỷ lệ attack trong mẫu gộp mà không nhân trọng số, recall ước lượng chỉ còn 86,46% (thật 99,84%) tại t_R và 15,38% (thật 90,63%) tại 0,95, vì tầng gần ngưỡng được kiểm dày hơn. Đếm thô "chỉ attack đã thấy" thì vẫn thổi phồng (95,09-100%).

3. **Kết quả xấu 1: Hajek khai báo cho SRS bị chệch.** Protocol dùng Hajek phân tầng cho cả SRS (thành hậu phân tầng), và tầng trống được tính bằng 0. Với SRS, tầng high (90 flow, chứa cả 8 attack bị bỏ sót) thường không có flow nào được chọn: tại r = 0,005 có 1.357/2.000 replicate gặp tầng trống, bias FN của Hajek là -5,0 trên 8 (HT: +0,3). Recall Hajek TB của SRS vì thế cao hơn thật (99,94% so với 99,84% tại r = 0,005), và C2 của SRS "đạt" ở r <= 0,001 chỉ vì ước lượng gần như luôn bằng 100% trong khi recall thật cũng gần 100%. Với SRS nên dùng HT (hoặc Hajek một tầng); với STRAT, Hajek và HT gần như trùng từ r >= 0,001. Sửa cần protocol mới, không sửa v1.

4. **Kết quả xấu 2: CI không thể hẹp với số flow kiểm thực tế (C3 không đạt).** Gần như toàn bộ flow không flag (95.926/96.458) có score < 0,001. Khi kiểm n flow ở tầng này và không thấy attack nào, cận trên 95% của tỷ lệ attack trong tầng vẫn cỡ 3,7/n, nên cận dưới của recall rất thấp. Tính tay (sau khi chạy, không phải mô phỏng): để median độ rộng CI <= 0,005 cần FN cận trên khoảng <= 33, tức cần kiểm khoảng 14.000 flow ở tầng low (khoảng 15% tầng này) trong một kỳ. CI vẫn đúng (độ phủ >= 0,97 ở mọi ô có analyst đúng), nhưng không chứng minh được "recall >= 99,5%" với ngân sách kiểm nhỏ. Đây là giới hạn của dữ liệu, không phải của phương pháp CI: mọi CI trung thực phải để ngỏ khả năng attack trốn trong vùng model rất tự tin.

5. **STRAT bắt được recall tụt dưới mục tiêu với ngân sách nhỏ, nhưng chỉ vì attack bị bỏ sót nằm gần ngưỡng.** Bảng 3: tỷ lệ replicate có cận trên CI recall < 99,5% (báo động). Tại t_R (99,84%), không ô nào của STRAT báo động sai; SRS báo sai 0,4% ở r = 0,05. Tại 0,85 (recall 98,11%), STRAT báo động ở 100% replicate từ r = 0,005 (485 flow kiểm), SRS chỉ 87,5% ở r = 0,1. Tại 0,95 (90,63%), STRAT báo động 100% từ r = 0,001, SRS cần r = 0,01 mới đạt 92,5%. Lý do: trên V_B mọi attack bị bỏ sót đều nằm ở tầng high (8/8, 95/95, 470/470), và STRAT kiểm tầng này dày. Nếu attack bị bỏ sót có score rất thấp (ví dụ dịch TTL ở #158 làm recall rơi về 79%), STRAT không còn lợi thế này; CI vẫn đúng nhưng chỉ báo động khi đủ attack được tìm thấy ở tầng low.

6. **Kết quả xấu 3: analyst gán nhầm 0,1% benign thành attack làm hỏng ước lượng.** Bảng 4: với độ nhạy 0,90 và 0,1% gán nhầm, recall ước lượng còn khoảng 98,0% (thật 99,84%), độ phủ CI rơi xuống 0,60 (STRAT, r = 0,01) và 0,03 (STRAT, r = 0,05), báo động sai 19-63%. Kiểm càng nhiều càng tệ, vì số flow benign bị gán nhầm tăng theo cỡ mẫu trong khi attack thật chỉ có 8. Khi mọi flow bị gọi là attack được người thứ hai kiểm độc lập, độ phủ trở lại >= 0,995 và không còn báo động sai; ước lượng hơi lạc quan (99,87% so với 99,84%) vì độ nhạy chung còn 0,81. Cách xử lý đưa vào `docs/analyst-feedback-loop.md`.

7. **FPR gần như không phụ thuộc mẫu kiểm.** FP biết chính xác (giả định mọi alert được gán nhãn đúng), TN khác N không flag chỉ bằng số FN. Tại t_R, FPR thật 1,3804%; RMSE của FPR ước lượng <= 2,6e-6 ở r = 0,005-0,01; độ phủ CI 1,000. Sai số FPR thực tế sẽ đến từ nhãn alert sai, phần v1 không mô phỏng.

8. **Wald không dùng được cho sự kiện hiếm.** Bảng 5: với SRS, CI Wald quanh HT chỉ phủ 0,9-34,9% vì phần lớn replicate không thấy attack nào, khiến phương sai ước lượng bằng 0. Korn-Graubard giữ độ phủ >= 0,97.

9. **Đề xuất (không phải kết luận theo luật):** nếu nhóm muốn bắt đầu kiểm ngay, dùng STRAT với kiểm toàn bộ tầng high, khoảng 20% tầng mid và vài trăm flow tầng low mỗi kỳ, ước lượng HT/Hajek kèm CI Korn-Graubard, và dùng CI như **báo động** recall dưới 99,5%, không như chứng nhận recall đạt. Trên V_B cách này tương ứng r khoảng 0,01 (khoảng 965 flow trên 96.458 flow không flag). Tỷ lệ cụ thể cho sản phẩm cần protocol v2 với tiêu chí báo động thay cho C3, sửa Hajek cho SRS, và chạy lại.

## Bảng 2: recall ngây thơ so với ước lượng có trọng số (V_B, r = 0,005, analyst đúng, trung bình 2.000 replicate)

| Ngưỡng | Recall thật | FN thật | Chỉ nhãn alert | Không trọng số: chỉ attack thấy | Không trọng số: tỷ lệ gộp | HT | Hajek |
|---|---:|---:|---:|---:|---:|---:|---:|
| t_R (SRS) | 99,84% | 8 | 100,00% | 100,00% | 99,84% | 99,84% | 99,94% |
| t_R (STRAT) | 99,84% | 8 | 100,00% | 99,92% | 86,46% | 99,84% | 99,84% |
| 0,85 (SRS) | 98,11% | 95 | 100,00% | 99,99% | 98,18% | 98,18% | 98,22% |
| 0,85 (STRAT) | 98,11% | 95 | 100,00% | 99,04% | 34,24% | 98,11% | 98,11% |
| 0,95 (SRS) | 90,63% | 470 | 100,00% | 99,95% | 90,85% | 90,86% | 90,77% |
| 0,95 (STRAT) | 90,63% | 470 | 100,00% | 95,09% | 15,38% | 90,64% | 90,63% |

Trung bình recall HT của SRS vẫn hơi khác recall thật dù FN_HT không chệch, vì recall là hàm phi tuyến của FN.

## Bảng 3: tỷ lệ replicate báo động "recall dưới 99,5%" (cận trên CI Korn-Graubard < 0,995), V_B, analyst đúng

| Ngưỡng (recall thật) | Thiết kế | 0,0005 | 0,001 | 0,0025 | 0,005 | 0,01 | 0,02 | 0,05 | 0,1 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| t_R (99,84%) | SRS | 0,000 | 0,000 | 0,000 | 0,000 | 0,000 | 0,000 | 0,004 | 0,000 |
| t_R (99,84%) | STRAT | 0,000 | 0,000 | 0,000 | 0,000 | 0,000 | 0,000 | 0,000 | 0,000 |
| | flow kiểm kỳ vọng (cả hai) | 48 | 96 | 241 | 482 | 965 | 1929 | 4823 | 9646 |
| 0,85 (98,11%) | SRS | 0,000 | 0,000 | 0,063 | 0,066 | 0,125 | 0,246 | 0,544 | 0,875 |
| 0,85 (98,11%) | STRAT | 0,000 | 0,000 | 0,417 | 1,000 | 1,000 | 1,000 | 1,000 | 1,000 |
| | flow kiểm kỳ vọng (cả hai) | 49 | 97 | 243 | 485 | 970 | 1940 | 4851 | 9701 |
| 0,95 (90,63%) | SRS | 0,059 | 0,147 | 0,324 | 0,653 | 0,925 | 0,998 | 1,000 | 1,000 |
| | flow kiểm kỳ vọng SRS | 49 | 98 | 245 | 490 | 980 | 1960 | 4901 | 9802 |
| 0,95 (90,63%) | STRAT | 0,584 | 1,000 | 1,000 | 1,000 | 1,000 | 1,000 | 1,000 | 1,000 |
| | flow kiểm kỳ vọng STRAT | 92 | 184 | 460 | 920 | 1839 | 2024 | 4901 | 9802 |

Lưu ý so sánh không cân: tại 0,95 tầng high có 1.655 flow, nên `pi_high = min(1, 100 r)` cộng sàn `r/10` của tầng low vượt ngân sách ở r <= 0,02 (ví dụ 1.839 so với 980 flow ở r = 0,01). Protocol cho phép giữ sàn và ghi số thực tế; so sánh STRAT với SRS ở ngưỡng 0,95 vì thế thiên về STRAT. Tại t_R và 0,85 số flow kiểm của hai thiết kế bằng nhau.

## Bảng 4: analyst gán nhầm (V_B, t_R, recall thật 99,84%)

| Analyst | Thiết kế | r | Recall Hajek TB | Độ phủ CI | Báo động sai (cận trên < 99,5%) | Replicate có ít nhất 1 "attack" |
|---|---|---:|---:|---:|---:|---:|
| đúng | SRS | 0,005 | 99,942% | 1,000 | 0,000 | 0,040 |
| đúng | SRS | 0,01 | 99,904% | 1,000 | 0,000 | 0,080 |
| đúng | SRS | 0,05 | 99,841% | 0,992 | 0,004 | 0,349 |
| đúng | STRAT | 0,005 | 99,840% | 1,000 | 0,000 | 0,999 |
| đúng | STRAT | 0,01 | 99,841% | 1,000 | 0,000 | 1,000 |
| đúng | STRAT | 0,05 | 99,841% | 1,000 | 0,000 | 1,000 |
| nhiễu | SRS | 0,005 | 98,095% | 0,899 | 0,090 | 0,412 |
| nhiễu | SRS | 0,01 | 98,071% | 0,730 | 0,107 | 0,651 |
| nhiễu | SRS | 0,05 | 97,986% | 0,100 | 0,578 | 0,994 |
| nhiễu | STRAT | 0,005 | 98,070% | 0,858 | 0,059 | 0,994 |
| nhiễu | STRAT | 0,01 | 98,013% | 0,602 | 0,188 | 1,000 |
| nhiễu | STRAT | 0,05 | 97,960% | 0,034 | 0,628 | 1,000 |
| nhiễu + người thứ hai | SRS | 0,005 | 99,960% | 1,000 | 0,000 | 0,028 |
| nhiễu + người thứ hai | SRS | 0,01 | 99,919% | 1,000 | 0,000 | 0,067 |
| nhiễu + người thứ hai | SRS | 0,05 | 99,870% | 0,995 | 0,003 | 0,289 |
| nhiễu + người thứ hai | STRAT | 0,005 | 99,870% | 1,000 | 0,000 | 0,981 |
| nhiễu + người thứ hai | STRAT | 0,01 | 99,870% | 1,000 | 0,000 | 1,000 |
| nhiễu + người thứ hai | STRAT | 0,05 | 99,867% | 0,999 | 0,000 | 1,000 |

"Nhiễu": độ nhạy 0,90, gán nhầm attack cho 0,1% flow benign (giả định, không đo từ analyst thật).

## Bảng 5: độ phủ CI 95% cho recall thật (V_B, t_R, analyst đúng)

| Thiết kế | r | HT + Wald | Hajek + Wald | Hajek + Korn-Graubard |
|---|---:|---:|---:|---:|
| SRS | 0,001 | 0,009 | 0,000 | 1,000 |
| SRS | 0,005 | 0,040 | 0,013 | 1,000 |
| SRS | 0,01 | 0,080 | 0,046 | 1,000 |
| SRS | 0,05 | 0,349 | 0,344 | 0,992 |
| STRAT | 0,001 | 0,558 | 0,557 | 1,000 |
| STRAT | 0,005 | 0,852 | 0,928 | 1,000 |
| STRAT | 0,01 | 1,000 | 1,000 | 1,000 |
| STRAT | 0,05 | 1,000 | 1,000 | 1,000 |

## Bảng 6: validation_all (cả hai nửa), t_R, analyst đúng

193.280 flow không flag, 12 attack bị bỏ sót (11 ở tầng high, 1 ở mid), recall thật 99,88%.

| r | Flow kiểm | SRS RMSE | SRS độ rộng | STRAT RMSE | STRAT độ rộng | STRAT độ phủ |
|---:|---:|---:|---:|---:|---:|---:|
| 0,0005 | 97 | 0,0024 | 0,4202 | 0,0018 | 0,4498 | 1,000 |
| 0,001 | 193 | 0,0032 | 0,2688 | 0,0013 | 0,2784 | 1,000 |
| 0,0025 | 483 | 0,0027 | 0,1290 | 0,0007 | 0,1304 | 1,000 |
| 0,005 | 966 | 0,0035 | 0,0690 | 0,0004 | 0,0705 | 1,000 |
| 0,01 | 1933 | 0,0033 | 0,0359 | 0,0002 | 0,0440 | 1,000 |
| 0,02 | 3866 | 0,0026 | 0,0183 | 0,0001 | 0,0217 | 1,000 |
| 0,05 | 9664 | 0,0015 | 0,0075 | 0,0000 | 0,0094 | 1,000 |
| 0,1 | 19328 | 0,0010 | 0,0055 | 0,0000 | 0,0049 | 1,000 |

Tổng thể gấp đôi nên cùng tỷ lệ cho số flow kiểm gấp đôi; C3 chỉ đạt ở STRAT r = 0,1 (độ rộng 0,0049, khoảng 19.300 flow kiểm). Luật chọn tỷ lệ chỉ áp cho V_B.

## Giới hạn

- Validation là tổng thể tĩnh của testbed UNSW-NB15: tỷ lệ attack khoảng 5% và chỉ 8-12 attack bị bỏ sót tại t_R, khác mạng thật. Số flow kiểm cần thiết tỷ lệ với số flow không flag của kỳ, nên trên mạng 1 triệu flow/ngày, r = 0,01 là khoảng 10.000 flow/ngày, quá sức một nhóm analyst; khi đó cần gộp nhiều kỳ (chỉ hợp lệ nếu tỷ lệ bỏ sót ổn định) hoặc kiểm theo nhóm flow thay vì từng flow.
- Analyst mô phỏng bằng nhãn ground truth và mô hình nhiễu giả định. Nhãn alert được giả định đúng hết.
- Ngưỡng 0,85 và 0,95 chỉ tạo tình huống recall thấp hơn trên cùng score; không mô phỏng dịch phân phối thật, nơi attack bị bỏ sót có thể nằm ở score rất thấp.
- Không mô phỏng lấy mẫu theo cụm host: file validation trong repo không có srcip/dstip. Suy luận ở đây là theo thiết kế cho flow của một kỳ, không suy rộng sang kỳ hay host khác.
- Tầng và hệ số phân bổ chọn từ phân phối score (không nhãn) của chính validation này.

## File

- `audit-sampling.json`: mọi ô (giá trị thật, xác suất chọn, bias/RMSE từng estimator, độ phủ/độ rộng từng loại CI, báo động), kiểm không chệch, kết quả luật chọn tỷ lệ, hash input, commit.
- `audit-sampling.csv`: một dòng mỗi ô, các cột chính.
- Chạy lại: `python -m evaluation.audit_sampling simulate --output-dir evaluation/reports/v1.0.0-A-audit-sampling`.
