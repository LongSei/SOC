# Kịch bản e2e có ghi hình

- Commit: `b7bc4fbe2433597b9c250132876c0f1489121ee5`; chạy 2026-12-08T03:15:50+00:00 đến 2026-12-08T03:17:06+00:00 (UTC).
- CI run: https://github.com/LongSei/SOC/actions/runs/47977266662.
- Playwright 1.55.0, Python 3.11.15; replay `data/fixtures/unsw-v2-development/runtime/replay.jsonl` (50 event).
- Server dùng ML bundle thật của B (`binary-review`), brief stub xác định trừ khi ghi khác. Token sinh ngẫu nhiên mỗi lần chạy và được che trong log.
- Retrieval profile `llm/runtime/legacy-development.v1.json` (corpus development trong repo, không phải corpus PDF đã review).

| Kịch bản | Nội dung | Invariant đạt | Lỗi chạy | Video |
|---|---|---:|---|---|
| s1 | Analyst xử lý một alert từ đầu đến cuối (brief stub) | 12/12 | - | `video-analyst-a.webm` |
| s2 | LLM lỗi: alert vẫn được giữ và vẫn xử lý được | 6/6 | - | `video-analyst-a.webm` |
| s3 | Event lỗi và ML không chạy: không bao giờ thành Normal | 7/7 | - | `video-analyst-a.webm` |
| s4 | Phân quyền: reader, ingest, không token, token sai | 14/14 | - | `video-dang-nhap.webm`, `video-reader.webm` |
| s5 | Hai analyst cùng thao tác, thao tác sai trạng thái, bấm hai lần | 6/6 | - | `video-analyst-a.webm`, `video-analyst-b.webm` |
| s6 | Server sập rồi khởi động lại: dữ liệu còn nguyên, gửi lại không nhân đôi | 8/8 | - | `video-analyst-a.webm` |

## s1: Analyst xử lý một alert từ đầu đến cuối (brief stub)

- Invariant: 12/12 đạt.
- Quan sát: /ready của server main: `{"ready_status": 200, "ready": {"ready": true, "checks": {"database_writable": true, "event_schema_loaded": true, "credentials_configured": true, "ml_adapter_loaded": true, "brief_workers_running": true}}}`
- Quan sát: simulator: alert_returned / ack_only (Not flagged): `[5, 45]`
- Quan sát: trạng thái brief sau khi chờ: `{"ready": 5}`
- Quan sát: brief: model/prompt/corpus: `{"status": "success", "model_version": "c-deterministic-stub-v1", "prompt_version": "source-brief-v8", "corpus_version": "dev-sha256:bc2579d23461ea68698eb40d71185a2407f55ab3242f140f880f7cf7ed373419", "error_code": null}`
- Lỗi console (1): `["Failed to load resource: the server responded with a status of 401 (Unauthorized)"]`

## s2: LLM lỗi: alert vẫn được giữ và vẫn xử lý được

- Invariant: 6/6 đạt.
- Quan sát: /ready của server llm-loi: `{"ready_status": 200, "ready": {"ready": true, "checks": {"database_writable": true, "event_schema_loaded": true, "credentials_configured": true, "ml_adapter_loaded": true, "brief_workers_running": true}}}`
- Quan sát: UI có nút mở brief lỗi để xem mã lỗi không: `không: hàng chỉ ghi 'Failed', analyst không xem được mã lỗi trên UI`
- Lỗi console (1): `["Failed to load resource: the server responded with a status of 401 (Unauthorized)"]`

## s3: Event lỗi và ML không chạy: không bao giờ thành Normal

- Invariant: 7/7 đạt.
- Quan sát: /ready của server main: `{"ready_status": 200, "ready": {"ready": true, "checks": {"database_writable": true, "event_schema_loaded": true, "credentials_configured": true, "ml_adapter_loaded": true, "brief_workers_running": true}}}`
- Quan sát: /ready của server ml-hong: `{"ready_status": 503, "ready": {"ready": false, "checks": {"database_writable": true, "event_schema_loaded": true, "credentials_configured": true, "ml_adapter_loaded": false, "brief_workers_running": true}}}`
- Quan sát: thứ tự priority trên dashboard (mặc định): `Medium x3, Unscored x10`
- Quan sát: thứ tự sort của API/DB: `Critical > High > Medium > Low > Unscored (db.py): Unscored nằm cuối`
- Lỗi console (1): `["Failed to load resource: the server responded with a status of 401 (Unauthorized)"]`

## s4: Phân quyền: reader, ingest, không token, token sai

- Invariant: 14/14 đạt.
- Quan sát: /ready của server main: `{"ready_status": 200, "ready": {"ready": true, "checks": {"database_writable": true, "event_schema_loaded": true, "credentials_configured": true, "ml_adapter_loaded": true, "brief_workers_running": true}}}`
- Quan sát: thông báo trình duyệt khi reader bấm action: `["Tài khoản reader không thực hiện action được."]`
- Quan sát: nút 'Gửi Test Event' bị khóa khi backend chạy luồng thật: `true`
- Hộp thoại trình duyệt: ['Tài khoản reader không thực hiện action được.']
- Lỗi console (4): `["Failed to load resource: the server responded with a status of 401 (Unauthorized)", "Failed to load resource: the server responded with a status of 401 (Unauthorized)", "Failed to load resource: the server responded with a status of 401 (Unauthorized)"]`

## s5: Hai analyst cùng thao tác, thao tác sai trạng thái, bấm hai lần

- Invariant: 6/6 đạt.
- Quan sát: /ready của server main: `{"ready_status": 200, "ready": {"ready": true, "checks": {"database_writable": true, "event_schema_loaded": true, "credentials_configured": true, "ml_adapter_loaded": true, "brief_workers_running": true}}}`
- Quan sát: B gửi sau A (backend 409): hộp thoại còn mở: `true`
- Quan sát: B gửi sau A: lỗi trong console, không có thông báo trên UI: `["Failed to load resource: the server responded with a status of 409 (Conflict)", "Failed to record action"]`
- Quan sát: UI vẫn cho mở action 'Xác nhận' trên alert đã closed: `true`
- Lỗi console (6): `["Failed to load resource: the server responded with a status of 401 (Unauthorized)", "Failed to load resource: the server responded with a status of 401 (Unauthorized)", "Failed to load resource: the server responded with a status of 409 (Conflict)"]`

## s6: Server sập rồi khởi động lại: dữ liệu còn nguyên, gửi lại không nhân đôi

- Invariant: 8/8 đạt.
- Quan sát: /ready của server main: `{"ready_status": 200, "ready": {"ready": true, "checks": {"database_writable": true, "event_schema_loaded": true, "credentials_configured": true, "ml_adapter_loaded": true, "brief_workers_running": true}}}`
- Quan sát: không kiểm trong kịch bản này: `worker chết giữa lúc đang lease brief job (C đã có app/backend/reports/v0.3.0-C-durable-queue/e2e_restart.sh)`
- Lỗi console (1): `["Failed to load resource: the server responded with a status of 401 (Unauthorized)"]`

## Giới hạn

- Kiểm thử e2e tự động, không thay user task với người thử thật và không chứng minh năng suất SOC.
- Replay là fixture development 50 event lấy từ train split, không phải benchmark.
- Trace Playwright có thể chứa cookie phiên của token tạm; token chỉ hợp lệ với server tạm đã tắt.
