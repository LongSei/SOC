# 4. Reliability, queue, budgets, UI và khả năng tái hiện

[Flow học](README.md) · Trước: [Generation](03-generation-validation.md) · Sau: [Evaluation](05-evaluation-research.md).

## 4.1 Hai state machines, không gộp làm một

Case status là trạng thái người dùng xử lý hồ sơ; brief status là trạng thái tạo nội dung. Brief failed không đóng case, không xóa alert và không đổi score/priority.

Vẽ state của một job: pending/claimed → processing → result delivery → ready hoặc failed, kèm lease/recovery theo C implementation. Đây là mô hình để đọc code, không tự đặt enum mới vào contract.

Bất biến: alert đã persist trước khi gọi LLM; result gắn đúng tuple IDs; stale result không ghi đè kết quả mới; delivery duplicate không tạo action/audit sai. C kiểm và ghi state, D chỉ trả result.

## 4.2 Timeline và latency boundaries

```text
t0 ingest nhận
t1 validate/ML/policy
t2 alert persisted/readable
t3 job bắt đầu xử lý sau queue wait
t4 retrieval xong
t5 provider xong
t6 validation xong
t7 result được C lưu/UI có thể đọc
```

Alert latency gần t2-t0; brief end-to-end gần t7-t0 theo boundary được chốt. Worker total gần t6-t3. Provider time gần t5-t4 nhưng có overhead payload/adapter. Cần timestamp/thời gian đo được xác định thống nhất; clock giữa processes có thể lệch.

Không cộng p95 của từng phase thành p95 end-to-end. Percentile không có tính cộng như tổng durations của từng request. Đo distribution end-to-end và các phase tương ứng theo job IDs.

Worker dùng monotonic/perf_counter cho elapsed tránh thay đồng hồ wall-clock. Epoch timestamp cho correlation, chưa tự bảo đảm clock synchronization.

## 4.3 Timeout khác deadline và cancellation

IO timeout giới hạn chờ ở một thao tác/socket theo implementation. Deadline là thời điểm/budget tổng; cancellation là cơ chế dừng công việc thật sự.

Repo có cooperative deadline: kiểm trước/sau một số phase, giới hạn timeout/backoff theo thời gian còn lại. Không cưỡng bức hủy mọi computation hoặc đảm bảo provider không tiếp tục tính/billing sau client timeout.

Ví dụ học tập: deadline 10s, queue wait 4s, retrieval 1s, API 4s, validation/callback 2s → end-to-end 11s dù worker/API riêng có thể chưa vượt limits riêng. C+D cần trừ toàn boundary đã chốt, không chỉ đặt API timeout=10.

Quá deadline phải có terminal/failure rõ và bảo toàn state. Giao muộn không tự được coi đúng thời hạn chỉ vì provider trả thành công.

## 4.4 Retry: thêm độ sẵn sàng và thêm rủi ro

Code retry hữu hạn cho một số lỗi transport/HTTP 429/5xx, backoff có giới hạn. Đọc [gemini.py](../gemini.py) thay vì suy mọi HTTP error đều retryable.

max_retries=2 có thể là 3 attempts. Deadline/call budget có thể chặn trước attempt thứ ba. Nếu một request tốn R tokens thì nhiều attempts có thể tăng phí; request lỗi hoặc client timeout cũng không chứng minh provider không tính.

Backoff exponential giúp giãn retries; jitter là kiến thức nâng cao để giảm đồng bộ nhiều clients, **chưa có trong implementation này**. Không giới thiệu jitter như hành vi đã triển khai.

Một lỗi callback không tự là lý do regenerate. Có thể model đã sinh xong nhưng delivery chưa persist; phải kiểm result/job state trước retry để tránh thêm generation/chi phí không cần.

## 4.5 At-least-once, idempotence và stale result

Không cần hứa exactly-once toàn hệ thống. Hãy tách:
- Một Event retry có tạo duplicate alert không?
- Một job có bị nhiều worker xử lý không?
- Một result có được lưu nhiều lần không?
- Một result cũ có thắng attempt mới không?
- Generation external có bị gọi lại dù DB mutation idempotent không?

Idempotence lưu result không tự là idempotence provider billing. Unique ID không tự chặn race nếu check-then-write thiếu transaction.

C quản lý queue/lease/restart và callback validation. D giữ identity/version/error đúng. Khi đọc C code, tìm điều kiện claim, lease expiry, atomic update, checks job state và attempt/version nếu có. Đừng tự khẳng định mọi cơ chế từ tên file.

## 4.6 Queue và capacity planning

Nếu arrival rate lambda lớn hơn sustainable completion rate, backlog sẽ tăng dù từng request không lỗi. Mô hình học tập worker throughput xấp xỉ concurrency / mean service time, nhưng provider rate limits/IO/CPU/variance làm thực tế khác.

Little's law L=lambda*W dùng cho một hệ/biên ổn định với đơn vị nhất quán; không áp để chứng minh queue overload đang tăng là ổn định. Đọc [giới thiệu của MIT về Little’s Law](https://betterworld.mit.edu/spectrum/issues/summer-2006/john-little/) để nối công thức với boundary đo.

Ví dụ synthetic: một worker xử lý trung bình 5s/job ~.2 job/s. Nạp .5 job/s liên tục vượt capacity đơn giản; tăng API timeout không giải quyết arrival/service mismatch.

Nên đo arrival/completion rate, queue depth/wait, success/failure/timeout, attempts và latency theo tải/hardware đã pin. Không đo throughput chỉ từ successful outputs mà bỏ backlog.

## 4.7 Budget và telemetry

[telemetry.py](../telemetry.py) có calls/tokens/estimated cost và tracker trong RAM. Mỗi HTTP attempt cần tiêu call budget, không chỉ mỗi job.

Giới hạn quan trọng:
- Token/cost usage thường biết sau call; không là reservation token chính xác trước call.
- Calls đồng thời có thể vượt token/cost mong muốn trước khi usage được cập nhật.
- Counter RAM mất qua restart; không tự là daily billing cap.
- Thiếu price/model rate → cost unknown; thiếu usage → unknown, không tự thành 0.
- Model request name và provider version cần ghi riêng.
- Sink hỏng không được làm mất result hợp lệ; last_telemetry không là record riêng của từng caller khi concurrency.

Telemetry không log key, full prompt hoặc raw sensitive features. Trace IDs và versions giúp join có kiểm soát; hash không thay access control.

## 4.8 UI là một phần correctness

[IncidentBrief.tsx](../../app/ui/brief/IncidentBrief.tsx) cần phân biệt model/mock/failure, hiển thị uncertainty/versions và không giả failure thành checklist hợp lệ.

[SourceReference.tsx](../../app/ui/brief/SourceReference.tsx) gửi source_id/corpus/index, xử lý auth/missing/mismatch. HTTPS và host allowlist hạn chế link không phù hợp; không suy link an toàn chỉ vì mở tab mới.

Một source response khác snapshot phải báo mismatch, không âm thầm đưa nguồn mới để hỗ trợ brief cũ. Browser fixtures kiểm rendering, chưa thay auth deployment hoặc live source integration.

Thao tác checkbox “đã xem” hoặc local UI state không tự là analyst action/audit persist. C vẫn sở hữu workflow state.

## 4.9 Fault drill và root-cause analysis

Mỗi scenario ghi precondition, injection point, expected state, actual result, recovery và limitations:

| Fault | Điều cần xác minh |
|---|---|
| No evidence/no guidance | Không gọi provider, failure typed, alert còn |
| 429/5xx/timeout | Attempts hữu hạn trong deadline/budget |
| Bad JSON/citation/unsafe content | Không lưu như brief success |
| Queue restart | Jobs/state đối soát được theo C implementation |
| Duplicate/late result | Không overwrite brief mới/khác job |
| Source mismatch/auth | Lỗi rõ, không trả nguồn không đúng quyền/snapshot |
| Sink failure | Result không mất, monitoring failure có giới hạn được ghi |

Đọc [test_monitoring_fallback_v060d.py](../../tests/llm/test_monitoring_fallback_v060d.py), [test_brief_queue_actions.py](../../tests/app/test_brief_queue_actions.py), [test_failsafe_and_brief.py](../../tests/app/test_failsafe_and_brief.py). Viết lại assertions bằng ngôn ngữ state/business rule.

## 4.10 Tái hiện độc lập

Venv/lock, code SHA, fixtures và source hashes cần đúng cùng candidate. Rebuild corpus khớp digest chứng minh reproducibility của build đó, không thay source rights hoặc quality.

Clean clone tests với synthetic không chứng minh clone có actual PDFs/live packet. Metadata checker xanh không xác minh mọi report hoặc peer approval.

Gate: trình bày một incident theo timeline đầy đủ, phân biệt timeout/deadline/cancellation, chứng minh failure giữ alert và nói rõ phần nào đã kiểm bằng fake, phần nào còn cần C/live evidence.
