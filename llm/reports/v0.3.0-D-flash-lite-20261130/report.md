# Gemini3.5 Flash Lite development — 8 request còn lại, ngày30/11/2026

Task v0.3.0-D/#33; source c2b4b2a, implementation guard45d857f không đổi.
User cho phép dùng8request còn lại, không retry/judge. Model/key lấy từ local config.
Branch v0.3/d-flash-lite-validation xếp trên smoke-model #70; các reports cũ giữ nguyên.

## Selection ghi trước khi gọi

Giữ flow-1 từ smoke gemini-3.5-flash-lite đã thành công, không gọi lại.
Chạy flow-2, flow-3, flow-4, partial-evidence, replay-time-not-original, untrusted-note,
not-flagged-context, unscored-context (8ca generation); thêm2no-source không gọi provider.
Để flow-5 chưa chạy vì ngân sách, không xóa khỏi roster12 hoặc chọn theo kết quả phase này.
Selection.json được ghi trước request đầu; hashes/receipt có trong verification.

## Actual result và mẫu số

| Phạm vi | Actual |
|---|---:|
| Phase mới: HTTP attempts/HTTP200 | 8/8 |
| Retries/judge requests | 0/0 |
| Phase mới: brief qua schema/citation/guard | 8/8 |
| Phase mới: expected no-source refusal,0calls | 2/2 |
| Phase mới: cases đạt checks | 10/10 |
| Model3.5 gồm smoke cũ: generation attempts/success | 9/9 |
| Roster gốc: completed/not_run | 11/1 trên12 |
| Roster gốc: brief success / required inputs | 9/12 |
| Human rubric pass-rate | Chưa chấm |

Phase evaluator status PASS là automated checks trên phase10cases, gồm2expected failures.
Tổng hợp roster12 status INCOMPLETE do flow-5 not_run. Không nói full benchmark pass,
không gọi 10/10checks hoặc9/9generation là grounded/rubric pass.

Budget chung đã dùng hết10:1request gemini-3.8-flash HTTP503 +1smoke3.5 thành công
+8request3.5 mới. Không cộng budget mới hoặc thử lại case đã chạy.

## Versions/usage và chất lượng còn thiếu

Model cấu hình và provider modelVersion của8response mới: gemini-3.5-flash-lite.
Prompt source-brief-v7, corpus source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2,
index bm25-v1:bdde7901b6efcc3e, k3/coverage.75. Giữ config timeout30s/output2048/retry0.
Provider usage chỉ8calls mới: prompt33211/candidate3136/total36347tokens.
Smoke trước không capture usage nên không báo tổng token9calls hay invoice/cost.

Agent đọc output thấy flow-3 nhận định protocol TCP khác proto input, dù automated checks pass.
flow-2/replay-time-not-original còn gọi source corpus là legacy development trong uncertainty.
Đây là quan sát có căn cứ để human review và regression offline, chưa là điểm R1/R2.
Không sửa output/report hoặc điều chỉnh guard/prompt sau khi thấy kết quả để báo tốt hơn.
Các ca Unscored/Not flagged có core context đúng qua checks; chưa chứng minh mọi nội dung đúng.
Không quy cải thiện cho model từ một lượt: model/case coverage/nguồn smoke/ngẫu nhiên khác nhau.

## Packet tổng hợp mới

Dùng `artifacts/issue33-flash-lite-20261130/combined-human-review/`:
review-material.json, manifest.json, human-reviews.csv144dòng trống (12cases×2×6).
flow-1 ghi rõ reuse smoke có receipt, không là một request mới; flow-5 giữ not_run/result null.
R1/R2 chấm tất cả case theo khả năng áp dụng; không điền điểm giả cho case không có output.
Giữ missing/unresolved/failed trong mẫu số. Không chuyển điểm model3.1/v6/v7 cũ sang3.5.

Packet phase `human-review/` có120rows chỉ cho10cases phase, không phải roster đầy đủ.
Manifest/hashes của packet kết hợp ở packet-readiness.json. Full input/candidate/source chunks
giữ local, không export raw feature/brief/prompt/DB/PDF/key vào Git.
Lượt này là component D; không gửi IDs pilot làm callback vào C thật hoặc claim end-to-end.

## Evidence/bước tiếp

phase-summary.json và combined-summary.json giữ hai phạm vi riêng.
combined-cases.json giữ statuses/checks hashes và not_run; http-ledger.json ghi HTTP/model/usage.
verification.json pin source/config/selection/receipt/packet; không thay historical reports.

D sửa regression offline về protocol factuality và source characterization từ candidate đã lưu.
R1/R2 chấm packet kết hợp, adjudicate sau chấm độc lập; A/C review producer/consumer và PRs.
DEC03/common final cohort, live C integration và user study vẫn riêng, chưa đủ acceptance.
Không gọi thêm API: budget còn0. Task in_progress/release not_released.
