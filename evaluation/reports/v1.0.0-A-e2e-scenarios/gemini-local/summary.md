# Kịch bản e2e có ghi hình

- Commit: `b7bc4fbe2433597b9c250132876c0f1489121ee5`; chạy 2026-12-08T03:14:50+00:00 đến 2026-12-08T03:15:25+00:00 (UTC).
- CI run: không chạy trên CI.
- Playwright 1.55.0, Python 3.11.15; replay `data/fixtures/unsw-v2-development/runtime/replay.jsonl` (50 event).
- Server dùng ML bundle thật của B (`binary-review`), brief stub xác định trừ khi ghi khác. Token sinh ngẫu nhiên mỗi lần chạy và được che trong log.
- Retrieval profile `llm/runtime/legacy-development.v1.json` (corpus development trong repo, không phải corpus PDF đã review).

| Kịch bản | Nội dung | Invariant đạt | Lỗi chạy | Video |
|---|---|---:|---|---|
| s1g | Như S1 nhưng brief do LLM Gemini thật sinh | 13/13 | - | `video-analyst-a.webm` |

## s1g: Như S1 nhưng brief do LLM Gemini thật sinh

- Invariant: 13/13 đạt.
- Quan sát: /ready của server main: `{"ready_status": 200, "ready": {"ready": true, "checks": {"database_writable": true, "event_schema_loaded": true, "credentials_configured": true, "ml_adapter_loaded": true, "brief_workers_running": true}}}`
- Quan sát: trạng thái brief sau khi chờ: `{"failed": 2, "ready": 3}`
- Quan sát: brief: model/prompt/corpus: `{"status": "success", "model_version": "gemini-3.5-flash-lite", "prompt_version": "source-brief-v8", "corpus_version": "dev-sha256:bc2579d23461ea68698eb40d71185a2407f55ab3242f140f880f7cf7ed373419", "error_code": null}`
- Quan sát: brief Gemini lỗi theo mã: `{"ERR_LLM_HTTP_503": 2}`
- Lỗi console (1): `["Failed to load resource: the server responded with a status of 401 (Unauthorized)"]`

## Giới hạn

- Kiểm thử e2e tự động, không thay user task với người thử thật và không chứng minh năng suất SOC.
- Replay là fixture development 50 event lấy từ train split, không phải benchmark.
- Trace Playwright có thể chứa cookie phiên của token tạm; token chỉ hợp lệ với server tạm đã tắt.
