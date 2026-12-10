# Cổng phát hành v1.0.0 (đề xuất, task v1.0.0-C)

Do A đề xuất cho C (owner `app/`, `deployment/`, `.github/`). C review và quyết định; D review phần brief.
Protocol khai báo trước: [`protocol.v1.json`](protocol.v1.json) (commit `c23dac8`, push trước khi chạy đo).

## Chạy

- CI: workflow `release-gate` (`.github/workflows/release-gate.yml`), một runner `ubuntu-24.04`, khoảng 3 phút.
  Report JSON và log server được upload thành artifact `release-gate`.
- Tay: `SOC_RELEASE_GATE=1 SOC_RELEASE_GATE_OUT=artifacts/release-gate python -m pytest tests/app/test_release_gate_*.py -rxXs`.
  Phần tải (vài phút, 2 server uvicorn) chỉ nên chạy trên CI hoặc máy dành cho đo.
- Job `ci` thường chỉ chạy phần chaos và các kiểm tĩnh; phần rollback/tải tự skip khi không đặt `SOC_RELEASE_GATE=1`.
- Không gọi LLM thật, không cần secret. Fixture validation 1.000 event (`data/fixtures/unsw-v2-demo-val`, PR #115
  chưa merge) được lấy đúng byte từ commit `1088df3` bằng `git show`, kiểm sha256 trước khi dùng; không đọc nhãn.
- Bundle seed 42 trên `main` có `metadata.json` và `training_receipt.json` khác byte với manifest của bundle (LF
  thay vì CRLF). Gate dựng bản tạm ngoài repo bằng cách đổi LF -> CRLF và chỉ dùng khi sha256 và size_bytes khớp
  manifest (`seed42_source: reconstructed_crlf`). Sau khi #116/#132 merge, gate dùng thẳng checkout.

## Kết quả CI (commit `ca61ae5`, run 48483906597, 4 CPU, Python 3.11.15)

### 1. Tải: đạt

| Lượt | Cấu hình | Tốc độ | Event | Alert (201) | Alert/s | P50 ms | P95 ms | P99 ms |
|---|---|---|---|---|---|---|---|---|
| baseline | shadow (`ml/bundle`, 0,85) | 20 event/s | 1.000 | 277 | 5,543 | 26,0 | 32,8 | 42,9 |
| stress | production #132 (seed 42, t_R) | 22 event/s | 1.000 | 286 | 6,296 | 26,9 | 33,0 | 59,0 |

- Độ trễ là thời gian HTTP POST trả 201 (alert đã commit trước response), đo phía client cùng máy.
  Phụ: `alerts.created_at_ms` trừ lúc gửi, P95 21,6 ms (baseline) và 25,1 ms (stress).
- L1 toàn vẹn: 0 lỗi HTTP/transport; 1.000/1.000 event trong DB mỗi lượt; số 201 = số alert; 0 alert_id thiếu;
  mọi prediction `success` (0 Unscored). Brief stub xả hết hàng đợi (277 và 286 `ready`).
- L2: alert/s tăng 1,136 lần (>= 1,08).
- L3: P95 stress 33,0 ms <= 1,5 x 32,8 + 5 = 54,2 ms.
- L4: 33,0 ms <= 2.000 ms (`alert_p95_ms_initial`).
- L5 (chỉ tham khảo): P95 <= 35 ms lần này đúng. Số 28,79 ms trong `ml/reports/latency-serving-fix.json` chỉ đo
  `adapter.predict` trên macOS arm64, không gồm HTTP/SQLite/brief, nên không so trực tiếp.
- Giới hạn: một runner dùng chung, server và client cùng máy, 1 lần chạy (chưa có phân phối qua nhiều lần chạy);
  không phải SLO production. Load test cũ (`eval/load-test-10k`, 10.000 event nhân bản, run 47297447857) ghi P95
  156 ms cho mọi response ở 20 event/s; khác fixture, khác số event nên không so với số ở đây.

### 2. Chaos LLM: đạt (1 xfail lúc chạy run 48483906597; marker đã bỏ, xem mục cuối)

GeminiGenerator thật của D, transport HTTP giả; 40 alert mỗi kịch bản; 2 worker nền; `D_LLM_MAX_RETRIES=0`.

| Kịch bản | Alert còn | Brief failed / ready | error_code | Lời gọi LLM | Job status |
|---|---|---|---|---|---|
| 503 toàn bộ | 40/40 | 40 / 0 | ERR_LLM_HTTP_503 x40 | 40 | done x40 |
| timeout toàn bộ | 40/40 | 40 / 0 | ERR_LLM_TIMEOUT x40 | 40 | done x40 |
| 503 một nửa | 40/40 | 20 / 20 | ERR_LLM_HTTP_503 x20 | 40 | done x40 |

- C1: mọi POST trả 201 `pending` và GET alert đọc được khi transport còn bị chặn (alert trước brief).
- C2: priority, score, case_status, policy_version, created_at_ms của 40 alert không đổi.
- C3: đúng 1 job và 1 BriefResult mỗi alert; gửi lại 40 event trả duplicate, không tạo job hay lời gọi mới.
- C4: brief failure -> alert `failed`, checklist/source rỗng; success -> `ready`.
- C5: audit trước khi mở transport còn nguyên; 0 action; callback failure của worker ngoài: accepted, gửi lại
  duplicate, result khác cho cùng job 409, alert giữ nguyên.
- C6: `/api/v1/metrics` `alerts_by_brief_status.failed` đúng bằng số failure.
- **C7 xfail strict** (phát hiện #133): job bị ghi `done` khi BriefResult failure, `brief_queue.terminal_errors`
  rỗng (`{}`) dù 40/40 brief lỗi. Luật `SocBriefFailuresIncreasing` và metric `soc_brief_jobs_terminal_by_error`
  (#125/#130) dựa trên nguồn này nên không thấy lỗi LLM/quota/timeout.

### 3. Rollback: đạt (1 xfail lúc chạy run 48483906597; marker đã bỏ, xem mục cuối)

200 event đầu fixture validation; bốn process mới production(a) -> shadow(a) -> production(b) -> shadow(b).

| Cấu hình | model_version | Ngưỡng | Feature event/model | Alert / Not flagged |
|---|---|---|---|---|
| shadow | v0.2.0_f2_optimized | 0,85 (metadata) | 37 / 37 | 33 / 167 |
| production | v0.2.0-baseline-seed-42 | 0,617296224162088 (override) | 43 / 43 | 36 / 164 |

- R1: score (bằng nhau tuyệt đối), binary, status, model_version giống hệt giữa (a) và (b) cho cả 200 event.
- R2: model_version, ngưỡng, nguồn ngưỡng đúng protocol; shadow không còn override.
- R3: score qua `/api/v1/events` bằng tuyệt đối score của `ml.adapter.PredictionAdapter` gọi trực tiếp.
- R4: cột event/model của adapter khớp manifest bundle trước và sau rollback; cả hai bộ cột nằm trong schema runtime
  và có trong mọi event của lát. Branch feature parity (C13) chưa push nên chưa tái dùng.
- R5: `SOC_ML_BUNDLE_DIR` sai đường dẫn -> 200/200 Unscored, 0 Not flagged.
- R7: đổi settings trong process đang chạy không đổi adapter đã nạp; rollback phải restart (đúng RUNBOOK/#132).
- **R6 xfail strict** (phụ thuộc #116): sau khi chuyển sang production, `/api/v1/status` vẫn báo
  `v0.2.0_f2_optimized` vì đọc cố định `ml/bundle/metadata.json`; người trực không thấy rollback/roll-forward qua status.

## Đề xuất sửa cho C (không đổi contract BriefResult)

1. Thêm vào `durable_metrics` (và `/metrics` Prometheus của #125) số BriefResult theo `status`/`error_code`, đọc từ
   bảng `brief_results`, ví dụ `brief_results_by_error: {"ERR_LLM_HTTP_503": 40}` và counter
   `soc_brief_results_total{status,error_code}`; đổi `SocBriefFailuresIncreasing` sang metric này. Cách này không đụng
   trạng thái job (migration hiện "sửa" job có result thành `done`, xem `test_job_with_result_is_always_repaired_to_done`).
2. Phương án khác: `save_brief_result` ghi job `failed` với `last_error = error_code` khi result failure; cần sửa
   migration và test trên. Cả hai cách làm test C7 thành XPASS, khi đó xóa marker xfail.
3. Merge #116 làm R6 XPASS; xóa marker xfail trong cùng PR cập nhật.

## Bỏ xfail C7 và R6 (thứ tự merge bắt buộc)

Bản tích hợp `v1.0/a-integration-preview` (main + #116 + #125 + #151 + các PR khác, gồm head `4cfc35a` của PR này)
cho cả hai test XPASS(strict) ở CI run 48522144398 (job release-gate). #151 làm C7 đạt, #116 làm R6 đạt. Vì vậy
hai marker xfail đã được bỏ, C7 và R6 thành tiêu chí trong verdict của report (`xfail` rỗng).

Hệ quả: trên `main` hiện tại (chưa có #116, #125, #151) hai test này fail, nên CI của PR này đỏ cho tới khi các PR
đó merge. **Thứ tự: #116, #125, #151 merge trước, rồi chạy lại CI của PR này, rồi mới merge PR này.** Không thêm lại
xfail để CI xanh sớm. Kế hoạch merge đầy đủ ở `handoffs/v1.0.0/v1.0.0-RELEASE-merge-plan.md` (PR riêng).

## Không khẳng định

Không phải SLO production; không chứng minh chất lượng model hay brief; chaos dùng transport giả nên không chứng minh
hành vi Gemini thật khi quá tải; rollback chỉ kiểm biến môi trường + restart, không kiểm registry/promotion gate (#127).
