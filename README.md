# Ảnh chụp UI cho các PR (branch mồ côi, chỉ chứa ảnh)

Branch này chỉ giữ ảnh PNG để nhúng vào comment PR, không merge vào `main`, không chứa code.

- `screenshots/pr-<số>/*.png`: ảnh của PR tương ứng, viewport 1440x900 hoặc ảnh chụp phần tử.
- Dữ liệu: 300 event đầu của fixture validation `data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl`
  (commit `1088df3`), gửi qua API ingest vào backend chạy local (SQLite tạm, bundle ML `ml/bundle`,
  policy `binary-review`, `D_RETRIEVAL_CONFIG=llm/runtime/legacy-development.v1.json`).
- Brief: worker `stub` (generator tất định, không gọi LLM) hoặc `mock` của C. Ảnh "LLM lỗi" dùng worker
  `gemini` với key trống (lỗi cấu hình `ERR_LLM_CONFIG`, không gọi mạng).
- Ảnh có tên `fixture-test` của PR #137 lấy từ test Playwright của chính PR
  (`tests/llm/test_brief_claim_sources_ui.py`), dữ liệu API tổng hợp của test, không phải backend thật.
- Không train, không benchmark. Commit của từng PR đã chụp ghi trong comment PR.
- Ảnh có tên `ghep` hoặc `ban-xem-truoc` của PR #137 dựng từ cây merge thử cục bộ của #145 và #137 (không push),
  để xem giao diện sau khi cả hai merge. Ảnh "bản xem trước" còn thêm 2 dòng nối tạm (chưa có trên branch nào),
  ghi rõ trong caption. Trạng thái pending được đặt thủ công trong DB SQLite tạm.
- Ảnh `10-12` của PR #145 và `11-12` của PR #137 (toast brief lỗi, nút "Xem chi tiết flow" trong panel lỗi có
  BriefResult) chụp trên cây merge thử cục bộ của #145 (`98470d8`) và #137 (`836e7b8`), không push; backend
  local, worker `gemini` key trống (`ERR_LLM_CONFIG`), event gửi vào sau khi đã mở trang.
