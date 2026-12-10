# v1.0.0-A: Audit an toàn hiển thị UI và brief trước v1.0.0

Trạng thái: checklist khai báo trước, commit trước khi bắt đầu đọc code để audit. Kết quả sẽ được thêm vào phần sau trong commit riêng; checklist này không sửa sau khi audit bắt đầu.

## Checklist khai báo trước

Mỗi phát hiện được gắn đúng một mục chính (C1-C6) và một mức độ.

| Mục | Yêu cầu |
|---|---|
| C1 | Chỉ triage nhị phân. Không có nhãn "High", tầng `t_H` hay bậc ưu tiên ba mức khi policy là `binary-review`. |
| C2 | Score không hiển thị như phần trăm, "xác suất"/"probability", "confidence" hay "độ chắc chắn". |
| C3 | "Not flagged"/không cảnh báo không được trình bày như an toàn, sạch, benign/Normal đã xác nhận. |
| C4 | Category tấn công (Tier-2, kể cả tập conformal) không phải kết luận chính và phải đi kèm cảnh báo về mơ hồ (khoảng 84% vector feature của flow trùng hệt flow thuộc category khác). |
| C5 | Brief (LLM hoặc fallback) không khẳng định xâm nhập đã xác nhận. |
| C6 | LLM lỗi/timeout vẫn giữ alert và trạng thái hiển thị đúng (alert xem được, không bị ẩn hay đổi priority). |

Mức độ:
- `high`: người dùng cuối thấy trực tiếp trên UI/brief và có thể hiểu sai kết luận (ví dụ score hiện thành %, "safe").
- `medium`: chuỗi trả về UI/API hoặc docs hướng người dùng có thể dẫn tới hiểu sai, hoặc thiếu cảnh báo bắt buộc.
- `low`: tên biến/khóa nội bộ, comment, hoặc diễn đạt mơ hồ không hiển thị trực tiếp.

## Phạm vi khai báo trước

1. `origin/main` tại `f17c793`: `app/ui/`, chuỗi trả về UI trong `app/backend/`, template brief/fallback trong `llm/` và `app/ui/brief/`, README và docs demo hướng người dùng.
2. PR UI đang mở (chỉ đọc, không push): #135 (`v1.0/c-ui-feature-deviation`), branch `v1.0/d-ui-brief-sources` (nếu đã có trên remote/PR), #133 (`v1.0/c-ops-dashboard`), Tier-2 #122/#123, branch `v1.0/b-tier2-conformal` (nếu có).

## Phương pháp khai báo trước

- Đọc thủ công các file hiển thị và grep theo mẫu: `%`, `probab`, `xác suất`, `confidence`, `độ tin`, `chắc chắn`, `High`, `t_H`, `safe`, `an toàn`, `sạch`, `benign`, `Normal`, `confirmed`, `xác nhận`, `xâm nhập`, `category`, `attack_cat`.
- Một mẫu chỉ được ghi là vi phạm khi chuỗi đến được người dùng (UI, brief, API trả về UI, docs hướng người dùng) hoặc khi nó là mặc định sinh ra chuỗi đó. Chuỗi trong test, comment nội bộ hoặc câu phủ định ("không phải xác suất") không phải vi phạm.
- Sửa ở main: copy tối thiểu trong PR riêng theo owner (C hoặc D). Vi phạm trong PR đang mở chỉ ghi lại và đề xuất cho owner.
- Test hồi quy nhẹ quét chuỗi UI/template với allowlist rõ ràng.
