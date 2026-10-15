# v0.1.0 Implementation C Ứng dụng và workflow

## Nhiệm vụ và đầu ra

**Ingestion và lưu alert.**

Bàn giao: Validation; event/alert store; policy mock; dashboard tối thiểu; worker interface.

## Phạm vi được sửa

- `app/backend/`
- `app/ui/shell/`
- `app/ui/alerts/`
- `app/ui/actions/`
- `tests/app/`
- `deployment/`

Contract đầu ra liên quan: Alert v1 và BriefJob v1. Shared contracts cần producer/consumer cùng review. Không sửa implementation component khác để né contract. Nếu cần hỗ trợ ngoài vùng, thống nhất issue trước và ghi người sửa; quyền sở hữu state không đổi.

## Đầu vào và cách tránh đợi

Event/Prediction/BriefResult fixture. App và UI làm với mock ngay; cổng tích hợp thật cần A/B/D bàn giao adapter.

Cách làm độc lập: Mock Prediction và BriefResult để xây API/UI; thay adapter mà không đổi consumer.

Không cần đợi UI đẹp hoặc candidate tốt hơn baseline để tích hợp. Mock giúp phát triển, không thay điều kiện nghiệm thu producer thật của mốc.

## Các bước triển khai

1. Đọc spec.yaml, shared policy và contract catalog; ghi các field/decision còn thiếu.
2. Viết hoặc cập nhật fixture hợp lệ, không hợp lệ và adapter đúng interface trước khi đổi logic.
3. Thực hiện nhiệm vụ của mốc trong vùng sở hữu; giữ API consumer ổn định hoặc version hóa breaking change.
4. Chạy tests chịu tác động; bàn giao output/fixture cho consumer trước khi ghép toàn bộ.
5. Mở PR nhỏ, thêm evidence và cập nhật docs/release record đúng thực tế.

## Điều kiện hoàn thành

Luồng mock xuyên hệ thống; alert lưu trước brief; reject invalid; trace đủ ID.

Ngoài ra: tests component và producer/consumer có kết quả; output version/ID đúng; không nhãn/secrets trong runtime; reviewer kiểm tra; lỗi và giới hạn được ghi. Không dùng test cuối để sửa artifact mà không công khai việc đã xem test.

## Bàn giao và review

Reviewer dự kiến: **D**, luân phiên nếu người này cùng viết thay đổi. Evidence tối thiểu: commit SHA, contract version, input fixture/run_id, output/report, cấu hình, actual vs expected và known limitations. Đầu ra là artifact, không phải tin nhắn “đã xong”.

Nếu task chạm contract: producer và mọi consumer chịu tác động kiểm tra ý nghĩa field/error. Nếu thiếu dữ liệu/protocol/corpus, ghi blocked dependency và tiếp tục phần mock độc lập. Không đánh dấu đạt phần benchmark đang thiếu đầu vào.

## Task được theo dõi

Task ID: `v0.1.0-C`. Input/output, dependencies, ownership và acceptance IDs có trong `tasks.yaml`. Gán tên thực tế trước khi chuyển sang in_progress; target là dự kiến. Mọi status thực tế ghi ở task manifest/issue, kết quả nghiệm thu chỉ ghi tại release.yaml.
