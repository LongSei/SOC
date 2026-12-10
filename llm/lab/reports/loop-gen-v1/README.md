# Vòng lặp sinh brief v1 (R9, Gemini, chấm bằng guard v2)

Khai báo trước: `llm/lab/generation-loop.v1.json` (commit `642c597`). Model `gemini-3.1-flash-lite`, temperature mặc định của API, chạy trên máy của A với key từ biến môi trường. Tổng cộng 172 lần gọi, khoảng **$0,405** theo giá công bố ($0,25 / $1,50 mỗi triệu token), trong trần $0,45. Số liệu trong `loop-metrics.json`. Prompt và brief thô lưu ngoài repo.

## Chỉnh trên 29 event dev (cửa sổ 142)

| Vòng | Prompt | Claim đề xuất | Bị loại (guard v2) | Brief từ LLM | Claim / event | Kết luận |
|---|---|---|---|---|---|---|
| it0 | v1 (baseline) | 192 | 3,65% | 93,1% | 6,62 | baseline |
| it1 | v2 (quy tắc quote chặt hơn) | 197 | 6,09% | 100% | 6,79 | không chọn (kém hơn) |
| it2 | v3 (cite theo mã câu) | 212 | 0,47% | 96,6% | 7,31 | **bản tốt nhất** (-3,18 điểm) |
| it3 | v3, chạy lại | 209 | 0,96% | 96,6% | 7,21 | nhiễu giữa hai lần chạy 0,49 điểm, nhỏ hơn lợi thế 2,7-3,2 điểm |

- it1 thua chủ yếu vì guard bắt nhầm, không phải vì model sai.
  - 6 câu "The activity may represent..." bị loại vì regex rào đón chưa có "may represent".
  - 2 câu "...nếu hệ thống bị xâm nhập" bị coi là khẳng định xâm nhập.
  - Prompt v2 còn khiến model viết giả thuyết bằng tiếng Anh.
  - Vì vậy xếp hạng của v2 không đáng tin. Sửa guard thì phải khai báo trong guard v3.

## Kiểm chứng trên 28 event held-out chưa dùng

| Cấu hình | Claim đề xuất | Bị loại | Brief từ LLM | Claim / event | Lý do loại |
|---|---|---|---|---|---|
| R9 + v3 | 198 | **0,51%** | 89,3% | 7,07 | 1 số không khớp |
| R9 + v1 | 173 | 5,78% | 85,7% | 6,18 | 3 quote bịa, 6 quote ngắn, 1 runtime guard |

- **Theo luật khai báo, v3 được xác nhận:** ít hơn v1 5,27 điểm, và đạt mọi ràng buộc (brief từ LLM không giảm, số claim không giảm, không claim nào khẳng định xâm nhập trên flow Normal).
- Brief từ LLM dưới 90% ở cả hai cấu hình là do Gemini trả HTTP 503 (3 event mỗi cấu hình), không phải do guard.
- **Không chạy R0 + v3.** Lần chạy này dự kiến làm tổng chi vượt trần $0,45, nên theo luật dừng thì bỏ. Vì vậy chưa có so sánh R0 với R9 khi dùng v3.

## Kiểm tra bổ sung sau khi chạy (không có trong khai báo): cite sai thẻ feature
Với v3, claim luôn qua kiểm quote vì code tự điền câu. Vì vậy cần đo xem claim có cite đúng thẻ hay không. Cách đo: claim nhắc tới feature X nhưng chỉ cite thẻ feature Y khác (ví dụ "sload ... vượt p90" cite thẻ dload).

| Lần chạy | Claim cite thẻ feature | Cite sai thẻ |
|---|---|---|
| it0 (v1) | 60 | 30,0% |
| it1 (v2) | 67 | 26,9% |
| it2 (v3) | 76 | 35,5% |
| it3 (v3) | 73 | 34,2% |
| held-out R9 + v3 | 70 | 30,0% |
| held-out R9 + v1 | 51 | 33,3% |
| chẩn đoán R9 (v1, 30 event khác) | 71 | 22,5% |

- Lỗi này có ở mọi prompt, khoảng 22-35%, không riêng v3. Trên held-out, v3 không tệ hơn v1.
- Nguyên nhân có thể (chưa kiểm chứng): retrieval không đưa thẻ của đúng feature vào context, ví dụ chỉ có thẻ dload khi event lệch ở sload, nên model cite thẻ gần nhất.
- Guard v1 và v2 đều không bắt lỗi này. Đây là giới hạn chính của chỉ số "claim giữ lại": giữ lại không có nghĩa là cite đúng thẻ.

## Kết luận và đề xuất
1. Prompt v3 (cite theo mã câu) gần như loại hết lỗi quote bịa hoặc quote ngắn, trên cả dev và held-out. Đây là thay đổi thiết kế (mẫu output gửi model khác đi), nên cần D (Hưng) review trước khi dùng ngoài lab. Mặc định CLI vẫn là v1.
2. Trước khi áp dụng, nên thêm vào guard một kiểm tra "claim nhắc feature nào thì phải cite thẻ của feature đó", và xem lại retrieval để đưa thẻ đúng feature vào context. Cả hai cần khai báo trước.
3. Guard v3 (khai báo sau): thêm "may represent" vào từ rào đón, và bỏ qua mệnh đề điều kiện "nếu ... bị xâm nhập" / "if ... compromised".
4. Chưa so R0 với R9 khi dùng v3, vì phần này cần ngân sách riêng.
