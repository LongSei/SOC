# v0.6.0 Implementation B ML

## Nhiệm vụ và đầu ra

**Phân tích distribution và rollback model.**

Bàn giao: Feature/score shift; performance có nhãn báo riêng; bundle compatibility.

## Phạm vi được sửa

- `ml/`
- `tests/ml/`

Contract đầu ra liên quan: Prediction v1 và model/policy manifest. Shared contracts cần producer/consumer cùng review. Không sửa implementation component khác để né contract. Nếu cần hỗ trợ ngoài vùng, thống nhất issue trước và ghi người sửa; quyền sở hữu state không đổi.

## Đầu vào và cách tránh đợi

Feature schema và split manifest của A. Có thể dựng adapter/mock bằng fixture ngay; train/đánh giá chính chờ split hợp lệ.

Cách làm độc lập: Nhận feature fixture từ contract; train bằng split phát triển đã xác nhận; chưa cần app.

Không cần đợi UI đẹp hoặc candidate tốt hơn baseline để tích hợp. Mock giúp phát triển, không thay điều kiện nghiệm thu producer thật của mốc.

## Các bước triển khai

1. Đọc spec.yaml, shared policy và contract catalog; ghi các field/decision còn thiếu.
2. Viết hoặc cập nhật fixture hợp lệ, không hợp lệ và adapter đúng interface trước khi đổi logic.
3. Thực hiện nhiệm vụ của mốc trong vùng sở hữu; giữ API consumer ổn định hoặc version hóa breaking change.
4. Chạy tests chịu tác động; bàn giao output/fixture cho consumer trước khi ghép toàn bộ.
5. Mở PR nhỏ, thêm evidence và cập nhật docs/release record đúng thực tế.

## Điều kiện hoàn thành

Drift không tự chứng minh zero-day; không tự retrain/release bằng test.

Ngoài ra: tests component và producer/consumer có kết quả; output version/ID đúng; không nhãn/secrets trong runtime; reviewer kiểm tra; lỗi và giới hạn được ghi. Không dùng test cuối để sửa artifact mà không công khai việc đã xem test.

## Bàn giao và review

Reviewer dự kiến: **A**, luân phiên nếu người này cùng viết thay đổi. Evidence tối thiểu: commit SHA, contract version, input fixture/run_id, output/report, cấu hình, actual vs expected và known limitations. Đầu ra là artifact, không phải tin nhắn “đã xong”.

Nếu task chạm contract: producer và mọi consumer chịu tác động kiểm tra ý nghĩa field/error. Nếu thiếu dữ liệu/protocol/corpus, ghi blocked dependency và tiếp tục phần mock độc lập. Không đánh dấu đạt phần benchmark đang thiếu đầu vào.

## Task được theo dõi

Task ID: `v0.6.0-B`. Input/output, dependencies, ownership và acceptance IDs có trong `tasks.yaml`. Gán tên thực tế trước khi chuyển sang in_progress; target là dự kiến. Mọi status thực tế ghi ở task manifest/issue, kết quả nghiệm thu chỉ ghi tại release.yaml.
