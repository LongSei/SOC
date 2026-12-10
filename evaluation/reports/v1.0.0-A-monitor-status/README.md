# v1.0.0-A: file trạng thái monitor-status.v1 cho dashboard

Monitor theo lô (`evaluation/monitor_live.py`) trước đây chỉ ghi report JSON lớn. PR này thêm một file trạng thái nhỏ,
ổn định, để dashboard của C đọc. Không đổi protocol, ngưỡng hay cách chấm cửa sổ.

## File và lệnh

- Schema: `evaluation/schemas/monitor-status.v1.schema.json` (JSON Schema 2020-12).
- Code: `evaluation/monitor_status.py`: dựng trạng thái, kiểm schema, kiểm nội dung cấm, ghi nguyên tử.
- `monitor_live` ghi `status/monitor-status.<run>.json` cho mỗi run, ngay sau report.
- Workflow `online-monitor` (job `monitor-v2`) kiểm các file này và upload artifact `monitor-status-<run_id>`.
- Xuất lại từ report đã có:

```sh
python -m evaluation.monitor_status --report OUT/monitor-v2-report.json --run control --output monitor-status.json
```

## Nội dung

| Trường | Ý nghĩa |
|---|---|
| `run_finished_at` | lúc run kết thúc, UTC `YYYY-MM-DDTHH:MM:SSZ` |
| `monitor_protocol` | protocol của monitor (id + sha256) |
| `model` | `model_version` và sha256 của `manifest.json` bundle production, ghi lúc chạy; report cũ không có thì để null |
| `windows_evaluated` | số cửa sổ 250 event đã chấm trong run |
| `channels.drift` | v3: PSI lớn nhất trên event not_flagged, ngưỡng khóa 2,35 |
| `channels.capture_trace` | v3: lệch tỷ lệ thiếu lớn nhất của ba cột FTP/HTTP, ngưỡng 0,15 |
| `channels.ttl_drift` | ttl-drift.v1: năm đặc trưng đang bật và ngưỡng; `hi_ttl_share` tắt theo file ngưỡng |
| `degraded` | bằng `channels.ttl_drift.alarm`; null khi kênh ttl_drift không có |

Quy ước:

- `alarm` của kênh là alarm của **cửa sổ cuối** đã chấm. `alarm_windows` đếm số cửa sổ alarm trong cả run.
- Kênh thiếu file ngưỡng hoặc chưa có cửa sổ nào được chấm thì ghi `available: false` kèm lý do. Không ghi số 0 thay
  cho "chưa đo".
- Thống kê không đủ dữ liệu (ví dụ `flagged_in_support` khi ít hơn 10 event flagged) có `value: null`.
- Không có nhãn, `attack_cat`, score hay tỷ lệ dạng phần trăm. Validator chặn các tên trường và giá trị này, chặn cả
  ký hiệu `%`. Trường số cửa sổ đặt là `windows_evaluated` để không chứa chuỗi "score".
- Ghi nguyên tử: file tạm cùng thư mục, fsync, `os.replace`, quyền 0644. Ghi lỗi thì file cũ giữ nguyên.

## Ví dụ từ CI

Thư mục `examples/` gồm ba file xuất từ report của CI run 48497719261 (commit `a9c60df`, job `monitor-v2`).
`run_finished_at` lấy theo giờ job kết thúc. Report này chưa ghi hash bundle nên `bundle_manifest_sha256` là null.

| Run | Cửa sổ | drift | capture_trace | ttl_drift | degraded |
|---|---:|---|---|---|---|
| control | 5 | không (PSI max 1,67) | không | không | false |
| shift (bytes/FTP-HTTP) | 5 | không | có (4/5 cửa sổ) | không | false |
| ttl_shift (sttl/dttl -1) | 5 | có (3/5) | không | có (4/5) | true |

Các cohort CI trộn V_A và V_B, nên bảng chỉ mô tả, không phải bằng chứng hiệu chỉnh (xem README của
`v1.0.0-A-monitor-psi-recal` và `v1.0.0-A-monitor-ttl-drift`).

## Giới hạn

- File phản ánh lần chạy theo lô gần nhất, không phải giám sát liên tục. Dashboard phải hiện tuổi của lần chạy.
- `online_pipeline.py` (nhánh có shadow) không xuất file này. Theo quyết định của người dùng, shadow không đưa lên
  dashboard.
