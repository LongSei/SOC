# Retrieval Evaluation với Golden Set candidate — v1.0.0-D

Trạng thái dev/candidate/approval=false. Người dùng yêu cầu chạy mới trên cùng
Corpus V1, không tune query/BM25 hoặc nhãn. Đây không là nghiệm thu, final benchmark
hoặc human review độc lập. Không gọi provider, đọc .env hay thay runtime defaults.

## Kiểm tra khả năng tương thích

- llm.evaluate.validate_suite hiện cần retrieval[{case_id,query,relevant_source_ids}]
  và chỉ có một tập gold; metrics cũ gồm Hit/Recall/MRR. Không hiểu core/supporting,
  proposed_relevance, event-specific, nguồn qrels hoặc case eligibility.
- compare_job_retrieval.compile_cases dùng replay + annotations[{spans,no_answer}].
  Golden Set mới có features/qrels/tier/source hashes, không phải schema spans đó.
- Không đưa Golden Set mới trực tiếp vào các validator cũ hoặc sửa nhãn để ép khớp.
  Mode --candidate-gold của llm.retrieval_development gọi adapter
  llm.candidate_retrieval; mode legacy và hàm experiment giữ nguyên.
- Existing BM25 Retriever, query_for_features, GENERIC, focused_query và scope guard
  được tái sử dụng. Chỉ phần CLI có nhánh mới, không sửa thuật toán hoặc targets.

## Schema và validator adapter

Input candidate: format_version1, status có candidate, partition dev, approval false,
k3, corpus_version/index_version và raw hash event-review gốc khớp.
Giữ đủ case_id, event_id, projection và features giống original; job tạo từ
original features với prediction={} và priority=Unscored, không chạy ML.

Với mỗi ca answerable:
- Reviews phải bao phủ đúng122 source IDs duy nhất của corpus.
- case/document/page/corpus_index/text_sha256 và quote phải khớp chunk thực.
- proposed_relevance thuộc irrelevant/general_triage/event_specific/insufficient_context.
- Supporting feature keys phải có; event_specific cần ít nhất1 key,
  insufficient_context cần missing_context.
- Core/supporting là utility tier riêng; hai tập không giao, hợp bằng broad.
- Broad bằng labels general_triage hoặc event_specific; event_specific set khớp
  đúng labels; tier lists khớp knowledge_priority và summary/counts khớp qrels.

Ba ca no-answer giữ scope gốc và không có qrels/core/supporting/broad theo chunk.
Không tự sinh366 nhãn irrelevant. Mọi kiểm tra trên là structural/provenance;
quote khớp không chứng minh relevance, tier utility hay feature mapping đúng.

Saved rankings, diagnostics, macro_metrics_provisional không được dùng để chấm.
Stored queries chỉ đối chiếu chẩn đoán; cả ba query được dựng lại từ features/code.
Không tự sửa nhãn, đồng bộ lại lists hoặc bỏ qrels lỗi để validator xanh.
JSON duplicate keys/NaN/Infinity bị từ chối. Hash cả input/corpus/profile trước/sau.

## Công thức công bố trước lượt retrieval mới

K=3, R là danh sách nguồn thực trả về (không trùng, tối đa K).
B = broad candidate positives; C = core utility tier; E = event_specific positives.

| Metric | Công thức trên ca answerable |
|---|---|
| Precision@K chính | số nguồn thuộc B trong R / K |
| Precision returned bổ sung | số nguồn thuộc B trong R / len(R); R rỗng=null |
| Recall@K | số nguồn thuộc B trong R / len(B) |
| Hit@K |1 nếu có nguồn thuộc B trong R, ngược lại0 |
| MRR@K |1/rank của nguồn B đầu tiên, không hit=0 |
| Core Recall@K | số nguồn thuộc C trong R / len(C) |
| Event-specific Hit@K |1 nếu R giao E, ngược lại0; E rỗng=null/N/A |

Danh sách ngắn/rỗng vẫn tính mẫu số K cho precision chính. Empty ranking trên
answerable vẫn là0 cho Recall/Hit/MRR/Core Recall; không lọc khỏi macro.
Macro tính trung bình từng ca có applicability và báo denominator mỗi metric.
counts-only không có event-specific gold nên metric này mẫu số9, không10.
Precision returned có thể mẫu số số-ca nhỏ hơn nếu có ranking rỗng.

Insufficient_context không thuộc positives. Báo unresolved_retrieved riêng và
giữ rõ đây là metrics theo candidate labels, không đổi unknown thành irrelevant
hoặc khẳng định precision/recall semantic cuối cùng. Unknown có thể làm thay đổi
cả tử/mẫu số khi được review; không tự tính target verdict.

Báo riêng10 answerable,6 full events và4 projections. Có6 event gốc;4 projections
cùng event2 tương quan, không coi10 ca là10 event độc lập hoặc suy significance.
Không chọn cohort/rule có lợi sau khi thấy kết quả.

## Chạy mới, cùng BM25 và input

Runtime: Retriever.for_job(job,k=3), query_for_features hiện hành.
Generic: GENERIC hiện hành nếu Runtime có supported query, nếu không giữ gate rỗng.
Focused: focused_query hiện hành và search(k=3), giữ gate query rỗng.
Coverage .75, tokenizer NFKC/EN stopwords, k1=1.5,b=.75,tie source_id giữ nguyên.
Không truyền gold, rationale hoặc labels vào query/retrieval.

Ba no-answer được giữ trong ledger và báo returned/abstention từng hệ.
Các metrics semantic cho chúng=null. Query eligibility/empty query gate không
chứng minh BM25 biết mọi câu hỏi SOC ngoài corpus hoặc semantic abstention đạt.

Từ root, dùng venv đã pin:

```powershell
$env:PYTHONHASHSEED='0'
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.retrieval_development --candidate-gold artifacts/role-d-event-relevance-20261202/experiment/role-d-golden-set-v1-candidate-13-cases.json --event-review artifacts/role-d-event-relevance-20261202/experiment/event-review.json --output artifacts/role-d-candidate-retrieval-20261203/run
```

Chọn output mới và tách thư mục input. Explicit profile mặc định
llm/runtime/public-pdfs-reviewed.v1.json phải giữ đúng3 documents/122 chunks,
corpus/index pins,coverage .75,K3; không có override bằng .env.
Mode candidate không trộn flags replay/annotations/intents/env-file.

Output: protocol.json (commit/source/input hashes),cases.json (query/ranking/score
mới và metrics từng ca),summary.json,report.md. Nếu retrieval lỗi, failure.json
ghi completed/not_run IDs và full scheduled denominator; không xuất summary pass.
Không overwrite event-review/candidate/output cũ. Raw candidate/qrels có quote
giữ local; bản report chia sẻ không cần copy raw text/PII.

## Phần còn mở

Nhận định relevance/core của Golden Set vẫn candidate, được AI hỗ trợ/transfer,
không là independent full review. Zeek chỉ field reference, mapping UNSW chưa
xác nhận. Common playbook/query/gold/targets và DEC03/06 vẫn mở.
Kết quả retrieval không thay brief rubric, user study, live integration hoặc release.
