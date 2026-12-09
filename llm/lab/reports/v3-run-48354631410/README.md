# RAG lab lần chạy 3 (CI run 48354631410, commit `8474c7f`)

Protocol `llm/lab/protocol.v3.json`, khai báo trước khi chạy: đo theo mục tiêu L01-L06 của D (căn cứ, độ phủ, bước xử lý), không chấm theo category. Bảng đầy đủ ở `summary.md`, số liệu ở `rag-lab-report.json`.

## Kết luận theo luật khai báo trước
Ba ứng viên áp dụng: **R2** (HyDE trong ô technique), **R6** (mở rộng đồ thị) và **R9** (đồ thị + lọc căn cứ). Còn lại "không đề xuất". Đây chỉ là ứng viên: theo mục `confirmation`, phải chạy lại trên cửa sổ validation mới trước khi đề xuất PR runtime cho D. Chưa áp gì vào runtime.

## Phân tích (mô tả, không phải verdict)
- **Runtime hiện tại (R0):** 55,7% card technique không có căn cứ, mọi event có ít nhất một card như vậy. Không có card feature nào giải thích feature lệch, và không có playbook giai đoạn phát hiện/phân tích.
- **Nền theo ô (R1)** phủ 66,7% feature lệch và đưa playbook phát hiện/phân tích vào 85,3% event, nhưng ô technique tệ hơn R0 (78,3% card không căn cứ). R1 trượt vì điều kiện chặn đó; các ứng viên đều xây trên R1 và sửa được ô technique.
- **R9 tốt nhất trên mọi chỉ số v3:**
  - 0% card không căn cứ, 100% event đủ điều kiện có technique có căn cứ, phủ 57,1% quan sát;
  - gắn technique cho 2/6 flow Normal bị flag nhầm, so với 6/6 ở R0;
  - p95 1,2 ms.
  - Lưu ý: R6 và R9 có căn cứ **theo cách dựng**, vì dùng chính bảng observation->technique mà chỉ số dùng. Chất lượng của chúng phụ thuộc hoàn toàn vào bảng 17 cạnh khai báo trước (nhiều cạnh "weak"), nên D cần review bảng này.
- **R2 là ứng viên không phụ thuộc bảng cạnh:** card không căn cứ giảm từ 78,3% xuống 35,7%, có technique có căn cứ tăng từ 44,9% lên 98,4%, chỉ bằng cách đổi truy vấn.
- **Rerank (R4) và abstention (R5) cho căn cứ rất tốt:** R5 chỉ còn 2,4% card không căn cứ và 1/6 Normal bị gắn technique. Cả hai trượt vì độ trễ (p95 khoảng 720-750 ms > 500 ms).
- **Lọc căn cứ một mình (R8)** làm trống ô technique ở nhiều event: có technique có căn cứ chỉ 44,9%, thấp hơn R0 quá 5 điểm nên trượt. Bộ lọc chỉ có ích khi đi cùng đồ thị (R9).
- **Dense (R3)** làm mất playbook phát hiện/phân tích (85,3% xuống 11,0%).
- **Sinh brief offline R9:** 25/277 event không có quan sát nào có căn cứ technique, nên đi brief tất định; 252 đủ điều kiện gọi LLM. Bộ gỡ injection không gỡ câu nào.

## Giới hạn
- Chỉ số v3 là proxy tự động ở mức retrieval cho L01, L02, L04; L01/L03 trên brief do LLM sinh chưa chạy (cần duyệt ngân sách Gemini).
- Thiết kế v3 biết kết quả lần 1-2 và phân bố observation trên fixture này; chỉ số v3 chưa từng được tính trước lần chạy này.
- 6 flow Normal bị flag nhầm ở held-out; corpus lab khác corpus runtime.
