# Chấm lại offline bằng guard v3 (không gọi API)

Khai báo trước: `llm/lab/generation-guard.v3.json` (commit `32843dc`). Phát lại 8 lần chạy Gemini đã lưu, mỗi lần chấm bằng v1, v2 và v3. Với cả 8 lần, guard gốc tái tạo đúng kết quả ban đầu. Chi tiết từng lần chạy ở `<run>.md` và `<run>.json`.

| Lần chạy | Giữ lại v2 | Giữ lại v3 | Bị C1 loại (thẻ đúng không có trong context) | Được H1-H3 cứu | Cite sai thẻ trong claim giữ lại v2 / v3 |
|---|---|---|---|---|---|
| chẩn đoán R9 (v1 prompt) | 181/190 | 165 | 16 (16) | 0 | 16/77 / 0/61 |
| chẩn đoán R0 | 190/194 | 182 | 9 (9) | 1 | 9/17 / 0/8 |
| it0 dev, prompt v1 | 185/192 | 168 | 17 (17) | 0 | 17/60 / 0/43 |
| it1 dev, prompt v2 | 185/197 | 184 | 9 (9) | 8 | 9/67 / 0/58 |
| it2 dev, prompt v3 | 211/212 | 186 | 25 (25) | 0 | 25/76 / 0/51 |
| it3 dev, prompt v3 | 207/209 | 183 | 25 (25) | 1 | 25/73 / 0/48 |
| held-out R9 + v3 | 197/198 | 176 (88,9%) | 21 (21) | 0 | 21/70 / 0/49 |
| held-out R9 + v1 | 163/173 | 146 (84,4%) | 17 (17) | 0 | 17/51 / 0/34 |

- **Cả 159 claim bị C1 loại đều rơi vào trường hợp thẻ của feature được nhắc không có trong context.** Không có ca nào model có thẻ đúng mà lại cite thẻ khác. Vì vậy cite sai thẻ là lỗi retrieval (ô explain), không phải lỗi sinh. Điều này khớp với phân tích độc lập trong `llm/lab/reports/research-20261210/README.md`.
- H1-H3 cứu 10 claim mà v2 bắt nhầm, phần lớn ở it1: "may represent" và "nếu hệ thống bị xâm nhập".
- Dùng guard v3, prompt v3 vẫn hơn prompt v1 trên held-out: 88,9% so với 84,4% claim giữ lại.
- C1 hạ tỷ lệ giữ lại khoảng 5-12 điểm. Đó là chi phí của việc bắt được lỗi cite sai, không phải model kém đi. Cách sửa gốc là để retrieval đưa thẻ của feature làm bằng chứng cho quan sát vào context.
- C1 chỉ bắt được claim có nêu tên cột feature. Claim cite thẻ feature mà không nêu tên cột thì không đo được.
- Không đổi kết luận của `confirmation.v3` hay `generation-loop.v1`. Mặc định CLI vẫn là v1.
