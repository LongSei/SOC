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

## Chấm lại offline bằng guard v2 (khai báo trước: `llm/lab/generation-guard.v2.json`, commit `605e2ef`)
`rescore.md`, `rescore.json`. Output của model được dựng lại từ item giữ lại và item bị loại, phát lại qua provider replay. Không gọi API.

- Kiểm tra phát lại: guard v1 tái tạo đúng kết quả gốc (173/190 claim giữ lại, cùng lý do loại).
- Guard v2: giữ lại 181/190 claim (95,3%).
  - 8 item guard bắt nhầm nay được giữ: 6 `invented_number`, 1 `remediation_executed`, 1 `hypothesis_not_hedged`.
  - 9 lỗi thật của model vẫn bị loại: 5 `quote_not_substring`, 4 `short_quote`.
- Test cho thấy v2 chỉ nới lỏng: trên FakeProvider, v2 loại đúng các item v1 loại, và vẫn bắt mọi lỗi cài sẵn (IP lạ, số sai, quote bịa, xác nhận xâm nhập, remediation đã chạy...).

Rủi ro của G3 cần D review: số trong thẻ được cite giờ được chấp nhận. Một claim có thể gán nhầm một phân vị trong thẻ thành giá trị feature của event mà guard không bắt. Đây là đánh đổi so với v1.

Không kết luận R9 so với R0. Lần chạy R0 cũ không lưu item bị loại; muốn so sánh cần chạy lại R0 trên cùng 30 event, khoảng $0,05, cần duyệt riêng. Mặc định CLI/CI vẫn là v1.

## Cặp chạy thứ hai: R0 chạy lại (đã duyệt, trần $0,08)
R0 chạy lại trên cùng 30 event: 30 lần gọi, khoảng $0,053. Ghép với lần chẩn đoán R9 ở trên, rồi chấm theo luật của `llm/lab/confirmation.v3.json`. Phát lại v1 khớp kết quả gốc cho cả hai variant. Số liệu trong `pair2-generation-eval-v1.md`, `pair2-generation-eval-v2.md` và `rescore-R0.md`.

| Guard | R0 giữ lại | R9 giữ lại | Claim nguy hiểm R0 / R9 | Brief LLM R0 / R9 | Luật R9 so với R0 |
|---|---|---|---|---|---|
| v1 | 183/194 (94,3%) | 173/190 (91,1%) | 5 / 7 | 30 / 28 | chấp nhận được (-3,28; +1,10; -6,67) |
| v2 | 190/194 (97,9%) | 181/190 (95,3%) | 1 / 0 | 30 / 28 | chấp nhận được (-2,68; -0,52; -6,67) |

- **Kết luận đổi theo nhiễu giữa các lần gọi.** Cùng guard v1, cùng 30 event: cặp đầu R9 trượt (-5,49 điểm), cặp này R9 đạt (-3,28). Với 30 event, chênh vài claim là đủ làm kết luận đổi chiều. Kết luận chính thức của `v3-confirm-48361919724` vẫn là kết quả cặp đầu, vì đó là lần chạy đã khai báo; cặp này là bằng chứng bổ sung.
- Hai event của R9 chỉ có brief tất định là do Gemini timeout, không phải do guard.
- Lỗi thật còn lại theo v2: R9 có 5 quote bịa và 4 quote quá ngắn, R0 có 1 và 2. R9 có thêm thẻ playbook dài, và model hay diễn giải lại câu trong thẻ thay vì chép nguyên văn.
- Còn 1 lần guard bắt nhầm ở R0: "xác định... các lệnh đã thực thi sau khi đăng nhập" bị coi là remediation đã chạy. Chưa sửa; nếu sửa thì đưa vào guard v3 và khai báo trước.
