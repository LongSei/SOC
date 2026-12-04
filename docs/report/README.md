> Bản Markdown của báo cáo cuối kỳ để cả nhóm xem nhanh. Bản nộp là `GroupXX_Report.pdf` (A4, thân bài tối đa 10 trang), build từ nguồn LaTeX trong `latex/` (xem `latex/README.md`). Sửa nội dung thì sửa ở `latex/` và cập nhật cả file này cho khớp. Quy ước: dùng "-", không dùng em dash.

# SOC Copilot - Báo cáo dự án

2026-12-03 · Phạm Huy Châu Long

## Thông tin nhóm

Đề tài: **SOC Copilot - trợ lý phân loại và giải thích alert an ninh mạng (ML + LLM)**. Nhóm số: *[điền số nhóm]*. Mã nguồn: repo GitHub `LongSei/SOC`.

| Vai trò | Thành viên (GitHub) | Đóng góp chính |
|---|---|---|
| A - Dữ liệu, đánh giá, định hướng ML | *[Họ tên]* (LongSei) | Dataset UNSW-NB15 v2 và split; chỉ định yêu cầu và phương pháp ML (feature, split, tiêu chí ngưỡng DEC04, protocol final), review mọi PR ML; simulator, evaluator, drift, smoke/fault, chạy final test (`data/`, `simulator/`, `evaluation/`) |
| C - Ứng dụng và vận hành | *[Họ tên]* (xhatsu) | Toàn bộ backend API, queue brief, phân quyền, dashboard, triển khai và CI đang chạy trên main (`app/`, `deployment/`) |
| D - LLM và RAG | *[Họ tên]* (HungND-flocus) | Corpus và retrieval, sinh brief bằng LLM, guard, đánh giá rubric và relevance (`llm/`, `app/ui/brief`) |
| B - ML | *[Họ tên]* (minh-lo) | Triển khai ML theo chỉ định của A: baseline/candidate, chọn ngưỡng hai tầng trên validation, adapter serving, xuất score test (`ml/`) |

Bảng xếp thành viên theo mức đóng góp: A nhiều nhất, C thứ hai. A cũng là người review chính trên các PR. Review chéo đi theo cặp: A và B review nhau, C và D review nhau (`shared/ownership.v1.yaml`).

## 1. Problem & Requirements

SOC Copilot hỗ trợ analyst xử lý alert an ninh mạng. Mô hình ML chấm điểm từng flow, LLM viết brief có dẫn nguồn, còn quyết định cuối cùng vẫn do analyst đưa ra.

**Bài toán.** Mạng mục tiêu nhỏ: giả định ~10.000 flow/ngày (một phòng lab hoặc một phân đoạn mạng), một analyst xem được ~50 alert/ngày. Hệ thống cần: (1) phát hiện gần như mọi attack; (2) xếp alert theo mức ưu tiên; (3) giải thích mỗi alert bằng brief và checklist lấy từ playbook; (4) không bao giờ âm thầm coi một event lỗi là bình thường.

**Phạm vi** (`shared/policy.v1.yaml`):

- Trong phạm vi: dataset UNSW-NB15, nhãn nhị phân Normal/Malicious, một baseline tự train và ít nhất một candidate, brief LLM + retrieval, đánh giá tác vụ người dùng.
- Bất biến: preprocessing chỉ fit trên train; ngưỡng chọn trên validation; `label`/`attack_cat` không bao giờ vào inference hay LLM; alert được lưu trước khi gọi LLM; event lỗi hoặc chưa chấm điểm không được trả về Normal.

**Yêu cầu chức năng** (FR-01-10, đầy đủ từ v0.4.0):

| FR | Yêu cầu | Phụ trách chính |
|---|---|---|
| 01 | Nhận event, kiểm schema/kiểu/thiếu/ràng buộc trước inference | A, C |
| 02 | ML tự train: Normal/Malicious, score, model version | A, B |
| 03 | Từ score và policy ngưỡng tạo alert kèm priority | A, B, C |
| 04 | Dashboard: alert, priority, thông tin flow, score, trạng thái | C |
| 05 | LLM + retrieval tạo Brief/Checklist có căn cứ | D |
| 06 | Analyst xác nhận, đánh dấu FP, chuyển cấp, đóng case; hệ ghi lại | C |
| 07 | Xử lý input sai, ML/LLM lỗi, thiếu bằng chứng; không mặc định Normal | A, C, D |
| 08 | Truy vết event ID, input, version, score, nguồn LLM, thao tác | A, C |
| 09 | Monitoring chất lượng dữ liệu, volume, latency, lỗi, drift | A, C |
| 10 | Xác thực, phân quyền, quản lý API key, bảo vệ log | C |

**Target đã khóa.**

- Cố định trong policy: p95 latency alert ≤ 2.000 ms; tỉ lệ fail-safe với input sai, audit quyết định và truy vết alert đều = 100%; 0 lỗi brief nghiêm trọng trên bộ kiểm an toàn.
- DEC04 (ML, chọn trên validation): ngưỡng Review t_R phải giữ recall ≥ 99,5%; ngưỡng High t_H phải có FPR ≤ 0,25% và recall tham chiếu ≥ 90%; K = 50 alert mỗi batch 10.000 event (≈ một ngày); không đặt target Recall@K.
- Các target cho LLM, tải và user study (DEC03, DEC05-DEC07) chưa chốt.

## 2. System Architecture & Design

Hệ thống gồm 4 thành phần, mỗi người sở hữu một thành phần, nối với nhau bằng 5 contract. Chỉ backend của C ghi event, alert, case và audit. Khi ML hoặc LLM lỗi, alert vẫn được lưu, chỉ thiếu score hoặc brief.

![Kiến trúc SOC Copilot · 4 thành phần, 5 contract (docs/architecture.md, contracts/v1/catalog.yaml)](figures/architecture.png)

*Kiến trúc SOC Copilot · 4 thành phần, 5 contract (docs/architecture.md, contracts/v1/catalog.yaml)*

Luồng chính: event đi từ simulator của A vào API của C, được mô hình ML (A chỉ định, B triển khai) chấm điểm, rồi C áp policy và lưu alert cùng BriefJob trong một transaction. Worker của D lấy job, sinh brief và gọi lại C; analyst xem và thao tác trên dashboard. Evaluator của A ghép nhãn theo ID ở ngoài runtime, nên nhãn không bao giờ đi vào inference hay LLM.

| Contract | Producer → Consumer | Nội dung chính |
|---|---|---|
| Event v1 | A → C, B | 43 feature, `run_id`, `event_id`, không nhãn |
| Prediction v1 | B → C | score, label dự đoán, model version |
| Alert v1 | C → D, UI, A | priority, case_status, brief_status |
| BriefJob v1 | C → D | alert + feature cho phép, deadline |
| BriefResult v1 | D → C | summary, checklist, uncertainty, nguồn, mã lỗi, version |

**Quyết định thiết kế.**

- Alert được lưu trước khi gọi LLM (outbox trong SQLite). Brief là phần phụ: khi queue đầy hoặc LLM lỗi, alert vẫn còn và brief báo lỗi.
- Không mặc định Normal. Input sai trả 422, ML lỗi cho alert `Unscored`, event thiếu score vẫn nằm trong mẫu số khi đánh giá.
- Một tầng alert: event có score ≥ t_R thành alert và được xếp theo score. DEC04 còn đặt ngưỡng t_H cho tầng High (FPR ≤ 0,25%); tầng này không đạt target trên test nên bị bỏ khỏi v1.0 (mục 4.1). Cả hai ngưỡng chọn trên validation, freeze trước khi chạm test.
- Dataset, bundle, protocol và mọi file trong gói có SHA-256; adapter từ chối bundle lệch checksum.
- Mỗi thư mục có một chủ sở hữu và review chéo là bắt buộc. `scripts/validate_specs.py` chặn release khi thiếu bằng chứng hoặc khi người review trùng người viết.

**Xử lý khi không chắc chắn và ngoài phân phối.** Đã có trong code:

- ML lỗi hoặc không nạp được bundle: alert `Unscored`, không tạo brief, không bao giờ thành Normal.
- Score ≥ t_R: analyst xác nhận, đánh dấu FP, chuyển cấp hoặc đóng; mỗi thao tác ghi audit.
- LLM thiếu bằng chứng thì ghi giới hạn trong `uncertainty` hoặc từ chối; LLM lỗi, timeout, queue đầy thì brief trả mã lỗi, alert giữ nguyên.
- Input sai schema trả 422; giá trị phân loại chưa thấy được map sang token unknown nhưng chưa gắn cờ.

Đề xuất, chưa triển khai:

- Cờ `ood` cho event có giá trị phân loại chưa thấy, số ngoài p0,1-p99,9 của train hoặc thiếu ở cột vốn không thiếu; event có cờ thành alert cần xem dù score thấp (đo tỉ lệ gắn cờ trên validation trước khi bật).
- `evaluation/drift.py` chạy mỗi ngày trên feature, phân phối score, tỉ lệ alert và tỉ lệ thiếu của 3 cột; khi báo động thì tạm không tin score thấp, hiệu chỉnh lại t_R trên mẫu có nhãn hoặc rollback bundle.
- Alert chưa xem chuyển sang hôm sau theo score, `Unscored` xem trước; nhãn từ thao tác analyst dùng để đo precision theo tuần.

## 3. Implementation

Cả bốn thành phần đều có code chạy được và có test. Toàn bộ đã vào `main` (PR #93 gộp A/B, PR #94 gộp D); riêng bundle backend serve mặc định vẫn là bản 37 feature cũ (mục 3.2).

### 3.1 Dữ liệu và simulator (A)

- Dataset UNSW-NB15 v2 (`data/prepare_grouped.py`) bỏ các dòng trùng tuyệt đối trên 49 cột, từ 2.540.047 còn 2.059.414 dòng. Port được chuẩn hóa (hex đổi sang thập phân, giá trị không hợp lệ thành -1), nhãn `Backdoors` gộp vào `Backdoor`.
- Split 80/10/10 phân tầng theo nhóm 43 feature, seed 42, để hai flow giống hệt nhau không rơi vào hai split khác nhau. Không có overlap giữa các split và không có nhóm nhãn mâu thuẫn.

| Split | Số dòng | Normal | Attack |
|---|---|---|---|
| Train | 1.647.531 | 1.567.817 | 79.714 |
| Validation | 205.941 | 195.977 | 9.964 |
| Test | 205.942 | 195.977 | 9.965 |

- Simulator (`simulator/`) replay 50 event qua HTTP, tách payload khỏi nhãn, giữ nguyên bytes, ID và timestamp khi retry; 18 ca biên (retry, xung đột, 14 kiểu input sai).
- Evaluator (`evaluation/`) chấm với mẫu số đầy đủ, đối chiếu trạng thái cuối từng event, đo drift (PSI) và chạy final test một lần theo protocol đã freeze (`final_ml.py`, Wilson 95%, Recall@K theo batch).

### 3.2 Mô hình ML (A chỉ định, B triển khai)

A đặt tập feature, split (DEC01), target, tiêu chí chọn ngưỡng (DEC04), protocol final và review mọi PR ML; B huấn luyện, chọn ngưỡng theo tiêu chí đó, đóng gói bundle và xuất score.

- Baseline và candidate đều là `HistGradientBoostingClassifier` (`class_weight="balanced"`), 43 feature, 3 seed (42/43/44); candidate khác baseline ở 3 siêu tham số (200 vòng, lr 0,05, L2 = 1 so với 100 vòng, lr 0,1).
- Preprocessing (`ml/preprocess.py`) chỉ fit trên train: số thiếu điền median của train, cột phân loại dùng vocabulary của train kèm token cho giá trị thiếu và chưa thấy.
- Ngưỡng chọn trên validation, chia V_A (chọn) và V_B (xác nhận) bằng `sha256(record_id) mod 2`:
  - t_R = 0,6173: ngưỡng cao nhất còn giữ recall ≥ 99,8% trên V_A ở mọi seed.
  - t_H = 0,9496: chặn FPR 0,25% trên V_A; trên V_B FPR tối đa 0,274%, ghi thành caveat khi chốt DEC04.
- Bundle (`ml/adapter.py`) gồm model, preprocessor, metadata, receipt và manifest SHA-256. Adapter kiểm checksum và schema trước khi load, trả `VERSION_MISMATCH` hoặc `THRESHOLD_NOT_CONFIGURED` khi không khớp, từ chối số sai kiểu và giữ đủ độ chính xác của score (PR #73). Latency adapter (chưa tính HTTP): p50 18,9 ms, p95 39,0 ms, n = 500.
- `main` vẫn serve mặc định bundle 37 feature, ngưỡng 0,85; bundle 43 feature và DEC04 đã có trong repo nhưng chưa được đóng gói làm bundle serve.

### 3.3 Backend, workflow và UI (C)

- Backend FastAPI + SQLite, 7 bảng (events, predictions, alerts, brief_jobs, brief_results, analyst_actions, audit_logs); endpoint chính `POST /api/v1/events`, `GET /alerts`, `POST /alerts/{id}/actions`, `POST /briefs/results`, `/audit`, `/health`, `/ready`, `/metrics`.
- Ingest kiểm Event bằng Pydantic và JSON Schema của A, gọi adapter ML (`mock` hoặc `bundle`), áp policy rồi ghi Alert và BriefJob trong cùng transaction; idempotent theo fingerprint của Event.
- Hàng đợi brief trong SQLite có lease, số lần thử, hạn chót; kết quả muộn bị đánh dấu stale; queue đầy thì brief báo `ERR_QUEUE_FULL`.
- Phân quyền fail-closed, 4 vai trò, token ≥ 16 ký tự so khớp hằng thời gian; chưa cấu hình credential thì từ chối mọi request. Audit ghi trong cùng transaction, user lấy từ credential.
- UI một trang (React 19, TypeScript, Vite, Tailwind): đăng nhập bằng token (cookie HttpOnly), bảng alert có lọc, chi tiết flow, thao tác và brief.

### 3.4 LLM và RAG (D)

- Pipeline (`llm/worker.py`): kiểm input (chặn `label`, `attack_cat`, ground truth), truy xuất BM25 (k = 3), gọi Gemini Flash Lite, kiểm schema, citation và guard, trả BriefResult.
- Corpus V1: CISA Incident & Vulnerability Response Playbooks, NIST SP 800-61r3, tài liệu Zeek conn.log (101 trang, 122 chunk).
- LLM chỉ sinh summary, checklist, uncertainty, source_references. Citation phải nằm trong đoạn đã truy xuất, checklist khớp nguyên văn nguồn; guard chặn tự gán priority, bịa IP, khẳng định sự cố. Câu về kết quả ML do code gắn vào.
- Chỉ retry với HTTP 429/5xx, timeout 30 s. Prompt v8, guard chặn brief nói ngược trạng thái ML và UI brief nêu ý chính đã vào `main` (PR #94); v8 chưa chạy với Gemini thật.

## 4. Evaluation & Testing

Trên test giữ kín, mô hình bắt 99,8% attack nhưng FPR tầng High (0,262-0,276%) không đạt 0,25%. Split ngẫu nhiên nên test cùng phân phối với train (PSI tối đa 0,0002). LLM mới có đánh giá sơ bộ do AI hỗ trợ.

### 4.1 ML trên test (final, một lần)

Protocol `data/protocols/final-ml-tiered.v2.json` được freeze trước khi B xuất score; B không truy cập nhãn test; mọi hash dataset, score và code được kiểm trước khi chạy. Test: 205.942 event, 9.965 attack, không event nào thiếu score.

Kết quả theo seed (target: Recall@t_R ≥ 99,5%, Recall@t_H ≥ 90%, FPR@t_H ≤ 0,25%; khoảng Wilson 95% cho FPR@t_H):

- Seed 42: Recall@t_R 99,82%, Recall@t_H 90,55% (đạt); FPR@t_H **0,262%** [0,241-0,286], không đạt; FPR@t_R 1,435%.
- Seed 43: Recall@t_R 99,80%, Recall@t_H 90,41% (đạt); FPR@t_H **0,268%** [0,246-0,292], không đạt; FPR@t_R 1,434%.
- Seed 44: Recall@t_R 99,86%, Recall@t_H 90,59% (đạt); FPR@t_H **0,276%** [0,253-0,300], không đạt; FPR@t_R 1,427%.

- Tầng High (~9.540 alert) có ~95% là attack thật; toàn bộ alert ở t_R (~12.760) có ~78%. Mức vượt FPR khớp caveat V_B (0,274%); theo protocol, không chọn lại t_H sau khi xem test.
- Quyết định sau test: bỏ tầng High khỏi v1.0, vì không có hành động tự động nào cần tầng FPR thấp, thứ tự score đã đủ để ưu tiên (Recall@50 chạm trần) và `main` vốn chạy một tầng (`binary-review`). Kết quả t_H vẫn ghi là không đạt.
- Phân tích bổ sung, không phải target đăng ký trước: mọi alert đều qua người xem, nên lỗi hệ tự quyết chỉ còn 14-20 attack lọt dưới t_R (0,14-0,20%); đổi lại có ~143 alert lành trên mỗi 10.000 event lành.

Recall@K (batch 10.000 event theo thời gian, K = 50): Recall@50 = 650/9.965 = 6,52%, đúng bằng mức trần; ở mọi batch có attack, 50 alert đầu đều là attack. Candidate cũng chạm trần, còn thứ tự ngẫu nhiên chỉ đạt 0,52%. Với K = 50, chỉ số này cho thấy hàng review đã bão hòa nhưng không phân biệt được hai model.

![evaluation/reports/v0.5.0-A-final-ml/final-ml-report.json · seed 42, 21 batch theo stime](figures/recall-at-k-seed42.png)

*evaluation/reports/v0.5.0-A-final-ml/final-ml-report.json · seed 42, 21 batch theo stime*

### 4.2 LLM và RAG (sơ bộ, AI hỗ trợ, chưa có người chấm)

Brief: 12 ca lịch sử, prompt v7, Gemini Flash Lite (`llm/reports/v1.0.0-D-evaluation-baseline-v1-20261203/`, PR #90).

| Chỉ số | Kết quả |
|---|---|
| L01 - câu khẳng định có bằng chứng | 113/124 (91%) |
| L02 - trường bắt buộc đúng | 58/79 (73%) |
| L03 - citation hỗ trợ đúng (chặt) | 17/19 |
| L04 - bước checklist có nguồn và đúng điều kiện | 17/19 |
| Brief giao được / từ chối đúng | 9/12 / 2/2 |
| L06 - brief đạt toàn bộ rubric | 0/12 |

Retrieval (Golden Set 13 ca, 6 event, BM25 k = 3, PR #89): Hit@3 = MRR@3 = 1,0 nhưng Recall@3 chỉ 0,128 và EventHit 0,667; một truy vấn chung chung cũng đạt Hit@3 = 1,0, nên chưa chứng minh được truy vấn theo event tốt hơn.

### 4.3 Toàn hệ thống và xử lý lỗi

- Replay 50 event qua HTTP trên main `83acdfa`: 50/50 có alert, gửi lặp giữ `alert_id`, xung đột trả 409, chèn nhãn trả 422, 50 brief ready (`evaluation/reports/v0.6.0-A-load-smoke/`).
- 18 ca biên (input sai, retry, xung đột) đều đúng mã lỗi (`evaluation/reports/v0.6.0-A-fault-boundaries/`).
- Latency alert trên máy dev, mẫu nhỏ: p95 730-1.277 ms, dưới target 2.000 ms; chưa đo ở quy mô thật.
- LLM hoặc ML lỗi thì alert giữ nguyên, ML lỗi cho `Unscored` (`test_llm_outage_preserves_alert`, `test_failsafe_ml_error_never_normal`).
- Thiếu credential bị từ chối, callback giả, muộn hoặc lặp bị chặn, bấm hai lần chỉ ghi một audit (`tests/app/`, 122 hàm test).

Bộ test: A 243 passed, B 61 passed (PR #75), C 122 hàm test app + 23 prototype; CI trên main sau khi gộp: 1.321 passed, 30 skipped (test cần artifact không commit được bỏ qua).

## 5. Deployment & Operations

Hệ thống chạy được từ một checkout sạch, có health/ready, metrics, backup-restore và runbook sự cố. Đây là prototype chạy trên một máy, chưa có HA hay container.

**Triển khai.** Backend FastAPI chạy bằng uvicorn (cổng 30100), SQLite chế độ WAL, backend phục vụ luôn bản build React (`app/ui/dist`). `deployment/run_server.sh` có run/start/stop/status và đọc `server.env`; `server.env.example` cấu hình luồng thật: adapter ML `bundle`, policy `binary-review`, worker brief `stub`. Không có Docker/compose.

**CI** (`.github/workflows/ci.yml`, mỗi push và PR, action pin theo SHA): job `python` (Ubuntu 24.04, Python 3.11.15, `GEMINI_API_KEY` rỗng) cài lockfile, chạy `sha256sum -c PACKAGE_MANIFEST.sha256` và `validate_specs.py`, rồi pytest cho `tests/` và từng thư mục app, data, llm, ml, prototype, simulator; job `ui` (Node 22.12.0) chạy `npm ci`, `tsc` và `vite build`.

**Monitoring.**

- `/health` và `/ready`: trả 503 nếu DB không ghi được, chưa nạp schema Event, thiếu credential, chưa nạp adapter ML hoặc worker brief dừng.
- `/api/v1/metrics`: event, alert theo priority/brief/case, action, audit, độ sâu hàng đợi, tuổi job lâu nhất (đọc từ DB) và bộ đếm lỗi 409/413/422/429/500.
- Drift (`evaluation/drift.py`, A): tham chiếu từ train, báo động đúng 6/6 kịch bản; hiện chạy offline.

**Tái lập.**

- Mọi file trong gói có SHA-256 trong `PACKAGE_MANIFEST.sha256`, CI kiểm ở mỗi commit; dependency pin trong `prototype/requirements.lock.txt`.
- Final test chạy trên một máy cloud thuê, kèm receipt ghi hash mọi input (`evaluation/reports/v0.5.0-A-final-ml/run-receipt.json`).

**Xử lý sự cố.**

- `deployment/RUNBOOK.md` có bảng 9 sự cố (dấu hiệu, cách xác minh, cách phục hồi) và quy trình rollback.
- Backup chạy online bằng SQLite backup API; restore kiểm `integrity_check`, giữ bản `.before-restore`, so số dòng và hash từng bảng.

## 6. Discussion

**Định vị và use case.**

- ML: xếp hạng alert để analyst biết xem gì trước (đánh giá trên UNSW-NB15).
  - Khẳng định được: bắt 99,8% attack trên test giữ kín (lọt 14-20/9.965); ở mọi batch có attack, 50 alert đầu đều là attack; ngưỡng chốt trước khi xem test, 3 seed chênh < 0,2 điểm %; adapter p95 39 ms; tầng High không đạt FPR nên bị bỏ, ngưỡng không bị chỉnh lại.
  - Không khẳng định: FPR tầng High < 0,25%; candidate tốt hơn baseline (hai mô hình ngang nhau); bắt 100% Worms/Shellcode (chỉ 9 và 153 mẫu); chạy tốt ngoài phân phối; sẵn sàng production hoặc phát hiện zero-day.
- LLM: soạn bản nháp brief có ràng buộc và dẫn nguồn cho analyst đọc trước.
  - Khẳng định được: chỉ 4 trường, guard chặn tự gán priority, bịa IP, khẳng định sự cố; 19/19 citation khớp nguồn, 17/19 bước checklist có nguồn và điều kiện; từ chối đúng 2/2 ca không có bằng chứng; LLM lỗi không ảnh hưởng alert; nguồn CISA, NIST, Zeek có hash.
  - Không khẳng định: brief giúp analyst nhanh hơn (chưa có user study); brief đạt chuẩn (L06 = 0/12); không bao giờ bịa (3/124 câu mâu thuẫn); retrieval theo đúng event; đánh giá độc lập; prompt v8 đã chạy thật.

**Hạn chế.**

- Tầng High không đạt FPR ≤ 0,25% (~26-28 alert sai mỗi ngày so với mức cho phép 25) nên bị bỏ; muốn có tầng hành động nhanh phải chọn lại ngưỡng trên dữ liệu mới.
- Ngày không có tấn công vẫn có ~143 alert lành, gần gấp 3 lần K = 50; khi có tấn công, số alert gấp 15-25 lần K. Analyst xem theo score và cần phương án tăng người.
- Test chỉ trong phân phối (split ngẫu nhiên), dữ liệu là UNSW-NB15 (lab 2015), phân loại nhị phân, quy mô mạng nhỏ là giả định. Ngay trong UNSW, 5/41 cửa sổ 10.000 event đã báo động drift.
- Cờ `ood`, giám sát drift khi chạy thật và quy tắc cho alert vượt K mới là đề xuất.
- Score chưa hiệu chỉnh, parity batch-serving chưa kiểm trên bundle thật: chỉ dùng score để xếp hạng.
- Brief v7 ghi sai `proto=sep` thành TCP vì prompt có ví dụ TCP cố định; v8 đã bỏ ví dụ và cấm thay giá trị lạ bằng giá trị phổ biến (PR #91) nhưng chưa chạy lại với Gemini. Không brief nào đưa score ML (0/8): cần đối chiếu dữ liệu gốc.
- Retrieval chưa bám theo event, corpus chỉ 3 tài liệu công khai: đọc đoạn nguồn trước khi làm theo checklist.
- Brief phụ thuộc Gemini API, chưa đo chi phí thật: chấp nhận alert không có brief, đặt hạn mức request.
- `main` vẫn serve bundle 37 feature (ngưỡng 0,85) vì bundle 43 feature chưa được đóng gói; prompt v8 đã vào nhưng chưa chạy thật, số liệu brief ở 4.2 là của v7. Khi demo cần nói rõ.

**Hướng cải thiện.**

1. Đánh giá ngoài phân phối: split theo thời gian và bỏ hẳn một loại attack khỏi train; triển khai cờ `ood` và drift hằng ngày; hiệu chỉnh score, kiểm parity batch-serving.
2. Cho người thật chấm brief và retrieval; chạy user study A/B (6-8 người, 4 case).
3. Chốt DEC05, load test đúng quy mô, thêm container và Prometheus.

