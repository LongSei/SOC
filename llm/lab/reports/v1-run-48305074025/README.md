# RAG lab lần chạy 1 (CI run 48305074025, commit `34e7a00`)

Protocol `llm/lab/protocol.v1.json`, khai báo trước khi chạy. Kết quả giữ nguyên dù không đạt; mọi thay đổi sau đây phải là protocol mới (v2), không sửa v1.

## Kết luận theo luật khai báo trước
Không kỹ thuật nào đạt luật v1 ("không đề xuất" cho V1-V6; V7 chưa chạy). Chưa áp gì vào runtime.

## Phân tích (mô tả, không phải verdict)
- **Baseline 59% là ảo:** V0 trúng toàn bộ Analysis, Reconnaissance và Fuzzers, nhưng 0/17 Exploits, 0/11 Backdoor, 3/17 DoS. Nó gắn kỹ thuật cho 6/6 flow bình thường bị flag nhầm. Ba nhóm trên cùng ánh xạ sang T1595/T1046, nên một kết quả "quét mạng" cố định cũng trúng. technique_hit không phân biệt được khi category_map chồng lấn.
- **V1 bằng 0:** query dạng tài liệu giả định chỉ chứa từ vựng feature, nên top-3 phẳng toàn thẻ feature và playbook, không có thẻ kỹ thuật. Đây là lỗi thiết kế của biến thể trong lab, không phải lỗi code. Vì so theo chuỗi (mỗi biến thể so với biến thể trước), V1 hỏng làm lệch verdict của V2.
- **So trực tiếp V2 với V0 (mô tả):** technique_hit -3,9 điểm; sensitivity 0,72 xuống 0,54, tức đặc thù theo event hơn; false technique như nhau.
- **Embedding và rerank giúp DoS:** từ 0/17 (V2) lên 11/17 (V3) và 16/17 (V4), nhưng Fuzzers tụt từ 14/17 xuống 0/17.
- **Độ trễ:** cross-encoder tốn khoảng 2,7 giây mỗi event trên CPU runner (p95 2.787 ms), vượt ngân sách 500 ms. V4-V6 trượt vì độ trễ.
- **Từ chối (V5):** false technique trên flow bình thường bị flag nhầm từ 6/6 xuống 2/6. Mẫu số chỉ có 6.
- **Chưa giải được:** Exploits và Backdoor gần như 0 ở mọi biến thể. T1219 và T1571 không có analytic mạng trong ATT&CK 20.1. Generic không có ánh xạ (27 event bị loại khỏi mẫu số).
- **Bộ gỡ prompt injection có thể gỡ quá tay:** gỡ 526 đoạn khỏi thẻ ở V0 và 222 ở V6. Cần kiểm xem có gỡ nhầm hướng dẫn hợp lệ không.
- **Sinh brief offline:** V6 đưa 52/277 event sang brief tất định vì retrieval từ chối, 225 event đủ điều kiện gọi LLM. Chưa gọi LLM thật.

## Ghi chú sau (protocol v3)
Phép đo theo category UNSW trong lần chạy này không khớp mục tiêu của D trong spec v1.0.0 (L01-L06: khẳng định có căn cứ, đủ thông tin, trích dẫn đúng, bước đúng điều kiện). RAG không có nhiệm vụ phân biệt nhóm tấn công. Số liệu ở trên giữ nguyên; đánh giá theo mục tiêu đúng ở `llm/lab/protocol.v3.json`.
