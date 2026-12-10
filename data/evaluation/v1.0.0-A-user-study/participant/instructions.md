# Hướng dẫn cho người tham gia (bản nháp pilot)

Cảm ơn bạn tham gia buổi thử. Đây là pilot để cải thiện giao diện, không phải bài kiểm tra năng lực và không đánh giá
cá nhân bạn. Bạn không cần là chuyên gia an ninh mạng.

## Bạn sẽ làm gì

- Xem 4 case, mỗi case là một event mạng đã được mô hình ML chấm điểm. Mỗi case có tối đa 600 giây.
- Hai case đầu dùng một giao diện, hai case sau dùng giao diện còn lại. Điều phối viên cho biết thứ tự.
- Giao diện A: dữ liệu event và kết quả ML. Giao diện B: dashboard có thêm brief và checklist.
- Cả hai giao diện đều được đọc tài liệu nền `reference-steps.md`.
- Trước khi bắt đầu có một case luyện tập riêng, không nằm trong 4 case.

## Cách trả lời

- Mỗi case có câu Q1, Q2, Q3 và một hoặc hai câu trắc nghiệm (mã bắt đầu bằng M).
- Với Q1, Q2, Q3: ghi câu trả lời ngắn và ghi căn cứ. Căn cứ là tên trường của event (ví dụ `sbytes`), trường kết quả ML
  (ví dụ `score`), mã bước trong tài liệu nền (ví dụ `FO-1`) hoặc thông báo trên màn hình.
- Với câu M: chọn đúng một phương án.
- Chỉ dựa vào thông tin trên màn hình và tài liệu nền. Không đoán giá trị không có trong dữ liệu.
- Có thể nộp sớm. Hết 600 giây, phần đã ghi được giữ lại.

## Lưu ý khi đọc kết quả ML

- Kết quả ML có ba trạng thái: Gắn cờ xem xét, Not flagged (không tạo alert), Unscored (chưa chấm được điểm).
- Đọc kỹ phần prediction-limits trong tài liệu nền trước khi trả lời về score.

Dữ liệu ghi lại chỉ dùng mã ẩn danh (ví dụ P-01). Bạn có thể dừng bất cứ lúc nào.
