# B — Serving và đánh giá validation

Bundle hiện tại lấy từ PR #7 commit `5c329b9`, model `HistGradientBoostingClassifier`. Bản sửa này giữ nguyên bytes model, preprocessor, metadata và threshold 0.85; không train lại hoặc chọn cấu hình bằng final test. Phiên bản dataset v2 khác phiên bản Event v1.

## Setup và test

Đã kiểm bằng Python 3.13.2, pandas 2.3.0, sklearn 1.9.1 trên macOS arm64. Tạo môi trường riêng từ root repo:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r ml/requirements-test.txt
.venv/bin/python -m pip check
.venv/bin/python -m pytest tests/ml -q
```

`ml/requirements.txt` pin runtime dùng để xác minh bundle; `requirements-test.txt` thêm test tooling. Môi trường train ban đầu ngoài sklearn version chưa có đầy đủ provenance, không gán môi trường vừa kiểm thành môi trường train gốc. Requirements này không chứa toàn bộ dependencies app/RAG.

Tests dùng 50 Event development đã commit của A, không yêu cầu tải CSV lớn hoặc đọc nhãn test. Batch/serving được đối chiếu trên cùng Event/features; error/wrong ID không được tính là inference thành công.

## Interface cho C

```python
from ml.adapter import PredictionAdapter

adapter = PredictionAdapter()  # Nạp một lần, tái sử dụng; không nạp mỗi request.
prediction = adapter.predict(event)  # Event đầy đủ, có run_id/event_id/schema_version/features.
```

Prediction giữ IDs, score_type và model/preprocessing/schema version; lỗi có status=error và score/binary_prediction=null. API batch nhận DataFrame features qua predict_proba_df/predict_df. Alias legacy được map trên bản copy, không sửa payload caller. C hiện gọi interface mock ba tham số và dùng PredictionResult: C cần wrapper chuyển interface/dict trước khi thay mock; bản sửa này không thay code C.

`features.transform_for_model` dùng chung cho train/serving/evaluator, xử lý object/category/StringDtype bằng API tương thích pandas 2.3. Model này dùng 37 cột theo bundle manifest, trong khi Event A có 43: bỏ hai cột port và bốn cột jitter/inter-packet là lựa chọn của bundle B đã có. Bốn cột này **có** ở replay A; không yêu cầu A xóa chúng. Projection/order được ghi rõ và áp dụng trước inference; feature bắt buộc bị thiếu không được tự tạo cho qua.

`ml/bundle/manifest.json` pin hashes model/preprocessor/metadata, source commit, model feature order, alias và verified runtime. Adapter kiểm các hashes trước joblib.load khi manifest có mặt. Khi đổi bundle cần tạo manifest mới và evidence tương ứng; checksum không thay quality review. Preprocessor class ở ml.preprocess phải có trong Python path.

Score là predict_proba lớp 1 chưa được hiệu chỉnh, không phải severity nghiệp vụ hoặc xác suất tấn công đã calibration. Threshold hiện tại chỉ là binary threshold của bundle; chưa thay policy review/high của C.

## Báo cáo validation

```sh
.venv/bin/python -m ml.evaluate --dataset-root /path/to/dataset-v2 --output runs/ml-validation-001.json
```

`python ml/evaluate_test.py` giữ tương thích tên entry cũ nhưng thực tế chỉ đọc validation. Không truyền --output thì tạo file mới có timestamp dưới runs/. Không ghi đè output đã có.

Report dùng loader A kiểm checksum/alignment, giữ nguyên threshold bundle và lưu metrics cùng số mẫu/prevalence, source/bundle/dataset hashes, môi trường. Tách rõ:

- F1 và F2 từ cùng confusion matrix và threshold.
- AP: sklearn.metrics.average_precision_score, không nội suy.
- PR-AUC hình thang: precision_recall_curve, đảo recall/precision sang thứ tự tăng rồi sklearn.metrics.auc. Thư viện/version nằm trong report. Hai phép tính không được đặt chung một tên dù số làm tròn có thể giống nhau.
- Recall từng attack_cat, số mẫu/TP/FN và Wilson 95% interval. attack_cat chỉ evaluator đọc; interval mang tính mô tả với giả định các quan sát Bernoulli độc lập, không bao phủ mọi phụ thuộc giữa flow hoặc bảo đảm dữ liệu tương lai.
- Mẫu số bằng 0 ghi null cho metric không xác định. Không có target FPR mặc định 5%; fpr_target_status=not_assessed. Chỉ dùng --fpr-max-alpha khi đã có quyết định protocol được ghi lại; flag không tự chọn lại threshold.

Report hiện hành: [validation-serving-fix.json](reports/validation-serving-fix.json). Đây là validation development, không phải kết quả test cuối hoặc nghiệm thu.

Định nghĩa PR-AUC nêu trên là lựa chọn development được ghi rõ để review; chưa sửa hoặc khóa protocol chung của nhóm.

## Microbenchmark

```sh
.venv/bin/python -m ml.benchmark --repeats 100 --output runs/ml-latency-001.json
```

Đo tuần tự adapter.predict trên 50 Event development luân phiên, một warmup. Mỗi lần phải success, score hợp lệ và đúng IDs trước khi tính latency; bất kỳ failure nào làm dừng với exit khác 0, không xuất báo cáo thành công. Report có mean/p50/p95/max, mẫu số, platform và phương pháp. Không coi 50ms là target chung đã duyệt. Đây không phải HTTP/ingestion→alert hoặc throughput benchmark.

Evidence: [latency chạy riêng](reports/latency-serving-fix-sequential.json), [verification.json](reports/verification-serving-fix.json), [handoff](../handoffs/v0.3.0/v0.3.0-B-serving-fixes.md). Lượt [diagnostic trước](reports/latency-serving-fix.json) chạy đồng thời với validation, được giữ lại nhưng không gán thành phép đo riêng khi máy rảnh.

## Phần còn thiếu theo thiết kế

Baseline/candidate comparison, ranking Recall@K/Precision@K với N/K và policy thống nhất, locked final-test evaluation, nối C và peer review vẫn chưa hoàn tất. A/B phối hợp evaluator/ranking và chốt targets; không tự suy targets từ số đẹp. Đã có rare slices validation không đồng nghĩa benchmark mọi loại tấn công đã đạt. Người sửa hỗ trợ B không tự làm reviewer độc lập cho chính thay đổi mình viết. Task/release không được tự gán done/accepted.
