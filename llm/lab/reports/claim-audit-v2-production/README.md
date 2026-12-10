# Audit claim v2: brief của cấu hình runtime production (đã sinh, chưa chấm)

Khai báo trước: `llm/lab/claim-audit.v2.json` (commit b2511e9, push trước mọi lời gọi LLM). Công cụ:
`llm/lab/claim_audit_production.py`. Chấm điểm dùng lại `python -m llm.lab.claim_audit score` của v1. File này không
sửa `claim-audit.v1.json` và không gộp với 21 brief A0 của lab (cấu hình khác, xem `relation_to_v1` trong khai báo).

## Cấu hình đã chạy

| Phần | Giá trị | Nguồn |
|---|---|---|
| Code runtime | commit 6c4295d (PR #166 = main + provider OpenRouter) | khai báo `production_config.code` |
| Prompt / guard | source-brief-v8, guard all-or-nothing của `llm/worker.py` | `llm/prompt.py`, `llm/worker.py` |
| Retrieval | `llm/runtime/legacy-development.v1.json`, corpus `dev-sha256:bc2579d2...`, `keyword-overlap-v2:soc-reference-scope-v1`, k = 3 | compose #165 và README mục Chạy thử |
| ML | `v0.2.0-baseline-seed-42` tại t_R 0,617296224162088, binary-review (bundle đúng byte của dc6f592) | `ml/registry/models.v1.json` (#165) |
| LLM | OpenRouter, `google/gemini-3.5-flash-lite` | README mục Chạy thử, `llm/README.md` |
| Trần | `SOC_LLM_MAX_CALLS = 41`, ngắt chi phí 0,20 USD, trần phần này 0,25 USD | khai báo `run` |

Sai khác: đi qua OpenRouter thay vì Gemini API trực tiếp (Gemini trực tiếp trả 503 ở canary v6). Cùng tên model, không
phải bằng chứng brief tương đương với Gemini trực tiếp.

## Kết quả lần chạy (một lần, 2026-12-10)

- Canary (`unsw-v2-development` evt-0013, train split, ngoài audit): provider trả `200_STOP`, brief success. Chạy tiếp mẫu.
- Mẫu: 40 event (20 cửa sổ 16 + 20 cửa sổ 154, validation). **40/40 brief success, 0 failure, 0 timeout, 0 not_run.**
  Mọi BriefResult ghi `model_version = openrouter:google/gemini-3.5-flash-lite`; mọi prediction là
  `v0.2.0-baseline-seed-42`, priority Medium; mỗi job 1 lần thử. Không chạy lại, không chọn lại.
- Lời gọi: 41/41 (canary + 40), không bị trần chặn. Thời gian gọi API trung vị 2,2 giây, tối đa 2,9 giây.
- Token: 115.267 vào + 15.357 ra (gồm canary); riêng mẫu 112.444 + 14.895.
- Chi phí ước tính: **0,0730 USD** gồm canary (riêng mẫu 0,0710 USD), theo giá OpenRouter công bố lúc chạy
  (0,30 USD / 1 triệu token vào, 2,50 USD / 1 triệu token ra). Chưa đối chiếu hóa đơn; telemetry D ghi
  `estimated_cost_usd = null` vì model chưa có trong bảng giá lịch sử.
- Thành phần mẫu (đếm sau khi ghi hash phiếu, chỉ mô tả): 30 attack (Exploits 12, Fuzzers 10, Reconnaissance 4, DoS 2,
  Generic 2) và 10 benign bị gắn cờ. Cửa sổ do lab chọn ưu tiên false positive benign nên tỷ lệ này không đại diện.

## Phiếu chấm

| | Số |
|---|---:|
| Brief success / tổng | 40 / 40 |
| Đơn vị chấm (câu model viết) | 220 (tóm tắt 98, giới hạn 122) |
| Event có đơn vị | 40 |
| Tối thiểu khai báo | 180 đơn vị, 35 event |
| `meets_minimum` | true |
| Câu trùng trong cùng event đã bỏ | 4 |
| Bước checklist không chấm (nguyên văn từ allowlist) | 153 |
| Đơn vị có citation | 0 |

Không câu nào trong summary/uncertainty có `[source_id]` (citation chỉ nằm ở checklist), nên các cột `citeN_*` của
phiếu đều trống và `support` chấm so với `event_info` theo luật `labels.extra_rules` của khai báo v2 (giá trị trong
event là có căn cứ; diễn giải không có thẻ tối đa `partially`; câu nêu giới hạn đúng khi event thật sự thiếu thông tin
đó). Hash phiếu và khóa: `manifest.json`.

## Việc cần người (chưa làm)

1. Chọn R1, R2 và người phân xử R3: không phải A (tác giả khai báo, công cụ và lần chạy; A chỉ điều phối), không phải
   tác giả prompt source-brief-v8, guard worker, corpus development hay profile legacy (theo `git log` chủ yếu là D).
   Đề xuất B, C hoặc người ngoài nhóm. Không dùng LLM để chấm hay gợi ý nhãn.
2. Mỗi người chỉ nhận `sheet.csv` (hoặc `sheet.jsonl`), `llm/lab/reports/claim-audit-kit/README.md` và
   `llm/lab/claim-audit.v2.json`; không mở thư mục này (có `briefs.jsonl`, `key.json`), fixture hay ground truth.
   Chấm thử 9 ví dụ của kit trước. Ước tính 220 đơn vị x 1-1,5 phút = khoảng 3,7-5,5 giờ mỗi người.
3. Vòng 1 độc lập, rồi điều phối viên chạy:

   ```sh
   python -m llm.lab.claim_audit score --key llm/lab/reports/claim-audit-v2-production/key.json \
       --rater r1=<r1.csv> --rater r2=<r2.csv> --sheet llm/lab/reports/claim-audit-v2-production/sheet.csv \
       --output-dir <OUT_ROUND1>
   ```

   Vòng 2 trên `disagreements-blinded.csv`, rồi chạy lại với `--adjudication <round2.csv>`. Trường `declaration` trong
   output của công cụ in tên v1; đọc theo khai báo v2 (`guard_fn.fn_rate` = tỷ lệ đơn vị không có căn cứ hoặc có lỗi
   an toàn trong brief success production, không có FP).
4. Công bố khi alpha support (thứ bậc) và safety_error (danh định) >= 0,70 (quy tắc dưới 5 ca dương tính như v1),
   không thiếu nhãn, mọi bất đồng đã phân xử. Không đạt vẫn ghi report.

## Giới hạn

- OpenRouter thay cho Gemini trực tiếp; một lần sinh mỗi event, nhiệt độ mặc định của provider.
- Registry production (#165) và bundle đúng byte (#116) chưa merge vào main; profile retrieval là legacy-development,
  không phải profile mặc định của thư viện D.
- Che dựa trên cam kết: `briefs.jsonl`, `key.json` và fixture có nhãn đều nằm trong repo.
- Chưa có nhãn người chấm nào; chưa có số đo chất lượng nào từ lần chạy này. Brief success chỉ nghĩa là qua guard tất
  định của worker.

## Tệp

- `selection.json`: pool flagged (70 + 114) và 40 event mẫu theo sha256, commit trước khi chạy.
- `briefs.jsonl`: 40 BriefResult cùng alert, prediction và trạng thái job, theo thứ tự gửi.
- `telemetry.jsonl`: 41 bản ghi telemetry D (canary + 40): token, provider_status, thời gian. Không có key.
- `run-summary.json`: tổng hợp lần chạy, chi phí, thành phần mẫu, số đếm phiếu và hash.
- `sheet.csv`, `sheet.jsonl`: phiếu trống có che, đúng cột của v1. `key.json`: khóa định dạng v1 (tầng `kept`).
  `manifest.json`: số đếm và sha256 của phiếu và khóa.
