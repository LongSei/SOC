# Kênh giám sát lấy mẫu kiểm tra (protocol v2): báo động recall và cờ đề xuất train lại

Protocol `data/protocols/audit-sampling.v2.json` (sha256 `9964e2c94be640307ff4e53025abdd1196b0c7c5cff502f9f4ae1fca7b135dd3`), khai báo và push ở commit `0afc5e0` trước khi chạy. Tool `evaluation/audit_channel.py` (dùng lại thiết kế mẫu và hàm ước lượng của `evaluation/audit_sampling.py`). Số liệu trong `audit-channel.json` chạy ở commit `3e9067d4cc66390b46804c170700fd826637d2da`. Liên quan #192, PR #201 (v1).

Đầu vào: score DEC04 có sẵn trên validation (hash khớp v1), nhãn validation chỉ đóng vai câu trả lời của analyst; phân phối score của flow attack bị bỏ sót trong testbed ns-3 (artifact ngoài repo của PR #203, lần chạy `run-20261212T0654Z`, `fixed/scores.jsonl`, sha256 `c1927934...dd8e`): 6.972 flow attack, không flow nào bị flag tại t_R; theo mốc tầng có 4.364 ở low, 2.411 ở mid, 197 ở high. Không train, không chấm lại model, không đọc test. 1.048 ô x 2.000 replicate, seed 20261212 cộng chỉ số ô; chạy khoảng 6 giây trên laptop.

Cách đọc: một kỳ kiểm là toàn bộ flow của V_B (102.817 flow). Báo động khi cận trên CI 95% (HT + Korn-Graubard) của recall < 0,995. Positive chỉ tính khi người thứ hai xác nhận. "Flow kiểm" là số flow kiểm kỳ vọng trong một kỳ. STRAT phân tầng theo score như v1 (low < 0,001; mid [0,001; 0,1); high [0,1; ngưỡng)); SRS là ngẫu nhiên đơn giản.

## Kết luận theo luật khai báo trước

Tỷ lệ kiểm chọn trên V_A: **r\* = 0,005** (khoảng 484 flow trên V_A; tỷ lệ nhỏ nhất có báo động sai S1 <= 5% và power S2 >= 90%: báo động sai 0,000, power 0,9975; ở r = 0,0025 power chỉ 0,066). Mọi số dưới đây là V_B tại r\*, STRAT, analyst đúng, trừ khi ghi khác.

| Kịch bản | Recall thật | Flow kiểm | Chỉ số | Kết quả | Luật | Kết luận |
|---|---:|---:|---|---:|---|---|
| S1 khỏe ở t_R | 99,84% | 482 | báo động sai | 0,000 | <= 0,05 | **đạt** |
| S2 tụt ở tầng high (ngưỡng 0,85) | 98,11% | 485 | power | 1,000 | >= 0,90 | **đạt** |
| S3 bỏ sót score thấp (phân phối ns-3), R = 0,981, chèn 89 attack | 98,10% | 487 | power | 0,039 | >= 0,90 | **trượt** |
| S3 phụ, R = 0,95, chèn 256 attack | 94,99% | 495 | power | 0,448 | >= 0,90 | **trượt** |
| S3b chỉ ở tầng low, chèn 89 attack | 98,10% | 483 | power | 0,043 | (chỉ báo) | **trượt** mục tiêu 0,90 |
| S5 nhiễu nhãn 0,1%, hai người | | 482-487 | báo động sai S1 / power S2 | 0,000 / 0,9975 | <= 0,05 / >= 0,90 | **đạt** |
| S5 nhiễu nhãn 0,1%, một người (so sánh) | | 482-487 | báo động sai S1 / power S2 | 0,0545 / 1,000 | (chỉ báo) | báo động sai vượt 5% |
| S6 tầng trống | | | HT trong 3 SE Monte Carlo | 60/60 ô | mọi ô | **đạt** |

Số flow cần kiểm để đạt power 90% (n_90; S4, STRAT, số flow kiểm kỳ vọng nhỏ nhất trong lưới budget khai báo):

| Khối lượng (flow/ngày) | S2 tụt ở tầng high | S3 score thấp (ns-3) | S3b chỉ tầng low | SRS (cả ba kịch bản) | Báo động sai S1 tại các budget này |
|---:|---:|---:|---:|---:|---:|
| 102.817 (V_B) | 500 | 3.023 | 15.013 | khoảng 15.000 | 0,000 |
| 250.000 | 750 | 7.558 | 15.013 | khoảng 15.000 | 0,000 |
| 500.000 | 1.500 | 10.081 | 15.012 | khoảng 15.000 | 0,000 |
| **1.000.000** | **3.000** | **10.093** | **15.012** | **khoảng 15.000** | 0,000 (SRS 0,0005) |

Tại 1 triệu flow/ngày, giữ nguyên tỷ lệ r\* (khoảng 4.700 flow, giữa budget 3.000 và 5.000) thì S2 có power 1,000 nhưng S3 chỉ 0,403-0,616; giữ nguyên số flow của V_B (budget 500) thì power S2 là 0,000 và S3 là 0,033 (bảng 3). Lưới budget thô (7.500 rồi 10.000), nên n_90 là cận trên trong lưới, không phải giá trị chính xác.

## Bảng 1: tỷ lệ báo động theo tỷ lệ kiểm (V_B, analyst đúng)

S1 là báo động sai; S2, S3, S3b là power. Flow kiểm là của S1 (các kịch bản khác chênh dưới 3%).

| r | Flow kiểm | STRAT S1 | STRAT S2 | STRAT S3 0,981 | STRAT S3 0,95 | STRAT S3b | SRS S1 | SRS S2 | SRS S3 0,981 | SRS S3b |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0,0005 | 48 | 0,000 | 0,000 | 0,022 | 0,067 | 0,030 | 0,006 | 0,046 | 0,035 | 0,043 |
| 0,001 | 96 | 0,000 | 0,000 | 0,048 | 0,113 | 0,064 | 0,000 | 0,005 | 0,006 | 0,005 |
| 0,0025 | 241 | 0,000 | 0,426 | 0,031 | 0,251 | 0,018 | 0,000 | 0,026 | 0,027 | 0,023 |
| **0,005** | **482** | **0,000** | **1,000** | **0,039** | **0,448** | **0,043** | 0,000 | 0,081 | 0,078 | 0,080 |
| 0,0075 | 723 | 0,000 | 1,000 | 0,052 | 0,743 | 0,098 | 0,001 | 0,166 | 0,149 | 0,160 |
| 0,01 | 965 | 0,000 | 1,000 | 0,085 | 0,978 | 0,159 | 0,000 | 0,075 | 0,083 | 0,080 |
| 0,02 | 1.929 | 0,000 | 1,000 | 0,462 | 1,000 | 0,197 | 0,001 | 0,294 | 0,291 | 0,326 |
| 0,03 | 2.894 | 0,000 | 1,000 | 0,882 | 1,000 | 0,410 | 0,000 | 0,328 | 0,341 | 0,328 |
| 0,05 | 4.823 | 0,000 | 1,000 | 1,000 | 1,000 | 0,567 | 0,000 | 0,536 | 0,538 | 0,535 |
| 0,1 | 9.646 | 0,000 | 1,000 | 1,000 | 1,000 | 0,850 | 0,000 | 0,848 | 0,866 | 0,877 |
| 0,15 | 14.469 | 0,000 | 1,000 | 1,000 | 1,000 | 0,954 | 0,000 | 0,959 | 0,969 | 0,969 |
| 0,2 | 19.292 | 0,000 | 1,000 | 1,000 | 1,000 | 0,993 | 0,000 | 0,990 | 0,990 | 0,989 |

Power ở tỷ lệ rất nhỏ không đơn điệu (ví dụ S3 0,048 ở r = 0,001 rồi 0,031 ở r = 0,0025) vì vài attack tìm thấy với trọng số lớn đôi khi đủ đẩy cận dưới lên; mức này đều xa 0,90.

## Bảng 2: cảnh báo low_stratum_positive và cờ train lại tại r\* (V_B, STRAT)

`low_stratum_positive`: tỷ lệ kỳ có >= 1 positive đã xác nhận ở tầng low. Cờ train lại qua nhánh hai kỳ: ghép replicate 2i và 2i+1 thành hai kỳ liên tiếp độc lập (nhánh PSI không mô phỏng, chỉ kiểm bằng tests).

| Kịch bản | Analyst | Báo động | low_stratum_positive | recommend_retrain (2 kỳ liên tiếp) | Độ phủ CI recall |
|---|---|---:|---:|---:|---:|
| S1 khỏe | đúng | 0,000 | 0,000 | 0,000 | 1,000 |
| S1 khỏe | nhiễu, hai người | 0,000 | 0,000 | 0,000 | 1,000 |
| S1 khỏe | nhiễu, một người | 0,055 | 0,309 | 0,004 | 0,868 |
| S2 tụt tầng high | đúng | 1,000 | 0,000 | 1,000 | 1,000 |
| S2 tụt tầng high | nhiễu, hai người | 0,998 | 0,000 | 0,995 | 1,000 |
| S3 score thấp 0,981 | đúng | 0,039 | 0,226 | 0,000 | 0,998 |
| S3 score thấp 0,981 | nhiễu, hai người | 0,020 | 0,175 | 0,001 | 0,999 |
| S3 score thấp 0,95 | đúng | 0,448 | 0,487 | 0,204 | 0,997 |
| S3b chỉ tầng low | đúng | 0,043 | 0,308 | 0,001 | 0,994 |
| S3b chỉ tầng low | nhiễu, hai người | 0,033 | 0,252 | 0,002 | 0,998 |

## Bảng 3: đường cong theo khối lượng tại 1 triệu flow/ngày (S4, STRAT, analyst đúng)

Tổng thể V_B phóng to 9,73 lần: 943.560 flow không flag ở t_R; S2 có TP 47.871 và 924 attack bị bỏ sót (đều ở tầng high, 6.283 flow); S3 chèn 866 attack.

| Budget | S1 báo động sai | S2 power | S3 power | S3 low_stratum_positive | S3b power | S3b low_stratum_positive |
|---:|---:|---:|---:|---:|---:|---:|
| 500 | 0,000 | 0,000 | 0,033 | 0,193 | 0,048 | 0,308 |
| 1.000 | 0,000 | 0,000 | 0,084 | 0,371 | 0,167 | 0,534 |
| 2.000 | 0,000 | 0,000 | 0,249 | 0,615 | 0,185 | 0,787 |
| 3.000 | 0,000 | 1,000 | 0,403 | 0,753 | 0,398 | 0,892 |
| 5.000 | 0,000 | 1,000 | 0,616 | 0,907 | 0,530 | 0,976 |
| 7.500 | 0,000 | 1,000 | 0,796 | 0,975 | 0,663 | 0,999 |
| 10.000 | 0,000 | 1,000 | 0,906 | 0,995 | 0,886 | 1,000 |
| 15.000 | 0,000 | 1,000 | 0,991 | 1,000 | 0,947 | 1,000 |
| 20.000 | 0,000 | 1,000 | 1,000 | 1,000 | 0,992 | 1,000 |

SRS tại 1 triệu flow/ngày: S2 cần 15.000 (power 0,958), S3 15.014 (0,973), S3b 15.014 (0,966). Đủ mọi khối lượng và budget trong `audit-channel.json`, mục `volume_curve`.

## Bảng 4: nhiễu nhãn 0,1% theo tỷ lệ kiểm (S5, V_B, STRAT)

| r | Một người: báo động sai S1 | Một người: power S2 | Một người: low_stratum_positive S1 | Một người: độ phủ S1 | Hai người: báo động sai S1 | Hai người: power S2 | Hai người: power S3 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0,0025 | 0,018 | 0,265 | 0,184 | 0,816 | 0,000 | 0,082 | 0,017 |
| **0,005** | **0,055** | **1,000** | **0,309** | **0,868** | **0,000** | **0,998** | **0,020** |
| 0,01 | 0,177 | 1,000 | 0,534 | 0,603 | 0,000 | 1,000 | 0,051 |
| 0,03 | 0,465 | 1,000 | 0,922 | 0,164 | 0,000 | 1,000 | 0,480 |
| 0,05 | 0,625 | 1,000 | 0,989 | 0,038 | 0,000 | 1,000 | 0,993 |
| 0,1 | 0,904 | 1,000 | 1,000 | 0,000 | 0,000 | 1,000 | 0,997 |

"Nhiễu": độ nhạy 0,90, gán nhầm attack cho 0,1% flow benign (giả định như v1, không đo từ analyst thật). Hai người: chỉ tính khi cả hai nói attack (độ nhạy 0,81, nhầm 1e-6).

## Bảng 5: tầng trống (S6, V_B, SRS, analyst đúng)

| Kịch bản | r | Tỷ lệ replicate tầng high không được chọn | FN thật | Bias FN HT (SE Monte Carlo) | Bias FN Hajek v1 (SE) | Độ phủ CI HT |
|---|---:|---:|---:|---:|---:|---:|
| S1 | 0,0005 | 0,949 | 8 | +3,0 (3,3) | -7,5 (0,1) | 0,995 |
| S1 | 0,001 | 0,916 | 8 | -0,5 (1,9) | -7,3 (0,2) | 0,993 |
| S1 | 0,005 | 0,640 | 8 | -1,3 (0,8) | -5,5 (0,3) | 1,000 |
| S1 | 0,01 | 0,410 | 8 | 0,0 (0,6) | -3,1 (0,4) | 0,997 |
| S2 | 0,0005 | 0,714 | 95 | +11,0 (10,2) | -65,0 (3,0) | 0,999 |
| S2 | 0,001 | 0,524 | 95 | -4,5 (6,8) | -49,3 (3,5) | 0,995 |
| S2 | 0,005 | 0,037 | 95 | -0,4 (3,1) | -6,4 (3,1) | 0,985 |

HT không chệch (|bias| trong 3 SE Monte Carlo) ở cả 60 ô của S6 (SRS và STRAT, S1 và S2, 15 tỷ lệ), Hajek v1 chệch âm nặng khi tầng high trống. HT không chệch nhưng sai số lớn với SRS (RMSE FN 36 trên 8 tại r = 0,005), nên SRS chỉ để so sánh.

## Diễn giải (viết sau khi chạy; không đổi luật, kịch bản hay số liệu)

1. **Kênh bắt được recall tụt ở vùng gần ngưỡng mà số liệu chỉ từ alert không thấy.** Recall từ nhãn alert luôn 100% (v1). Với khoảng 485 flow kiểm mỗi kỳ trên V_B, STRAT báo động ở 100% kỳ khi recall tụt còn 98,1% ở tầng high, không báo động sai kỳ nào khi khỏe, và bật cờ đề xuất train lại ở 100% cặp kỳ liên tiếp (99,5% khi nhãn nhiễu có người thứ hai).

2. **Kết quả xấu 1: tấn công score thấp trốn được ở ngân sách r\*.** Khi attack bị bỏ sót có score như các flow tấn công của testbed ns-3 (63% ở tầng low, 35% ở mid), cùng mức tụt 98,1% chỉ được báo động ở 3,9% kỳ (S3) và 4,3% kỳ nếu tất cả nằm ở tầng low (S3b). Muốn đạt power 90% trên V_B cần khoảng 3.000-4.900 flow kiểm (S3) và khoảng 14.500-15.000 (S3b), khoảng 6-31 lần số flow ở r\*. Recall tụt mạnh hơn (95%, S3 phụ) thì khoảng 990 flow là đủ.

3. **Cảnh báo `low_stratum_positive` là tín hiệu sớm cho trường hợp này, không phải báo động.** Ở r\*, kỳ khỏe không bật cảnh báo (0/2.000 với người thứ hai kiểm), còn khi có attack score thấp, cảnh báo bật ở 22,6% kỳ (S3) và 30,8% kỳ (S3b). Một positive xác nhận ở tầng low không đủ để kết luận recall dưới 99,5%, nhưng chỉ đúng chỗ model đang tự tin sai.

4. **Kết quả xấu 2: số flow cần kiểm tăng theo khối lượng, không cố định.** Từ V_B lên 1 triệu flow/ngày, n_90 của S2 tăng từ 500 lên 3.000 và của S3 từ khoảng 3.000 lên khoảng 10.000. Kiểm tra sau khi chạy (post_hoc: true, chạy lại 4 ô bằng cùng hàm với seed riêng nên khác ô chính một chút, không dùng cho kết luận đạt/trượt): báo động gần như hoàn toàn đến từ cận dưới "số positive đã xác nhận" chứ không từ CI thống kê. Ở 1 triệu flow/ngày, S2, budget 3.000: 100% kỳ báo động vì số attack tìm thấy (trung bình 294) vượt FN\* = TP x (1/0,995 - 1) = 240,6; nếu chỉ dùng CI Korn-Graubard thì chỉ 0,55% kỳ báo động. Budget 2.000 tìm thấy trung bình 196 < 240,6 nên power gần 0. Trên V_B, S3, budget 3.000: báo động 93,8%, trong đó 93,4% kỳ có số tìm thấy vượt FN\* = 25,2; CI thống kê một mình chỉ 37,6%. Nguyên nhân: Korn-Graubard kẹp cỡ mẫu hiệu dụng tại n (theo v1), quá bảo thủ khi positive hiếm. Vì FN\* tỷ lệ với TP, số flow cần kiểm tăng gần tuyến tính với khối lượng. Một CI ít bảo thủ hơn có thể giảm số này nhưng phải kiểm lại độ phủ trong protocol mới.

5. **Người thứ hai là bắt buộc.** Một người gán nhầm 0,1% flow benign: tại r\* báo động sai 5,5% (vượt luật 5%), cảnh báo tầng low sai ở 30,9% kỳ khỏe, và cả hai tăng theo số flow kiểm (90% báo động sai ở r = 0,1). Hai người: 0 báo động sai ở mọi tỷ lệ, cảnh báo tầng low sai <= 0,1% kỳ tới r = 0,01 (4,4% ở r = 0,5, vì mẫu tầng low lớn); giá phải trả là độ nhạy 0,81 làm power S3 thấp hơn (2,0% so với 3,9% tại r\*).

6. **HT sửa được lỗi Hajek tầng trống của v1** (bảng 5) và từ nay là ước lượng duy nhất của báo động và file trạng thái.

## Câu được nói khi trình bày / câu không được nói

Được nói:

- "Kiểm phân tầng, positive có người thứ hai kiểm, bắt được recall tụt ở vùng gần ngưỡng mà số liệu chỉ từ alert không thấy: trên validation, khoảng 485 flow mỗi kỳ báo động ở 100% kỳ khi recall tụt còn 98,1%, không báo động sai kỳ nào khi khỏe."
- "Kênh này chỉ rõ chỗ tấn công score thấp trốn được: với phân phối score kiểu testbed ns-3, cùng ngân sách chỉ báo động khoảng 4% kỳ; cần khoảng 3.000 flow (validation) đến khoảng 10.000 flow (1 triệu flow/ngày) mới đạt power 90%, và 15.000 nếu attack nằm hết ở tầng score thấp nhất."
- "Cảnh báo riêng khi tầng score thấp có positive đã xác nhận bật ở 23-31% kỳ có attack score thấp và 0% kỳ khỏe khi có người thứ hai."
- "Cờ đề xuất train lại là cờ cho người quyết, không tự train."

Không được nói:

- "Khoảng 485 flow mỗi kỳ bảo đảm recall >= 99,5%", dưới bất kỳ dịch phân phối nào hay ở 1 triệu flow/ngày.
- "Không có báo động nghĩa là recall đạt 99,5%." CI chỉ dùng để báo động, không chứng nhận.
- "Kênh bắt được tấn công score thấp ở ngân sách r\*."
- "Số flow cần kiểm cố định khi khối lượng tăng."
- "Kết quả ns-3 là tỷ lệ bỏ sót thực tế." Testbed ns-3 chỉ dùng để đặt attack bị bỏ sót vào tầng.
- "Analyst thật đã được đo." Nhiễu nhãn là giả định.

## File trạng thái mỗi kỳ (`audit-status`)

```sh
python -m evaluation.audit_channel status --period period.json \
    [--previous-status audit-status-kytruoc.json] \
    [--psi-max 0.27 | --monitor-report online-report.json [--monitor-cohort demo]] \
    --output audit-status.json
```

Đầu vào `period.json` (C xuất từ bảng mẫu kiểm): `period_id`, `unflagged_by_stratum`, `inclusion_prob`, `alerts.tp/fp` và `audits` (mỗi flow: `event_id`, `stratum`, `verdicts` gồm `reviewer_id`, `verdict` thuộc `attack | benign | unsure`), hoặc số đếm sẵn `audited_by_stratum`, `confirmed_positive_by_stratum`. Đầu ra (schema `soc-audit-status-v1`): kỳ, flow kiểm và positive đã xác nhận theo tầng, flow chờ người thứ hai / bất đồng / unsure / chưa kiểm, FN, recall, FPR HT kèm CI 95%, `alarm`, `low_stratum_positive`, PSI, `recommend_retrain`, `status` (`ok | alarm | insufficient_data`) và lý do bằng tiếng Việt. PSI đọc từ báo cáo online monitor (`cohorts.*.drift_windows[].max_psi`); không sửa `evaluation/online_monitor.py` để tránh xung đột với PR #188.

## Giới hạn

- Validation UNSW-NB15 là tổng thể tĩnh; S2 tạo recall thấp bằng cách nâng ngưỡng lên 0,85, không phải dịch phân phối thật.
- S3 lấy tầng từ phân phối score của testbed ns-3 (OOD, chưa kiểm độ trung thực, PR #203); chỉ dùng để đặt attack vào tầng, không phải ước lượng tỷ lệ bỏ sót.
- S4 phóng to V_B tuyến tính; mạng thật có tỷ lệ attack, tỷ lệ flow ở từng tầng và số alert khác. Lưới budget thô.
- Analyst mô phỏng bằng nhãn ground truth và mô hình nhiễu giả định; nhãn alert (TP, FP) giả định đúng. TP sai sẽ dời FN\* và ngưỡng báo động.
- Mô phỏng cờ train lại giả định các kỳ độc lập; nhánh PSI chỉ kiểm bằng tests.
- Một kỳ = 102.817 flow của V_B; r\* chọn trên V_A có 4 attack bị bỏ sót tại t_R (3 high, 1 mid), số nhỏ.

## File và chạy lại

- `audit-channel.json`: chọn r\* trên V_A (`rate_selection_V_A`), kết luận (`verdicts`), tổng thể từng kịch bản (`populations`), mọi ô V_B (`grid_V_B`) và S4 (`volume_curve`), hash input, số flow ns-3 theo tầng, commit.
- Chạy lại: `python -m evaluation.audit_channel simulate --ns3-scores <thư mục testbed>/run-20261212T0654Z/fixed/scores.jsonl --output-dir evaluation/reports/v1.0.0-A-audit-sampling-v2` (khoảng 6 giây; tool dừng nếu hash input lệch).
