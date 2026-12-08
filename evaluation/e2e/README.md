# Kịch bản e2e có ghi hình (v1.0.0-A)

`python -m evaluation.e2e.scenarios` chạy các case study trên hệ thống thật: backend C (uvicorn,
SQLite riêng cho từng kịch bản), ML bundle B (`SOC_ML_ADAPTER=bundle`, `binary-review`), dashboard
React đã build và simulator A. Playwright điều khiển trình duyệt như analyst, ghi lại toàn bộ.

Chạy trên GitHub Actions (`.github/workflows/e2e-scenarios.yml`), không cần máy riêng. Kết quả nằm
trong artifact `e2e-scenarios-<run id>` của run, không commit vào repo (video/trace nặng).

## Kịch bản

| ID | Case study | Kiểm chính (invariant) |
|---|---|---|
| s1 | Simulator gửi 50 event, analyst mở flow, đọc brief, tiếp nhận, chuyển cấp, đóng | alert có brief; UI ghi rõ brief stub; action không đổi score/priority; audit đủ 3 action đúng người |
| s1g | Như s1, brief do Gemini thật sinh (chỉ chạy khi bật, có trần số lần gọi) | brief có `model_version` gemini-*, UI ghi nguồn Gemini |
| s2 | Worker brief Gemini không có key | mọi brief `failed` với `ERR_LLM_CONFIG`, alert giữ nguyên và vẫn tiếp nhận được |
| s3 | Event sai schema, có `label`, sai kiểu; sau đó ML bundle hỏng | event lỗi bị từ chối 422 (schema A hoặc contract C) và không lưu; ML hỏng thì mọi event thành alert `Unscored`, không có Not flagged; UI hiện score N/A |
| s4 | Không token, token sai, reader, ingest, analyst gửi event | 401/403 đúng theo vai trò ở backend; state không đổi; UI chặn reader và token không phải reader/analyst |
| s5 | Hai analyst cùng tiếp nhận một alert; thao tác trên alert đã đóng; bấm hai lần | chỉ một action được ghi; alert đã đóng không đổi; lần hai trả 409 |
| s6 | Kill -9 server rồi khởi động lại, gửi lại toàn bộ replay, gửi event trùng ID khác payload | alert, case, brief, audit còn nguyên; gửi lại không tạo alert mới; 409 khi khác payload |

Ngoài invariant, mỗi kịch bản ghi `observation`: hành vi UI thấy được (ví dụ hộp thoại có báo lỗi
khi backend trả 409 không, thứ tự Unscored trên dashboard). Observation không chấm đạt/không đạt.

## Mỗi kịch bản ghi lại

- `video-<người dùng>.webm`: video màn hình từng người dùng (thao tác chậm 250 ms để dễ xem).
- `trace-<người dùng>.zip`: Playwright trace (DOM, network, console theo từng bước). Mở bằng
  `npx playwright show-trace trace-analyst-a.zip` hoặc trace.playwright.dev.
- `NN-*.png`: ảnh chụp ở các bước chính.
- `api-log.jsonl`: mọi request/response API do kịch bản gọi (token đã che).
- `server-*.log`: log server (token đã che); `server-profiles.json`: biến môi trường `SOC_*` đã dùng.
- `simulator*/`: report và attempts của simulator A.
- `state-*.json`, `state/soc.db`: trạng thái alert/audit sau khi chạy.
- `scenario.json`: bước, invariant, observation, hộp thoại và lỗi console.
- Cấp run: `run.json`, `summary.md` (cũng hiện trong trang tóm tắt của run trên GitHub).

Exit code 1 nếu có invariant không đạt; report vẫn được ghi đủ.

## Brief LLM thật (s1g)

Job `llm-real` chỉ chạy khi bấm tay workflow (`llm_real`) hoặc push lên branch `e2e/llm-real-run`,
và cần secret `GEMINI_API_KEY` do người có quyền tự thêm (`gh secret set GEMINI_API_KEY`). Gửi 20 event
đầu của replay, trần `SOC_LLM_MAX_CALLS` mặc định 6. Không chạy trong mỗi push.

## Giới hạn

- Kiểm thử e2e tự động, **không thay user task với người thử thật** (`docs/evaluation.md`) và không
  chứng minh năng suất SOC.
- Replay là fixture development 50 event lấy từ train split, không phải benchmark.
- Brief (stub và Gemini) dùng retrieval profile `llm/runtime/legacy-development.v1.json` với corpus
  development trong repo, vì corpus PDF đã review nằm ở `artifacts/` không được commit.
- Token sinh ngẫu nhiên mỗi lần chạy, chỉ hợp lệ với server tạm; log do công cụ ghi đã che token.
  Trace Playwright có thể chứa cookie phiên của token tạm này.
- Không kiểm worker chết giữa lúc đang lease brief job; C đã có
  `app/backend/reports/v0.3.0-C-durable-queue/e2e_restart.sh` cho phần đó.
