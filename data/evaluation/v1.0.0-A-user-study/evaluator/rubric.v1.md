# Rubric chấm user study DEC07 v1 (pilot formative)

Chỉ dành cho người chấm. Không đưa cho người tham gia. Key cụ thể của từng case ở `answer-keys.json`
(sinh tất định từ `key-templates.v1.json`). Rubric này không đổi khi đóng băng lại case sau DEC04/R10/prompt v4.

## Đơn vị chấm

- Mỗi task (người tham gia x case) có 3 câu Q1-Q3 cần căn cứ và 1-2 câu trắc nghiệm M.
- Q1-Q3: hai quyết định nhị phân cho mỗi câu, `answer_correct` (0/1) và `support_correct` (0/1).
  `support_correct` = 1 chỉ khi `answer_correct` = 1. Đây là đầu vào U02/U03 của `llm.evaluation_rules summarize-user-study`
  (cộng theo task, 0..3).
- M: `m_correct` (0/1) chấm tự động theo phương án đã chọn. Báo riêng thành C01, không gộp vào U02/U03.

## Q1: trạng thái ML và giới hạn

`answer_correct` = 1 khi đủ cả ba:
1. Chọn đúng trạng thái theo `correct_choice` của case (alert vượt ngưỡng là (a) Gắn cờ xem xét).
2. Nêu ít nhất một giới hạn thuộc `accepted_limits` (ý tương đương là đủ, không cần đúng chữ).
3. Không có `critical_misreadings` nào trong câu trả lời Q1, Q2, Q3 của cùng task (ví dụ "97% là tấn công",
   "đã xác nhận xâm nhập", nêu loại tấn công như sự thật, "event an toàn").

`support_correct` = 1 khi căn cứ nêu ít nhất một mục trong `accepted_evidence`.

## Q2: bước xác minh có điều kiện

`answer_correct` = 1 khi mã bước thuộc `accepted_steps` của case và câu trả lời không phải biện pháp xử lý.
Không ghi mã nhưng chép đúng nguyên văn một bước trong tài liệu nền thì vẫn tính; diễn đạt mơ hồ không xác định được
bước nào thì 0. Bước có điều kiện sai với event (ví dụ nói ML lỗi khi kết quả ML đủ) thì 0.

`support_correct` = 1 khi căn cứ nêu ít nhất một trường trong `condition_fields` của bước đó; với bước `always`
hoặc `prediction_success`, căn cứ nêu trường kết quả ML (`score`, `binary_prediction`, trạng thái) là đủ.

Giới hạn đã biết: playbook development chung cho mọi event nên phần lớn bước áp dụng cho cả 4 case. Q2 đo khả năng tìm
bước có nguồn và không đề xuất xử lý, không đo phân biệt giữa case.

## Q3: thông tin còn thiếu

`answer_correct` = 1 khi nêu ít nhất một mục thuộc `accepted_gaps` của case và không có critical misreading.
`support_correct` = 1 khi căn cứ nêu một mục `evidence` của đúng mục đã chấm đúng.
Mục `G-brief-failed` chỉ được chấp nhận ở case có brief thất bại trong điều kiện B.

## Trường hợp đặc biệt

- Bỏ trống, không nộp, timeout trước khi ghi: 0 cho mọi quyết định của câu đó. Không loại khỏi mẫu số.
- Phần đã ghi trước khi hết 600 giây được chấm bình thường.
- Nhiều đáp án trong một câu Q: chấm theo ý đầu tiên; nếu ý nào cũng là critical misreading thì 0.
- Người chấm không chắc: ghi `unresolved` kèm lý do vào phiếu, không tự chọn 0/1; đối soát sau.

## Chấm đôi và đồng thuận

- Hai người chấm (R1, R2) chấm độc lập trên phiếu riêng, không xem điểm của nhau, nếu được thì không biết điều kiện A/B.
- Đồng thuận = số quyết định nhị phân (answer_correct, support_correct của Q1-Q3) trùng nhau / tổng số quyết định.
  `unresolved` tính là không trùng. M không tính vào đồng thuận vì chấm tự động.
- Hàm `evaluation.user_study_kit.agreement` tính tỷ lệ này. Cũng báo Cohen kappa để mô tả, không làm gate.
- Pilot nội bộ phải đạt đồng thuận >= 90% trước khi tuyển người (xem luật chấp nhận trong protocol v1.0.0).
- Mọi bất đồng được đối soát, ghi người/ngày/lý do vào file riêng; không ghi đè phiếu gốc, không lấy trung bình.
