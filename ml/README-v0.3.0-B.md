# v0.3.0-B – Transform và Serving nhất quán

## 1. Phạm vi

- Owner: B
- Reviewer: A
- Task: v0.3.0-B
- Phạm vi sở hữu: ml/, tests/ml/

## 2. Xác nhận protocol A v2

B xác nhận đồng ý sử dụng phương án A v2 làm chuẩn kỹ thuật:
- Dataset version: 2.0.0.
- Feature schema: 43 features theo split_manifest.json.
- Split: Train 80%, Validation 10%, Test 10%, seed 42.
- Loại IP, thời gian, nhãn khỏi model input.
- Chuẩn hóa sport/dsport theo quy tắc A.
- Missing numeric được xử lý bằng thống kê học trên Train.
- Không tự suy luận đơn vị feature khi nguồn chưa xác nhận.

Việc đóng DEC01 chính thức cần A+B cập nhật decision/policy dùng chung.

## 3. Triển khai

- Xác thực schema chính xác theo 43 feature canonical.
- Preprocessing dùng chung giữa batch và serving.
- Categorical vocabulary được học từ Train và tái sử dụng.
- Categorical unseen được ánh xạ vào unknown token.
- Numeric missing được điền bằng median học trên Train.
- Port normalization theo protocol A.
- Adapter xác minh artifact checksum, metadata, manifest và schema hash.
- Schema không tương thích trả VERSION_MISMATCH.
- Bundle lịch sử 37 features không bị ghi đè.

## 4. Batch/serving equivalence

Bundle: Candidate seed 42, tái sử dụng từ paired experiment v0.2.0-B.

- Event features: 43.
- Model features: 43.
- Replay events: 50.
- Successful events: 50.
- Failed events: 0.
- Maximum absolute score difference: 0.0.
- Tolerance: 0.001.
- Binary prediction consistency: PASS.

## 5. Inference latency

Báo cáo: ml/reports/v0.3.0-B-candidate-seed-42-serving.json

| Chỉ số | Kết quả |
|---|---:|
| Số lượt đo | 500 |
| Successful | 500 |
| Failed | 0 |
| Mean | 24.503 ms |
| P50 | 18.897 ms |
| P95 | 39.037 ms |
| Max | 454.518 ms |

Feature schema version: unsw-nb15-v2.0.0-43f

Model version: v0.2.0-candidate-seed-42

Preprocessing version: preproc-v0.2.0-paired-train-only

Latency đo Python Adapter, không bao gồm HTTP, database, storage hoặc LLM. Chưa có latency target được phê duyệt, nên chưa thể kết luận SLA.

## 6. Prediction và version mismatch

Adapter trả các trường theo Prediction v1. Request không tương thích schema trả VERSION_MISMATCH. Lỗi inference không được chuyển thành Normal.

Score là uncalibrated predict_proba cho class 1, không phải xác suất tấn công đã hiệu chuẩn.

## 7. Kiểm thử

Lệnh: python -m pytest tests/ml -q

Kết quả lần chạy cuối: 55 passed.

## 8. Giới hạn

- Candidate seed 42 được tái sử dụng từ paired experiment v0.2.0-B, không phải model retrain mới cho v0.3.0-B.
- Replay phát triển gồm 50 events.
- Latency chỉ đo Python Adapter.
- Threshold 0.5 là diagnostic override, không phải production threshold.
- DEC04 vẫn cần được quyết định riêng.
- Chưa đánh giá end-to-end latency.

## 9. Trạng thái bàn giao

Đề nghị A review code, preprocessing, bundle compatibility và test evidence.

Ready for A code review; không đồng nghĩa production release approval.
