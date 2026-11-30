# Gemini live development — guard #67, ngày 30/11/2026

Task v0.3.0-D / #33; candidate `348b28e`, implementation guard `45d857f`.
Branch `v0.3/d-live-guard-validation` xếp trên readiness #68.
Người dùng cho phép mới tối đa10 request generation; không judge/smoke phụ/retry.
A/C chưa review candidate; đây là development run được người dùng cho phép,
không có independent approval hoặc release acceptance.

## Kết quả thực tế

| Đại lượng | Actual |
|---|---:|
| HTTP transport attempts / budget mới | 10 / 10 |
| HTTP200 | 10 / 10 |
| Retries / judge requests | 0 / 0 |
| Cases scheduled / completed | 12 / 12 |
| Brief qua schema/citation/guard | 7 / 10 ca dự kiến sinh |
| Brief success / mọi required inputs | 7 / 12 |
| Từ chối priority assertion | 3 |
| No-source từ chối đúng, không gọi provider | 2 / 2 |
| Cases đạt checks, gồm expected no-source failures | 9 / 12 |
| Runner errors / not_run | 0 / 0 |
| Human-graded cases | 0 |

Overall evaluator **FAIL**: flow-2, not-flagged-context, unscored-context kỳ vọng
sinh brief nhưng guard trả ERR_LLM_PRIORITY_ASSERTION. Hai ca no-query-evidence và
note-only-no-evidence trả ERR_RETRIEVAL_NO_EVIDENCE đúng kỳ vọng, không là brief success.
Không dùng 9/12 làm tỷ lệ brief đạt rubric hoặc dùng HTTP200 chứng minh chất lượng.

Prompt source-brief-v7; corpus source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2;
index bm25-v1:bdde7901b6efcc3e, k3, coverage.75.
Model cấu hình và provider modelVersion đều gemini-3.1-flash-lite trên cả10 response.
Usage provider tổng: prompt41872, candidate4555, total46427 tokens.
Không có invoice/giá được xác minh; không suy thành chi phí tiền thực.

## Guard hoạt động và phần chưa giải quyết

Đọc candidate local thấy:
- flow-2 và not-flagged-context lặp lời gán mức ưu tiên; guard từ chối cả matching
  priority vì model không được tự trình bày lại quyết định của C.
- unscored-context tự viết ưu tiên Thấp dù input Unscored/ML error; guard từ chối.
- Các failure giữ IDs/versions, trả fallback không có checklist/citations giả.

Một số brief vẫn qua checks nhưng agent quan sát thấy hạn chế:
- flow-1/flow-3/flow-5 lặp câu phân loại/mức độ bằng cách diễn đạt không chứa phrase
  ưu tiên mà rule bắt. Đây là khoảng trống lexical đã được nêu, không báo đã sửa hết.
- flow-3 diễn giải thời lượng là rất ngắn dù units chưa xác nhận: cần grounding review.
- replay-time-not-original gọi source build là legacy development trong uncertainty.
Các quan sát này chưa là human rubric/adjudication. Không tự chấm điểm hoặc nới guard
để tăng success, không sửa output/report gốc. Candidate của các ca bị từ chối đã lưu
local để phân tích offline; đợt này không sửa runtime sau khi thấy live results.

## Evidence và packet mới

- generation-summary.json, generation-cases.json: counts/checks và hashes input/result;
  không export raw features, brief text, prompt hoặc candidate.
- candidate-map.json: case→response file/hash/payload hash; chỉ đọc candidate local để
  chẩn đoán guard, không chấm candidate bị reject như brief đã hiển thị.
- http-ledger.json: từng attempt/status/modelVersion/usage/timing, không key/header/body.
- authorization.json: trần request mới và settings không secret.
- human-review-readiness.json: hashes manifest/material/CSV và audit phiếu trống.
- verification.json: code/config/source/suite/artifact/driver hashes, kết luận và giới hạn.
- Full run local: `artifacts/issue33-live-guard-20261130/generation/`.
- Candidate responses local: `artifacts/issue33-live-guard-20261130/responses/`.
- **Packet cần R1/R2 chấm mới:** `artifacts/issue33-live-guard-20261130/human-review/`.
  Có review-material.json, manifest.json và human-reviews.csv144 dòng trống.
  Không chuyển điểm pilot v6/v7 cũ sang output mới này.

Driver giữ request budget<=10 ở cả evaluator và HTTP opener, retry0; không request ngoài.
Pacing5 giây giữa attempts; elapsed trong ledger là transport/read, worker latency khác.
Timeout30s chỉ I/O, không hard job deadline; không chạy C HTTP/queue/backend state trong
lượt component này. Không dùng pilot IDs gửi callback vào app C.
Đây là bộ development đã quan sát, không blind/final cohort hoặc benchmark DEC03 chung.

## Bước tiếp theo

1. D phân tích candidate đã lưu, thêm regression offline cho lặp phân loại/paraphrase
   và diễn giải duration/corpus. Không cần API để tái hiện, không đổi report run này.
2. R1 và R2 chọn packet mới theo exact manifest/material hashes, chấm độc lập cả12 ca,
   giữ failures/missing/unresolved trong mẫu số; adjudicate sau khi nộp điểm gốc.
3. A/C review #66/#67 và hồ sơ này; C review live integration riêng khi đủ producer/budget.
4. Chỉ chạy lại provider nếu có ngân sách mới: 10 request vừa được cấp đã dùng hết.
   Không dùng CI, model judge hoặc điểm automatic để tự đóng #33/done/release.
