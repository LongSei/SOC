# Nhánh giám sát online và shadow (08/12/2026)

Protocol khai báo trước: `data/protocols/online-monitor.v1.json`. Công cụ: `evaluation/online_monitor.py`
(monitor, parity, shadow, evaluator tách nhãn) và `evaluation/online_pipeline.py` (dựng sản phẩm, gửi cohort, đo
từ bên ngoài). Workflow: `.github/workflows/online-monitor.yml`. Kết quả dưới đây là run CI `48046224061` ở commit
`dfe24b4` (`ci-48046224061/`). Server log thô chỉ có trong artifact của run, không commit.

## Cách nối vào sản phẩm

Hai nhánh chạy bên cạnh, chỉ đọc, không đổi alert, priority, brief hay model đang chạy:

```
Simulator -> POST /api/v1/events -> ML đang chạy -> policy -> Alert -> brief (stub) -> UI
     |                                   |
     |  payload đã gửi + run_report      |  GET /runs/{run}/events/{id}, /alerts, /audit, /metrics (reader)
     v                                   v
  monitor: drift / chất lượng dữ liệu / KPI      shadow: chấm lại bằng bundle đang chạy (parity)
                                                         và bằng candidate (chỉ ghi điểm)
                       evaluator (đọc nhãn riêng, chỉ cohort demo)
```

Event trace không trả feature thô, nên feature lấy từ payload đã gửi và được nhận (khớp `payload_sha256`).
Để chạy cho mọi event ngoài demo, cần C thêm API đọc event theo run (đã đề xuất qua issue).

## Kết quả (CI 48046224061)

Model đang chạy `v0.2.0_f2_optimized` (ngưỡng 0,85). Candidate `v0.2.0-baseline-seed-42`, ngưỡng t_R 0,617296 chọn
trên validation; bundle lấy từ commit `40b792c` của #116 vì bản trên main lệch byte so với manifest bundle.

| | Cohort demo | Cohort shifted |
|---|---:|---:|
| Gửi / nhận | 1000 / 1000 | 1000 / 1000 |
| Alert (Medium) / Unscored | 277 / 0 | 286 / 0 |
| Brief ready / failed | 277 / 0 | 286 / 0 |
| Parity: event so / chênh score lớn nhất / lệch binary | 1000 / 0,0 / 0 | 1000 / 0,0 / 0 |
| Shadow: production gắn cờ / candidate gắn cờ | 277 / 286 | 286 / 286 |
| Shadow: đồng thuận / Spearman score | 99,1% / 0,986 | 100% / 0,973 |
| Cửa sổ 250 event báo alarm | 4/4 | 4/4 |

Evaluator trên cohort demo (nhãn, chỉ mô tả vì validation đã dùng chọn model/ngưỡng; 263 attack/1.000):

| | TP | FP | FN | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| Production đã phục vụ | 262 | 15 | 1 | 0,946 | 0,996 |
| Candidate (shadow) | 263 | 23 | 0 | 0,920 | 1,000 |

Acceptance khai báo trước: cả 3 đạt (shifted alarm trên cả 4 cột bị nhân ở mọi cửa sổ; parity đạt hai cohort;
không event nào ML lỗi mà ra Not flagged).

## Đọc kết quả và giới hạn

- **Parity là bằng chứng cho #31:** 2.000 event, score sản phẩm lưu trùng tuyệt đối với score chấm lại ngoài sản
  phẩm bằng cùng bundle. Chỉ cho bundle `ml/bundle` và payload của hai cohort này.
- **Shadow cho thấy candidate gắn cờ thêm 9 event ở cohort demo** (thêm 1 TP, 8 FP). Đây là đúng loại thông tin để B
  quyết định đổi model, nhưng không đủ để đổi: một cohort 1.000 event lấy từ validation.
- **Cohort shifted đổi 9 dự đoán của model đang chạy** (277 lên 286) dù chỉ nhân 4 cột byte/load: model nhạy với
  thang đo byte. Candidate gắn cờ 286 ở cả hai cohort.
- **Giới hạn lớn: cohort demo tự nó đã alarm so với train** ở cả 4 cửa sổ (proto, state, dpkts...). Cửa sổ 250 event
  này nhiều tấn công (26,3%) và thuộc giai đoạn ghi 18/02, nên khác train thật. Vì vậy acceptance "shifted alarm" là
  bằng chứng yếu; bảng so PSI 4 cột bị nhân (demo 0,06-1,09 so với shifted 1,14-4,54, trong `summary.md`) mới cho
  thấy monitor phân biệt được. Không đổi ngưỡng sau khi xem. Hướng cho v2 của protocol: reference từ chính luồng
  bình thường gần đây (cửa sổ đầu hoặc baseline đã duyệt) thay vì train, khai báo trước rồi đánh giá trên cohort mới.
- 3 cột hay thiếu bị bỏ qua ở mọi cửa sổ vì dưới 100 giá trị quan sát (đúng luật; cohort thuộc giai đoạn 18/02).
- KPI thao tác (thời gian tới hành động đầu, tỷ lệ FP) đến từ analyst giả lập (30 acknowledge, 5 false_positive),
  chỉ chứng minh đường đo chạy được, không phải số đo analyst.
- Brief dùng worker stub nên tỷ lệ brief lỗi 0 không nói gì về LLM thật.
