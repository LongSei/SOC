# Kịch bản e2e có ghi hình: kết quả (08/12/2026)

Công cụ `evaluation/e2e/scenarios.py`, workflow `.github/workflows/e2e-scenarios.yml`. Hệ thống thật:
backend C, ML bundle B (`v0.2.0_f2_optimized`, `binary-review`), dashboard đã build, simulator A,
replay development 50 event. Cách đọc invariant/observation và danh sách file ghi lại: xem
`evaluation/e2e/README.md`.

| Lần chạy | Nơi chạy | Commit | Kết quả | Bằng chứng đầy đủ (video, trace, ảnh, log) |
|---|---|---|---|---|
| s1-s6, brief stub | GitHub Actions run 47977266662 | `b7bc4fb` | **53/53 invariant đạt** | artifact `e2e-scenarios-47977266662` (giữ 30 ngày); `ci/summary.md`, `ci/run.json` |
| s1g, Gemini thật | máy cục bộ, có key của nhóm, trần 10 lần gọi | `b7bc4fb` | 13/13 invariant đạt; 3/5 brief ready, 2/5 `ERR_LLM_HTTP_503` | `gemini-local/summary.md`, `gemini-local/run.json` |

Video và trace không commit (khoảng 50 MB mỗi lần chạy). Ngoài artifact CI, người chạy giữ bản sao cục bộ.

## Invariant đã kiểm (đều đạt)

- s1: alert được tạo từ simulator, brief stub ready, UI ghi rõ "MOCK / STUB", action tiếp nhận, chuyển cấp, đóng
  đổi đúng case_status, không đổi score/priority, audit đủ 3 action đúng người.
- s2: worker Gemini không có key: 50 event vẫn nhận, mọi brief `failed` với `ERR_LLM_CONFIG`, alert giữ nguyên
  và vẫn tiếp nhận được.
- s3: event thiếu feature hoặc sai kiểu bị schema A từ chối (422 `INVALID_EVENT`); event có `label` bị contract
  Pydantic của C từ chối (422, thông báo chống lộ nhãn). Không event lỗi nào được lưu. ML bundle hỏng: 10/10
  event thành alert `Unscored`, score N/A, không có Not flagged, không tạo brief job.
- s4: không token/token sai 401; reader đọc được, action 403; ingest đọc/action/tạo phiên 403; analyst gửi
  event 403; state không đổi sau các lần bị chặn; UI chặn reader và token không phải reader/analyst.
- s5: hai analyst cùng tiếp nhận: chỉ một action được ghi; thao tác trên alert đã đóng không đổi state;
  gửi hai lần: 200 rồi 409, audit một action.
- s6: kill -9 rồi khởi động lại: alert, case, brief, audit giữ nguyên; gửi lại cả replay không tạo alert mới;
  cùng ID khác payload trả 409.

## Phát hiện cần owner xem (observation, không phải lỗi invariant)

| # | Phát hiện | Bằng chứng | Owner |
|---|---|---|---|
| 1 | Khi backend trả 409 cho action (người khác đã xử lý, hoặc alert đã đóng), hộp thoại vẫn mở, không có thông báo nào trên UI; lỗi chỉ nằm trong console ("Failed to record action") | s5 `02-b-sau-khi-gui.png`, `video-analyst-b.webm` | C |
| 2 | Nút action vẫn bấm được trên alert đã closed; reader vẫn thấy nút action (chỉ bị chặn bằng `window.alert`) | s5, s4 | C |
| 3 | Brief lỗi chỉ hiện chữ "Failed", analyst không mở được brief để xem mã lỗi, dù component brief có phần hiển thị failure | s2 `01-brief-failed.png` | C/D |
| 4 | Dashboard xếp Unscored cuối (`Medium x3, Unscored x10`), khác câu "Unscored đưa lên xem trước" trong slide PR #96 | s3 `01-medium-va-unscored.png` | báo cáo |
| 5 | Retrieval profile mặc định cần corpus trong `artifacts/` không có trong repo: server với `SOC_BRIEF_WORKER=stub/gemini` không khởi động được (exit 3) nếu không đặt `D_RETRIEVAL_CONFIG` | lần chạy CI đầu của branch | D/C |
| 6 | Gemini trả 503: `gemini-3.1-flash-lite` (mặc định trong `llm/config.py`) 1/1 job lỗi; `gemini-3.5-flash-lite` 2/10 job lỗi qua 2 lần chạy. Alert luôn được giữ | `gemini-local/summary.md`, 3 lần chạy cục bộ | D |
| 7 | README gốc hướng dẫn `simulator.http_replay --limit 5` nhưng CLI không có `--limit` (đọc code, không chạy) | `simulator/http_replay.py`, `README.md` | A (simulator), người viết README |

Bundle B ở ngưỡng 0,85 gắn cờ 5/50 event của replay development; các kịch bản cần alert dùng đủ 50 event.

## Giới hạn

Kiểm thử e2e tự động, không thay user task với người thử thật và không chứng minh năng suất SOC. Replay là
fixture development lấy từ train split. Brief dùng corpus development (`llm/runtime/legacy-development.v1.json`).
Lần chạy Gemini là chạy cục bộ một lần ở commit cuối (cộng 2 lần thử trước ở commit trước), không phải benchmark LLM.
