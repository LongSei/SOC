# RAG lab: kết quả bước sinh brief

- Prompt: `brief-lab-v1`; KB: `rag-lab-kb-v1`; chế độ: `offline`.
- Số event: 277; số lần gọi provider: 0 (giới hạn 0).
- Đoạn giống injection bị gỡ khỏi thẻ: 222; card_id thiếu trong KB: 0.
- Event có field nhãn/ID bị loại trước suy luận: 0.

## Định tuyến

| Route | Số event | Ý nghĩa |
|---|---:|---|
| `deterministic` | 52 | Brief tất định (Low, Not flagged, retriever abstain hoặc không có thẻ) |
| `llm` | 225 | Đủ điều kiện gọi LLM (Critical/High/Medium, có context) |

| Route:lý do | Số event |
|---|---:|
| `deterministic:retrieval_abstained` | 52 |
| `llm:eligible` | 225 |

## Nguồn brief và fallback

| Nguồn brief | Số event |
|---|---:|
| `deterministic` | 277 |

| Lý do fallback sang tất định | Số event | Ý nghĩa |
|---|---:|---|
| `offline_no_llm` | 225 | Chạy offline, không gọi LLM |

## Claim của LLM

- Đề xuất: 0; giữ: 0; loại: 0 (chưa tính summary/limitations).

| Lý do loại | Số item | Ý nghĩa |
|---|---:|---|
| (không có) | 0 | |

- Item bị loại khi tự kiểm brief tất định: 0.
- Token: 0 trên 0 call có usage.

## Giới hạn

- Kiểm tra bằng code chỉ là điều kiện cần: quote là chuỗi con không chứng minh thẻ hỗ trợ ngữ nghĩa claim.
- Không dùng LLM judge để tự xác nhận chất lượng; cần rubric và người chấm.
- Priority, score, trạng thái gắn cờ do code điền từ input; LLM không đổi các giá trị này và không thực thi remediation.
- Brief tất định ở đây chỉ để so sánh trong lab; fallback chính thức của D là PR #117.
