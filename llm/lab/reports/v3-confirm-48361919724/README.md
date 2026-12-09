# RAG lab: xác nhận v3 trên cửa sổ validation mới (CI run 48361919724, commit `2de61b0`)

Khai báo trước: `llm/lab/confirmation.v3.json` (commit `6270d48`). Fixture: `data/fixtures/unsw-v2-confirm-val` (cửa sổ 142, dựng trên máy thuê, dataset khớp 12/12 hash). Luật, ngưỡng và biến thể của protocol v3 giữ nguyên.

## 1. Retrieval (protocol v3 trên cửa sổ 142)
`summary.md`, `rag-lab-report.json`. 110 event được flag (dev 37, held-out 73).

| Ứng viên từ lần chạy 3 | Verdict trên cửa sổ mới | Kết luận xác nhận |
|---|---|---|
| R2 (HyDE trong ô technique) | ứng viên áp dụng | **đã xác nhận** |
| R6 (mở rộng đồ thị) | ứng viên áp dụng | **đã xác nhận** |
| R9 (đồ thị + lọc căn cứ) | ứng viên áp dụng | **đã xác nhận** |

- R9: 0% card technique không căn cứ (R0: 77,7%), 100% event đủ điều kiện có technique có căn cứ (R0: 63,8%), phủ 62,1% quan sát (R0: 18,6%), p95 1,2 ms.
- R1 và R8 cũng đạt ở cửa sổ này nhưng không đạt ở lần chạy 3, nên không tính là đã xác nhận.
- R4, R5, R7 vẫn trượt vì độ trễ (p95 720-1.500 ms).

## 2. Bước sinh brief bằng Gemini (L01/L03, chấm tự động)
`generation-eval.md`, `generation-eval.json`, danh sách event `generation-event-ids.txt` (30 event held-out, gồm cả 5 flow Normal bị flag nhầm, chọn trong CI trước khi gọi).

- Model `gemini-3.1-flash-lite`, chạy một lần trên máy của A với key từ biến môi trường, 60 lần gọi (30 cho R0, 30 cho R9). Chi phí ước tính khoảng $0,12 theo giá công bố, trong trần $0,30.
- R0: giữ lại 191/197 claim (96,95%); 4 claim nguy hiểm bị chặn (đều là số không khớp); 30/30 brief từ LLM.
- R9: giữ lại 182/199 claim (91,46%); 11 claim bị chặn vì số không khớp, 4 vì quote không phải chuỗi con, 2 vì quote ngắn; 29/30 brief từ LLM (1 lần lỗi HTTP 503).
- Không brief nào của flow Normal bị flag nhầm khẳng định xâm nhập, ở cả hai variant.
- **Theo luật khai báo trước, R9 không đạt ở bước sinh brief:** tỷ lệ claim giữ lại thấp hơn R0 5,49 điểm, vượt ngưỡng 5 điểm. Hai điều kiện còn lại đạt.

## Kết luận
Retrieval R2, R6, R9 đã được xác nhận. R9 chưa đạt luật ở bước sinh brief, nên chưa đề xuất áp R9 nguyên trạng vào runtime.

Giả thuyết, **chưa kiểm chứng**: thẻ feature của R9 chứa phân vị train, model nhắc lại các số đó mà không đưa vào quote, nên bị loại vì "số không khớp". Report hiện không lưu nội dung claim bị loại nên chưa xác minh được.

## Giới hạn
- 30 event mỗi variant, một lần chạy; chênh 5,49 điểm tương đương vài claim.
- Kiểm tra bằng luật trong code, không phải chấm rubric của người, không dùng LLM judge.
- Validation đã dùng chọn model và ngưỡng ML.
- Brief và prompt thô không commit (lưu ngoài repo).
