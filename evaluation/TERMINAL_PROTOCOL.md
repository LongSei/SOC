# A v0.3.0 — Đối soát trạng thái tại cutoff

Issue #30, nối tiếp evaluator của #26/PR #50. Protocol `soc-terminal-dev-v1` là
**đề xuất development cho C/D review**, không sửa runtime contracts hoặc freeze spec.
Evaluator chỉ nhận manifest và observation/export, không đọc DB nội bộ C.

## Input và state mapping

Manifest JSON gồm:

- `protocol_version`, `clock_kind=monotonic_elapsed_ms`, `clock_id` duy nhất cho
  process quan sát và `cutoff_ms` tính từ gốc monotonic của process đó.
- `events`: mỗi `(run_id,event_id)` đúng một lần, `sent_at_ms` trước/đúng cutoff,
  `deadline_ms >= sent_at_ms`, `cohort=nominal|fault` và `expected_terminal_states`.
- Khi biết trước binding, có thể pin `alert_id`/`job_id` vào entry. Binding nhận
  được lần đầu cũng phải giữ nguyên; một ID không được thuộc hai event.

Observations là array JSON hoặc JSONL, gồm `run_id,event_id,clock_id,observed_at_ms,
state,alert_id,job_id,alert_visible`. `alert_visible` là boolean cho kết quả đọc
alert qua API đúng IDs, không phải việc React đã render hoặc browser paint.
Không cần features, nhãn GT, prompt, brief text, response body hay credentials.

| Nhóm | Enum chuẩn hóa của evaluator |
|---|---|
| Chưa terminal | accepted, processing, alert, brief_pending |
| Terminal không có brief | rejected, unscored, not_flagged, internal_error |
| Terminal brief | brief_ready, brief_failed, brief_fallback, callback_failed |
| Phục hồi | interrupted (chỉ có brief latency khi có job binding) |
| Do evaluator suy tại cutoff | pending, timeout, missing, invalid |

Tên trùng với prototype hiện có được giữ nguyên. `brief_fallback` là chỗ chờ enum
C/D xác nhận, không tuyên bố backend đã triển khai fallback. `invalid` trong report
là observation/binding không tin cậy; `rejected` là C đã từ chối Event. Không biến
inference error/Unscored thành Normal. Fault không vào metric detection của #26.

## Cutoff, deadline và mẫu số

Mỗi event có một outcome và thuộc đúng một bucket:

`submitted = terminal + pending + timeout + missing + invalid`.

Terminal được quan sát trước/đúng deadline mới tính vào terminal completion.
Nếu chưa terminal khi cutoff >= deadline, ghi timeout (kể cả terminal chỉ xuất
hiện sau deadline). Timeout là kết luận của evaluator, không ghi sửa state C.
Trước deadline: có state hợp lệ thì pending; chưa có observation thì missing.
Không có observation luôn có violation riêng, kể cả đã chuyển thành timeout.

Observation sau cutoff chỉ tăng `late_observations`, không thay outcome/latency
tại cutoff đã khóa. Sau deadline nhưng trước cutoff có cờ
`terminal_observed_after_deadline`, không hồi tố thành completion đúng hạn.
Giữ report cũ bất biến; CLI dùng chế độ tạo file mới và từ chối ghi đè.

Retry/callback lặp không thêm logical event. Exact repeat được đếm riêng; polling
cùng trạng thái ở thời điểm mới không nhân latency samples. Khác state/binding tại
cùng timestamp, terminal đổi sang state khác, hoặc job/alert đổi chủ đều là violation.
Mọi unmatched ID/clock sai/output lỗi có counters và violation codes cụ thể.

`complete` chỉ nói ledger development hoàn tất và đúng expected states. Nó không
đồng nghĩa chạy thành công: một fault timeout đúng kỳ vọng vẫn được báo timeout,
terminal_completion_rate vẫn 0. `release_acceptance` luôn false. Pending hợp lệ
cho status `in_progress`; có violation cho status `violations`.

## Latency và clock

- Alert-visible: từ lần submit logic đầu đến lần đầu API xác nhận đọc được alert
  đúng run/event/alert. Không reset thời gian bắt đầu vì retry.
- Brief-terminal: từ cùng mốc submit đến lần đầu thấy ready/failed/fallback hoặc
  callback_failed/interrupted có job binding. Bao gồm failure, không chỉ successes.
- Mỗi loại báo N, measured, not_applicable và missing riêng. Not flagged/rejected
  không có alert được N/A có lý do; Unscored có alert vẫn được đo alert latency.
- P50/P95 dùng nearest rank; không đủ sample là null, không phải 0. Không dùng run
  50 events hoặc kết quả nhỏ để tuyên bố throughput/load/SLO đã đạt.
- Độ trễ quan sát có overhead HTTP/polling. Probe gửi xong cohort mới poll nên đây
  là upper-bound quan sát với lịch sampling được công khai; không phải exact server
  completion time. Hai latency có thể bằng nhau nếu lần poll đầu đã thấy terminal.
- Không trừ UTC/replay timestamps hoặc monotonic của hai process/máy khác nhau.
  Clock observer không khớp thì báo invalid, không tính duration âm hoặc giả 0.

Producer có thể cung cấp `stage_durations` với các khóa `queue_wait`, `retrieval`,
`provider_api`, `callback`; mỗi giá trị là `{duration_ms,clock_kind:"monotonic",
clock_id:<producer-process/boot>}`. Đây là duration đã đo trong một process, không
phải timestamp để evaluator tự trừ xuyên máy. Thiếu instrumentation giữ missing.
Probe hiện **không** chuyển các timestamps wall-clock của trace thành durations này.

## CLI offline

```sh
python -m evaluation.terminal \
  --manifest artifacts/my-run/manifest.json \
  --observations artifacts/my-run/observations.json \
  --output artifacts/my-run/report-offline.json
```

Report pin input và source hashes. Exit 0 chỉ khi `complete`; exit 2 cho pending
hoặc violations. Sai cấu trúc manifest bị từ chối trước khi báo kết quả.

## Probe HTTP development

Tái chạy cả hai chế độ trên snapshot/server/DB riêng, tự dừng server sau run
(Python 3.12+, dùng môi trường dependencies của prototype):

```sh
python tests/evaluation/run_prototype_probe.py \
  --source-ref 2c048cfb40d8349ad588a28bd3061a99d1ae71c6 \
  --output-root artifacts/terminal-http/new-pair
```

Chạy trên server loopback riêng có API prototype của C:

```sh
python -m evaluation.prototype_probe \
  --base-url http://127.0.0.1:30110 \
  --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl \
  --server-commit <40-character-server-commit> \
  --repeat-first --deadline-ms 15000 --poll-ms 50 \
  --output artifacts/terminal-http/new-run
```

Server phải được dựng riêng từ commit đã pin, chọn `stub` hoặc `disabled`; probe
kiểm health trước khi gửi Event, từ chối live Gemini. Ingest key nếu có lấy từ env
`SOC_INGEST_API_KEY`, không ghi vào output. HTTP chỉ POST replay development và GET
trace/alert; không đọc DB, không gửi callback giả, không ghi ground truth vào runtime.
Mỗi run tạo run_id mới; `--repeat-first` gửi cùng bytes lần nữa để kiểm idempotency.

Probe ghi manifest/observations/attempts/transport_errors/report vào output mới.
Không giữ raw response, flow features, brief text hoặc secret. `last_attempt` log
không dùng như timestamp browser. Report source commit do người dựng server cung
cấp; cần đối chiếu lúc deploy, hash không tự chứng minh server identity.

Probe này không chạy live-provider acceptance. Nominal cho phép not_flagged hoặc
brief_ready; disabled/fault IDs từ health cho phép not_flagged hoặc brief_failed.
Unexpected ML failure vẫn là violation, không đổi expectation để pass.

## Bàn giao cho C/D

C/D review enum/binding, observer-visible timestamp/clock và API/export của app
chính. Prototype export không tự chứng minh queue bền/auth/restart của PR #51 hoặc
nhánh v0.4. Cần lượt trên candidate tích hợp mới, cùng model/policy/corpus versions.
Worker/API timeout, callback late/restart đã có fixtures kiểm evaluator; cần fault
runs producer thật để nghiệm thu behavior hệ thống. LLM thật cần budget mới và
corpus/quality readiness của D. Không tự chạy vượt budget cũ hoặc đổi release status.

## App C tích hợp

`evaluation.prototype_probe` nhận `--backend app`: đọc `/api/v1/status` bằng reader
credential, yêu cầu `ml_adapter=bundle`, rồi GET
`/api/v1/runs/{run_id}/events/{event_id}` cho **mọi** input ID, kể cả not-flagged.
Projection của C không trả features/allowed_evidence/brief text hoặc timestamp để
trừ chéo host. Nguồn citation dùng cùng Retriever snapshot với worker C.

`brief_not_requested` là terminal quan sát khi C chủ động tắt dispatch: phải có alert
đọc được, không giả là LLM failure và không tạo job giả. Alert latency vẫn đo;
brief-terminal latency là not-applicable nếu không có job. Enum này chỉ thuộc
projection/evaluator, không đổi BriefResult runtime contract.

Probe chỉ chấp nhận stub/disabled; app Gemini thiếu config chỉ được kiểm đường lỗi
khi status xác nhận `ERR_LLM_CONFIG` và `llm_real=false`. Gemini đã cấu hình bị từ chối
trước submit, để không sử dụng budget/provider ngoài run live đã chốt riêng.
