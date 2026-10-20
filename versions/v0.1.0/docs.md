# v0.1.0 Nền tảng và tích hợp bằng mock

Mục tiêu dự kiến tuần 4: Contracts v1 và luồng mock chạy được. Hồ sơ đang đề xuất; trạng thái chạy thực tế xem release.yaml, không suy ra hoàn thành từ nội dung tài liệu.

## Khởi động task A ngày 2026-10-20

Task `v0.1.0-A` giữ assignee `A`, trạng thái `in_progress` theo yêu cầu người dùng. Chọn tỷ lệ train/validation/test 80/10/10; nguồn và protocol còn chờ audit/review trong [protocol](../../data/protocols/unsw-nb15-80-10-10.v1.yaml).

[Event/API](../../contracts/v1/event-ingestion.md) có JSON Schema và OpenAPI cho profile phát triển `event.dev.v1`: `POST http://localhost:8000/api/v1/events`. B/C review để viết adapter; chưa có backend, simulator hoặc integration run. Cổng 8000 không ấn định stack. Acceptance và mode của spec giữ nguyên.

## Hành vi và kiến trúc của mốc

Cumulative scope giữ các năng lực mốc trước. Luồng chung: simulator → ingestion/validation → ML adapter → policy/store → UI; brief worker chạy riêng sau alert. Mốc này dùng ML `mock`, LLM `mock_or_stub`. Stub CI không thay output thật trong demo hoặc benchmark.

## Thay đổi so với mốc trước

- A: Audit UNSW và tạo replay tối thiểu. Bàn giao Manifest nguồn/checksum/split; replay không nhãn; ground truth riêng; simulator gửi HTTP.
- B: Baseline đầu và predict adapter. Bàn giao Preprocessing fit train; baseline đầu; Prediction mock và adapter thật có cùng interface.
- C: Ingestion và lưu alert. Bàn giao Validation; event/alert store; policy mock; dashboard tối thiểu; worker interface.
- D: Brief schema và mock worker. Bàn giao BriefJob/BriefResult; mock output; cấu trúc corpus; danh sách quyết định playbook.

## Phụ thuộc và dữ liệu

A cung cấp replay/Event cùng manifest; B cung cấp Prediction và bundle/policy; C cung cấp Alert/BriefJob; D trả BriefResult. Làm bằng mock đúng contract trước, sau đó thay adapter. Tích hợp thật chỉ nghiệm thu khi producer/consumer thật đều sẵn sàng.

UNSW-NB15 là dữ liệu bắt buộc. Protocol/features/playbook/query và targets chưa chốt giữ null trong shared policy; fixtures tạm không làm benchmark chính. Test cuối không dùng tối ưu model, threshold hoặc prompt. User task A/B là điều kiện đánh giá riêng, không phải chỉ số tự suy từ nhãn dataset.

## Kiểm tra và bằng chứng

Mỗi criterion trong spec.yaml cần actual result, run/commit, config/artifact version và reviewer. Chỉ ghi đạt khi có bằng chứng; không bỏ ca lỗi/timeout khỏi mẫu số. Từ v0.5.0 phải có đủ protocol và mục tiêu trước benchmark. Mốc trước có thể dùng mock theo mode, không được coi mốc đó đã chứng minh toàn bộ FR thật.

## Setup và runbook cần bổ sung khi triển khai

Thành viên phụ trách phải điền lệnh setup/run/test thực tế, dependencies, config, nơi lấy dữ liệu/model và cách xem logs vào tài liệu khi code tồn tại. Bộ hồ sơ hiện chưa có application code nên không cung cấp lệnh chạy sản phẩm giả. LLM lỗi giữ alert và evidence; service failure không được thành Normal.

## Điều kiện bàn giao

Contracts v1 và luồng mock chạy được. Cả bốn implementation có evidence; version/hash được lưu; review chéo đã xong. Mọi thay đổi spec/docs/implementation cùng PR. Release cuối không tự đạt chỉ vì build/CI thành công; quality gates và giới hạn vẫn phải được báo.

## Giữ nguyên hồ sơ đã freeze

Chốt mục tiêu và protocol cần thiết ngay khi freeze v0.4.0, trước test tuần 8. Khi còn proposed, tạo snapshot dependencies riêng cho mốc, cập nhật references và pin SHA256 rồi mới freeze; mốc sau dùng shared version mới. Không sửa bản cũ để làm validator xanh. Kết quả chạy nằm trong release.yaml; task status nằm trong implementation/tasks.yaml. Kết quả chất lượng không đạt không đồng nghĩa phải giấu báo cáo; lưu report không đạt và chưa gắn release đạt.


Quy tắc snapshot: tạo snapshot trước khi chuyển spec sang frozen, gồm toàn bộ file phụ thuộc cần thiết (policy, ownership, catalog, schemas/fixtures). Cập nhật references và tính hashes khi spec còn proposed. Sau freeze không sửa snapshot/reference của mốc cũ; mốc mới dùng shared version mới. Không đợi shared file đã đổi mới tìm cách sửa spec cũ để qua kiểm tra.
