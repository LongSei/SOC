# Kênh capture_trace báo ở cửa sổ 1 của S12: nguyên nhân và cách sửa

Vấn đề: trong clip S12 (CI run 48550711039, job `s12`, commit `5a1dc0d` của branch tích hợp), kênh `capture_trace` của
monitor v3 báo động từ cửa sổ 1 (event 1013-1262 của phiên), trước đoạn TTL lệch (event 1500-2499). Kênh `ttl_drift`
đúng như mong đợi.

## Kết luận: lỗi kịch bản (a), không phải lỗi hiệu chỉnh (b)

S12 ghép hai fixture validation khác đợt ghi vào một run:

| Đoạn của phiên | Nguồn | Đợt ghi | Tỷ lệ thiếu ba cột FTP/HTTP |
|---|---|---|---|
| 0-999 | `unsw-v2-demo-val` | P2 (18/02/2015) | khoảng 0,87-0,99 |
| 1000-1999 | `unsw-v2-monitor/shift`, event 0-999 | P1 (22/01/2015) | 0 |
| 2000-2999 | `unsw-v2-monitor/shift`, event 1000-1999 | P2 (18/02/2015) | khoảng 0,97-1,0 |

Fixture `unsw-v2-monitor/shift` được dựng để kiểm dịch đợt ghi (README của fixture: điểm chuyển P1 sang P2 ở event 1000).
Đặt nó sau demo-val (P2) làm luồng có hai lần đổi đợt ghi: P2 sang P1 ở event 1000 và P1 sang P2 ở event 2000. Reference
của monitor là 500 event `not_flagged` đầu run, tức là lấy từ demo-val (P2). Từ event 1000, luồng là P1, mã hóa ô trống
của ba cột `ct_flw_http_mthd`, `is_ftp_login`, `ct_ftp_cmd` khác hẳn reference, nên kênh capture_trace báo. Đây là dịch
đợt ghi thật mà kịch bản tạo ra ngoài ý muốn, và kênh báo đúng; kênh không báo sai.

Kênh này không bật `soc_monitor_degraded` vì theo thiết kế của `monitor-status.v1` (#162), `degraded` bằng alarm của
kênh `ttl_drift`. Thiết kế đó đúng ở đây.

## Bằng chứng: tái hiện offline khớp từng cửa sổ của phiên

Dựng lại luồng S12 từ chính hai fixture đã commit (cùng thứ tự, tiền tố event_id, TTL -1 cho event 1500-2499). Chấm
trạng thái bằng model production DEC04 (`v0.2.0-baseline-seed-42`, ngưỡng t_R 0,617296224162088, manifest sha256
`0a74d868...`, đúng byte như ở commit `5a1dc0d`). Sau đó cho luồng qua `LiveMonitor` với ngưỡng v3 và ttl-drift.v1 đã
khóa. Không đọc nhãn, không dùng test split.

- Model gắn cờ 390 event, bằng 390 alert của phiên S12. Reference đóng ở event 762, nên cửa sổ 0 là 763-1012, như S12.
- Cờ `capture_trace`, `drift` và `ttl_drift` của cả 8 cửa sổ khớp bảng "cửa sổ monitor theo chỉ số event của phiên" trong
  `run.json` của S12, cả danh sách feature của ttl_drift.

| Cửa sổ | Event | Thiếu `ct_flw_http_mthd` | D (lệch thiếu lớn nhất) | capture_trace | ttl_drift |
|---:|---|---:|---:|---|---|
| reference | 500 event not_flagged trong 0-762 | 0,882 | - | - | - |
| 0 | 763-1012 | 0,848 | 0,044 | không | không |
| 1 | 1013-1262 | 0 | 0,972 | **có** | không |
| 2 | 1263-1512 | 0 | 0,972 | **có** | có |
| 3 | 1513-1762 | 0 | 0,972 | **có** | có |
| 4 | 1763-2012 | 0,052 | 0,920 | **có** | có |
| 5 | 2013-2262 | 1,0 | 0,118 | không | có |
| 6 | 2263-2512 | 1,0 | 0,118 | không | có |
| 7 | 2513-2762 | 0,996 | 0,114 | không | không |

Ngưỡng `missing_threshold` = 0,15 (khóa trong `evaluation/reports/v1.0.0-A-monitor-psi-recal/thresholds.v3.json`). Cửa
sổ báo đúng là các cửa sổ chứa phần P1 (event 1000-1999). Bỏ dịch TTL (`s12-as-run-no-ttl.json`), capture_trace vẫn báo
đúng các cửa sổ 1-4, còn drift và ttl_drift không báo cửa sổ nào. Vậy alarm này không do dịch TTL.

Các khả năng đã loại trừ:

- Cửa sổ thiếu event hoặc đang khởi động: mọi cửa sổ đủ 250 event, reference đủ 500 event và đóng ở event 762, đúng như
  phiên.
- Sai thứ tự: luồng dựng theo thứ tự của S12 khớp từng ranh giới cửa sổ của phiên.
- Reference sai model (bundle cũ thay vì DEC04): D của capture_trace không phụ thuộc model, trừ việc chọn event nào vào
  reference. Bỏ qua trạng thái (coi mọi event là not_flagged, reference là event 0-499), cửa sổ chứa event 1000-1249 vẫn có
  D = 0,984.
- Cột thiếu hoặc đổi kiểu, trường bị ghi đè: ô trống là `null` ngay trong fixture; S12 chỉ sửa `sttl`/`dttl`.
- Hiệu chỉnh (b): ở các cửa sổ cùng đợt với reference, D không quá 0,118 (dưới 0,15). Vì vậy không cần protocol mới hay
  ngưỡng mới. Không chỉnh ngưỡng nào theo phiên S12.

Về DEC04 (#132): capture_trace không cần hiệu chỉnh lại vì vấn đề này. Ghi chú riêng: ngưỡng v3 được chọn với trạng thái
từ model cũ (`ml/bundle`, ngưỡng 0,85). Biến thể drift `not_flagged/global` vì vậy gắn với model đó. Việc này không
thuộc phạm vi sửa ở đây.

## Thay đổi

- `evaluation/monitor_stream_check.py` (mới): kiểm luồng trước khi phát. Với luồng đã ghép, công cụ tính D của
  capture_trace theo đúng luật cửa sổ của `LiveMonitor`, ngưỡng đọc từ file đã khóa. `ok` sai khi có alarm ngoài các đoạn
  khai báo là cố ý đổi mã hóa. Không có trạng thái thì coi mọi event là not_flagged. CLI có thêm chế độ tái hiện monitor
  với trạng thái do một bundle chấm (dùng cho bảng trên).
- `tests/evaluation/test_monitor_stream_check.py` (mới): hồi quy. Luồng S12 (demo-val rồi monitor-shift) bị chặn, cửa sổ
  hỏng đầu tiên bắt đầu ở event 1000 và có D >= 0,85. Luồng cùng đợt thì sạch. Kết quả trùng `LiveMonitor`. Ngưỡng bằng
  giá trị đã khóa.
- Không đổi protocol, file ngưỡng, `monitor_live`, `monitor_status` hay cách chấm cửa sổ.

## Luồng cùng đợt đề xuất cho S12 (kiểm offline, cùng cách tái hiện)

| File | Thành phần | Alert (model) | capture_trace | drift | ttl_drift |
|---|---|---:|---|---|---|
| `same-period-ttl.json` | demo-val, shift[1000:2000], demo-val lặp lại; TTL -1 ở 1500-2499 | 674 | không cửa sổ nào | 3-6 | 2-6 |
| `same-period-no-ttl.json` | như trên, không dịch TTL | 688 | không | không | không |
| `same-period-chronological-no-ttl.json` | shift[1000:2000] rồi demo-val (2.000 event) | 402 | không | 2 | 3 (`psi_dttl`) |

Luồng `demo-val, shift[1000:2000], demo-val` giữ 3.000 event, đoạn lỗi 300-399 và đoạn TTL 1500-2499. Không dịch TTL thì
không kênh nào báo. Có dịch TTL thì ttl_drift báo từ cửa sổ 2 (cửa sổ này chứa event 1500-1512, như S12) và hết báo ở cửa
sổ 7. Phần cuối là demo-val lặp lại với tiền tố mới, nên feature trùng phần đầu; đây là giới hạn của bản xem trước, không
phải dữ liệu mới. Luồng theo thời gian (shift P2 rồi demo-val, cách nhau khoảng 4,7 giờ trong P2) vẫn có drift ở cửa sổ 2
và ttl_drift ở cửa sổ 3 dù không có dịch tiêm. Số này chỉ để mô tả (một luồng). Nó không đủ để kết luận về tỷ lệ báo giả
của hai kênh, và không dùng cho S12.

## Cách cập nhật S12 trên branch tích hợp sau khi merge

PR này không sửa branch tích hợp. Sau khi merge, người giữ S12 làm như sau:

1. Trong `evaluation/e2e/s12.py`, đổi `SOURCES` thành ba lát cùng đợt P2: demo-val (`dv`), `unsw-v2-monitor/shift`
   event 1000-1999 (`ms`), demo-val lặp lại (`dv2`). `build_session_replay` cắt lát sau `load_replay` và ghi lát vào
   `sources[].slice`.
2. Trước khi ghi replay, gọi `monitor_stream_check.capture_trace_preflight([e["features"] for e in events])`. Dừng kịch
   bản nếu `ok` sai, và ghi kết quả vào observation.
3. Thêm bất biến "kênh capture_trace không báo ở cửa sổ nào" (dịch TTL không đụng ba cột FTP/HTTP). Sửa docstring và
   ghi chú "demo-val (1.000) rồi monitor-shift (2.000)" cho khớp luồng mới.
4. Chạy lại job `s12`. Kỳ vọng theo bảng trên: alert khoảng 674, capture_trace 0 cửa sổ, ttl_drift báo từ cửa sổ 2. Kết
   quả CI là kiểm độc lập; nếu khác bảng trên thì ghi lại, không chỉnh ngưỡng.

Tái hiện (từ root repo; `BUNDLE` là thư mục bundle DEC04 đúng byte như manifest; trên base của PR này hai file JSON của
bundle khác ký tự xuống dòng nên adapter từ chối checksum, cần lấy bundle từ base đã sửa):

    python -m evaluation.monitor_stream_check \
        --source data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl \
        --source data/fixtures/unsw-v2-monitor/shift/runtime/replay.jsonl \
        --ttl-segment 1500 2500 --bundle BUNDLE --threshold 0.617296224162088 \
        --output evaluation/reports/v1.0.0-A-monitor-capture-trace-fix/s12-as-run.json

## Giới hạn

- Fixture validation đã dùng để chọn model và ngưỡng model. Ở đây chỉ dùng cho monitor không nhãn, không phải benchmark.
- Tái hiện offline gửi feature trực tiếp vào `LiveMonitor`, không qua backend. Khớp từng cửa sổ với phiên CI cho thấy
  backend không làm đổi các cột liên quan, nhưng đó không phải kiểm thử backend.
- Kiểm trước khi phát không có trạng thái thì ranh giới cửa sổ lệch so với phiên thật. Kiểm này để bắt lỗi ghép nguồn
  (D khoảng 0,9), không thay cho monitor chạy thật.
