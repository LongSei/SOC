# v1.0.0-A: monitor online v2 (chạy liên tục, reference từ luồng bình thường đầu run)

Protocol: `data/protocols/online-monitor.v2.json`, khai báo trước khi dựng cohort và trước khi chạy monitor.

## Thay đổi so với v1 (#121)
- **Nguồn feature:** v1 đo trên payload simulator sau khi đã chạy xong. v2 đọc `GET /api/v1/runs/{run_id}/events` (#120, #125) theo cursor trong lúc simulator đang gửi, nên đo đúng feature mà sản phẩm đã lưu.
- **Reference:** v1 dùng reference train trộn hai đợt ghi, nên cohort demo cũng alarm. v2 tự dựng reference từ 500 event `not_flagged` đầu run, đóng băng ngay khi đủ, và không dùng nhãn.
- **Cảnh báo tỷ lệ thiếu:** v2 so tỷ lệ thiếu của ba cột FTP/HTTP với reference, thay vì so với cửa sổ trước. Nhờ vậy dịch kéo dài vẫn tiếp tục được báo, không chỉ báo ở cửa sổ đầu tiên.
- **Alarm PSI kéo dài:** v2 thêm cờ cho trường hợp cùng một feature alarm ở hai cửa sổ liên tiếp.

## Cohort
Xem `data/fixtures/unsw-v2-monitor/README.md`. Cohort được dựng trên máy thuê từ commit `2b0cc1c`:
- dataset v2 dựng lại khớp 12/12 hash (`rebuild-hash-check.json`);
- 3 test của bộ dựng cohort chạy trên máy thuê đều qua (`cohort-build-log.txt`);
- tỷ lệ ô trống theo đợt ghi ở `missing-by-period.json`.

## Kết quả
Monitor chạy trong CI, job `monitor-v2` của workflow `online-monitor`. Kết quả A1-A4 và các số mô tả nằm trong artifact `monitor-v2-<run_id>` (`monitor-v2-report.json`, `summary.md`).

Chưa đánh giá: phần này chưa có số. Sẽ điền sau khi CI chạy trên commit của PR. Nếu không đạt, mình vẫn ghi kết quả và không đổi điều kiện.

## Giới hạn
- **Reference nhỏ:** 500 event là ước lượng có nhiễu. PSI trên cửa sổ 250 có nền khác 0 ngay cả khi không có dịch. Vì vậy số cửa sổ alarm ở run control chỉ để mô tả.
- **Control không có attack:** block control rơi đúng một đoạn không có attack. Điều này không ảnh hưởng monitor vì monitor không dùng nhãn, nhưng run này không nói gì về alert.
- **Không phải benchmark:** cohort lấy từ validation, mà validation đã dùng để chọn model và ngưỡng.
- **Không gửi cảnh báo ra ngoài:** monitor chỉ ghi report vào artifact CI. Chưa nối với Prometheus/Alertmanager; hướng nối sang nhánh `v1.0/c-monitoring-stack` ghi ở handoff.
