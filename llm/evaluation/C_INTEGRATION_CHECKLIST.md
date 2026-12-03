# Đề xuất tích hợp D → C — v1.0.0-D

Ngày 02/12/2026. Chưa áp patch backend C, chưa chứng minh live integration.
C là editor backend/state; D bàn giao interface/tests. Giữ BriefJob/BriefResult v1,
policy và corpus/index/prompt pins. Không thay score/priority/case/audit.

## Khoảng trống đã đối chiếu

`app/backend/services/brief_worker.py:BriefRunner` hiện tạo
`BriefWorker(self.retriever, generator)` chưa truyền budget_tracker/telemetry_sink.
`llm.worker.BriefWorker` đã nhận hai dependencies này; queue thật C dùng runner đó.
Harness `llm.demo` có metrics riêng, chưa thay việc nối queue thật.

## Wiring để C review

C cấp cấu hình call budget đã duyệt và đường dẫn telemetry dưới artifacts/ local.
Không tự đặt cap, SLO hoặc price rate chưa thống nhất theo DEC05.

```python
from llm.telemetry import BudgetPolicy, BudgetTracker, JsonlTelemetrySink
from llm.worker import BriefWorker

tracker = BudgetTracker(BudgetPolicy(max_calls=approved_max_calls))
sink = JsonlTelemetrySink(approved_local_artifacts_path)
worker = BriefWorker(retriever, generator, budget_tracker=tracker, telemetry_sink=sink)
```

Các biến phải do cấu hình nhóm cấp. Đây là proposal, không phải code đã áp dụng.
Không tạo tracker mới mỗi job nếu muốn giới hạn toàn run. Chốt scope per-run hay
per-process; tránh chia budget giữa các run hoặc nhân cap theo số process.
Lock/counter RAM không chia sẻ qua process/restart, không là daily/hard billing cap.
Persistence budget cần thiết kế riêng do C review.

Sink ghi theo từng job, không dùng last_telemetry như record riêng mỗi caller trong
concurrency. Sink lỗi hiện bị bắt để giữ result; C cần phát hiện monitoring missing,
không tự báo coverage 100%. Không log raw evidence/prompt/key. Model chưa có rate
thì cost unknown; usage thiếu không là zero. Monetary cap thiếu rate chặn trước call.
Không lấy giá model khác hoặc gọi estimate là invoice.

## Boundary thời gian và retries

D có request timeout, cooperative deadline/retries; C có queue deadline/lease/attempts.
C+D chốt tổng attempt budget hữu hạn, tránh queue retries nhân provider retries.
Client timeout không chứng minh provider đã dừng/billing bằng 0. Store/callback
failure không mặc nhiên là lý do regenerate; cần đối soát state trước phục hồi.

Đo ingestion nhận → brief lưu và API/UI đọc được, gồm queue/retrieval/API/validation/
store hoặc callback theo boundary chốt. Worker total không là end-to-end. Không cộng
p95 phases thành p95 tổng. Kết quả muộn phải bị kiểm deadline/lease/attempt trước lưu.

## Ma trận cần kiểm trên đúng candidate

| Scenario | Expected | Evidence |
|---|---|---|
| cap=0/cấm provider | Không call, failure rõ, alert còn | Attempts=0, tracker và job/result IDs |
| 429/503 retry | Mỗi HTTP attempt tính budget, hữu hạn | Attempt ledger; fake transport ghi rõ |
| No evidence/guidance | Không call | ERR_RETRIEVAL_NO_EVIDENCE/ERR_RETRIEVAL_NO_GUIDANCE |
| Thiếu key/config | Không chuyển ngầm stub | Mode/config failure |
| Bad schema/citation/content | Không lưu success giả | Typed error và candidate local nếu được phép |
| Sink hỏng | Result hợp lệ còn | Store result và monitoring gap |
| Duplicate/conflict | Không trùng alert/audit sai | Same payload duplicate, different payload conflict |
| Restart/lease/stale | Recover đúng, attempt cũ không overwrite | Queue/terminal ledger |
| Timeout/late result | Alert/score/priority/case giữ đúng | Trước/sau, deadline/attempt/version |
| Source auth/snapshot | 401/403/404/409 đúng boundary | Reader/worker/ingest roles và source pin |
| Concurrent jobs | Đúng per-job metrics và cap scope | Sink records, missing/counts |
| Live | Đúng candidate/model/config, output mới thật | Request/usage và integration receipts |

Tests D: `tests/llm/test_monitoring_fallback_v060d.py`. Tests C:
`tests/app/test_brief_worker_modes.py`, `test_brief_queue_actions.py`,
`test_failsafe_and_brief.py`. Offline/fake trước; live cần budget mới.
Fault injection không chứng minh outage provider thật; browser fixtures không là
bằng chứng auth deployment. Các hàng trên là acceptance plan, chưa claim đã chạy.

## Cần C phản hồi

Editor/branch tích hợp; budget scope/attempts/lease/deadline/load/hardware;
sink retention/read permissions và cách phát hiện missing;
end-to-end timestamps/terminal evidence; independent auth/state/source review.
Metadata Windows paths thuộc A/C; CLI encoding thuộc C. Giữ baseline failures trong
handoff, không sửa ngoài D chỉ để tests xanh khi editor chưa rõ.
