# Bản xem trước tích hợp `v1.0/a-integration-preview` (2026-12-10)

**Không merge branch này.** Branch chỉ dùng để quay clip e2e trên bản gộp các PR sản phẩm đang mở. Không có PR
vào `main`. Mỗi PR vẫn được review và merge riêng theo quy trình repo; khi một PR đổi head, bản này không tự cập nhật.

- Base: `origin/main` tại `f17c793`; đợt 5 gộp thêm `origin/main` tại `fbd36e4` (xem mục Đợt 5).
- Cách gộp: `git merge --no-ff` từng head theo thứ tự phụ thuộc ghi trong PR body (không squash, không rebase).
- Không gộp PR RAG lab (#131 và các PR có base `v1.0/d-rag-lab`).

## PR đã merge (theo thứ tự)

| Thứ tự | PR | Branch | Head đã merge | Xung đột |
|---:|---|---|---|---|
| 1 | #118 | `fix/manifest-sync-100` | `c3e131f` | không |
| 2 | #116 | `fix/b-ml-runtime-configuration` | `b425418` | không |
| 3 | #125 | `v1.0/c-metrics-events-api` | `ce2bee9` | PACKAGE_MANIFEST |
| 4 | #151 | `v1.0/c-brief-result-metric` (stack trên #125) | `3b2f1af` | không |
| 5 | #148 | `v1.0/b-feature-parity` | `f98c786` | PACKAGE_MANIFEST |
| 6 | #121 | `v1.0/a-online-monitor` (stack trên #115) | `0d62397` | PACKAGE_MANIFEST |
| 7 | #127 | `v1.0/a-model-promotion` (stack trên #121) | `fe555ce` | không |
| 8 | #132 | `v1.0/a-promote-dec04` (stack trên #127) | `bd23566` | PACKAGE_MANIFEST, `deployment/server.env.example` |
| 9 | #162 | `v1.0/a-monitor-status-export` (chồng #160 -> #153 -> #129 -> #121) | `814d2ec` | PACKAGE_MANIFEST |
| 10 | #163 | `v1.0/c-dashboard-model-health` (chồng #133 -> #130 -> #124) | `991b071` | PACKAGE_MANIFEST |
| 11 | #135 | `v1.0/c-ui-feature-deviation` | `69e9db7` | PACKAGE_MANIFEST |
| 12 | #137 | `v1.0/d-ui-brief-sources` | `c515ff1` | PACKAGE_MANIFEST |
| 13 | #145 | `v1.0/c-ui-safety-copy` | `779817f` | PACKAGE_MANIFEST, `FlowDetailsModal.tsx`, `llm/handoff/v1.0.0/artifact-manifest.json` |
| 14 | #146 | `v1.0/d-brief-safety-copy` | `fa8a2e4` | PACKAGE_MANIFEST |
| 15 | #149 | `v1.0/c-release-gate` | `4cfc35a` | PACKAGE_MANIFEST |
| 16 | #114 | `v1.0/a-e2e-scenarios` | `d60baba` | PACKAGE_MANIFEST |

### Đợt 2 (2026-12-10, sau CI run 48522144398)

Merge thêm head mới của các PR đã sửa theo phát hiện của đợt 1, cùng cách `git merge --no-ff`, không viết
lại lịch sử. Thứ tự: dashboard (#133) trước compose (#165), rồi UI brief (#137) trước UI shell (#145) vì
#145 truyền prop `onShowFlow` của #137, cuối cùng provider LLM (#166) đụng `brief_worker.py`/`health.py`.

| Thứ tự | PR | Branch | Head đã merge | Xung đột |
|---:|---|---|---|---|
| 17 | #133 | `v1.0/c-ops-dashboard` (cột ngưỡng đủ chữ số) | `1377b4b` | PACKAGE_MANIFEST, `soc-operations.json` |
| 18 | #165 | `v1.0/c-compose-production-model` (gồm #116, #130) | `dc6f592` | PACKAGE_MANIFEST |
| 19 | #137 | `v1.0/d-ui-brief-sources` (nút flow trong panel lỗi) | `836e7b8` | PACKAGE_MANIFEST |
| 20 | #145 | `v1.0/c-ui-safety-copy` (popup brief lỗi) | `98470d8` | PACKAGE_MANIFEST |
| 21 | #166 | `v1.0/d-llm-openrouter-fallback` (mặc định tắt) | `6c4295d` | PACKAGE_MANIFEST, `llm/handoff/v1.0.0/artifact-manifest.json` |
| 22 | #172 | `v1.0/c-ui-degraded-banner` (banner Detector suy giảm, CI xanh) | `0ec3704` | PACKAGE_MANIFEST, `app/ui/App.tsx` |

### Đợt 4 (2026-12-10, sau CI run 48550711039 của S12)

Merge theo hai phát hiện của S12. #177 xếp chồng #162; chuỗi #153 -> #160 -> #162 (head `814d2ec`) đã có trong bản này
từ đợt 1 nên chỉ merge head của #177. #176 có CI xanh (job `python` và `ui`, run 48556716216 và 48557038138).

| Thứ tự | PR | Branch | Head đã merge | Xung đột |
|---:|---|---|---|---|
| 23 | #177 | `v1.0/a-monitor-capture-trace-fix` (kiểm luồng ghép trước khi phát) | `48c35e7` | không |
| 24 | #176 | `v1.0/c-ui-alert-paging` (phân trang alert, `X-Total-Count`, `/alerts/count`) | `ada97f5` | PACKAGE_MANIFEST, `App.tsx`, `AlertTable.tsx`, `StatCards.tsx` |

### Đợt 5 (2026-12-10, sau khi 7 PR vào `main`)

`main` đã merge #118, #125, #151, #145, #137, #176 (15:37-15:57Z) và #171 (16:01Z). Bản này gộp `origin/main` tại
`fbd36e4` (commit `d251232`), rồi merge #178 sau khi #178 đổi base sang `main` và gộp `main` (commit `30e4bdc`).

| Thứ tự | PR | Branch | Head đã merge | Xung đột |
|---:|---|---|---|---|
| 25 | (main) | `origin/main` (gồm #171 `v1.0/c-backend-hardening`, mới với bản này) | `fbd36e4` | PACKAGE_MANIFEST, `app/backend/core/config.py`, `llm/handoff/v1.0.0/artifact-manifest.json` |
| 26 | #178 | `v1.0/c-ui-toast-paging-fix` (toast brief lỗi đúng khi có phân trang) | `5eeea23` | PACKAGE_MANIFEST |

Trạng thái PR sau đợt 5:

- Đã ở `main` (bản này chỉ còn giữ cùng nội dung): #118, #125, #151, #145, #137, #176, #171.
- Còn gộp riêng trong bản này (PR mở): #114, #116, #121, #127, #132, #133, #135, #146, #148, #149, #162, #163, #165, #166,
  #172, #177, #178; base của stack: #115, #124, #129, #130, #153, #160.

PR có mặt vì là base của stack ở trên (merge head của PR trên cùng kéo theo các commit này, không merge riêng):
#115 `v1.0/a-demo-cohort-encoding` `6ee80be`, #124 `v1.0/c-container` `833f814`, #129 `v1.0/a-monitor-v2` `4948bc6`,
#130 `v1.0/c-monitoring-stack` `5c2bd22`, #133 `v1.0/c-ops-dashboard` `0f4efb1`, #153 `v1.0/a-monitor-psi-recal` `4f487f7`,
#160 `v1.0/a-monitor-ttl-drift` `f73c72f`.

## PR bị bỏ

Không bỏ PR nào trong danh sách ứng viên (cả đợt 1 và đợt 2). Không có xung đột ý nghĩa contract/ML/policy
phải bỏ PR.
Ngoài phạm vi theo yêu cầu: #131 và các PR base `v1.0/d-rag-lab` (RAG lab).

## Cách giải xung đột

- **`PACKAGE_MANIFEST.sha256`** (mọi lần): mọi path nằm trong hunk xung đột được tính lại sha256 từ nội dung file
  đã merge trong cây làm việc; dòng ngoài hunk giữ nguyên; giữ thứ tự byte của path. Sau mỗi merge kiểm
  `sha256sum -c` toàn bộ manifest: 0 dòng lệch. Không có path nào bị xóa.
- **#132 `deployment/server.env.example`**: #116 và #132 đặt cùng giá trị `SOC_ML_BUNDLE_DIR` (seed 42) và
  `SOC_ML_THRESHOLD_OVERRIDE` (t_R); chỉ khác chú thích. Lấy chú thích của #132 (đề xuất nâng production, có
  hướng dẫn rollback). Giá trị cấu hình không đổi nên không có ý nghĩa ML/policy khác.
- **#145 `app/ui/alerts/FlowDetailsModal.tsx`**: hai import khác nhau ở cùng dòng (`FeatureDeviationChart` của
  #135, `SCORE_HINT` của #145). Giữ cả hai.
- **#145 `llm/handoff/v1.0.0/artifact-manifest.json`**: xung đột đã biết ở dòng hash `app/ui/brief/IncidentBrief.tsx`.
  File `IncidentBrief.tsx` tự merge và trùng đúng bản của #137 (sha256 `c89f460a...`); dòng hash lấy theo file đã
  merge (tức phía #137), rồi dòng `artifact-manifest.json` trong PACKAGE_MANIFEST được tính lại.

- **Đợt 2, #133 `deployment/monitoring/grafana/dashboards/soc-operations.json`**: cùng sửa chuỗi markdown của panel
  "Cách đọc và giới hạn". #133 đổi câu về cột ngưỡng (`Ngưỡng t_R`, đủ chữ số, chỉ là ngưỡng khóa khi chạy model
  production theo registry); #163 thêm mục **Sức khỏe model** và sửa dòng "Chưa có metric". Giữ cả hai: câu
  ngưỡng của #133, mục Sức khỏe model và dòng Chưa có metric của #163. Chỉ là chữ, không đổi query/ngưỡng.
  Phần đổi cột (override unit `string`, tên cột) tự merge.
- **Đợt 2, #165**: chỉ PACKAGE_MANIFEST; `docker-compose.yml`, `Dockerfile`, `container.yml` tự merge với #149.
- **Đợt 2, #137**: `artifact-manifest.json` tự merge (phía bản xem trước vẫn là hash cũ của #137 nên lấy hash mới
  của #137); hash `IncidentBrief.tsx` khớp file đã merge.
- **Đợt 2, #145**: chỉ PACKAGE_MANIFEST; `App.tsx` tự merge, giữ `alert={briefAlert}` của commit bản xem trước
  và thêm popup, `onShowFlow` của #145.
- **Đợt 2, #166 `llm/handoff/v1.0.0/artifact-manifest.json`**: hai phía cùng thêm entry vào cuối mảng artifact
  (#137: các file UI brief; #166: `llm/openrouter.py`, `llm/providers.py`, `tests/llm/test_openrouter.py`). Giữ cả
  hai, không trùng path, mọi hash mới khớp file. `brief_worker.py`, `health.py`, `config.py` tự merge, đã đọc
  lại: giữ queue/metric BriefResult của #125 #151 và chọn provider, `begin_job`, ghi `model_version` thực tế,
  check `/ready` `brief_llm_configured` của #166. Với `SOC_BRIEF_WORKER=gemini` thiếu key, `/ready` nay trả 503
  (hành vi mới của #166); alert vẫn được ghi.
- **Đợt 3, #172 `app/ui/App.tsx`**: hai khối import khác nhau ở đầu file (popup brief lỗi của #145 và banner
  `DetectorDegradedBanner` của #172). Giữ cả hai; phần render tự merge. PACKAGE_MANIFEST tính lại như trên.
  Test `tests/app/test_detector_health_status.py`, `tests/app/test_monitor_status_metrics.py`: 28 passed.
- **Đợt 4, #176** (ba file UI, base của #176 là `main` nên chưa có prop `policyVersion` của #145 và state toast của
  #145): hai phía sửa cùng chỗ nhưng ý nghĩa độc lập (#145: nhãn binary-review; #176: nguồn số đếm và phân trang).
  Giữ cả hai, không bỏ hành vi nào:
  - `App.tsx`: nhận trang từ `loadAlertWindow` (#176), rồi `setAlerts`, `alertsRef` và `notifyBriefFailures` (#145) chạy
    trên các alert đã tải; truyền cả `policyVersion` (#145) và `total`/`onLoadMore`/`isLoadingMore` (#176).
  - `AlertTable.tsx`: props gộp; giữ `binaryReview`, `SCORE_HINT` (#145) và nhãn "Đang hiện X/Y", nút "Tải thêm" (#176).
  - `StatCards.tsx`: số đếm lấy từ `/alerts/count` (#176). Thẻ thứ hai giữ quy tắc của #145: ở binary-review đếm
    `by_priority.Medium`, ngược lại Critical + High. Nhận diện binary-review vẫn theo `policyVersion` hoặc alert đã tải.
    Không đổi priority, score hay thứ tự.
  - Giới hạn đã biết: toast brief lỗi của #145 so trạng thái trên các alert đã tải; alert failed lần đầu được tải qua
    "Tải thêm" có thể sinh toast như một lần chuyển failed mới (giống hành vi cũ khi alert lọt vào top 200). Ghi cho C,
    không sửa ở đây.
  - Kiểm: `tsc --noEmit` và `vite build` đạt; `node --test app/ui/alerts/paging.test.mjs` 5 pass;
    `pytest tests/app tests/evaluation/test_monitor_stream_check.py` 316 passed, 1 failed là XPASS(strict) đã biết của
    `test_release_gate_chaos.py` (ghi ở mục cổng phát hành bên dưới), 28 skipped.
- **Đợt 5, `origin/main` `app/backend/core/config.py`**: chỉ chú thích của `brief_lease_s`. Lấy chú thích mới của `main`
  (#171: deadline tổng `D_LLM_TOTAL_DEADLINE_SECONDS`, mặc định 60 s, tối đa 120 s) và giữ câu về
  `LLM_PROVIDER=gemini_then_openrouter` của #166. Giá trị cấu hình không đổi.
- **Đợt 5, `origin/main` `llm/handoff/v1.0.0/artifact-manifest.json`**: giữ ba entry OpenRouter của #166 ở cuối mảng;
  hash `IncidentBrief.tsx` và `tests/llm/test_brief_claim_sources_ui.py` lấy theo file đã merge. Lệch còn lại vẫn là 7
  entry đã biết (dưới đây).
- **Đợt 5, #178**: chỉ PACKAGE_MANIFEST; `App.tsx` tự gộp (giữ banner #172, `alert={briefAlert}` của commit bản xem
  trước, phân trang #176). Diff so với commit trước chỉ là phần sửa toast của #178.
  Kiểm: `tsc --noEmit`, `node --test tests/app/test_brief_failure_toasts.mjs` 11 pass, Playwright toast/phân trang, popup
  brief lỗi và safety copy 20 passed; `pytest tests/app tests/llm` 1191 passed, 1 failed là XPASS(strict) đã biết của
  `test_release_gate_chaos.py`, 69 skipped.
- Kiểm thêm: 7 entry của `artifact-manifest.json` (báo cáo D v0.3/v0.5, fixture `brief_job.uc0*.json`) lệch
  hash so với file; lệch y hệt trên `main` `f17c793`, không do bản tích hợp.

## Commit chỉ cho bản xem trước (không thuộc PR nào)

`preview(ui): chỉ cho bản xem trước tích hợp, nối huy hiệu Đang tạo`: hai chỗ #145 ghi là C còn thiếu sau khi
#137 và #145 cùng merge:

1. `app/ui/App.tsx`: truyền `alert={briefAlert}` cho `IncidentBrief` (để panel hiện huy hiệu "Đang tạo" khi chưa có BriefResult).
2. `app/ui/alerts/AlertRow.tsx`: ô "Đang tạo" thành nút gọi `onViewBrief`.

Đây là thay đổi vùng C để quay clip, không đề xuất merge từ branch này; C quyết định có làm trong PR riêng hay không.

Đợt 2: head mới của #145 (`98470d8`) thêm popup và `onShowFlow` nhưng vẫn không truyền `alert={briefAlert}` và
không đổi ô "Đang tạo" thành nút, nên commit này được giữ (không revert).

Đợt 5: `main` (đã có #145, #137) vẫn chưa truyền `alert={briefAlert}` và chưa đổi ô "Đang tạo" thành nút, nên commit
này vẫn giữ.

## Phần thêm cho clip (vùng A, `evaluation/e2e/`)

- `evaluation/e2e/clips.py`: 11 kịch bản S01-S11, mỗi kịch bản một clip có overlay tiếng Việt và bất biến tự động.
- `evaluation/e2e/llm_fault_launcher.py`: chạy uvicorn sau khi cài lỗi giả lập (503/429 của provider trong process,
  giữ generator stub tới khi có file). Không đổi code sản phẩm.
- `evaluation/e2e/encode_clips.py`: webm -> `SNN-<slug>.mp4`, trích khung hình để xem kiểm.
- `evaluation/e2e/scenarios.py`: thêm thuộc tính `launcher` cho `Server` (mặc định `uvicorn`, hành vi cũ giữ nguyên).
- `.github/workflows/e2e-clips.yml`: chạy khi push branch này: job clip (S01-S09, S11), job cổng phát hành (#149),
  job Grafana (S10, compose profile monitoring).
- Đợt 2 (`clips.py`, workflow): S01 đối chiếu model với stage production của registry (DEC04 seed 42) qua header,
  `/api/v1/status` và Prediction; S05 kiểm popup brief lỗi của #145 (xuất hiện khi brief chuyển failed, đúng mã
  lỗi, nút "Xem alert" mở đúng alert), nút "Xem chi tiết flow" trong panel lỗi (#137) và `/ready` của #166; S10
  kiểm bảng model (DEC04, ngưỡng `0.617296224162088` đủ chữ số) và cuộn tới đúng tiêu đề hàng "Sức khỏe model",
  dừng để thấy trọn 3 panel. Job Grafana thêm bước `container_smoke.py model` (mặc định compose của #165).

- Đợt 3, S12 "luồng liên tục" (một clip dài, đoạn chờ tua nhanh):
  - `evaluation/e2e/s12.py`: ghép luồng 3.000 event validation (demo-val 1.000 rồi monitor-shift 2.000, tiền tố
    `dv-`/`ms-`, run_id mới, không nhãn, không test split), 10 event/giây; lỗi LLM 503 giả lập ở event 300-399;
    TTL -1 hop ở event 1500-2499 (sửa phía simulator); monitor theo lô mỗi 15 giây trên
    `GET /api/v1/runs/{run_id}/events` bằng `monitor_live`/`monitor_status` với ngưỡng đã khóa, ghi file trạng thái
    vào thư mục compose mount; analyst (biểu đồ feature, brief, claim, đóng case, audit); Grafana cả phiên.
  - `evaluation/e2e/compose.s12.yml`: override chạy backend qua `llm_fault_launcher`, mount thư mục lỗi giả lập.
  - `evaluation/e2e/llm_fault_launcher.py`: thêm lỗi cho generator stub khi có file (`E2E_STUB_FAULT_FILE`, 503/429).
  - `evaluation/e2e/encode_clips.py`: mã hóa theo timeline (mỗi đoạn một tốc độ, dải chữ ghi tốc độ và "brief stub"),
    mã hóa từng đoạn rồi ghép để không hết bộ nhớ.
  - `evaluation/e2e/clips.py`: thêm S12, mục "Bỏ qua (không tính)"; workflow thêm job `s12` (`workflow_dispatch`
    với `jobs=s12` chỉ chạy job này).
  - Merge #172 (banner) trước khi quay vì CI của #172 xanh; bất biến banner được kiểm thật, không bỏ qua.

- Đợt 4, S12 sửa theo #177 và #176:
  - `evaluation/e2e/s12.py`: nguồn là ba lát cùng đợt ghi P2: demo-val (`dv-`), `unsw-v2-monitor/shift` event
    1000-1999 (`ms-`), demo-val lặp lại (`dv2-`); vẫn 3.000 event, lỗi LLM ở event 300-399, TTL -1 ở event 1500-2499.
    Lát ghi trong `sources[].slice` của manifest phiên. Trước khi mở trình duyệt, kịch bản chạy
    `monitor_stream_check.capture_trace_preflight` trên luồng đã ghép; `ok` sai thì dừng, không phát
    (`stream-preflight.json`). Bất biến mới: kênh capture_trace không báo cửa sổ nào trước đoạn TTL (ghi số cửa sổ báo
    trong/sau). Bất biến "API = UI" viết lại cho phân trang của #176: tổng phải > 200; trang đầu có thẻ Tổng Cảnh Báo =
    API = `/alerts/count`, nhãn "Đang hiện 200/Y" với Y = API, nút "Tải thêm"; bấm "Tải thêm" tới khi bảng đủ Y hàng
    và nhãn, nút biến mất. Các bất biến cũ giữ nguyên. Không chỉnh ngưỡng monitor.
  - `evaluation/e2e/s12_local.py`: nguồn cùng đợt P2 (demo-val 0-299 rồi shift 1000-1899, 1.200 event, ước tính khoảng
    184 alert), TTL -1 ở event 900-1199, cùng kiểm luồng trước khi phát và bất biến capture_trace; khai báo trước khi
    chạy, chưa chạy (không gọi LLM ở đợt này).
  - `evaluation/e2e/llm_fault_launcher.py`: lỗi provider giả lập áp cả host OpenRouter; thêm
    `E2E_PROVIDER_FAULT_FILE` (bật/tắt theo file, 503/429 trong process, không rời máy, không tốn token) để bản local
    có đoạn lỗi LLM. `s12_local.py` dùng nếu có biến này, không có thì bất biến popup ghi bỏ qua như trước.
  - `evaluation/e2e/encode_clips.py`: `--max-mb`; job `s12` dùng 6,9 MB (mã hóa lại hai lượt theo thời lượng).
  - Test: `tests/evaluation/test_e2e_clips.py` thêm kiểm ba lát cùng đợt, luồng cũ bị chặn ở cửa sổ chứa event 1000,
    tách capture_trace theo đoạn TTL, lỗi OpenRouter theo file không gọi mạng.

- Đợt 5, S12 kiểm phần sửa của #178 (`evaluation/e2e/s12.py`, hàm `ui_vs_api`), 3 bất biến mới, 22 bất biến cũ giữ nguyên
  tên và điều kiện:
  - popup tóm tắt lúc mở trang dùng số brief failed của backend: số đầu popup = số failed theo API = `by_brief_status.failed`
    của `/alerts/count`, không phải câu "trong các alert đã tải";
  - bấm "Tải thêm" không bật popup "vừa lỗi" (loại `single`/`group`) cho alert đã failed từ trước: theo dõi 6,5 giây sau mỗi
    lần bấm (hơn một chu kỳ polling), cần ít nhất một alert failed cũ nằm trong các hàng mới tải để bất biến có nghĩa;
  - popup không che nút "Tải thêm": không đóng popup trước khi bấm; cuộn tới cuối trang, kiểm điểm giữa nút thuộc nút
    (`elementFromPoint`) và khung nút không giao phần nhìn thấy của popup, rồi bấm thường (không force). Nút bị che thì ghi
    lại, đóng popup rồi bấm để kịch bản chạy tiếp. Cần ít nhất một lần bấm khi popup còn hiện.
  - Đối chứng cục bộ trên UI build thật với API fixture 450 alert, 45 failed (không backend, không LLM): bản trước #178
    (`d251232`) trượt cả 3 bất biến mới (popup "20 alert có brief lỗi" khi backend có 45; popup gộp "20 brief lỗi gần đây"
    sau lần "Tải thêm" đầu; popup che nút), bản có #178 đạt cả 3.

## S12L: bản local với brief LLM thật (commit `61013ae`, chạy local một lần, không phải CI)

- `evaluation/e2e/s12_local.py`: 1.200 event validation (demo-val 300 đầu, monitor-shift 900 đầu), 10 event/giây,
  TTL -1 hop ở event 836-1199; brief do worker thật qua OpenRouter (`google/gemini-3.5-flash-lite`, prompt
  `source-brief-v8`); không Grafana/Prometheus, không lỗi giả lập (cơ chế sẵn có không áp cho `OpenRouterGenerator`).
- 13/14 bất biến đạt: 86 alert, 85 brief ready, 1 failed (`ERR_LLM_CITATION`), mọi BriefResult `openrouter:...`,
  không mất alert, mọi event có kết quả, model DEC04, audit đóng case, ttl_drift và banner đúng đoạn lệch.
  86 lời gọi LLM, 267.797 token, chi phí ước tính 0,148 USD theo giá công bố (chưa đối chiếu hóa đơn).
- **Phát hiện (vùng D, `app/ui/brief/briefStatus.ts`)**: huy hiệu nguồn sinh chỉ nhận `model_version` bắt đầu bằng
  `gemini-`, nên brief `openrouter:...` hiện "Chưa xác định nguồn sinh brief".
- Giới hạn: nguồn event trộn đợt P2 (demo-val) với đợt P1 (shift 0-999) nên kênh `capture_trace` báo ở cả hai cửa
  sổ (do kịch bản, xem #177); không phải đánh giá chất lượng brief.

## Kết quả CI S12 (đợt 5, commit `134e458`, run 48590674546)

- 25/25 bất biến đạt ngay lần chạy đầu (22 cũ và 3 mới cho #178), clip 6:07, 6.727.358 byte. Phiên giống đợt 4: 674 alert,
  2.326 not_flagged, 629 ready, 45 failed (`ERR_LLM_HTTP_503`), ttl_drift 0/2 trước, 5/6 trong/sau, capture_trace 0/2 và 0/6.
- Popup tóm tắt lúc mở trang: "45 alert có brief lỗi (29 trong các alert đã tải; ...)", 45 = API = `/alerts/count`.
- Ba lần "Tải thêm" tải lên 16 alert đã failed từ trước: không popup "vừa lỗi" nào.
- Không đóng popup trước khi bấm: ở cuối trang nút "Tải thêm" ở y 652-684, đỉnh popup ở y 778 (khung 900); 2 lần bấm khi
  popup còn hiện, không lần nào bị che.
- Phát hiện vùng C của đợt 4 (popup cho alert cũ khi tải thêm, số tóm tắt theo alert đã tải, popup che nút) không còn
  trên bản có #178.

## Kết quả CI S12 (đợt 4, commit `75c96b2`, run 48564267413)

- 22/22 bất biến đạt, clip 5:49, 6.715.515 byte (mã hóa lại hai lượt, 151 kbps). Kiểm luồng trước khi phát: không
  cửa sổ capture_trace nào báo. Phiên: 674 alert (bằng dự kiến offline của #177), 2.326 not_flagged, 629 ready, 45 failed
  (đủ 3.000 event, mẫu số 674), không mất alert khi LLM lỗi. ttl_drift: 0/2 cửa sổ trước đoạn lệch, 5/6 trong/sau.
  capture_trace: 0/2 trước, 0/6 trong/sau. UI: thẻ Tổng Cảnh Báo 674 = API = `/alerts/count`, trang đầu
  "Đang hiện 200/674 alert", ba lần "Tải thêm" ra đủ 674 hàng. P95 độ trễ alert 0,0293 giây (chỉ báo số).
- Lần trước trên cùng kịch bản (run 48561204981, `58e427e`): 21/22, dừng ở lần bấm "Tải thêm" thứ hai vì popup brief
  lỗi che nút (lỗi kịch bản; commit `75c96b2` đóng popup trước mỗi lần bấm).
- **Phát hiện (vùng C, tương tác #145 với #176)**: lần "Tải thêm" đầu làm hiện popup "8 brief lỗi gần đây" cho 8 alert
  đã failed từ khoảng 278 giây trước, chỉ là lần đầu được tải lên bảng. Popup tóm tắt lúc mở trang đếm trên alert đã tải
  ("29 alert có brief lỗi" khi API có 45). Popup góc phải dưới che nút "Tải thêm".
- Ghi nhận: `alerts_15m`/`failed_15m` của Prometheus (463/0) không khớp API vì cửa sổ 15 phút không bao trọn đầu phiên,
  như lần trước; không phải bất biến.

## Kết quả CI S12 (đợt 3, commit `5a1dc0d`, run 48550711039)

- 18/19 bất biến đạt, clip 5:26. Đạt: không mất alert khi LLM lỗi (390/390, 45 brief failed vẫn giữ
  score/priority), mọi event có kết quả (2.610 not_flagged, 345 ready, 45 failed), popup trong đoạn lỗi, phục hồi,
  analyst và audit đóng case, ttl_drift chỉ báo trong/sau đoạn lệch, `soc_monitor_degraded=1`,
  `SocTTLDriftDegraded` firing, Grafana và banner đổi trạng thái, model DEC04 trên mọi Prediction, brief đủ mẫu số.
  P95 độ trễ alert 0,0284 giây (log simulator, chỉ báo số).
- **Phát hiện (vùng C)**: số alert UI khác API. UI gọi `GET /alerts?limit=200` nên bảng và thẻ "Tổng cảnh báo"
  dừng ở 200 khi phiên có 390 alert, không phân trang và không báo danh sách bị cắt.
- Lần trước (run 48546362293, `57735d4`) cùng kết quả 18/19; chỉ đổi tốc độ đoạn chờ cuối để clip đủ 5 phút.
- Job `s12` báo failure do bước "Fail if invariants failed" (phát hiện trên), artifact vẫn đủ.

## Kết quả CI lần trước (đợt 1, commit `e591b5d`, run 48522144398)

- Clip: S01-S04, S06-S09, S11 đạt hết bất biến; S10 9/9 nhưng khung hình không thấy hàng "Sức khỏe model"
  (bước cuộn bắt nhầm chữ "Sức khỏe model" trong panel Cách đọc ở đầu trang).
- **Phát hiện S05** (19/22): với cả 503, 429 và cấu hình sai, panel brief lỗi có BriefResult không có nút
  "Xem chi tiết flow", chỉ có câu hướng dẫn dùng nút trên bảng alert. Đã sửa ở #137 `836e7b8` (prop `onShowFlow`)
  và #145 `98470d8` (truyền prop, thêm popup báo brief lỗi).
- Stack compose của job Grafana phục vụ bundle cũ `v0.2.0_f2_optimized` (ngưỡng 0,85) thay vì model production
  DEC04: compose không đặt `SOC_ML_BUNDLE_DIR`/`SOC_ML_THRESHOLD_OVERRIDE` và image không chứa bundle DEC04.
  Đã sửa ở #165 `dc6f592`.
- Job cổng phát hành (#149): 23 pass, 2 fail do **XPASS(strict)**: hai test `xfail(strict=True)` ghi phụ thuộc
  đã được thỏa trên bản tích hợp nên pass ngoài dự kiến:
  1. phát hiện từ #133 (BriefResult failure làm job thành `done` nên `brief_queue.terminal_errors` không thấy
     lỗi LLM): trên bản tích hợp metric BriefResult theo `error_code` của #151 (`3b2f1af`) có mặt nên test thấy lỗi;
  2. `test_r6_status_endpoint_reports_serving_model` (phụ thuộc #116: `/api/v1/status` đọc `SOC_ML_BUNDLE_DIR`).
  Đây không phải lỗi sản phẩm; C cần bỏ marker xfail khi #116 và PR liên quan vào `main`.

## Kiểm tra trên bản tích hợp

- `python scripts/test_validate_specs.py`: 31 test OK.
- `python scripts/validate_specs.py`: metadata hợp lệ.
- `shasum -a 256 -c PACKAGE_MANIFEST.sha256`: 0 dòng lệch.
- Test sản phẩm và clip chạy trên GitHub Actions (CI và `e2e-clips`), không chạy trên máy cá nhân. Kết quả
  ghi trong báo cáo clip, không ghi ở đây để tránh gán kết quả cho commit khác.
