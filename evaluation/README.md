# Evaluator development — A, v0.2.0

Theo dõi #26. Chạy offline bằng Python 3.10+, chỉ dùng standard library; không import
backend/ML, không gọi provider và không đọc final test tự động. Fixtures dưới đây
là dữ liệu số học tổng hợp, không phải kết quả của model hoặc benchmark UNSW.

## Chạy ví dụ tái lập

Từ root repo, dùng output mới cho mỗi lượt (công cụ từ chối ghi đè):

```sh
python -m evaluation.evaluate \
  --cohort evaluation/fixtures/v0.2-arithmetic/cohort.json \
  --truth evaluation/fixtures/v0.2-arithmetic/truth.json \
  --observations evaluation/fixtures/v0.2-arithmetic/baseline.json \
  --output artifacts/evaluation/arithmetic-run-1/baseline.json
python -m evaluation.evaluate \
  --cohort evaluation/fixtures/v0.2-arithmetic/cohort.json \
  --truth evaluation/fixtures/v0.2-arithmetic/truth.json \
  --observations evaluation/fixtures/v0.2-arithmetic/candidate.json \
  --output artifacts/evaluation/arithmetic-run-1/candidate.json
python -m evaluation.compare \
  --baseline artifacts/evaluation/arithmetic-run-1/baseline.json \
  --candidate artifacts/evaluation/arithmetic-run-1/candidate.json \
  --output artifacts/evaluation/arithmetic-run-1/comparison.json
```

Exit 0: đủ đầu ra theo protocol development. Exit 2: report đã ghi nhưng dữ liệu
không đầy đủ, hoặc CLI arguments sai. Input sai cấu trúc có thể raise ValueError;
không sinh report thành công giả. `complete` không nghĩa đạt quality target hoặc
nghiệm thu; `release_acceptance` luôn false và comparison không tự chọn winner.

## Đầu vào và quyền sở hữu

- Cohort JSON: `protocol_version=soc-evaluation-dev-v1`, `k`, `priority_order` theo
  thứ tự ưu tiên cao xuống thấp, `events` chứa `run_id,event_id,cohort`.
- Mỗi event được khai báo **trước khi xem outputs**, `cohort` là `detection` hoặc
  `fault`. Key không được lặp. Không tạo danh sách expected bằng cách lấy alerts
  thành công; dùng toàn bộ logical cohort của run A, kể cả not-sent/timeout.
- Ground truth riêng: array JSON, JSONL hoặc CSV với `run_id,event_id,label`.
  Label chỉ 0/1 integer; CSV chỉ chuyển chuỗi chính xác `0`/`1`. Có thể giữ metadata
  A như record_id/attack_cat ở file này, tuyệt đối không đưa sang inference/LLM.
- Observations riêng: array JSON hoặc JSONL, một snapshot cuối cho mỗi logical
  event. Prediction `status=success` cần integer `binary_prediction` và finite
  `score` trong [0,1], không error_code. Giữ model/preprocessing/schema/policy
  versions trong export để input hash pin đúng artifact.
- `priority` lấy đúng giá trị C đã áp dụng, không suy từ GT hoặc tự đổi threshold.
  Thiếu priority vẫn tính conditional ML nếu prediction hợp lệ, nhưng ranking
  thiếu và report incomplete. Nếu C không xuất non-alert predictions, báo thiếu;
  không gán score/priority giả để đủ hàng.
- Export có thể dùng `status=error/invalid/timeout`, `error_code` khác rỗng và không
  score/prediction để đối soát vận hành. `invalid/timeout` là dạng observation của
  evaluator, **không thay enum Prediction contract của B**. Đây không phải event
  history: retry/transitions phải đối soát thành snapshot trước khi đưa vào.
- `sent_at_ms,prediction_at_ms` là optional, cùng epoch/clock đã xác minh. Counts
  missing/invalid luôn giữ N. Không dùng replay_timestamp ảo làm actual latency.
  Mean/max này không phải alert/brief SLO; latency đầy đủ thuộc #30.

`simulator.http_replay` đã có rate, seed, shuffle, run ID, timeout/backoff và log
attempt. Bản này thêm logical_index, first_sent_at_utc, last_attempt_finished_at_utc và
logical_cohort_sha256. Hash cohort bao gồm ID và exact payload hash, không phụ thuộc
delivery order/retries; đổi run_id/payload sẽ đổi hash. Dry-run có timestamps null.
Hash không xác nhận nhãn detection: phân loại detection/fault nằm trong manifest A.

## Mẫu số và công thức

N là số expected detection events, không lấy từ outputs. Fault vẫn được đếm/đối soát,
nhưng GT và predictions của chúng không bao giờ vào ML hoặc ranking. Input không
khai báo loại cohort bị từ chối; không mặc định fault giữ nhãn cũ.

Join bằng tuple `(run_id,event_id)`. Exact duplicate không nhân mẫu; số hàng duplicate
vẫn báo. Cùng key khác nội dung bị conflict và không chọn bản có điểm tốt hơn.
Wrong-run/orphan/malformed IDs được đếm, không silently drop. Conflicting, missing
hoặc invalid GT của detection tắt metrics thay vì thu nhỏ label denominator.

Conditional ML chỉ trên detection có prediction hợp lệ; báo samples, full N và
scoring_coverage riêng. Dùng binary prediction B đã xuất, không chọn threshold mới.
Confusion có TP/FP/TN/FN; precision, recall, F1, FPR theo các mẫu số chuẩn, null khi
không định nghĩa. AP là tổng Δrecall × precision tại các threshold nhóm score bằng
nhau; PR-AUC là diện tích hình thang với đầu đường PR `(recall=0,precision=1)`.
Không có positive: AP/PR-AUC/recall null; không có negative: FPR null.

Ranking các output hợp lệ có priority, theo priority → score DESC → event_id ASC.
Bao gồm error/Unscored nếu C thực sự đã cấp priority: score null đứng cuối cùng mức
priority, không tạo prediction Normal. `ranked_unscored` được báo riêng; recall
queue có thể bao gồm ca Unscored được analyst xem, không phải recall của model.
run_id ASC chỉ là tie-break cuối khi ghép nhiều run có cùng event_id. N luôn là
cohort đã khai báo; K bắt buộc 1..N, không clamp K=0 hoặc K>N. Đây là lựa chọn
**development đề xuất**, không tự ghi DEC04 đã duyệt.

Precision@K = số positive trong queue quan sát được chọn / K. Recall@K dùng tổng
positive **toàn detection cohort**. Nếu ít hơn K output, giữ unused_budget; không
đổi denominator sang số output thành công. Nếu có unranked/missing, đánh dấu ranking
incomplete: không biết thứ hạng phản thực của output thiếu, không dùng partial queue
để tuyên bố benchmark hoàn chỉnh. So baseline/candidate cần đọc coverage trước delta.

Report pin SHA256 ba file inputs và source evaluator; comparison chỉ nhận cùng
cohort/truth hash và cùng evaluator sources. Không so những cohort có khác membership
hoặc K dù chúng có số lượng bằng nhau. Thay model/policy phải xuất observations mới.

## Đáp án fixture và kiểm thử

Fixture có detection N=4, positive=2, K=2 và một fault timeout có nhãn cũ cố ý để
kiểm loại khỏi metrics. Baseline tổng hợp: TP=FP=TN=FN=1; precision/recall/F1/FPR=0.5;
AP=5/6; PR-AUC=19/24; Precision@2=Recall@2=0.5. Candidate tổng hợp phân loại đúng cả
bốn; không phải kết quả train. Hai ca cùng score với label [1,0] cho AP=0.5 và
PR-AUC=0.75, độc lập thứ tự trong tie.

```sh
python -m pytest tests/evaluation tests/simulator tests/data tests/ml/test_metrics.py -q
python scripts/test_validate_specs.py
python scripts/validate_specs.py
```

Tests dùng pytest và scikit-learn từ môi trường ML/test hiện có để đối chiếu công
thức AP/PR-AUC độc lập. CLI production của evaluator không cần các dependencies đó.

## Chưa đủ nghiệm thu #26

[Input proposal](../data/protocols/v0.2-evaluation-inputs.proposed.json) pin ba nhóm
protocol bắt buộc từ artifact A v2 đã có; không tạo split mới và không sửa shared
policy/DEC01 thành accepted. B cần xác nhận units/feature protocol và bàn giao
baseline/candidate outputs trên cùng validation; C cần export đầy đủ logical cohort
và priority policy. A+B còn phải chốt N/K/targets cho benchmark. Chưa rerun raw ZIP
data audit, full train, final test hoặc provider trong công việc này. #16/PR #12 còn
độc lập chờ bàn giao/review. Task v0.2.0-A giữ in_progress tới khi merge và đủ gate.

## Nhận paired validation exports từ B (#27 → #26)

```sh
python -m evaluation.paired_validation \
  --run-root /path/to/20261123T051412018264Z \
  --dataset-root /path/to/unsw-dataset-v2 \
  --output artifacts/evaluation/paired-validation-new.json
```

Adapter dùng standard library và `binary_metrics` của A. Cần `experiment.json`,
các `reports/{baseline,candidate}/seed-*.json` và score CSV được report pin; dataset
chỉ cần `split_manifest.json`, `validation_ids.csv`, `validation_ground_truth.csv`.
Không mở train/test CSV, không unpickle model hoặc gọi server/provider. CSV ground
truth chỉ thuộc evaluator; không chuyển sang runtime/LLM.

Membership/N lấy từ IDs validation, kiểm GT cùng tập IDs; join theo `record_id`,
không theo thứ tự CSV. Experiment/report/split phải pin cùng inputs; report và CSV
phải khớp SHA256. Giữ mọi seed, reject duplicate IDs/seed, hash sai, score NaN/ngoài
[0,1], đường dẫn thoát khỏi run root. Missing/orphan giữ N và ghi IDs/count; không
báo paired delta khi coverage một bên thiếu. Không ghi đè report có sẵn.

B hiện xuất score, không xuất serving binary prediction hoặc priority C. Adapter
chỉ tái tính **diagnostic** `score >= reference_metrics.threshold` do report B khai
báo; yêu cầu cùng threshold trên mọi pair/seed, không chọn ngưỡng từ kết quả.
AP/PR-AUC dùng cùng code A. Không gọi đây là batch–serving parity hoặc policy thật.
Ranking bị chặn (`K=null`) đến khi DEC04 và full-cohort C priority export có thật;
không gán một priority giả cho toàn dataset để làm report complete.

Exit 0 nghĩa audit ML đủ membership, status `ml_complete_ranking_blocked`; exit 2
nghĩa coverage thiếu. Provenance/schema sai raise lỗi và không ghi report. Cả hai
không là quality/release verdict. Các hashes chứng minh integrity của gói nhận,
không thay independent review nguồn huấn luyện hoặc protocol dữ liệu.

## Kiểm gói ML trước khi audit nội dung

```sh
python -m evaluation.artifact_intake \
  --run-root /path/to/20261123T051412018264Z \
  --dataset-root /path/to/unsw-dataset-v2 \
  --output artifacts/evaluation/intake-new.json
```

Exit 2 ghi rõ file thiếu/hash sai hoặc dependency chưa liệt kê được. Thiếu
experiment thì không đoán đường dẫn score CSV. Exit 0 chỉ là
`ready_for_content_audit`: tiếp tục chạy paired_validation ở trên để kiểm
membership/metrics; không coi file tồn tại là chứng minh training hoặc parity.
Công cụ chỉ mở experiment, reports/validation scores được khai báo và ba file
metadata validation; không scan dataset, không mở train/final-test/model.

## Đối soát hai phiếu chấm brief

```sh
python -m evaluation.brief_reviews \
  --cases llm/reports/v0.3.0-D-public-pdfs-v2/pilot-preparation.json \
  --reviews llm/reports/v0.3.0-D-pilot-rubric/human-reviews.csv \
  --output artifacts/evaluation/review-audit-new.json
```

Roster `cases[].case_id` hoặc `case_plan[].case_id` phải được chọn riêng trước khi
xem output; không lấy riêng brief thành công để giảm mẫu số. Lệnh ví dụ dùng
case_plan lịch sử để kiểm membership của worksheet hiện có, **không chứng minh**
corpus/brief snapshot của hai gói đã khớp hay cohort final được duyệt.

CSV giữ định dạng worksheet D (UTF-8 BOM/CRLF được hỗ trợ). Mỗi tuple
case/slot/criterion chỉ xuất hiện một lần; duplicate/conflict bị reject. Score chỉ
nhận 0/1/2, `unresolved` hoặc trống. Điểm số phải kèm tên người chấm, reason và
critical_error (`none` là khai báo không có lỗi). Báo riêng missing, unresolved,
form thiếu metadata, người chấm không nhất quán và bất đồng giữa hai slot. Hai
slot cùng tên chuẩn hóa không được coi là hai người độc lập.

Exit 2: phiếu chưa đủ. Exit 0: đủ hai form số học, **vẫn chờ adjudication**.
Không suy pass/fail rubric, không trung bình hóa bất đồng, không chấm thay người,
không gọi LLM judge và không trả semantic_pass_rate. Danh tính trong CSV là
attribution chưa được xác thực. Report tổng hợp không sao chép quote/reason/brief
text. Input và evaluator được pin SHA256; output mới cho mỗi lượt.

## Bộ chạy evaluator tái lập (development)

```sh
python -m evaluation.rerun \
  --recipe evaluation/recipes/arithmetic-dev-v1.json \
  --root . --output artifacts/evaluation/rerun-arithmetic-new
python -m evaluation.rerun \
  --recipe evaluation/recipes/pilot-forms-dev-v1.json \
  --root . --output artifacts/evaluation/rerun-forms-new
```

Recipe arithmetic chạy lại baseline, candidate rồi comparison bằng các CLI hiện
có: kết quả số học, không phải validation UNSW/model thật. Recipe forms cố ý exit 2
vì worksheet thiếu R2; thiếu phiếu không được biến thành complete. Cả hai có
scope `development_only`, `release_acceptance=false`; không dùng như recipe final.

Recipe pin SHA256 của mọi input và bảy file evaluator. Sửa code/input thì recipe
cũ bị reject trước khi tạo output; chỉ cập nhật pin sau review thay đổi, không
tự refresh pin trong mỗi lần chạy. Root là thư mục input tường minh, mọi path
phải nằm trong root kể cả symlink. Output phải là thư mục mới.

Chỉ có bốn engine: `ml`, `compare`, `terminal`, `brief_reviews`. Không nhận shell,
command, module hoặc executable tùy ý. Compare có thể dùng `step:<id>` của bước
trước; forward reference/cycle/duplicate ID/đường dẫn thoát root bị reject.

Mỗi bước lưu report và exit code; bước lỗi giữ nguyên lỗi loại gì, không đưa raw
exception/input vào receipt. Bước độc lập vẫn chạy; bước phụ thuộc output lỗi
ghi blocked. Input/recipe/code được hash lại cuối run; thay đổi hoặc biến mất
trong khi chạy làm toàn run incomplete. `rerun-receipt.json` pin kết quả từng bước
và ghi `independent_rerun=not_attested`, `target_verdict=not_assessed`.

Chỉ cần Python 3.10+ standard library cho hai recipe này; không cần cài dependency
ML/backend hoặc key. Từ thư mục khác, đặt `PYTHONPATH` tới checkout chứa evaluator,
truyền đường dẫn tuyệt đối cho recipe/root/output. Người review vẫn cần tự rerun
và ký nhận: chạy bởi tác giả/agent trong venv sạch không thay independent review.

## Chỉ số xếp hạng bổ sung và monitor drift v2 (#110, #108)

`evaluation/ranking_metrics.py` bổ sung các chỉ số còn phân biệt được model khi
Recall@50 đã chạm trần: FP mỗi batch tại t_R/t_H, AP của thứ tự xếp toàn batch,
số FP xen giữa trước khi bắt được 90% attack của batch, recall theo loại tấn công.
Định nghĩa khai báo trước trong `data/protocols/ranking-metrics.v1.proposed.json`
(chờ B review). Chọn model trên validation; chạy trên test chỉ là mô tả post-hoc
cho bundle đã đánh giá và phải bật `--allow-test-post-hoc`.

```sh
python -m evaluation.ranking_metrics --dataset-root /path/to/dataset --split validation \
  --scores 42=.../seed-42.csv 43=.../seed-43.csv 44=.../seed-44.csv \
  --t-r <t_R> --t-h <t_H> --output-dir artifacts/evaluation/ranking-validation-new
```

`evaluation/drift.py` giữ nguyên các trường cũ và thêm `monitor_v2`: với
`ct_flw_http_mthd`, `is_ftp_login`, `ct_ftp_cmd`, PSI tính trên giá trị quan sát
được; tỷ lệ thiếu được báo riêng khi đổi từ 20 điểm % trở lên so với cửa sổ liền
trước. Cột có dưới 500 giá trị quan sát trong cửa sổ không tính PSI và được ghi
tên trong report. Report v0.6 không bị ghi đè; chạy lại phải ra thư mục mới.
