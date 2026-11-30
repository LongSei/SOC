# Đính chính mô tả benchmark

- Run: `20261123T051412018264Z`.
- Dòng `known_limitations` trong `experiment.json` mô tả phép chiếu đặc trưng 43 xuống 37 là nội dung cũ, không còn phù hợp với cấu hình thực tế của benchmark.
- Sáu manifest của mô hình xác nhận `event_feature_count = 43`.
- Sáu manifest xác nhận `model_feature_count = 43`.
- Sáu manifest xác nhận `excluded_from_model_features = []`.
- Baseline và Candidate sử dụng cùng phép chiếu 43 đặc trưng.
- Dữ liệu Test cuối cùng không được nạp hoặc sử dụng.

Giữ nguyên `experiment.json` gốc để bảo toàn bằng chứng của lần chạy. Đính chính này giải thích nội dung mô tả lỗi thời, không thay đổi kết quả benchmark. Việc chọn threshold, chọn mô hình thắng và nghiệm thu phát hành vẫn ở trạng thái `blocked_DEC04` cho đến khi có phê duyệt của A+B.
