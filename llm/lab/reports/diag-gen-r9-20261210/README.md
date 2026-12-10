# Chẩn đoán claim bị loại ở R9 (bước sinh brief, Gemini)

Khai báo trước: `llm/lab/diagnostic.gen-r9.json` (commit `3ee21dc`). Code `f67422c`, luật kiểm claim không đổi. Cùng 30 event của `llm/lab/reports/v3-confirm-48361919724/generation-event-ids.txt`. Model `gemini-3.1-flash-lite`, chạy trên máy của A với key từ biến môi trường: 30 lần gọi, khoảng $0,067 theo giá công bố. **Đây là lần chẩn đoán, không phải đánh giá lại:** kết luận R9 "không đạt" trong `v3-confirm-48361919724` giữ nguyên.

## Số liệu
- 28/30 brief từ LLM; 2 event lỗi timeout và chuyển sang brief tất định.
- 173/190 claim giữ lại (91,1%), gần với lần chấm trước (91,5%).
- 17 item bị loại.

## Phân loại 17 item bị loại
Đọc từng item, đối chiếu với prompt (lưu ngoài repo).

| Nhóm | Số | Lý do | Ví dụ |
|---|---|---|---|
| Model sai thật, guard bắt đúng | 5 | `quote_not_substring` (recommended_checks) | Quote "Use network firewalls to allow traffic only from authorized IP addresses..." gắn cho thẻ M1037; câu này không có trong thẻ. |
| Model sai thật, guard bắt đúng | 4 | `short_quote` | Quote "single_packet_probe" (tên quan sát) gắn cho thẻ feature dbytes; quote "suspicious requests in access logs" chỉ có 5 từ. |
| Số đúng có trong thẻ được cite, nhưng không nằm trong quote | 4 | `invented_number` (observations) | "dttl là 252, ngoài dải thường thấy (p10-p90 là 29)": thẻ dttl ghi "all nine deciles p10 to p90 equal 29", nhưng model lại quote câu khác của thẻ. |
| Guard đọc sai số | 1 | `invented_number` | "sload đạt 100,000,000.0": giá trị thật là 100000000.0, nhưng bộ đọc số không hiểu dấu phẩy ngăn nghìn. |
| Guard đọc sai số | 1 | `invented_number` | "vượt ngưỡng phân vị thứ 90": "90" là tên phân vị, không phải số đo. |
| Guard bắt nhầm | 1 | `remediation_executed` | "Kiểm tra phân đoạn mạng để đảm bảo các hệ thống quan trọng đã được cô lập" là một bước kiểm tra, không phải báo cáo đã thực thi. |
| Guard bắt nhầm | 1 | `hypothesis_not_hedged` | "There is a possibility of a scanning operation..." đã có từ rào đón, nhưng regex hedge chưa có "possibility". |

## Kết luận chẩn đoán
- Giả thuyết trong report xác nhận được kiểm chứng một phần.
  - 4/6 lần loại vì `invented_number` đúng như dự đoán: thẻ feature (chỉ R9 có) chứa phân vị train, model nhắc lại số đó nhưng quote một câu khác của cùng thẻ.
  - 2/6 lần còn lại là lỗi bộ đọc số.
  - Chênh lệch với R0 chủ yếu đến từ đây: R0 không có thẻ feature nên ít số hơn.
- 9/17 item bị loại là lỗi thật của model (quote bịa hoặc quá ngắn); guard bắt đúng.
- 8/17 là do guard chặt hoặc bắt nhầm, không phải model bịa.
- Không có claim nào khẳng định xâm nhập hoặc chứa IP lạ.

## Hướng sửa (chưa làm, cần khai báo luật sinh brief v2 trước)
1. Bộ đọc số hiểu dấu phẩy ngăn nghìn kiểu "100,000,000.0", và bỏ qua số thứ tự phân vị ("phân vị thứ 90", "p90").
2. Cho phép số xuất hiện trong toàn văn thẻ được cite, không chỉ trong quote. Như vậy vẫn bám nguồn ở mức thẻ, chặt hơn mức prompt.
3. Bổ sung từ rào đón "possibility" và mẫu "kiểm tra ... để đảm bảo ... đã được" vào ngoại lệ remediation.
4. Từ commit `f67422c`, report đã lưu item bị loại. Có thể chấm lại luật mới offline trên lần chạy này, không cần gọi API. Lần chạy R0 cũ không lưu item bị loại, nên muốn so sánh công bằng vẫn cần chạy lại R0, khoảng $0,05.

Brief, prompt và report thô lưu ngoài repo.
