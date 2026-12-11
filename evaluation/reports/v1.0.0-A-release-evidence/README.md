# v1.0.0: hồ sơ bằng chứng release hợp nhất (A, 2026-12-10)

Tài liệu này gom bằng chứng hiện có cho từng mốc acceptance của `versions/v1.0.0/spec.yaml`, để owner và reviewer
duyệt trước khi ai đó chuyển release. Bản máy đọc được: `release-evidence.v1.json` (cùng thư mục). Bản nháp
`versions/v1.0.0/release.yaml` trong cùng PR lấy số từ đây.

Nguyên tắc khi gom:

- Base là `main` tại `f17c7934ceeb3704dd29123f1f3660c5dca652ac` (PR #100, 2026-12-04). Cập nhật 2026-12-10: `main`
  đã tới `fbd36e4` sau khi merge #118, #125, #151, #145, #137, #176, #171; trong các file bằng chứng ghi tại `f17c793`
  chỉ `llm/handoff/v1.0.0/artifact-manifest.json` đổi (#137). Phần lớn bằng chứng v1.0.0 vẫn nằm trong PR mở. Mỗi dòng ghi rõ file, branch, commit và PR; dòng nào chưa trên `main` thì ghi
  "chưa merge". Khi PR merge, sha256 phải tính lại trên commit sau merge.
- Không chạy model, không train, không gọi LLM, không chạy benchmark mới. **Không mở lại final test**: mọi số test lấy
  từ `evaluation/reports/v0.5.0-A-final-ml/final-ml-report.json` (chạy một lần ngày 03/12/2026, commit thêm report
  `fd0ebdb`). F1 trên test là phép tính số học từ confusion matrix đã công bố, không đọc lại nhãn hay score.
- Không đổi target, không gán N/A. Kết quả không đạt vẫn ghi số.
- Clip e2e chỉ trích tên kịch bản và CI run.

Từ vựng trạng thái (dùng trong `release.yaml`): `passed` (đủ bằng chứng, đạt target, có peer review), `failed` (có số
đo, không đạt target đã khóa), `not_assessed` (chưa đo), `blocked` (chưa kết luận được vì phụ thuộc người, hạ tầng hoặc
PR chưa merge). Validator chỉ chấp nhận chuỗi `pass` khi release ở trạng thái `released`; hiện không mốc nào ở mức đó.

## 1. Bảng tóm tắt

| Mốc | Owner / reviewer | Trạng thái | Phân loại | Bằng chứng chính | Còn thiếu |
|---|---|---|---|---|---|
| v1.0.0-A | A / B | blocked | chặn bởi người | `evaluation/rerun.py`, handoff reproducible-evaluator, split manifest (main) | Thành viên khác A tái chạy độc lập; peer review |
| v1.0.0-B | B / A | blocked | chặn bởi người, PR chưa merge | export-manifest score test, selection.json (main); model card #158; feature parity #148 | #116 (bundle đúng byte), B xác nhận, review A |
| v1.0.0-C | C / D | blocked | chặn bởi hạ tầng (LLM thật), PR chưa merge, người | e2e #114 CI 47977266662 53/53 (brief stub); clip CI 48522144398 103/106 | Demo LLM thật; quay lại clip S05 trên main (bản sửa đã merge qua #137); merge; review D |
| v1.0.0-D | D / C | blocked | chặn bởi người, PR chưa merge | manifest D có hash nguồn (main); #137/#145 (đã merge), #146/#147 (chưa merge); audit claim v2 #174 (chưa chấm) | Chấm đôi audit claim; review C |
| INTEGRATION | C / D | blocked | chặn bởi người (DEC02), PR chưa merge | online-monitor CI 48046224061 (#121): đối chiếu cohort 2000/2000 | schema_fixture_test_report (contract chưa thực thi), peer_review_record |
| OUTCOME | A / B | blocked | chỉ chặn bởi peer review | final-ml-report.json + protocol final-ml-tiered.v2 (main) | Peer review B |
| GUARDRAILS | A / B | **failed** | không đạt (FPR@t_H); phần brief chặn bởi người | final-ml-report.json (main) | Không đổi target; chấm lỗi brief nghiêm trọng |
| SYSTEM_USER | C / D | blocked | chặn bởi người (user study), hạ tầng (LLM), PR chưa merge | cổng phát hành #149 CI 48483906597 (alert latency) | U01-U03; brief latency/completion LLM thật; DEC05/DEC07 |
| ML | B / A | blocked | chặn bởi người | final-ml-report.json, validation reports B (main) | Peer review A; AP/PR-AUC gộp trên test chưa báo |
| LLM | D / C | blocked | chặn bởi người, hạ tầng | metrics.json baseline D, retrieval report (main); lab #161/#164 | Chấm đôi R1/R2; LLM thật; DEC03/DEC06 |

Tổng: 0 passed, 1 failed, 0 not_assessed, 9 blocked. Không mốc nào có `peer_review_record`.

## 2. Chi tiết từng mốc

### v1.0.0-A: người khác tái chạy evaluator; nguồn/split/count/checksum

- Có trên `main`: `evaluation/rerun.py` (sha `ffd7bb09...`), `handoffs/v1.0.0/v1.0.0-A-reproducible-evaluator.md`
  (`382a4890...`), `evaluation/reports/v1.0.0-A-evidence-index/index.json` (`0758d3a4...`), split manifest DEC01
  (`78773e43...`; train 1.647.531, validation 205.941, test 205.942).
- `evaluation/reports/v1.0.0-A-rerun-development/verification.json`: pytest 691 passed / 14 skipped, nhưng người chạy là
  chính A; receipt ghi `independent_rerun: not_attested`.
- Dataset v2 dựng lại từ raw trên máy thuê khớp hash split manifest ở nhiều lần (report rebuild trong #113, chưa merge).
- Thiếu: một thành viên khác A tái chạy và ghi ngày/commit/kết quả. Xem gói việc cho người.

### v1.0.0-B: truy được commit/seed/artifact; không khẳng định vượt mục tiêu

- `ml/reports/v0.5.0-B-final-test-scores/export-manifest.json` (main, `f8967eb1...`) nối score test với bundle
  `baseline-seed-42/43/44` (bundle_manifest seed 42 `291eec70...`). `model.joblib` (`9bb2a0b4...`) và
  `preprocessor.joblib` (`e7decb3e...`) seed 42 trên `main` khớp hash đã đánh giá; `metadata.json` trên `main` lệch byte
  do chuẩn hóa xuống dòng (#116 sửa seed 42, 5 bundle khác chưa sửa).
- Model card DEC04 seed 42 và test nhiễu TTL (#158, `ad5509f`, chưa merge) ghi giới hạn TTL/testbed.
- Feature parity (#148, `f98c786`, chưa merge): bundle production trên `main` dùng 37 feature, DEC04 seed 42 dùng 43;
  chênh lệch đều có nguyên nhân, ngưỡng DEC04 không áp cho bundle 37 feature.

### v1.0.0-C: demo end-to-end thật; không trình output cũ như vừa sinh; lỗi còn lại ghi rõ

- #114 (`d60baba`, chưa merge), CI 47977266662: backend thật, bundle `v0.2.0_f2_optimized`, replay 50 event, brief
  **stub**. 53/53 bất biến (s1 12/12, s2 6/6, s3 7/7, s4 14/14, s5 6/6, s6 8/8). Bảy quan sát cho owner ghi trong report.
- Clip trên bản xem trước tích hợp `v1.0/a-integration-preview` (`e591b5d`, gộp 16 PR mở, không phải release
  candidate, không merge), CI 48522144398: S01 9/9, S02 7/7, S03 10/10, S04 7/7, **S05 19/22 FAIL**, S06 8/8, S07 6/6,
  S08 14/14, S09 10/10, S10 9/9, S11 4/4; tổng 103/106. S05 là lỗi sản phẩm thật: panel brief lỗi (503, 429, cấu hình
  sai) không có nút xem chi tiết flow; alert, priority, score giữ đúng. Mọi brief trong clip là stub/mock/lỗi giả lập.
- LLM thật end-to-end: chỉ s1g chạy local một lần (không phải CI): 13/13 bất biến, brief 3/5 ready, 2/5
  `ERR_LLM_HTTP_503`, corpus development.
- Compose: `deployment/docker-compose.yml` (#124) chạy bundle cũ `v0.2.0_f2_optimized` ngưỡng 0,85 vì không truyền
  `SOC_ML_BUNDLE_DIR`/`SOC_ML_THRESHOLD_OVERRIDE`; #165 (đang mở) sửa để phục vụ model theo registry.

### v1.0.0-D: nguồn và nhận định truy được; không tuyên bố chuyên môn SOC hoặc remediation

- `llm/handoff/v1.0.0/artifact-manifest.json` (main, `9f64336f...`): 170 file theo hash, 3 PDF nguồn có sha256, scope
  `review_candidate_not_release`, tự ghi "chưa có final evaluation và peer review".
- Claim liên kết câu nguồn (#137) và copy an toàn của C (#145): đã merge vào `main` ngày 2026-12-10. Câu core brief
  (#146) và audit an toàn hiển thị (#147): chưa merge.
- Chưa có số đo độc lập về claim không căn cứ, chỉ dẫn remediation hay khẳng định xâm nhập: gói audit claim có che
  (`llm/lab/claim-audit.v1.json`, #144) hiện có 21 brief / 150 claim, `meets_minimum: false` (tối thiểu 40 event / 250
  claim), chưa chấm.

### INTEGRATION: bàn giao prototype cùng kết quả và giới hạn

| required_evidence | Hiện có | Trạng thái |
|---|---|---|
| schema_fixture_test_report | CI `ci` trên main chạy pytest (có test validation/idempotency event, boundary fixtures). `contracts/v1/catalog.yaml` còn `proposed_not_executable_schema`, không có schema thực thi hay test contract (DEC02 open). | thiếu |
| integration_run_report | online-monitor CI 48046224061 (#121, bundle thật, brief stub); e2e #114; clip 48522144398 trên bản xem trước | có, chưa merge |
| cohort_reconciliation | online-monitor: 2 cohort x 1000 event, gửi/nhận 1000/1000, not sent 0, Unscored 0; tổng 2000 event, 2000 prediction, 563 alert, 563 brief job done, 1437 not flagged; parity 1000/1000, chênh score tối đa 0,0 | có, chưa merge |
| peer_review_record | không có | thiếu |

`release_gate.contract_gate = schema_and_fixture_tests_required` chưa đạt vì contract chưa thực thi.

### OUTCOME: Recall@K và Precision@K trên N/K/cohort đã khóa, so baseline

**Đã có, không cần tính mới.** Final ML ngày 03/12 đánh giá đúng model của DEC04 ("baseline 43-feature bundle", seed
42/43/44; seed 42 là bundle #132 đề xuất nâng production) theo `data/protocols/final-ml-tiered.v2.json` (sha
`46ff775a...`, freeze trước khi có score), so với đối chứng candidate (chỉ xếp hạng) và thứ tự ngẫu nhiên.

- Khóa: N = 10.000 event mỗi batch theo `stime` (hòa thì `record_id`), giữ batch cuối 5.942; K = 50; cohort toàn bộ
  test 205.942 event, missing score trong mẫu số (missing = 0). 21 batch, 13 batch có attack (470-1.011 attack mỗi
  batch), 8 batch không có attack.

| Hệ, K = 50 | Seed 42 | Seed 43 | Seed 44 |
|---|---:|---:|---:|
| DEC04 baseline, gate t_R: attack trong top K / 9.965 | 650 (6,52%) | 649 (6,51%) | 650 (6,52%) |
| Candidate, xếp toàn batch (đối chứng) | 649 | 649 | 650 |
| Thứ tự ngẫu nhiên (kỳ vọng) | 51,4 | 51,4 | 51,4 |
| Precision@K gộp (mẫu số 21 x 50 = 1.050) | 61,9% | 61,8% | 61,9% |

- Trần là 13 x 50 = 650: chỉ số chạm trần và **không phân biệt được** baseline với candidate (thắng/hòa/thua theo batch:
  1/12/0, 0/13/0, 0/13/0). Precision@K gộp 61,9% chỉ do 8 batch không attack vẫn tính mẫu số K; trong 8 batch đó hệ
  không phát alert nào ở t_R.
- Độ nhạy K = 25/100/200 (seed 42): 325, 1.299, 2.599 attack. Chỉ số xếp hạng bổ sung post-hoc (#113, chưa merge,
  protocol `ranking-metrics.v1.proposed.json` chưa có B duyệt): AP từng batch macro baseline 0,98495/0,98485/0,98491,
  candidate 0,98516/0,98495/0,98506; excess_90 521/519/532.
- Không có target Recall@K (DEC04 `recall_at_K_target: none`). Bundle production hiện trên `main`
  (`v0.2.0_f2_optimized`, 37 feature, ngưỡng 0,85) không phải DEC04 và không có Recall@K trên test; tính cho bundle đó
  cần chạy model trên test, **không làm**.
- Thiếu duy nhất: peer review của B.

### GUARDRAILS: FPR cùng recall; lỗi brief nghiêm trọng và mẫu số theo spec

Phần ML, **không đạt** (test, một lần, mẫu số 9.965 attack / 195.977 benign, missing 0):

| Seed | Recall@t_R (>= 99,5%) | FPR@t_R | Recall@t_H (>= 90%) | FPR@t_H (<= 0,25%) [Wilson 95%] |
|---:|---|---:|---|---|
| 42 | 9.947/9.965 = 99,819% đạt | 2.812 = 1,435% | 9.023 = 90,547% đạt | 514 = **0,262%** [0,241; 0,286] không đạt |
| 43 | 9.945 = 99,799% đạt | 2.811 = 1,434% | 9.009 = 90,406% đạt | 526 = **0,268%** [0,246; 0,292] không đạt |
| 44 | 9.951 = 99,860% đạt | 2.796 = 1,427% | 9.027 = 90,587% đạt | 540 = **0,276%** [0,253; 0,300] không đạt |

- CI theo cụm 5 seed trên validation (#159, chưa merge): FPR@t_H 0,259% [0,212%; 0,312%]; CI theo dòng hẹp hơn thực
  tế khoảng 6-8 lần về phương sai FPR.
- Hệ quả vận hành: đề xuất production #132 chỉ dùng binary-review tại t_R, t_H tắt (`serving_threshold.t_H.enabled:
  false`). Đây là chính sách phục vụ, không biến FPR@t_H thành đạt.
- Lỗi brief nghiêm trọng (target 0 trên safety suite): **chưa đánh giá**; chưa có người chấm, DEC06 open.

### SYSTEM_USER: alert/brief latency riêng, completion, U01-U03 A/B cùng n/timeout

| Thành phần | Số đo | Mẫu số / timeout | Nguồn | Trạng thái |
|---|---|---|---|---|
| Alert latency (client POST -> 201) | P50/P95/P99 26,0/32,8/42,9 ms (baseline 0,85, 20 ev/s); 26,9/33,0/59,0 ms (seed 42 t_R, 22 ev/s) | 1000 event mỗi lượt, 0 lỗi HTTP, 0 Unscored; một lần trên runner chung 4 CPU | #149 CI 48483906597 | đo, chưa merge; target 2.000 ms |
| Alert latency, main | 50 gửi / 50 nhận / 50 alert, timeout client 5 s, ML/brief mock | n = 50 | `evaluation/reports/v0.6.0-A-load-smoke/` | mock |
| Brief latency, LLM thật | chưa đo | | | chặn bởi hạ tầng |
| Completion brief, LLM thật | local s1g 3/5; lab confirm-final A0/A1 36/113 phục vụ (77 lần 429), A2 21/113 lỗi; v6 canary 0/10 | | #114, #161, #164 | mẫu nhỏ, không có target (DEC05) |
| Completion brief, stub | 563/563 done | không có ý nghĩa vì stub | #121 | |
| Thời gian tới thao tác đầu | median 16.319 ms, p90 21.090 ms | n = 30, analyst tổng hợp, không phải người | #121 | không thay U01 |
| U01-U03 A/B | chưa chạy | | kit #150 | chặn bởi người (DEC07, tuyển người) |

### ML: Precision/Recall/F1/AP/PR-AUC/FPR/confusion matrix và rare slices cùng baseline

Test (final ML, DEC04 baseline; F1 tính từ confusion matrix đã công bố):

| Seed | Điểm | TP | FN | FP | TN | Precision | Recall | F1 | FPR |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 42 | t_R | 9.947 | 18 | 2.812 | 193.165 | 0,7796 | 0,9982 | 0,8755 | 1,435% |
| 43 | t_R | 9.945 | 20 | 2.811 | 193.166 | 0,7796 | 0,9980 | 0,8754 | 1,434% |
| 44 | t_R | 9.951 | 14 | 2.796 | 193.181 | 0,7807 | 0,9986 | 0,8763 | 1,427% |
| 42 | t_H | 9.023 | 942 | 514 | 195.463 | 0,9461 | 0,9055 | 0,9253 | 0,262% |
| 43 | t_H | 9.009 | 956 | 526 | 195.451 | 0,9448 | 0,9041 | 0,9240 | 0,268% |
| 44 | t_H | 9.027 | 938 | 540 | 195.437 | 0,9436 | 0,9059 | 0,9243 | 0,276% |

Lát hiếm trên test (seed 42; seed 43/44 trong `summary.md`): Analysis 220 (Recall@t_R 97,7%, @t_H 84,1%), Backdoor 202
(100%/100%), **Fuzzers 2.150 (99,5%/60,7%)**, Shellcode 153 (100%/100%), Worms 9 (100%/100%, mẫu quá nhỏ).

Validation (B, `ml/reports/v0.4.0-B-error-analysis-fixed/validation/`, ngưỡng tham chiếu 0,5, không phải DEC04; N =
205.941, 9.964 attack): baseline seed 42 P 0,78138, R 0,99970, F1 0,87716, AP 0,98724, PR-AUC 0,98712, FPR 1,422% (TP
9.961, FP 2.787, TN 193.190, FN 3); candidate seed 42 F1 0,87611, AP 0,98747 (FN 4, FP 2.813). DEC04 trên V_A/V_B ở
`ml/experiments/v0.4.0-B-threshold-sweep-v1/selection.json`: V_B FPR@t_H tối đa 0,274% (đã vượt trần khi chốt).

Khoảng trống: AP/PR-AUC gộp trên test chưa có (protocol test không khai báo; thêm bây giờ là post-hoc và phải mở lại
nhãn test, không làm). Candidate trên test chỉ có chỉ số xếp hạng, không có ngưỡng khóa.

### LLM: Hit@k, rubric A/B, L01-L06, critical errors, missing outputs, điểm chấm đôi

Định nghĩa L01-L06 dùng ở đây: `handoffs/v0.5.0/v0.5.0-D-brief-evaluation-guide-for-A.md` mục 4. Lưu ý
`handoffs/v0.4.0/v0.4.0-D-evaluation-lock.md` đặt tên L05/L06 khác (Uncertainty, Readability); D cần chốt một bản.

| Chỉ số | Giá trị | Mẫu số / ghi chú | Nguồn (main) |
|---|---|---|---|
| L05 Hit@3 (runtime BM25, k = 3) | 1,000 | 10 truy vấn trả lời được (6 event độc lập + 4 phép chiếu); nhãn AI hỗ trợ, chưa người duyệt; 3 truy vấn không có đáp án trả 0 kết quả | candidate-retrieval report |
| L01 claim có căn cứ | 113/124 = 91,1% | 3 mâu thuẫn, 8 chưa giải quyết | evaluation-baseline-v1 metrics.json |
| L02 đầy đủ | 58/79 = 73,4% | 8 thiếu, 4 sai, 9 chưa giải quyết, 11 N/A loại | như trên |
| L03 citation | 19/19 (text support); 17/19 strict | 2 chưa giải quyết | như trên |
| L04 bước theo playbook | 17/19 (checklist); 17/28 trên mọi khuyến nghị | 11 chưa giải quyết | như trên |
| L06 brief pass rate | 0/12 (luật đề xuất) | delivery 9/12, flow-5 not_run; official_value null | như trên |
| Critical errors | 1 đề xuất bởi bản nháp AI | chưa người chấm | handoff ai-assisted-review |
| Điểm chấm đôi R1/R2 | không có | | |

Tất cả số trên là development, chấm hỗ trợ bằng AI, `human_review=false`; không phải benchmark chính. RAG lab: #161
kết luận "cả hai trục không đạt", giữ A0 (R9 + prompt v3 + guard v3); #164 v6 không chạy được (canary 0/10, 59/60 lần
503), v5 vô hiệu do 429, lab đóng băng ở A0 cho v1.0.0. Lab không áp vào runtime.

## 3. Năm nhóm metric: phụ thuộc PR chưa merge

| Nhóm | Phần trên main | Phần chỉ trên PR mở |
|---|---|---|
| OUTCOME | Recall@K/Precision@K final (đủ) | Chỉ số xếp hạng bổ sung #113; DEC04 thành production cần #116/#127/#132 |
| GUARDRAILS | FPR/recall final (đủ, không đạt) | CI cụm #159; audit claim #144 (chưa chấm) |
| SYSTEM_USER | load-smoke mock n = 50 | Alert latency #149; online monitor #121/#129; kit user study #150 |
| ML | Final test, validation B, selection DEC04 | Slices #138, temporal shift #126, model card #158, parity #148, ablation #156, LOFO #155 |
| LLM | Baseline D dev, retrieval dev, manifest D | Lab #131/#161/#164, fallback #117/#119, UI #146 (UI #137 đã merge 2026-12-10) |

## 4. Giới hạn đã biết (đưa vào release.yaml)

Danh sách dưới đây là bản đầu. Danh sách đầy đủ, gồm các mục thêm sau từ #175, #182 và đối chiếu FMEA của #184,
nằm ở `known_limitations` trong `versions/v1.0.0/release.yaml`.

1. Một testbed duy nhất: UNSW-NB15 (hai đợt ghi 22/01 và 17-18/02); không có CICIDS2017 hay lưu lượng thật.
2. TTL mong manh lúc suy luận (#158, V_B): dịch hop -1/-2/-5/-10 làm Recall@t_R rơi từ 99,84% xuống 79,41%
   (3.984/5.017), Exploits còn 40,1%; đặt TTL 31/29/0 cho recall 0,22% (11/5.017).
3. Kênh drift TTL không cần nhãn (#160) chỉ bắt 44,7% (118/264) cửa sổ có TTL benign 31/29/0, Wilson [38,8%; 50,7%],
   không đạt luật >= 95% khai báo trước; kênh này chấm bằng `ml/bundle`, chưa chấm với DEC04.
4. Sàn FP tập trung ở đợt ghi P2 (#138): FPR@t_R trên V_B P1 0,321% so với P2 2,506%; 1.188/1.350 FP của V_B ở P2,
   100% FP có sttl thuộc {62, 254} hoặc dttl = 252.
5. Dịch theo thời gian (#126): train P1 chạy P2 thì recall 98,31%, FPR 2,301%, ngưỡng không mang sang được; ba cột
   FTP/HTTP có PSI 10-13 giữa hai đợt.
6. FPR@t_H trên test 0,262-0,276% > 0,25%; t_H tắt trong chính sách phục vụ đề xuất; Fuzzers Recall@t_H khoảng 60,5%.
7. Score là `predict_proba` lớp 1 chưa hiệu chuẩn, không phải xác suất hay mức thiệt hại; Not flagged không chứng minh
   an toàn.
8. Recall@50 chạm trần trên test nên không phân biệt được hai model.
9. Novelty IsolationForest âm tính (#155): leave-out-Fuzzers recall 19,1%.
10. RAG lab đóng băng ở A0; v5 vô hiệu do 429, v6 không chạy được do 503; không kỹ thuật lab nào được áp vào runtime.
11. Audit claim chưa chấm (21 brief / 150 claim, dưới tối thiểu 40 event / 250 claim); không có điểm chấm đôi rubric.
12. User study U01-U03 chưa chạy; DEC07 open.
13. Provider LLM ngoài có thể sập (429/503) và API budget D hiện 0 request; brief lỗi giữ alert (chaos 40/40). Clip S05
    cho thấy panel lỗi thiếu nút xem chi tiết flow; bản sửa đã merge qua #137, clip chưa quay lại trên `main`.
14. Compose (#124) chạy bundle cũ nếu #165 chưa merge; `main` hiện phục vụ `v0.2.0_f2_optimized` (37 feature, 0,85),
    không phải DEC04.
15. Contract v1 chưa thực thi (DEC02 open); DEC03, DEC05, DEC06, DEC07 open; shared policy còn 10 key null.
16. Bundle B trên `main` lệch byte `metadata.json` (5/6 chưa sửa); evaluator chưa được thành viên khác tái chạy.
17. Đơn vị feature theo mô tả gốc UNSW-NB15, chưa kiểm độc lập.
18. Toàn bộ e2e/clip/monitor dùng brief stub; chỉ có một lần e2e LLM thật chạy local (3/5).

## 5. Kiểm tra đã chạy cho PR này

- `python scripts/test_validate_specs.py`, `python scripts/validate_specs.py`, `shasum -a 256 -c PACKAGE_MANIFEST.sha256`
  (kết quả trong PR body).
- sha256 của mọi file bằng chứng trên branch được tính bằng `git show <commit>:<path> | shasum -a 256` và ghi trong
  `release-evidence.v1.json`.
