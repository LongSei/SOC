# RAG lab lần chạy 2 (CI run 48348201937, commit `03005d1`)

Protocol `llm/lab/protocol.v2.json`, khai báo trước khi chạy. Kết quả giữ nguyên dù không đạt. Bảng đầy đủ ở `summary.md`, số liệu ở `rag-lab-report.json`.

## Kết luận theo luật khai báo trước
Không kỹ thuật nào đạt luật v2 ("không đề xuất" cho R1-R7). Chưa áp gì vào runtime.

## Phân tích (mô tả, không phải verdict)
- **Giới hạn nằm ở dữ liệu, không ở RAG:** 174/206 attack được tính điểm (84%) có vector feature, kể cả cổng, giống hệt một event được flag thuộc nhóm khác. Với các event này, không hàm nào của features (retrieval, profile hay model) phân biệt được category.
- **Trần theo profile là 40,8%** specific_hit ở held-out; câu trả lời cố định tốt nhất (một thẻ category chọn bằng nhãn) đạt 21,4%. Mọi variant chỉ đạt 16-19%, thấp hơn cả câu trả lời cố định. Phép đo theo category không còn chỗ để retrieval cải thiện đáng kể trên fixture này.
- **technique_hit tăng nhưng không đặc thù:** R6 (đồ thị) lên 66% và R7 lên 75,7% vì thêm thẻ ngụ ý nhiều nhóm; specific_hit không tăng. Đây đúng là kiểu tăng ảo mà specific_hit được thiết kế để loại.
- **Abstention (R5) là kỹ thuật duy nhất có tác dụng rõ:** gắn kỹ thuật cho flow bình thường bị flag nhầm giảm từ 6/6 xuống 1/6, specific_hit chỉ giảm 0,81 điểm. R5 đạt nhánh "an toàn hơn" của luật nhưng trượt vì độ trễ (p95 785 ms > 500 ms). Mẫu số chỉ có 6.
- **Rerank nhanh giảm độ trễ khoảng 3,3 lần** (p95 2.787 ms ở V4 xuống 836 ms ở R4) nhưng vẫn vượt ngân sách. Gần như toàn bộ thời gian là cross-encoder: R1 cùng cấu hình không rerank chỉ mất 1,2 ms. ONNX trên runner CPU rất chậm; riêng embed 152 thẻ đã mất 33 giây.
- **HyDE trong ô technique (R2) làm hỏng Analysis, Fuzzers và Reconnaissance** nhưng giúp DoS (0 lên 14/17): câu mô tả "flood" kéo kết quả về T1498 cho mọi flow một gói.
- **Dense + RRF (R3)** không đổi specific_hit; p95 125 ms.
- **Bộ gỡ injection sau khi sửa:** không gỡ câu nào trong KB (`kb_injection_audit` rỗng ở mọi lần sinh brief offline), so với 526 lượt gỡ nhầm ở lần 1.
- **Sinh brief offline R7:** 24/277 event sang brief tất định vì retrieval từ chối, 253 đủ điều kiện gọi LLM. Chưa gọi LLM thật.

## Giới hạn
- Held-out đã được xem ở dạng tổng hợp khi thiết kế v2, nên kể cả nếu có verdict đạt cũng chỉ là ứng viên (mục `confirmation` của protocol).
- Fixture validation đã dùng chọn model và ngưỡng ML; 6 flow Normal được flag ở held-out.

## Ghi chú sau (protocol v3)
Phép đo theo category UNSW trong lần chạy này không khớp mục tiêu của D trong spec v1.0.0 (L01-L06: khẳng định có căn cứ, đủ thông tin, trích dẫn đúng, bước đúng điều kiện). RAG không có nhiệm vụ phân biệt nhóm tấn công. Số liệu ở trên giữ nguyên; đánh giá theo mục tiêu đúng ở `llm/lab/protocol.v3.json`.
