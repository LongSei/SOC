> Bản Markdown của báo cáo cuối kỳ để cả nhóm xem nhanh. Bản nộp là `GroupXX_Report.pdf` (A4, thân bài tối đa 10 trang), build từ nguồn LaTeX trong `latex/` (xem `latex/README.md`). Sửa nội dung thì sửa ở `latex/` và cập nhật cả file này cho khớp. Quy ước: dùng "-", không dùng em dash.

# SOC Copilot - Báo cáo dự án

2026-12-04 · Phạm Huy Châu Long

## Thông tin nhóm

Nhóm số *[điền số nhóm]* thực hiện đề tài **SOC Copilot - trợ lý phân loại và giải thích alert an ninh mạng kết hợp ML + LLM**; mã nguồn lưu tại GitHub `LongSei/SOC`.

| Vai trò | Thành viên | Phần việc |
|---|---|---|
| Dữ liệu, đánh giá, định hướng ML | Phạm Huy Châu Long | Dataset UNSW-NB15 v2 và split; đặc tả feature và protocol final, cùng thành viên ML chốt DEC01, DEC04; simulator, evaluator, drift, smoke/fault và chạy final test; review và merge PR ML; thư mục `data/`, `simulator/`, `evaluation/` |
| Ứng dụng và vận hành | Nguyễn Đức Dũng | Backend API, queue brief, phân quyền, dashboard, triển khai và CI; thư mục `app/`, `deployment/` |
| LLM và RAG | Nguyễn Đức Hưng | Corpus/provenance, query BM25, prompt/Gemini/BriefWorker, structured output/validator, UI Brief/Source Viewer, telemetry/budget interfaces; evaluation harness, Baseline V1, error analysis, historical regression; candidate experimental, live re-evaluation/comparative analysis và evidence/docs |
| ML | Lò Châu Minh | Audit near-duplicate B-1, đề xuất DEC04; triển khai baseline/candidate theo đặc tả, chọn ngưỡng hai tầng trên validation, adapter serving và xuất score test; thư mục `ml/` |

Review chéo thực hiện theo cặp giữa vai trò dữ liệu, đánh giá với ML và giữa vai trò ứng dụng với LLM; phân công này được ghi trong `shared/ownership.v1.yaml`.

## 1. Problem & Requirements

SOC Copilot hỗ trợ analyst xử lý alert an ninh mạng: mô hình ML chấm điểm từng flow, LLM tạo brief có dẫn nguồn, còn quyết định cuối cùng thuộc về analyst.

**Bài toán.** Mạng mục tiêu quy mô nhỏ cỡ phòng lab hoặc phân đoạn mạng, giả định ~10.000 flow/ngày, còn một analyst xem xét được ~50 alert/ngày. Hệ thống cần: (1) phát hiện gần như mọi attack; (2) xếp alert theo mức ưu tiên; (3) giải thích mỗi alert qua brief và checklist từ playbook; (4) không bao giờ âm thầm coi event lỗi là bình thường.

**Phạm vi.** File `shared/policy.v1.yaml` quy định phạm vi bài toán và các bất biến hệ thống.

- Trong phạm vi: dataset UNSW-NB15 [1] nhãn nhị phân Normal/Malicious, một baseline tự train và ít nhất một candidate, brief LLM + retrieval, đánh giá tác vụ người dùng.
- Bất biến: preprocessing chỉ fit trên train, ngưỡng chọn trên validation; `label`/`attack_cat` không bao giờ vào inference hay LLM; lưu alert trước khi gọi LLM; event lỗi hoặc chưa chấm điểm không được trả về Normal.

**Yêu cầu chức năng.** Bảng sau tóm tắt FR-01-10, đầy đủ từ v0.4.0.

| FR | Yêu cầu |
|---|---|
| 01 | Nhận event, kiểm tra schema/kiểu/thiếu/ràng buộc trước inference |
| 02 | ML tự train trả về Normal/Malicious, score, model version |
| 03 | Tạo alert kèm priority từ score và policy ngưỡng |
| 04 | Dashboard hiển thị alert, priority, thông tin flow, score, trạng thái |
| 05 | LLM + retrieval tạo Brief/Checklist có căn cứ |
| 06 | Analyst xác nhận, đánh dấu FP, chuyển cấp, đóng case và hệ thống ghi lại |
| 07 | Xử lý input sai, lỗi ML/LLM, thiếu bằng chứng; không mặc định Normal |
| 08 | Truy vết event ID, input, version, score, nguồn LLM, thao tác |
| 09 | Monitoring chất lượng dữ liệu, volume, latency, lỗi, drift |
| 10 | Xác thực, phân quyền, quản lý API key, bảo vệ log |

> **Target đã khóa.** Nhóm đã chốt các chỉ tiêu cố định trong policy và tiêu chí chọn ngưỡng ML theo DEC04; target cho LLM, tải và user study chưa chốt.

- Cố định trong policy: p95 latency alert ≤ 2.000 ms; fail-safe với input sai, audit quyết định và truy vết alert đều = 100%; 0 lỗi brief nghiêm trọng trên bộ kiểm tra an toàn.
- DEC04 cho ML, chọn trên validation: ngưỡng Review t_R phải giữ recall ≥ 99,5%; ngưỡng High t_H phải đạt FPR ≤ 0,25%, recall tham chiếu ≥ 90%; K = 50 alert mỗi batch 10.000 event, tức ≈ một ngày; không đặt target Recall@K.
- Các target LLM, tải và user study gồm DEC03, DEC05-DEC07 chưa được chốt.

## 2. System Architecture & Design

Hệ thống gồm 4 thành phần do từng thành viên sở hữu, kết nối qua 5 contract. Chỉ backend ghi event, alert, case và audit. Khi ML hay LLM lỗi, alert vẫn được lưu và chỉ thiếu score hoặc brief.

![Kiến trúc SOC Copilot: 4 thành phần, 5 contract tại `docs/architecture.md` và `contracts/v1/catalog.yaml`](figures/architecture.png)

*Kiến trúc SOC Copilot: 4 thành phần, 5 contract tại `docs/architecture.md` và `contracts/v1/catalog.yaml`*

Trong luồng chính, event từ simulator vào API của backend để mô hình ML chấm điểm; backend áp policy, lưu alert cùng BriefJob trong một transaction. Worker LLM nhận job, sinh brief rồi trả về backend; analyst xem và thao tác trên dashboard. Evaluator ghép nhãn theo ID ngoài runtime nên nhãn không bao giờ vào inference hay LLM.

| Contract | Producer → Consumer | Nội dung chính |
|---|---|---|
| Event v1 | Simulator → Backend, ML | 43 feature, `run_id`, `event_id`, không nhãn |
| Prediction v1 | ML → Backend | score, label dự đoán, model version |
| Alert v1 | Backend → LLM, UI, Evaluator | priority, case_status, brief_status |
| BriefJob v1 | Backend → LLM | alert + feature cho phép, deadline |
| BriefResult v1 | LLM → Backend | summary, checklist, uncertainty, nguồn, mã lỗi, version |

> **Quyết định thiết kế.** Alert được lưu độc lập với LLM, hệ thống không mặc định Normal, chỉ chạy một tầng alert, mọi artifact có checksum và mọi thay đổi phải qua review chéo.

- Alert lưu trước khi gọi LLM qua outbox SQLite; brief là phần phụ nên khi queue đầy hay LLM lỗi, alert vẫn còn, brief báo lỗi.
- Không mặc định gán Normal: input sai trả 422, lỗi ML tạo alert `Unscored`, event thiếu score vẫn tính trong mẫu số đánh giá.
- Chỉ dùng một tầng alert: event có score ≥ t_R thành alert, xếp theo score. DEC04 còn đặt ngưỡng t_H cho tầng High với FPR ≤ 0,25%, nhưng không đạt target trên test nên bị loại khỏi v1.0, xem mục 4.1. Hai ngưỡng chọn trên validation và freeze trước khi chạm test.
- Dataset, bundle, protocol và mọi file trong gói có SHA-256; adapter từ chối bundle lệch checksum.
- Mỗi thư mục một chủ sở hữu, bắt buộc review chéo; `scripts/validate_specs.py` chặn release khi thiếu bằng chứng hay người review trùng người viết.

**Xử lý khi không chắc chắn và ngoài phân phối.** Code đã triển khai xử lý lỗi ML, sự cố LLM, sai schema và audit thao tác analyst.

- Lỗi ML hoặc lỗi nạp bundle tạo alert `Unscored`, không tạo brief và không bao giờ gán Normal.
- Khi score ≥ t_R, analyst xác nhận, đánh dấu FP, chuyển cấp hay đóng; mọi thao tác ghi audit.
- LLM thiếu bằng chứng ghi giới hạn vào `uncertainty` hay từ chối; khi LLM lỗi, timeout hay queue đầy, brief trả mã lỗi, alert giữ nguyên.
- Input sai schema trả 422; giá trị phân loại chưa thấy ánh xạ sang token unknown nhưng chưa gắn cờ.

Đề xuất chưa triển khai gồm gắn cờ ngoài phân phối, giám sát drift và chuyển alert chưa xem.

- Gắn cờ `ood` khi giá trị phân loại chưa thấy, số ngoài p0,1-p99,9 của train hay thiếu ở cột vốn không thiếu; event có cờ thành alert cần xem dù score thấp; đo tỉ lệ gắn cờ trên validation trước khi bật.
- Chạy `evaluation/drift.py` hằng ngày trên feature, phân phối score, tỉ lệ alert và tỉ lệ thiếu 3 cột; khi có cảnh báo, nhóm tạm không tin score thấp, hiệu chỉnh t_R trên mẫu có nhãn hay rollback bundle.
- Alert chưa xem chuyển sang hôm sau theo score, ưu tiên `Unscored`; nhãn từ thao tác analyst dùng đo precision theo tuần.

## 3. Implementation

Cả bốn thành phần đều có mã nguồn chạy được, có test, đã gộp vào `main` qua PR #93 cho phần dữ liệu và ML, PR #94 cho phần LLM; riêng bundle mặc định backend serve vẫn là bản 37 feature cũ ở mục 3.2.

### 3.1 Dữ liệu và simulator

Dataset UNSW-NB15 v2 được làm sạch và chia split không overlap.

- `data/prepare_grouped.py` lọc dòng trùng tuyệt đối trên 49 cột, giảm từ 2.540.047 còn 2.059.414 dòng; chuẩn hóa port từ hex sang thập phân, gán -1 cho giá trị không hợp lệ và gộp nhãn `Backdoors` vào `Backdoor`.
- Nhóm chia split 80/10/10 phân tầng theo nhóm 43 feature với seed 42 để hai flow giống hệt nhau không rơi vào hai split khác nhau; không có overlap giữa các split và không có nhóm nhãn mâu thuẫn.

| Split | Số dòng | Normal | Attack |
|---|---|---|---|
| Train | 1.647.531 | 1.567.817 | 79.714 |
| Validation | 205.941 | 195.977 | 9.964 |
| Test | 205.942 | 195.977 | 9.965 |

Nhóm xây dựng simulator replay event và evaluator chấm điểm.

- `simulator/` replay 50 event qua HTTP, tách payload khỏi nhãn, giữ nguyên bytes, ID, timestamp khi retry, kèm 18 ca biên gồm retry, xung đột và 14 kiểu input sai.
- `evaluation/` chấm điểm trên mẫu số đầy đủ, đối chiếu trạng thái cuối từng event, đo drift bằng PSI và chạy final test một lần qua `final_ml.py` theo protocol đã freeze với Wilson 95%, Recall@K theo batch.

### 3.2 Mô hình ML

Phần đặc tả và phần triển khai do hai người khác nhau đảm nhận: người đặc tả xác định tập feature, split theo DEC01, target, protocol final và review các PR ML; tiêu chí chọn ngưỡng DEC04 do hai người cùng chốt từ đề xuất của người triển khai; người triển khai huấn luyện, chọn ngưỡng theo đó, đóng gói bundle và xuất score.

> Bundle 43 feature và DEC04 đã có trong repo, nhưng `main` vẫn serve mặc định bundle 37 feature ngưỡng 0,85.

- Baseline và candidate đều dùng `HistGradientBoostingClassifier` của scikit-learn [2], `class_weight="balanced"`, trên 43 feature, 3 seed 42/43/44; candidate khác baseline ở 3 siêu tham số: 200 vòng, lr 0,05, L2 = 1 so với 100 vòng, lr 0,1.
- Preprocessing tại `ml/preprocess.py` chỉ fit trên train: giá trị số thiếu điền bằng median train, cột phân loại dùng vocabulary train kèm token cho giá trị thiếu và chưa thấy.
- Ngưỡng chọn trên validation, chia thành V_A để chọn và V_B để xác nhận theo `sha256(record_id) mod 2`:
  - t_R = 0,6173: ngưỡng cao nhất giữ recall ≥ 99,8% trên V_A ở mọi seed.
  - t_H = 0,9496: giới hạn FPR 0,25% trên V_A; trên V_B, FPR tối đa 0,274%, ghi thành caveat khi chốt DEC04.
- Bundle nạp qua `ml/adapter.py` gồm model, preprocessor, metadata, receipt và manifest SHA-256. Trước khi load, adapter kiểm tra checksum, schema, trả `VERSION_MISMATCH` hoặc `THRESHOLD_NOT_CONFIGURED` khi không khớp, từ chối số sai kiểu, giữ đủ độ chính xác score theo PR #73. Latency adapter chưa tính HTTP đạt p50 18,9 ms, p95 39,0 ms với n = 500.
- Nhánh `main` vẫn serve mặc định bundle 37 feature ngưỡng 0,85; bundle 43 feature và DEC04 đã có trong repo nhưng chưa đóng gói làm bundle serve.

### 3.3 Backend, workflow và UI

Backend FastAPI và SQLite xử lý ingest, hàng đợi brief, phân quyền, đi kèm UI một trang.

- Backend FastAPI và SQLite gồm 7 bảng: events, predictions, alerts, brief_jobs, brief_results, analyst_actions, audit_logs; endpoint chính: `POST /api/v1/events`, `GET /alerts`, `POST /alerts/{id}/actions`, `POST /briefs/results`, `/audit`, `/health`, `/ready`, `/metrics`.
- Luồng ingest kiểm tra Event bằng Pydantic và JSON Schema của contract Event, gọi adapter ML dạng `mock` hoặc `bundle`, áp policy rồi ghi Alert và BriefJob cùng transaction, đảm bảo idempotent theo fingerprint Event.
- Hàng đợi brief trong SQLite quản lý lease, số lần thử và hạn chót; kết quả muộn đánh dấu stale, khi queue đầy brief báo `ERR_QUEUE_FULL`.
- Phân quyền fail-closed với 4 vai trò, dùng token ≥ 16 ký tự so khớp hằng thời gian, từ chối mọi request khi chưa cấu hình credential; audit ghi cùng transaction với user từ credential.
- UI một trang dùng React 19, TypeScript, Vite, Tailwind, hỗ trợ đăng nhập token qua cookie HttpOnly, bảng alert có lọc, chi tiết flow, thao tác và brief.

### 3.4 LLM và RAG

Pipeline RAG bổ sung hướng dẫn có nguồn cho analyst; ML phân loại và backend quyết định priority, LLM không thay hai kết quả này.


- `llm/\allowbreak{`worker.py} kiểm input không nhãn, eligibility và evidence, dựng query từ features, truy xuất BM25 với $K=3$, đưa Event/Prediction, passages và giới hạn vào payload rồi gọi Gemini. Không phải mọi Event/Alert đều đủ điều kiện sinh Brief.
- Corpus V1 gồm 3 PDF, 101 trang, 122 chunks từ CISA [3], NIST SP 800-61r3 [4] và Zeek conn.log snapshot 9.0.1 [5], giữ source ID, trang/đoạn ký tự, hash và corpus/index versions. Zeek chỉ là field reference, chưa có mapping UNSW-NB15 được duyệt; thủ tục CISA có giới hạn đối tượng áp dụng.
- GeneratedBrief chỉ gồm summary, checklist, uncertainty, source_references. BriefWorker lắp BriefResult với ID/status/error/versions, thêm câu phân loại/priority và disclaimer bằng code. Citation phải thuộc context; checklist khớp allowlist hướng dẫn có điều kiện, không phải nguyên văn PDF. Factuality và ML-state guards chỉ bắt một số mẫu explicit claim, không phát hiện mọi hallucination; failure trả mã lỗi, backend giữ Alert.
- Timeout cấu hình 30 s; retry hữu hạn cho một số HTTP tạm thời, timeout/network trong deadline, không chỉ HTTP 429/5xx. Các run ngày 04/12 đặt retry = 0. Prompt v8 và UI Brief đã tích hợp qua PR \#94; live v8 và candidate experimental được đánh giá riêng tại mục 4.2.
- UI Brief/Source Viewer mở kết quả đã xử lý và nguồn tại Nguồn tham chiếu; inline checklist citation vẫn là text, nút Xem Brief không gọi generation. Score ML có ở Alert/Flow Details nhưng chưa pass-through vào BriefResult. Telemetry/Budget interfaces đã có, wiring backend/prototype chưa đầy đủ; harness lưu request/response và usage riêng, estimated cost unknown do thiếu pricing configuration.

## 4. Evaluation & Testing

Trên tập test giữ kín, mô hình phát hiện 99,8% attack nhưng FPR tầng High ở mức 0,262-0,276%, không đạt 0,25%. Do split ngẫu nhiên, test cùng phân phối train với PSI tối đa 0,0002. LLM mới có đánh giá sơ bộ do AI hỗ trợ.

### 4.1 ML trên test (final, một lần)

Protocol `data/protocols/final-ml-tiered.v2.json` được freeze trước khi xuất score; người triển khai ML không truy cập nhãn test, mọi hash dataset, score, code đều được kiểm tra trước khi chạy. Tập test gồm 205.942 event, 9.965 attack, không event nào thiếu score.

> Cả ba seed đều đạt target Recall@t_R ≥ 99,5% và Recall@t_H ≥ 90%, nhưng không seed nào đạt FPR@t_H ≤ 0,25%; khoảng trong ngoặc vuông là khoảng Wilson 95% [6].

- Seed 42: Recall@t_R 99,82%, Recall@t_H 90,55%, đạt; FPR@t_H **0,262%** [0,241-0,286], không đạt; FPR@t_R 1,435%.
- Seed 43: Recall@t_R 99,80%, Recall@t_H 90,41%, đạt; FPR@t_H **0,268%** [0,246-0,292], không đạt; FPR@t_R 1,434%.
- Seed 44: Recall@t_R 99,86%, Recall@t_H 90,59%, đạt; FPR@t_H **0,276%** [0,253-0,300], không đạt; FPR@t_R 1,427%.

Do vượt FPR, nhóm giữ đánh giá t_H không đạt, bỏ tầng High khỏi v1.0 và xét đánh đổi chạy một tầng.

- Tầng High gồm ~9.540 alert có ~95% attack thật, còn toàn bộ ~12.760 alert tại t_R có ~78%. Mức vượt FPR khớp caveat V_B là 0,274%; theo protocol, nhóm không chọn lại t_H sau khi xem test.
- Sau test, nhóm bỏ tầng High khỏi v1.0 vì không có hành động tự động cần tầng FPR thấp, thứ tự score đã đủ để ưu tiên vì Recall@50 chạm trần và `main` vốn chạy một tầng `binary-review`; kết quả t_H vẫn ghi không đạt.
- Phân tích bổ sung, không phải target đăng ký trước: do mọi alert qua người xem, lỗi hệ thống tự quyết chỉ còn 14-20 attack, tức 0,14-0,20%, lọt dưới t_R; đổi lại có ~143 alert lành mỗi 10.000 event lành.

Với Recall@K tại K = 50 trên batch 10.000 event theo thời gian, Recall@50 = 650/9.965 = 6,52%, đúng mức trần; ở mọi batch có attack, 50 alert đầu đều là attack. Candidate cũng chạm trần, còn thứ tự ngẫu nhiên chỉ đạt 0,52%. Ở K = 50, chỉ số này cho thấy hàng review bão hòa nhưng không phân biệt hai model.

![Số attack mỗi batch 10.000 event và K = 50 alert được xem ở seed 42, 21 batch theo `stime`, nguồn `evaluation/reports/v0.5.0-A-final-ml/`](figures/recall-at-k-seed42.png)

*Số attack mỗi batch 10.000 event và K = 50 alert được xem ở seed 42, 21 batch theo `stime`, nguồn `evaluation/reports/v0.5.0-A-final-ml/`*

### 4.2 LLM và RAG (development, AI hỗ trợ)

Retrieval và generation là hai population riêng. Mọi semantic kết quả dưới đây là AI-assisted, provisional, `approval=false`; official/human acceptance = null. L01 chấm claims supported, L02 required fields đúng, L03 tách text support/context, L04 tách checklist/mọi khuyến nghị; unresolved giữ trong mẫu số, N/A theo applicability, không dùng L05 trong generation. Proposed pass cần evidence, completeness, citation, playbook, uncertainty = 2 khi áp dụng, readability $≥1$ và không critical error. Technical checks không thay semantic review.

**Baseline V1 v7.** Mười hai ca lịch sử, mixed-origin: một output tái sử dụng, tám success khác, một not_run và hai expected refusals; flow-1 thiếu full historical context. Nguồn `llm/\allowbreak{`reports/v1.0.0-D-evaluation-baseline-v1-20261203/}, PR \#90.


| Chỉ số | Kết quả |
|---|---|---|
| L01 - claims có bằng chứng | 113/124 |
| L02 - trường bắt buộc đúng | 58/79 |
| L03 - text support; historical strict | 19/19; 17/19 |
| L04 - checklist; mọi khuyến nghị | 17/19; 17/28 |
| Delivery toàn roster; expected-success | 9/12; 9/10 |
| Expected refusals đúng | 2/2 |
| ML score coverage | 0/8 |
| Proposed Brief Pass; official/human | 0/12; null |


**Retrieval.** Golden Set candidate gồm 13 ca: 10 answerable (6 Event và 4 projections tương quan), Event-specific Hit áp dụng 9 ca; qrels chưa human approve. BM25 [7], $K=3$: Runtime Precision@3 = 100%, Recall@3 = 12,85%, Hit@3 = 100%, MRR@3 = 1,0, Core Recall@3 = 33,33%, EventHit@3 = 66,67%. Generic cùng precision/recall/hit nhưng EventHit = 0; Focused có EventHit = 100% nhưng precision/recall/hit = 70/8,69/90%. Ba no-answer chỉ kiểm scope gating/abstention, không chứng minh mọi chunk irrelevant. Chưa chọn retrieval winner.

**Live v8 ngày 04/12.** Tái sử dụng ba smoke đúng một lần, thêm bốn attempts, tổng 7; stop rule dừng tại partial-evidence vì cùng action khác citation bị `ERR_LLM_DUPLICATE_STEP`. Giữ 6 delivered, 1 failure, 5 not_run; delivery 6/10 expected-success, 6/12 toàn roster; refusals 0 executed/2 scheduled, correctness chưa có. Không coi not_run là failed generation hoặc nói đã chạy đủ 12 ca. Trên delivered outputs: L01 raw 60/68, final 84/92; L02 43/53; L03 text 12/13, actual context membership 13/13; L04 checklist 12/12, mọi khuyến nghị 12/17; score 0/5. Proposed pass 0/12, human null; 33.112 tokens, cost unknown. Raw bị reject phân tích riêng, failure/not_run giữ trong mẫu số tương ứng; không suy nhân quả v7/v8 từ hai population thực chạy khác nhau.

**Error analysis và candidate.** Lịch sử có SEP thành TCP và ML-state contradiction, được kiểm bằng offline guard regression; v8 còn checklist lặp, citation tài liệu không hỗ trợ Event facts, summary recommendations, ML diagnosis thiếu căn cứ, thiếu score và provenance mơ hồ. Candidate `source-brief-v8-grounding-candidate-1` thêm instruction và internal `evidence_context`, phân biệt protocol/service và Event/reference knowledge, không đoán nguyên nhân lỗi ML, dedup action allowlist và Summary Action Guard hữu hạn. Đây là cấu hình opt-in experimental, chưa tích hợp main; giữ corpus/retrieval/model/shared contracts. I1 score pass-through chưa triển khai vì chưa có agreement A/B/C.

**Paired live.** Cùng flow-4, flow-3, unscored-context; inputs, retrieved context, model `gemini-3.5-flash-lite` và requested settings giữ nguyên; mỗi phiên bản một output/case. Candidate 3 attempts, retry/judge = 0, 39/39 technical checks.


| Chỉ số | v8 paired | Candidate paired |
|---|---|---|
| Delivery | 3/3 | 3/3 |
| L01 raw; final | 30/35; 42/47 | 25/26; 37/38 |
| L02 | 22/26 | 23/26 |
| L03 text; context | 6/6; 6/6 | 6/6; 6/6 |
| L04 checklist; mọi khuyến nghị | 6/6; 6/8 | 6/6; 6/9 |
| ML score; Proposed Brief Pass | 0/2; 0/3 | 0/2; 0/3 |
| Total tokens | 14.093 | 14.866 |


Raw L01 tăng 10,44 điểm %, final tăng 8,01, L02 tăng 3,85 nhưng mọi khuyến nghị giảm 8,33. Inventory raw đổi 35 thành 26 claims; final thêm 12 supported units deterministic mỗi bên, không phải model tự cải thiện. Candidate tách UDP/DNS rõ, giữ SEP và ML unavailable nhưng cả ba summary còn khuyến nghị generic, Unscored còn nguyên nhân ``do lỗi hệ thống'' chưa xác minh. Token tăng 773, worker latency cao hơn cả ba lần; $n=3$ không chứng minh statistical superiority, chất lượng/performance tổng thể hoặc E2E backend/UI. Partial-evidence không thuộc paired live, nên chưa live-verified failure đó sau dedup.

**Regression và quyết định.** Receipts offline: focused 101 passed; broad 1.046 passed, 31 skipped, 1 failed; lỗi Windows encoding tái hiện trên main. Metadata 31 passed; 8 explicit-action controls và hai summary lịch sử bị guard reject, 18 negative controls được chấp nhận; callback/storage compatibility và checksums được kiểm. Reject thêm không đồng nghĩa generation tốt hơn. Giữ v8 trên main, candidate experimental cần verification thêm: grounding có tín hiệu tích cực nhưng mọi recommendations giảm, guard bỏ sót generic, score thiếu, proposed pass = 0, chưa live lại partial-evidence và chưa Independent Human Review. Không tuyên bố đã loại bỏ hoàn toàn SEP/TCP.

### 4.3 Toàn hệ thống và xử lý lỗi

Kiểm thử toàn hệ thống xác nhận luồng alert, ca biên, chịu lỗi và xác thực hoạt động đúng; riêng latency mới đo mẫu nhỏ.

- Replay 50 event qua HTTP trên main `83acdfa` tạo 50/50 alert, 50 brief ready; gửi lặp giữ `alert_id`, xung đột trả 409, chèn nhãn trả 422, tại `evaluation/reports/v0.6.0-A-load-smoke/`.
- Cả 18 ca biên gồm input sai, retry, xung đột đều trả đúng mã lỗi, tại `evaluation/reports/v0.6.0-A-fault-boundaries/`.
- Latency alert mẫu nhỏ trên máy dev có p95 730-1.277 ms, dưới target 2.000 ms, nhưng chưa đo ở quy mô thật.
- Khi LLM hoặc ML lỗi, alert vẫn giữ nguyên; nếu ML lỗi, hệ thống gán `Unscored`; hai hành vi này được kiểm bằng `test_llm_outage_preserves_alert` và `test_failsafe_ml_error_never_normal`.
- Yêu cầu thiếu credential bị từ chối; callback giả, muộn hoặc lặp bị chặn; nhấn hai lần chỉ ghi một audit, gồm 122 hàm test tại `tests/app/`.

Bộ test ghi nhận 243 passed ở phần dữ liệu và đánh giá, 61 passed ở phần ML tại PR #75, 122 hàm test app và 23 prototype ở backend. Trên main sau khi gộp, CI đạt 1.321 passed và 30 skipped; các test bị bỏ qua là test cần artifact không commit được.

## 5. Deployment & Operations

Hệ thống chạy được từ checkout sạch, kèm health/ready, metrics, backup-restore và runbook sự cố. Đây là prototype một máy, chưa có HA hay container.

**Triển khai.** Backend FastAPI chạy uvicorn cổng 30100 với SQLite WAL, phục vụ trực tiếp build React tại `app/ui/dist`. `deployment/run_server.sh` hỗ trợ run/start/stop/status, đọc `server.env`; `server.env.example` cấu hình luồng thật gồm adapter ML `bundle`, policy `binary-review`, worker brief `stub`. Không có Docker/compose.

**CI.** Workflow `.github/workflows/ci.yml` chạy mỗi push và PR với action pin SHA. Job `python` dùng Ubuntu 24.04, Python 3.11.15, `GEMINI_API_KEY` rỗng; cài từ lockfile, chạy `sha256sum -c PACKAGE_MANIFEST.sha256`, `validate_specs.py`, rồi chạy pytest cho `tests/` và từng thư mục app, data, llm, ml, prototype, simulator. Job `ui` dùng Node 22.12.0, chạy `npm ci`, `tsc`, `vite build`.

**Monitoring.** Hệ thống giám sát qua health/ready, metrics và drift offline.

- `/health`, `/ready`: trả 503 khi DB không ghi được, chưa nạp schema Event, thiếu credential, chưa nạp adapter ML hoặc worker brief dừng.
- `/api/v1/metrics`: thống kê event, alert theo priority/brief/case, action, audit, độ sâu hàng đợi, tuổi job lâu nhất đọc từ DB và đếm lỗi 409/413/422/429/500.
- Drift trong `evaluation/drift.py`: tham chiếu từ train, báo động đúng 6/6 kịch bản; hiện chạy offline.

**Tái lập.** Hệ thống hỗ trợ tái lập qua hash file, lockfile và receipt.

- Mọi file trong gói có SHA-256 ở `PACKAGE_MANIFEST.sha256`, CI kiểm tra mỗi commit; dependency pin tại `prototype/requirements.lock.txt`.
- Final test chạy trên một máy cloud thuê, kèm receipt ghi hash mọi input tại `evaluation/reports/v0.5.0-A-final-ml/run-receipt.json`.

**Xử lý sự cố.** Ứng phó sự cố dựa vào runbook, rollback và backup-restore.

- `deployment/RUNBOOK.md` gồm quy trình rollback và bảng 9 sự cố nêu dấu hiệu, cách xác minh và phục hồi.
- Backup online qua SQLite backup API; restore chạy `integrity_check`, giữ bản `.before-restore`, đối chiếu số dòng và hash từng bảng.

## 6. Discussion

**Định vị và use case.**

> Với cả phần ML và phần LLM, nhóm tách rõ điều đã khẳng định được và điều chưa khẳng định được.

- ML: xếp hạng alert cho analyst chọn thứ tự kiểm tra, đánh giá trên UNSW-NB15.
  - Khẳng định được: phát hiện 99,8% attack trên test giữ kín, sót 14-20/9.965; mọi batch có attack, 50 alert đầu đều là attack; ngưỡng chốt trước khi xem test, 3 seed chênh < 0,2 điểm %; adapter p95 39 ms; loại tầng High do không đạt FPR, không chỉnh ngưỡng.
  - Không khẳng định: FPR tầng High < 0,25%; candidate tốt hơn baseline, vì hai mô hình tương đương; phát hiện 100% Worms/Shellcode, vì chỉ có 9 và 153 mẫu; chạy tốt ngoài phân phối; sẵn sàng production hoặc phát hiện zero-day.
- LLM: soạn nháp brief có ràng buộc, dẫn nguồn cho analyst tham khảo trước.
  - Khẳng định được: có worker, structured output, source provenance, UI Brief và guards hữu hạn; kết quả v7, live v8 và paired candidate được báo riêng ở mục 4.2. Backend giữ Alert khi Brief lỗi; không dùng technical checks thay semantic quality.
  - Không khẳng định: candidate tốt hơn tổng thể, Brief đạt official acceptance, không có hallucination hoặc tăng năng suất analyst; chưa có Independent Human Review/User Study. Proposed pass không phải official/human result.

**Hạn chế.** Các giới hạn nằm ở đánh giá, lượng alert, brief và phần chưa triển khai.

- Tầng High bị loại do không đạt FPR ≤ 0,25%, tức ~26-28 alert sai/ngày so với mức cho phép 25; cần chọn lại ngưỡng trên dữ liệu mới để có tầng hành động nhanh.
- Ngày không tấn công vẫn có ~143 alert lành, gần gấp 3 lần K = 50; khi có tấn công, alert gấp 15-25 lần K. Analyst xem theo score, cần phương án bổ sung nhân sự.
- Đánh giá chỉ trong phân phối, split ngẫu nhiên trên UNSW-NB15 lab 2015 dạng nhị phân, giả định quy mô mạng nhỏ. Ngay trong UNSW, 5/41 cửa sổ 10.000 event đã báo động drift.
- Cờ `ood`, giám sát drift vận hành và quy tắc xử lý alert vượt K mới là đề xuất.
- Score chưa hiệu chỉnh và parity batch-serving chưa kiểm trên bundle thật, nên chỉ dùng để xếp hạng.
- Historical SEP/TCP và ML-state có mitigation/offline regression, không chứng minh loại bỏ hoàn toàn. Candidate live chỉ ba ca, generic recommendations và ML diagnosis chưa được kiểm soát đầy đủ; score vẫn thiếu. Giữ v8 main, candidate experimental cần verification thêm.
- Retrieval coverage thấp, corpus ba tài liệu có usage limits; chưa chọn winner hoặc có RAG vs No-RAG. Chưa đánh giá giá trị với analyst bằng User Study.
- Gemini cost unknown; telemetry/budget chưa wiring đầy đủ. Live worker chưa thay current E2E Gemini backend/UI; phải xác nhận runtime mode (backend mặc định mock, prototype mặc định stub). Clone sạch có thể thiếu corpus/local artifacts. Bundle ML serving giữ giới hạn như mục 3.2.

**Hướng cải thiện.** Ba ưu tiên gồm mở rộng đánh giá ML, đánh giá người thật và hoàn thiện triển khai.

1. Đánh giá ngoài phân phối bằng split thời gian, bỏ hẳn một loại attack khỏi train; triển khai cờ `ood`, theo dõi drift hằng ngày; hiệu chỉnh score, kiểm parity batch-serving.
2. Thống nhất score pass-through A/B/C/D, mở rộng candidate verification, cải thiện uncertainty/recommendation grounding; controlled prompt và RAG vs No-RAG, retrieval optimization khi có evidence; Human Review, User Study và performance/reliability.
3. Chốt DEC05, chạy load test đúng quy mô, bổ sung container và Prometheus.

## Tài liệu tham khảo

1. Nour Moustafa and Jill Slay. UNSW-NB15: a comprehensive data set for network intrusion detection systems (UNSW-NB15 network data set). In *2015 Military Communications and Information Systems Conference (MilCIS)*, pages 1-6. IEEE, 2015.
2. Fabian Pedregosa, Gaël Varoquaux, Alexandre Gramfort, Vincent Michel, Bertrand Thirion, Olivier Grisel, Mathieu Blondel, Peter Prettenhofer, Ron Weiss, Vincent Dubourg, Jake Vanderplas, Alexandre Passos, David Cournapeau, Matthieu Brucher, Matthieu Perrot, and Édouard Duchesnay. Scikit-learn: Machine learning in Python. *Journal of Machine Learning Research*, 12:2825-2830, 2011.
3. Cybersecurity and Infrastructure Security Agency. Federal government cybersecurity incident and vulnerability response playbooks. CISA, 2021.
4. Alex Nelson, Sanjay Rekhi, Murugiah Souppaya, and Karen Scarfone. Incident response recommendations and considerations for cybersecurity risk management: A CSF 2.0 community profile. NIST Special Publication 800-61r3, National Institute of Standards and Technology, 2025.
5. The Zeek Project. conn.log. Zeek documentation, https://docs.zeek.org/en/master/logs/conn.html. Truy cập 12/2026.
6. Edwin B. Wilson. Probable inference, the law of succession, and statistical inference. *Journal of the American Statistical Association*, 22(158):209-212, 1927.
7. Stephen Robertson and Hugo Zaragoza. The probabilistic relevance framework: BM25 and beyond. *Foundations and Trends in Information Retrieval*, 3(4):333-389, 2009.
