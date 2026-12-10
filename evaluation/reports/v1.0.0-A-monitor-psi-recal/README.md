# v1.0.0-A: hiệu chỉnh ngưỡng drift monitor theo cửa sổ null

Protocol `data/protocols/online-monitor.v3.json` được commit và push (commit `8d29662`) trước khi chạy. Hiệu chỉnh chạy trên máy thuê từ đúng commit đó. Dataset v2 dựng lại từ raw khớp 12/12 hash (`rebuild-hash-check.json`), 15 test của module chạy trên máy thuê đều qua (`run-log.txt`). Không đọc nhãn, không dùng test.

## Vì sao cần
Run control CI 48295764535 không có dịch có chủ đích, nhưng ngưỡng v2 (PSI >= 0,25 trên mọi feature) vẫn báo alarm ở 2/5 cửa sổ. Trên null liên tiếp của bản hiệu chỉnh này, luật v2 báo alarm ở **88,3% cửa sổ V_A (233/264)** và **88,6% cửa sổ V_B (234/264)**. Nối luật đó vào Grafana thì gần như cửa sổ nào cũng có cảnh báo.

Nguyên nhân: trong cùng một đợt ghi, luồng liên tiếp tự dao động khá mạnh. Phân vị 50/90/97/99 của max PSI trên null liên tiếp V_A lần lượt là 0,76 / 1,63 / 2,28 / 2,59. Null trộn ngẫu nhiên (chỉ còn nhiễu lấy mẫu) có max PSI thấp hơn nhiều: ngưỡng mới báo 0/264 cửa sổ trên cả V_A và V_B.

## Ngưỡng mới (`thresholds.v3.json`)
Ngưỡng và biến thể được chọn chỉ trên V_A, theo luật khai báo trước, rồi đóng băng trước khi đọc V_B.

| Kênh | Luật mới | Luật v2 |
|---|---|---|
| drift (40 feature, không có ba cột FTP/HTTP) | max PSI tính trên event `not_flagged` của cửa sổ >= **2,35**; cửa sổ có dưới 100 event `not_flagged` thì ghi insufficient | max PSI trên mọi event, mọi 43 feature, >= 0,25 |
| capture_trace (ba cột `ct_flw_http_mthd`, `is_ftp_login`, `ct_ftp_cmd`) | max qua ba cột của \|tỷ lệ thiếu cửa sổ - tỷ lệ thiếu reference\| >= **0,15**, alarm riêng | >= 0,20 |
| data_quality (40 cột còn lại) | tỷ lệ thiếu tăng >= 0,20 (giữ nguyên) | như cũ |

Reference giữ như v2 (500 event `not_flagged` đầu run), cửa sổ 250 event. State dùng để lọc là của model production phân giải theo registry; trên base này registry chưa có nên là `ml/bundle` (`v0.2.0_f2_optimized`, ngưỡng 0,85). Model này để 94,3% event ở trạng thái `not_flagged`.

Kết quả trên V_A của bốn biến thể, mỗi biến thể hiệu chỉnh về báo động giả drift 2,65%:

| Biến thể | T | S1 | S2 | S3 | S4 | Trung bình |
|---|---:|---:|---:|---:|---:|---:|
| all/global | 2,40 | 1,00 | 0,55 | 1,00 | 0,03 | 0,644 |
| all/standardized | 19,4 | 1,00 | 0,03 | 1,00 | 0,03 | 0,513 |
| **not_flagged/global** | **2,35** | 1,00 | 0,73 | 1,00 | 0,03 | **0,688** |
| not_flagged/standardized | 16,4 | 1,00 | 0,03 | 1,00 | 0,05 | 0,518 |

Biến thể chuẩn hóa theo phân vị 90 của từng feature kém hơn: T bị đẩy lên 16-19, có lẽ vì vài feature thường gần như không dao động nhưng thỉnh thoảng nhảy mạnh (chưa phân tích riêng).

## Kết quả xác nhận trên V_B
Mỗi tập có 66 run (33 run cho mỗi đợt), mỗi run 4 cửa sổ, tổng 264 cửa sổ.

| Điều kiện khai báo trước | Kết quả | Đạt |
|---|---|---|
| C1: báo động giả any_alarm <= 5% trên >= 20 cửa sổ null | **0,76% (2/264)**, Wilson 95% [0,21%; 2,72%], bootstrap cụm run [0%; 1,89%] | đạt |
| C2: mỗi dịch tổng hợp chính được phát hiện >= 80% | S1 trộn 50% đợt kia: 100%; S2 bytes x2: **69,7%**; S3 đổi mã hóa FTP/HTTP 50%: 100%; S4 nhiễu thang σ=0,5: **0,8%** | **không đạt** |
| C3: phát hiện dịch P1->P2 thật >= 80% | 100% (132/132), Wilson [97,2%; 100%] | đạt |

Số mô tả, không dùng làm điều kiện đạt:
- **Null V_B theo đợt:** P1 có 2/132 cửa sổ alarm (feature `service`), P2 có 0/132. Theo run: 2/66 run có ít nhất một cửa sổ alarm. Không cửa sổ nào alarm drift ở hai cửa sổ liên tiếp (0/198).
- **Null V_A:** 7/264 (2,65%), 4/66 run. **Null train** (mật độ 80%, 200 run): 9/800 (1,1%).
- **Chỉ kênh drift:** S1 1,1%, S3 0,8%, P1->P2 10,6%, P2->P1 5,3%. Ba dịch này được phát hiện gần như hoàn toàn nhờ kênh capture_trace. Kênh drift đơn độc không tách được P1 với P2.
- **Dose-response trên V_B:** bytes x1,25 / x1,5 / x2 / x3 đạt 4,2% / 7,6% / 69,7% / 88,3%. Nhiễu thang σ 0,25 / 0,5 / 1,0 đạt 0,8% / 0,8% / 15,2%. Trộn đợt kia 10% / 25% đạt 6,8% / 100%. Đổi mã hóa 10% / 25% đạt 3,8% / 100%.
- **Ba cột FTP/HTTP (V_B):** trên null, lệch tỷ lệ thiếu có trung vị 0 và lớn nhất 0,10 (`ct_flw_http_mthd`). Với P1->P2, trung vị lệch là 0,90-0,98. Dịch này được báo ở kênh capture_trace riêng, không đẩy kênh drift lên.

## Diễn giải
- Ngưỡng mới chấm dứt việc gần như cửa sổ nào cũng báo alarm: báo động giả trên null liên tiếp giảm từ khoảng 88% xuống 0,8% (V_B). Có thể cấu hình hai cảnh báo Grafana riêng là drift và capture_trace.
- Cái giá là kênh drift kém nhạy. Muốn PSI vượt nền dao động tự nhiên của luồng liên tiếp, phải là dịch lớn như bytes x3 (88%). Bytes x2 chỉ đạt khoảng 70%, còn nhiễu nhân σ=0,5 trên 14 cột liên tục thì không phát hiện được. Vì vậy C2 không đạt, nên **không coi kênh drift là bằng chứng đủ để nói "không có dịch"**.
- Dịch đợt ghi thật P1->P2 và dịch kiểu mã hóa ô trống từ 25% event trở lên được bắt ở mọi cửa sổ, nhưng là nhờ kênh capture_trace. Đổi mã hóa chỉ ở 10% event thì không bắt được, vì lệch tỷ lệ thiếu dưới ngưỡng 0,15.

## Áp ngưỡng mới vào run live CI (mô tả)
Kết quả lấy từ CI run 48486832056 (commit `e1b258a`), artifact `monitor-v2-48486832056` của workflow `online-monitor`. Cohort CI lấy từ validation trộn cả V_A và V_B, nên kết quả này không độc lập với calibration.

- **A1-A4 của v2:** vẫn đạt.
- **Run control:** 0/5 cửa sổ any_alarm theo ngưỡng mới. Luật v2 cùng run báo 2/5 cửa sổ PSI alarm. Max PSI drift lớn nhất là 1,17 (cửa sổ 3), thấp hơn ngưỡng 2,35.
- **Run shift:**
  - cả 3 cửa sổ nằm hoàn toàn sau điểm chuyển đều có capture_trace alarm cho cả ba cột, không cửa sổ nào có drift alarm (max PSI drift 1,15-1,59);
  - cửa sổ đầu tiên (event 526-775) nằm hoàn toàn trước điểm chuyển và không alarm;
  - cửa sổ giáp điểm chuyển (event 776-1025) chỉ có 25 event P2, nên lệch tỷ lệ thiếu khoảng 0,10, dưới 0,15, và chưa báo; luật v2 (0,20) trong cùng lượt chạy cũng không báo cửa sổ này. Độ trễ phát hiện của cả hai luật là 276 event sau điểm chuyển.
- **Số event `not_flagged` mỗi cửa sổ:** 204-240 trên 250. Phần thiếu gồm event bị gắn cờ và event còn ở trạng thái `processing` lúc monitor đọc. Event `processing` bị loại khỏi kênh drift; đây là khác biệt so với mô phỏng trên máy thuê, nơi mọi event đã có state.

## Giới hạn
- **Mật độ luồng:** null liên tiếp trên V_A/V_B chỉ có mật độ 5% luồng gốc (train 80%). Dao động thời gian của luồng production thật có thể khác; khi có traffic shadow thật cần hiệu chỉnh lại.
- **Chọn biến thể trên chính V_A:** ngưỡng và biến thể chọn trên cùng tập V_A; V_B dùng để xác nhận. Các cửa sổ trong cùng run dùng chung reference, nên khoảng Wilson có thể hẹp hơn thực tế; khoảng bootstrap cụm run được báo kèm.
- **Phụ thuộc state:** biến thể `not_flagged` phụ thuộc model đang chạy. Khi registry đổi production (#132), tỷ lệ `not_flagged` thay đổi và nên chạy lại hiệu chỉnh.
- **Kích thước cố định:** ngưỡng chỉ đúng cho reference 500 và cửa sổ 250.
- **Validation đã dùng:** validation đã dùng để chọn model; ở đây chỉ dùng cho monitor không nhãn.

## Tệp
- `thresholds.v3.json`: ngưỡng đã chọn. `evaluation/monitor_live.py` tự đọc file này.
- `calibration-report.json`: toàn bộ số, gồm mọi biến thể, kênh, đợt và dose.
- `null-windows.csv`: từng cửa sổ null liên tiếp của V_A và V_B, áp ngưỡng đã chọn.
- `run-log.txt`, `rebuild-hash-check.json`: nhật ký chạy trên máy thuê.

Chi phí máy thuê khoảng 0,03 USD (1 instance CPU 0,078 USD/giờ trong khoảng 24 phút, đã hủy).
