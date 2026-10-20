# v0.1.0 Implementation A Dữ liệu và đánh giá

## Nhiệm vụ và đầu ra

**Audit UNSW và tạo replay tối thiểu.**

Bàn giao: Manifest nguồn/checksum/split; replay không nhãn; ground truth riêng; simulator gửi HTTP.

Khởi động ngày 2026-10-20: assignee `A` theo yêu cầu người dùng. Xem [protocol 80/10/10](../../../data/protocols/unsw-nb15-80-10-10.v1.yaml), [Event/API](../../../contracts/v1/event-ingestion.md), [handoff](../../../handoffs/v0.1.0/v0.1.0-A-event-contract.md). Nhánh nhận task và chuẩn bị contract/fixtures; CSV audit, split và simulator chưa hoàn thành. B+C review shared Event/API; B review dữ liệu.

## Phạm vi được sửa

- `data/`
- `simulator/`
- `evaluation/`
- `tests/data/`
- `tests/simulator/`
- `tests/evaluation/`

Contract đầu ra liên quan: Event v1. Shared contracts cần producer/consumer cùng review. Không sửa implementation component khác để né contract. Nếu cần hỗ trợ ngoài vùng, thống nhất task trước và ghi người sửa; quyền sở hữu state không đổi.

## Đầu vào và cách tránh đợi

CSV/protocol và contracts đã xác nhận. Model/UI/LLM chưa xong vẫn làm được simulator/evaluator bằng outputs fixture.

Cách làm độc lập: Event fixture và replay nhỏ không nhãn; không phụ thuộc model/UI/LLM.

Không cần đợi UI đẹp hoặc candidate tốt hơn baseline để tích hợp. Mock giúp phát triển, không thay điều kiện nghiệm thu producer thật của mốc.

## Các bước triển khai

1. Đọc spec.yaml, shared policy và contract catalog; ghi các field/decision còn thiếu.
2. Viết hoặc cập nhật fixture hợp lệ, không hợp lệ và adapter đúng interface trước khi đổi logic.
3. Thực hiện nhiệm vụ của mốc trong vùng sở hữu; giữ API consumer ổn định hoặc version hóa breaking change.
4. Chạy tests chịu tác động; bàn giao output/fixture cho consumer trước khi ghép toàn bộ.
5. Mở PR nhỏ, thêm evidence và cập nhật docs/release record đúng thực tế.

## Điều kiện hoàn thành

Kiểm tra no-label, ID ổn định, retry cùng payload; không gọi tắt model.

Ngoài ra: tests component và producer/consumer có kết quả; output version/ID đúng; không nhãn/secrets trong runtime; reviewer kiểm tra; lỗi và giới hạn được ghi. Không dùng test cuối để sửa artifact mà không công khai việc đã xem test.

## Bàn giao và review

Reviewer dự kiến: **B**, luân phiên nếu người này cùng viết thay đổi. Evidence tối thiểu: commit SHA, contract version, input fixture/run_id, output/report, cấu hình, actual vs expected và known limitations. Đầu ra là artifact, không phải tin nhắn “đã xong”.

Nếu task chạm contract: producer và mọi consumer chịu tác động kiểm tra ý nghĩa field/error. Nếu thiếu dữ liệu/protocol/corpus, ghi blocked dependency và tiếp tục phần mock độc lập. Không đánh dấu đạt phần benchmark đang thiếu đầu vào.

## Task được theo dõi

Task ID: `v0.1.0-A`. Input/output, dependencies, ownership và acceptance IDs có trong `tasks.yaml`. Gán tên thực tế trước khi chuyển sang in_progress; target là dự kiến. Mọi status thực tế ghi ở task manifest/PR, kết quả nghiệm thu chỉ ghi tại release.yaml.
