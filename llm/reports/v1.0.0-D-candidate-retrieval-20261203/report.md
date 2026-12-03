# Retrieval Evaluation — Golden Set candidate V1

Development/candidate/approval=false; không là nghiệm thu hoặc human review độc lập.

BM25 chạy mới; saved rankings/metrics trong input không dùng để tính kết quả.
Corpus: 3 tài liệu/122 chunks; K=3, coverage=0.75. Query giữ nguyên.

## So sánh trên 10 ca answerable (có projections tương quan)

| Hệ | Precision@3 (K cố định) | Recall@3 | Hit@3 | MRR@3 | Core Recall@3 | Event-specific Hit@3 |
|---|---:|---:|---:|---:|---:|---:|
| runtime | 1.000000 | 0.128466 | 1.000000 | 1.000000 | 0.333333 | 0.666667 |
| generic | 1.000000 | 0.128466 | 1.000000 | 1.000000 | 0.333333 | 0.000000 |
| focused | 0.700000 | 0.086851 | 0.900000 | 0.850000 | 0.083333 | 1.000000 |

Các metrics trên là macro theo ca; mẫu số từng metric nằm trong summary.json.
Event-specific chỉ áp dụng ca có gold; các ca N/A không tự tính như miss.
Precision theo số thực trả về báo riêng; danh sách rỗng có mẫu số0 nên null.
Unresolved giữ riêng; các giá trị chỉ theo positives của candidate, không coi unknown là nhãn irrelevant.

## 3 ca no-answer — kiểm eligibility/abstention

| Ca | Runtime returned | Generic returned | Focused returned |
|---|---:|---:|---:|
| empty | 0 | 0 | 0 |
| units-not-confirmed | 0 | 0 | 0 |
| unsupported-fields | 0 | 0 | 0 |

No-answer là scope candidate của input, không chứng minh mọi chunk irrelevant.
Query rỗng và generic/focused gate giữ nguyên; abstention ở đây chưa là semantic no-answer benchmark.

## Giới hạn

- Nhãn AI-assisted candidate chưa có human review độc lập hoặc common approval.
- 10 ca answerable gồm6 event đầy đủ và4 projections tương quan; không là10 event độc lập.
- Core là utility tier đề xuất, không là relevance label hoặc severity.
- Insufficient_context không tự là irrelevant; metrics chỉ theo positives hiện có.
- Counts-only không có event-specific gold; metric này có mẫu số9 thay vì10.
- Ba no-answer không có366 negative qrels; chỉ đo scope/eligibility của pipeline hiện hành.
- Zeek là field reference, chưa xác nhận mapping UNSW hoặc checklist riêng event.
- Không tune query/BM25/gold; không chọn winner, nghiệm thu hoặc promote runtime.
