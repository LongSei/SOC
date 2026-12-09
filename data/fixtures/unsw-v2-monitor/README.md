# Cohort cho monitor online v2

Dựng bằng `python -m simulator.build_monitor_cohorts` trên máy thuê (dataset v2 dựng lại từ raw, 12/12 hash khớp `split_manifest`), theo luật khai báo trước trong `data/protocols/online-monitor.v2.json`. Bằng chứng dựng nằm ở `evaluation/reports/v1.0.0-A-monitor-v2/`.

- Nguồn: validation (không dùng test), sắp theo `(stime, record_id)`. P1 là đợt 22/01/2015, P2 là đợt 17-18/02/2015.
- `control/`: run `monitor-control`, 2.000 event liên tiếp ở giữa P1 (vị trí 50.178 trong 102.357 event P1). Block này không có attack.
- `shift/`: run `monitor-shift`, 1.000 event đầu block P1 rồi 1.000 event liên tiếp ở giữa P2 (vị trí 51.292 trong 103.584). Điểm chuyển ở event index 1000 (event thứ 1.001). Có 76 attack, tất cả nằm trong phần P2.
- Không dùng nhãn để chọn block. Nhãn và đợt chỉ ghi trong `evaluator/ground_truth.csv`; monitor không đọc file này.
- Tỷ lệ ô trống của ba cột FTP/HTTP (`missing-by-period.json`): P1 là 0 ở cả ba cột; P2 là 0,999 (`ct_flw_http_mthd`) và 0,981 (`is_ftp_login`, `ct_ftp_cmd`). Đây là kiểu dịch mã hóa ô trống theo đợt đã thấy ở #115 và #126.

Không phải benchmark. Validation đã dùng để chọn model và ngưỡng; cohort này chỉ để kiểm monitor không nhãn.
