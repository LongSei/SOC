# v0.6.0 Monitoring và phục hồi

Mục tiêu dự kiến tuần 9: Diễn tập sự cố prototype và khóa demo release. Hồ sơ đang đề xuất; trạng thái chạy thực tế xem release.yaml, không suy ra hoàn thành từ nội dung tài liệu.

## Hành vi và kiến trúc của mốc

Cumulative scope giữ các năng lực mốc trước. Luồng chung: simulator → ingestion/validation → ML adapter → policy/store → UI; brief worker chạy riêng sau alert. Mốc này dùng ML `real`, LLM `real_for_demo_and_benchmark`. Stub CI không thay output thật trong demo hoặc benchmark.

## Thay đổi so với mốc trước

- A: Load fault và distribution scenarios. Bàn giao Replay manifests; load/failure counts; reference/window drift và báo cáo.
- B: Phân tích distribution và rollback model. Bàn giao Feature/score shift; performance có nhãn báo riêng; bundle compatibility.
- C: SLO và phục hồi ứng dụng. Bàn giao Queue/latency/errors; runbook; release health; rollback và smoke sau phục hồi.
- D: Monitoring RAG LLM. Bàn giao Retrieval/API latency; timeout/fallback; token/cost; version và lỗi nội dung.

## Phụ thuộc và dữ liệu

A cung cấp replay/Event cùng manifest; B cung cấp Prediction và bundle/policy; C cung cấp Alert/BriefJob; D trả BriefResult. Làm bằng mock đúng contract trước, sau đó thay adapter. Tích hợp thật chỉ nghiệm thu khi producer/consumer thật đều sẵn sàng.

UNSW-NB15 là dữ liệu bắt buộc. Protocol/features/playbook/query và targets chưa chốt giữ null trong shared policy; fixtures tạm không làm benchmark chính. Test cuối không dùng tối ưu model, threshold hoặc prompt. User task A/B là điều kiện đánh giá riêng, không phải chỉ số tự suy từ nhãn dataset.

## Kiểm tra và bằng chứng

Mỗi criterion trong spec.yaml cần actual result, run/commit, config/artifact version và reviewer. Chỉ ghi đạt khi có bằng chứng; không bỏ ca lỗi/timeout khỏi mẫu số. Từ v0.5.0 phải có đủ protocol và mục tiêu trước benchmark. Mốc trước có thể dùng mock theo mode, không được coi mốc đó đã chứng minh toàn bộ FR thật.

## Setup và runbook cần bổ sung khi triển khai

Thành viên phụ trách phải điền lệnh setup/run/test thực tế, dependencies, config, nơi lấy dữ liệu/model và cách xem logs vào tài liệu khi code tồn tại. Bộ hồ sơ hiện chưa có application code nên không cung cấp lệnh chạy sản phẩm giả. LLM lỗi giữ alert và evidence; service failure không được thành Normal.

## Điều kiện bàn giao

Diễn tập sự cố prototype và khóa demo release. Cả bốn implementation có evidence; version/hash được lưu; review chéo đã xong. Mọi thay đổi spec/docs/implementation cùng PR. Release cuối không tự đạt chỉ vì build/CI thành công; quality gates và giới hạn vẫn phải được báo.

## Giữ nguyên hồ sơ đã freeze

Chốt mục tiêu và protocol cần thiết ngay khi freeze v0.4.0, trước test tuần 8. Khi còn proposed, tạo snapshot dependencies riêng cho mốc, cập nhật references và pin SHA256 rồi mới freeze; mốc sau dùng shared version mới. Không sửa bản cũ để làm validator xanh. Kết quả chạy nằm trong release.yaml; task status nằm trong implementation/tasks.yaml. Kết quả chất lượng không đạt không đồng nghĩa phải giấu báo cáo; lưu report không đạt và chưa gắn release đạt.


Quy tắc snapshot: tạo snapshot trước khi chuyển spec sang frozen, gồm toàn bộ file phụ thuộc cần thiết (policy, ownership, catalog, schemas/fixtures). Cập nhật references và tính hashes khi spec còn proposed. Sau freeze không sửa snapshot/reference của mốc cũ; mốc mới dùng shared version mới. Không đợi shared file đã đổi mới tìm cách sửa spec cũ để qua kiểm tra.
