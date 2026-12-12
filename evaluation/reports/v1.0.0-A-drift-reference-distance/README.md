# Pilot điểm drift: khoảng cách tới họ trộn của các cửa sổ tham chiếu (v1.0.0-A)

Protocol `data/protocols/drift-reference-distance.v1.json`, khai báo và push ở commit `a8aa9e7` trước khi chấm bất kỳ cửa sổ đánh giá nào. Đây là **pilot khám phá**: cửa sổ V_A, V_B, giai đoạn P1/P2 và flow testbed ns-3 đã được dùng hoặc xem trong các nghiên cứu trước, nên số ở đây không phải xác nhận độc lập. Metric chỉ ở dạng shadow; không đổi t_R, alert hay cổng promotion. Phần B của review vòng 9 (độ nhạy score) **hoãn**, không làm trong PR này.

## Cách làm

- **Biểu diễn** (fit trên 50.000 dòng train của phần fit, rời phần tham chiếu và phần đánh giá): 43 feature Event; cột số không âm lệch nặng (skewness > 2) dùng log1p(x / c) với c = median giá trị dương, rồi median/IQR (IQR = 0 thì chia độ lệch chuẩn); chỉ báo thiếu cho ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd; one-hot proto, state, service. 62 chiều, không clip.
- **Tham chiếu**: train sắp theo stime, chia K = 5 khối đều số dòng (khối 0-1 thuộc P1, khối 2 trộn 48% P1, khối 3-4 thuộc P2); mỗi khối 1.000 flow làm mẫu R_k.
- **Ứng viên `mix_sw`**: L = 64 hướng chiếu cố định (seed 20261214). Cửa sổ 1.000 flow chia đôi ngẫu nhiên; trên một nửa ước lượng trọng số w trên simplex (dùng chung mọi hướng) bằng cực tiểu sai khác bình phương giữa CDF của nửa đó và CDF trộn sum_k w_k F_k (lồi bậc hai, SLSQP); trên nửa kia đo sliced W2 tới phân phối trộn (quantile trộn tính số từng hướng); đổi vai hai nửa, lấy trung bình.
- **Baseline** (cùng flow, cùng biểu diễn): `pooled_sw` (SW tới train gộp = trộn đều), `nearest_sw` (SW tới mẫu tham chiếu gần nhất), `psi_max` và `psi_count` (số feature PSI >= 0,2; bins của `evaluation/drift.py`), `mmd` (MMD^2 RBF, băng thông median heuristic, 1.000 flow tham chiếu).
- **Ngưỡng**: mọi phương pháp dùng phân vị 0,99 (numpy `higher`) trên 409 cửa sổ trượt (bước 250) của V_A; báo động khi điểm > ngưỡng.
- **Đánh giá**: 102 cửa sổ rời theo thời gian của V_B (nền); 300 mixture tổng hợp từ hai đoạn thời gian của phần synth của train; trộn ns-3 bằng cách thay 1%, 5%, 20% flow của mỗi cửa sổ V_B rời bằng flow ns-3 benign-only hoặc attack-only, bốn lần chạy C0, C1, C2, C2_noisn báo riêng (C2 là chính cho tiêu chí (b)).
- **Bước phát triển trên train trước khi khóa** (ghi trong protocol): bản log1p(x) đầu tiên làm ackdat, tcprtt, synack (đơn vị giây, IQR khoảng 1e-4) chiếm khoảng 99% phương sai, nên đổi sang log1p(x / c); kiểm L = 64 với 128 trên 100 mixture của phần dev: Spearman 0,952 (`mix_sw`) và 0,974 (`pooled_sw`), khóa L = 64 (sát ngưỡng 0,95).
- Study chạy ở commit `a8aa9e7` (protocol sha256 `bf996132...93e0de`); lệnh post-hoc thêm ở commit kết quả. Chạy local, offline: 3.565 cửa sổ, 260 giây CPU, RSS lớn nhất 1,94 GB (giới hạn 20 phút và 6 GB). Điểm từng cửa sổ lưu ngoài repo (`window-scores.csv.gz`, sha256 trong JSON).

## Kết luận theo tiêu chí A4: KHÔNG ĐẠT

| Tiêu chí | Giá trị `mix_sw` | Luật | Kết quả |
|---|---|---|---|
| (a1) báo động giả, cửa sổ V_B nền rời | 1 / 102 = 0,98%, CP 95% [0,02%; 5,34%] | quan sát <= 2% và cận trên <= 2% | **chưa đủ bằng chứng** (cần >= 183 cửa sổ độc lập) |
| (a2) báo động giả, mixture tổng hợp từ train | 2 / 300 = 0,67%, CP 95% [0,08%; 2,39%] | như trên | **chưa đủ bằng chứng** |
| (b) C2 benign-only, liều 5% | sensitivity 1 / 102 = 0,98% [0,02%; 5,34%]; baseline mạnh nhất `pooled_sw` 0,98%; chênh 0,0 [0,0; 0,0] | >= 80% và hơn baseline >= 10 điểm, cận dưới CI > 0 | **không đạt** |
| (b) C2 attack-only, liều 5% | 1 / 102 = 0,98% [0,02%; 5,34%]; `pooled_sw` 0,98%; chênh 0,0 [0,0; 0,0] | như trên | **không đạt** |

A4 = **KHÔNG ĐẠT** vì (b) không đạt. Ở liều 5%, không phương pháp nào báo động nhiều hơn mức nền trên C2: các cửa sổ có ns-3 có điểm tăng nhưng vẫn dưới ngưỡng phân vị 99 của V_A.

## Báo động giả của mọi phương pháp (cùng quy tắc ngưỡng)

| Phương pháp | Ngưỡng (q99 V_A) | V_B rời | Mixture tổng hợp | V_B trượt (mô tả) |
|---|---:|---|---|---:|
| **mix_sw** | 0,426 | 1/102, cận trên 5,3% | 2/300, cận trên 2,4% | 1,2% |
| pooled_sw | 0,480 | 1/102, cận trên 5,3% | 2/300, cận trên 2,4% | 1,2% |
| nearest_sw | 0,428 | 1/102, cận trên 5,3% | 2/300, cận trên 2,4% | 1,0% |
| psi_max | 4,695 | 1/102, cận trên 5,3% | 0/300, cận trên 1,2% | 1,5% |
| psi_count | 15 feature | 0/102, cận trên 3,6% | 15/300 = 5,0%, cận trên 8,1% (không đạt) | 1,2% |
| mmd | 0,0729 | 1/102, cận trên 5,3% | 2/300, cận trên 2,4% | 1,2% |

## Đáp ứng liều (tỷ lệ cửa sổ V_B báo động, n = 102 mỗi ô)

Liều 0% là chính các cửa sổ V_B nền (mọi phương pháp khoảng 1%, `psi_count` 0%).

| Lần chạy / nguồn | Liều | mix_sw | pooled_sw | nearest_sw | psi_max | psi_count | mmd |
|---|---:|---:|---:|---:|---:|---:|---:|
| C2 benign-only | 1% | 0,01 | 0,01 | 0,01 | 0,00 | 0,00 | 0,01 |
| C2 benign-only | 5% | 0,01 | 0,01 | 0,01 | 0,00 | 0,00 | 0,01 |
| C2 benign-only | 20% | 0,01 | 0,01 | 0,01 | 0,00 | 0,11 | 0,01 |
| C2 attack-only | 1% | 0,01 | 0,01 | 0,01 | 0,00 | 0,00 | 0,01 |
| C2 attack-only | 5% | 0,01 | 0,01 | 0,01 | 0,00 | 0,00 | 0,01 |
| C2 attack-only | 20% | **1,00** | **1,00** | **1,00** | 0,00 | 0,24 | 0,01 |
| C2_noisn benign-only | 5% / 20% | 0,01 / 0,01 | 0,01 / 0,01 | 0,01 / 0,01 | 0,00 / 0,00 | 0,00 / 0,13 | 0,01 / 0,01 |
| C2_noisn attack-only | 5% / 20% | 0,01 / 1,00 | 0,01 / 1,00 | 0,01 / 1,00 | 0,00 / 0,00 | 0,00 / 0,21 | 0,01 / 0,01 |
| C1 benign-only | 5% / 20% | 0,01 / 0,02 | 0,01 / 0,01 | 0,01 / 0,01 | 0,00 / 0,00 | 0,00 / 0,13 | 0,01 / 0,01 |
| C1 attack-only | 5% / 20% | 0,01 / 1,00 | 0,01 / 1,00 | 0,01 / 1,00 | 0,00 / 0,01 | 0,00 / 0,39 | 0,01 / 0,01 |
| C0 (cũ) benign-only | 1% / 5% / 20% | 1,00 / 1,00 / 1,00 | 1,00 / 1,00 / 1,00 | 1,00 / 1,00 / 1,00 | 0,00 / 0,00 / 0,00 | 0,00 / 0,00 / 0,13 | 0,01 / 0,01 / 0,01 |
| C0 (cũ) attack-only | 1% / 5% / 20% | 1,00 / 1,00 / 1,00 | 1,00 / 1,00 / 1,00 | 1,00 / 1,00 / 1,00 | 0,00 / 0,00 / 0,00 | 0,00 / 0,00 / 0,44 | 0,01 / 0,01 / 0,01 |

Mọi số kèm CP 95% và chênh lệch với baseline mạnh nhất trong `drift-reference-distance.json` (`dose_response`). Ở C2 liều 20%, `mix_sw` không hơn baseline mạnh nhất: attack-only hòa với `pooled_sw` (cùng 1,00), benign-only kém `psi_count` 9,8 điểm [-15,7; -4,9].

C0 (lần chạy trước khi sửa extractor) có giá trị cực lớn ở một số feature nên mọi điểm SW nhảy lên 9-79 ngay ở liều 1%; vì biểu diễn không clip, một vài flow lỗi đủ làm SW báo động. Đây là phát hiện lỗi dữ liệu nguồn, không phải độ nhạy của phương pháp.

## P1/P2 (mô tả, V_B rời)

| Giai đoạn | Số cửa sổ | Báo động `mix_sw` | Median `mix_sw` | Median `pooled_sw` | Trọng số trộn trung bình (khối 0..4) |
|---|---:|---:|---:|---:|---|
| P1 | 51 | 1 (2,0%) | 0,158 | 0,284 | 0,38 / 0,58 / 0,03 / 0,01 / 0,00 |
| P2 | 51 | 0 | 0,167 | 0,222 | 0,00 / 0,01 / 0,03 / 0,54 / 0,41 |

Trọng số trộn bám đúng chế độ thời gian: cửa sổ P1 dồn trọng số vào khối 0-1, cửa sổ P2 vào khối 3-4. Median `mix_sw` trên toàn V_B rời (0,163) thấp hơn `pooled_sw` (0,271) khoảng 40%. Trên 300 mixture tổng hợp, tổng trọng số rơi vào hai khối nguồn trung bình 0,62 (mô tả).

## Mô tả thêm sau khi thấy kết quả (post_hoc, không dùng cho kết luận)

File `post-hoc-descriptive.json`. Đuôi phân phối điểm trên cửa sổ V_A dài: với `mix_sw`, median 0,164, phân vị 90 là 0,230, phân vị 99 là 0,426. Ở C2 liều 5% attack-only, median `mix_sw` tăng lên 0,228 và 100% cửa sổ có điểm cao hơn chính cửa sổ nền của nó (benign-only: 51%). Như vậy tín hiệu có, nhưng nhỏ hơn dao động tự nhiên giữa các cửa sổ thời gian của UNSW (cửa sổ có đợt lưu lượng bất thường kéo phân vị 99 lên). PSI max bị chi phối bởi ba cột thiếu theo file nguồn (ngưỡng 4,69) nên không phản ứng với ns-3.

## Runtime và bộ nhớ (3.565 cửa sổ)

| Phương pháp | CPU mỗi cửa sổ | CPU tổng | Đỉnh cấp phát (10 cửa sổ) | Trạng thái |
|---|---:|---:|---:|---:|
| mix_sw | 12,6 ms | 45 s | 8,5 MB | 8,5 MB (chung với SW) |
| pooled_sw | 5,2 ms | 18 s | 8,3 MB | chung |
| nearest_sw | 30,6 ms | 109 s | 8,3 MB | chung |
| psi (max và count) | 5,9 ms | 21 s | 0,7 MB | bins |
| mmd | 13,4 ms | 48 s | 32 MB | 0,5 MB |

Toàn tiến trình 260 giây CPU, 262 giây wall, RSS lớn nhất 1,94 GB.

## Câu được nói / không được nói

- Được nói: "Trong pilot khám phá này, điểm khoảng cách tới họ trộn của các cửa sổ tham chiếu không cho thấy giá trị tăng thêm so với PSI và các baseline đa biến ở liều 5% flow ns-3 (C2); trọng số trộn bám chế độ thời gian P1/P2 và giảm khoảng cách nền điển hình."
- Không được nói: "Điểm khoảng cách đa biến có giá trị tăng thêm so với PSI" (tiêu chí không đạt); "phát hiện tấn công mới"; "bảo đảm an toàn"; "chứng minh nội suy/ngoại suy" hay "chứng minh cửa sổ nằm trong vùng tham chiếu"; "kết quả V_A/V_B/P1/P2 là xác nhận độc lập".

## Giới hạn

- Chỉ thấy thay đổi phân phối đầu vào; không đo concept drift hay chất lượng model.
- Flow ns-3 là drift nguồn (testbed khác UNSW), không phải bằng chứng phát hiện tấn công.
- V_A/V_B/P1/P2 và ns-3 đã được xem trong nghiên cứu trước: kết quả là khám phá.
- Khoảng 102 cửa sổ V_B rời không đủ để chứng nhận báo động giả <= 2% (cần >= 183).
- Ngưỡng phân vị 99 trên 409 cửa sổ V_A trượt (khoảng 103 cửa sổ rời) nhạy với vài cửa sổ đuôi.
- Ước lượng trọng số dùng nửa cửa sổ (500 flow), nên điểm `mix_sw` có nhiễu do chia đôi; ổn định L sát ngưỡng khai báo.
- Trộn ns-3 bằng thay flow ngẫu nhiên, không mô phỏng phụ thuộc thời gian trong cửa sổ.

## Đề xuất (không tích hợp)

Không đạt nên **không** thêm `mix_sw` vào shadow monitor. Nếu muốn thử tiếp, cần protocol mới khai báo trước và dữ liệu chưa xem, ví dụ: ngưỡng theo chế độ thời gian thay vì một phân vị toàn cục, hoặc nhiều cửa sổ nền hơn. Không sửa v1.

## Tái lập

```sh
python -m evaluation.drift_reference_study run --dataset-root DS --ns3-root NS3 --output-dir OUT \
    --report-dir evaluation/reports/v1.0.0-A-drift-reference-distance
python -m evaluation.drift_reference_study post-hoc --scores OUT/window-scores.csv.gz \
    --report-dir evaluation/reports/v1.0.0-A-drift-reference-distance
```

DS là dataset v2 (chỉ train_* và validation_*, hash theo split_manifest), NS3 là thư mục artifact testbed ns-3 (hash trong protocol). Không cần mạng.
