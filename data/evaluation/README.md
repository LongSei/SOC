# Năm manifest development đề xuất — A, v0.4.0 / #34

`v0.4.0-A-proposed/` giữ các membership/expected behavior riêng. Đây là inputs để
review protocol, không là frozen final cohorts hoặc kết quả benchmark.

| Nhóm | N hiện có | Đơn vị mẫu số | Chặn còn mở |
|---|---:|---|---|
| ML/ranking | 50 | Logical replay events | GT sidecar, model outputs, DEC01/04 K/policy |
| Retrieval/brief | 5 | Logical replay events | Predictions/jobs thật, corpus/query gold, rubric DEC03/06 |
| User tasks | 0 | Task cases; participant/trial N chưa biết | Matched fixtures, answer keys, assignment và DEC07 |
| Load | 50 | Logical events; gửi lại cùng ID không tăng N | Rate/duration/hardware/cutoff DEC05 |
| Fault | 18 | Scenarios của boundary suite, có positive controls | Backend pin và timeout/cutoff; operational only |

ML/load lấy mọi input replay ID. Retrieval chọn 5 input IDs theo thứ tự hash
`SHA256("42:" + event_id)`, rồi tie-break event_id. Không dùng score hoặc brief
success để chọn ca. User tasks để rỗng vì A chưa nhận bộ ca matched đã review;
không tự biến 4 mô tả UC trong proposal thành fixtures/đáp án được nghiệm thu.
Fault sao chép expectations của 18 scenario đã có; không coi mỗi HTTP attempt
là một scenario mới, không gắn nhãn detection cũ cho mutated inputs.

Các nhóm có thể cùng dùng replay input development nhưng mẫu số/metric khác nhau;
không cộng số của năm nhóm thành một cohort. N=50 này không phải full validation
205.941 records của B. Input đã có development exposure, không tự tái dùng làm
blind final sample. Khi chốt final phải có manifests mới pin selection/split unit,
check overlap với dev/pilot, sample/targets/timeouts và review producer+consumer.

```sh
# Kiểm membership, expected N, source hashes, labels và settings types
python -m evaluation.cohort_plans --check-dir data/evaluation/v0.4.0-A-proposed
# Integrity có thể valid nhưng readiness vẫn blocked; lệnh này phải exit 2
python -m evaluation.cohort_plans --check-dir data/evaluation/v0.4.0-A-proposed --require-ready
# Tái tạo ở thư mục mới (không ghi đè bản đã có)
python -m evaluation.cohort_plans --output-dir artifacts/cohort-plan-new
```

Checker chỉ hỗ trợ plans proposed và luôn báo decision dependencies chờ xác nhận;
không có thao tác freeze/release. `settings` null là missing, không được đổi thành
0/N/A hoặc targets tự chọn. Hash nguồn chứng minh nội dung input, không thay review.
Các trường hash/version sau này phải trỏ artifacts đã bàn giao; checker hiện chỉ
kiểm shape của setting đó, chưa chứng minh chúng tồn tại/được duyệt.

DATA-01–05 và producer/consumer evidence được map trong
`handoffs/v0.4.0/v0.4.0-A-cohort-plans.md`.
