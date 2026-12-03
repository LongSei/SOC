# Runbook D — candidate offline v1.0.0-D (02/12/2026)

Đọc [README hiện hành](README.md), [workflow chấm](evaluation/REVIEW_WORKFLOW.md)
và [checklist C integration](evaluation/C_INTEGRATION_CHECKLIST.md).

Worker nhận BriefJob và trả BriefResult v1; C ghi state. Không đổi contract, prompt,
corpus, index hoặc policy trong thay đổi này. Không log key, prompt hay raw features.

## Theo dõi

`BriefWorker.last_telemetry` và `telemetry_sink` nhận latency retrieval/API/validation/
total, attempts, provider status, tokens, estimated cost và bốn phiên bản artifact.
Sink JSONL chỉ ghi dưới `artifacts/` (gitignored). Sink lỗi không làm mất BriefResult;
record vẫn đọc được qua last_telemetry. Thu thập bằng sink theo job khi có concurrency:
last_telemetry là record hoàn tất gần nhất, không phải record riêng của từng caller.

Harness `llm.demo.create_demo_app` đo queue_wait_ms/callback_ms/callback_status tại
`app.state.demo_delivery_metrics[job_id]`. Đây là harness loopback, không chứng minh
queue lease/restart hoặc auth deployment của C. C cần nối metrics tương ứng vào queue thật.

## Deadline, retry, ngân sách

Settings: D_LLM_TIMEOUT_SECONDS=30 (1..60), D_LLM_TOTAL_DEADLINE_SECONDS=60 (1..120),
D_LLM_MAX_RETRIES=0 (0..2), D_LLM_MAX_OUTPUT_TOKENS=2048 (128..4096).
Worker trừ thời gian retrieval trước gọi Gemini và kiểm lại sau validation. Adapter
kiểm deadline trước attempt, trước backoff và sau khi đọc response; response muộn bị từ chối.
Đây là deadline hợp tác: không cưỡng bức hủy retrieval/validation đang chạy hoặc socket
đang đọc. Queue wait/callback thuộc C; không tuyên bố hard end-to-end cancellation.

HTTP 429/500/502/503/504 và lỗi mạng/timeout được retry hữu hạn, backoff min(2^attempt,4).
`BudgetTracker(BudgetPolicy(max_calls=...))` dùng chung theo run giới hạn từng HTTP attempt,
kể cả retry. Token/cost là ngưỡng trên usage đã biết: chặn attempt tiếp theo khi hết,
không bảo đảm không vượt trong một lời gọi hoặc nhiều lời gọi đang chạy. Tracker trong RAM,
không phải budget theo ngày bền vững. DEC05 phải thống nhất trước khi dùng như SLO chính thức.
Bảng giá trong telemetry chỉ là cấu hình lịch sử chưa xác minh invoice/provider hiện tại.
Model chưa có rate (gồm gemini-3.5-flash-lite) ghi cost=null/unknown, không dùng giá
fallback của model khác. usage_available=false khác với token usage bằng 0; modelVersion
provider ghi riêng với model request. Monetary cap khi thiếu rate từ chối trước request;
missing usage sau request chặn call có token/cost cap tiếp theo. Không dùng counters
này để kết luận billing chính xác hoặc áp hard monetary cap.

Candidate live đã chạy gemini-3.5-flash-lite, API budget hiện 0. Không chạy lệnh
worker/live chỉ vì có key. Settings default model giữ compatibility lịch sử;
vận hành ghi GEMINI_MODEL explicit và đối chiếu receipt, không tự đổi key/model.

## Xử lý sự cố

- Không có nguồn/guidance: không gọi provider; trả ERR_RETRIEVAL_NO_EVIDENCE/NO_GUIDANCE.
- 429/5xx/timeout/network: hết retry trả failure typed, giữ versions và IDs.
- Response JSON/schema/citation sai: failure; không tính như brief grounded thành công.
- Hết call budget: ERR_LLM_BUDGET_EXCEEDED; không thêm HTTP attempt.
- Callback trùng cùng nội dung: C trả duplicate; callback khác trên job đã có result: 409.
  Không tự retry generation khi callback lỗi; đối soát job/result trước phục hồi thủ công.
- Source snapshot mismatch: API nguồn trả lỗi, không chuyển ngầm sang snapshot mới.

UI failure hiển thị lỗi, giới hạn và model/prompt/corpus/index. Alert/score/priority do C giữ.
Không tính fallback như brief đạt rubric; đánh giá riêng theo required input denominator.

## Kiểm tra

Từ root, dùng venv đã cài dependency D/C:

```powershell
.venv\Scripts\python.exe -X utf8 -m pytest tests/llm/ tests/app/ -q -p no:cacheprovider -p tests.llm.offline_network_guard
.venv\Scripts\python.exe -X utf8 scripts/test_validate_specs.py
.venv\Scripts\python.exe -X utf8 scripts/validate_specs.py
npm run build --prefix app/ui
```

Không gọi provider trả phí trong suite này. Cần review C, scenario ledger A, DEC03,
DEC05 và quality evidence #41 trước nghiệm thu toàn bộ #45. Đổi model/prompt/corpus phải
đánh giá lại chất lượng chịu tác động; unit tests không thay final benchmark/chấm đôi.

## Packet hiện hành và chấm offline

Chạy `python -X utf8 -m llm.review_workspace audit` bằng venv D để kiểm năm raw
hashes đã pin, full roster, IDs/versions và form gốc trống; không ghi file hoặc call API.
Tạo phiếu riêng bằng lệnh trên một dòng:

```powershell
python -X utf8 -m llm.review_workspace prepare --output-dir artifacts/reviewer-new-workspace
```

Output mới dưới artifacts/, tách run gốc. Thiếu/sai packet cần nhận lại snapshot,
không sửa historical hashes. Đọc REVIEW_WORKFLOW trước giao người chấm.
Form/receipt trống không là human review. 9 success/12 required inputs chỉ là
delivery history; chưa có semantic pass-rate. Offline guards không là live run mới.
