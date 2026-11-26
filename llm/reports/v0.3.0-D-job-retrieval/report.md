# So retrieval từ Event-derived BriefJob — development

13 cases: 6 full Event từ replay A theo thứ tự cố định, 4 projections có evidence
được query builder hỗ trợ, 3 projections không đủ query evidence. Có 10 answerable,
3 no-answer, 10 chuỗi runtime query khác nhau (bao gồm query rỗng). Không gọi ML/LLM;
prediction rỗng/priority Unscored là fixture, không giả là B/C live.

Gold span document/page/quote được khai báo trước lượt ranking này, tách khỏi input
job; kiểm exact quote tồn tại rồi ánh xạ chunk IDs, không dùng retriever để tạo gold.
Gold general triage do agent soạn, chưa human/common approval. Không đo tấn công
hoặc mapping UNSW/Zeek. Mọi case giữ trong mẫu số, projections không là detection cases.

## Kết quả trên cùng corpus tại k=3

| Hệ thống | Hit@3 /10 | Mean Recall@3 | MRR@3 | No-answer /3 |
|---|---:|---:|---:|---:|
| Keyword overlap + tên feature | 0/10 | 0 | 0 | 2/3 |
| BM25 + tên feature, coverage0 | 0/10 | 0 | 0 | 2/3 |
| BM25 + query evidence, coverage0 | 10/10 | 0,667 | 0,95 | 3/3 |
| BM25 + query triage cố định, coverage runtime | 10/10 | 0,667 | 0,50 | 3/3 |
| Runtime for_job, coverage0.75 | 10/10 | 0,667 | 0,95 | 3/3 |

Recall là mean tỷ lệ gold chunk IDs được lấy trên từng case; không phải tỷ lệ
“brief đúng ngữ nghĩa”. Baseline generic bỏ query khi không có evidence được hỗ trợ,
nên 3/3 no-answer của baseline này không phải khả năng tự hiểu câu hỏi thiếu nguồn.

Baseline generic được bổ sung sau lượt đầu để kiểm confound gold chung; giữ nguyên
gold, k candidates và targets, lưu cả hai runs local trong verification.json.
Hit/Recall giống baseline generic cho thấy bộ gold chưa phân biệt tốt mức phù hợp
theo event. Runtime có MRR cao hơn trên bộ này, chưa chứng minh hiểu riêng ngữ cảnh.

## Bằng chứng chọn k, không tune trên eval/final

K candidates đã khai báo: 1/3/5/10. Targets exploratory dev: Hit>=.8,
Recall>=.5, abstention=1; chưa phải targets chung được duyệt.

| k runtime | Hit@k | Recall@k | MRR@k | Abstention |
|---|---:|---:|---:|---:|
| 1 | 0,90 | 0,30 | 0,90 | 1 |
| 3 | 1 | 0,667 | 0,95 | 1 |
| 5 | 1 | 0,667 | 0,95 | 1 |
| 10 | 1 | 0,70 | 0,95 | 1 |

Theo quy tắc chọn k nhỏ nhất đạt cả ba targets, recommendation là 3, khớp profile
runtime hiện tại. Không đổi profile/k/coverage hoặc query builder sau khi xem kết
quả. Không dùng bộ v2 hay final để chọn. Recommendation cần review D+A/C, không
được gọi là tối ưu toàn cục hay đã nghiệm thu.

## Kiểm tra, tái hiện và giới hạn

207 tests D/prototype/consumer pass. Metadata validator valid; metadata unit vẫn
26 tests/28 errors Windows/POSIX. Zero provider calls; không ghi state C.
Các tests mới kiểm denominators, query thật từ feature, leakage ở field không được
project, gold stale/missing quote, duplicate, no-answer không khớp, determinism và
không ép recommended_k khi không candidate nào đạt.

```powershell
.venv/Scripts/python.exe -m llm.compare_job_retrieval --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --annotations llm/evaluation/event-query-dev.v1.json --output-dir artifacts/your-new-job-retrieval-run
```

Output directory phải mới. Source profile mặc định và corpus reviewed cần tồn tại,
kiểm như phần 2. `status=measured`/exit0 nói công cụ hoàn tất, không phải acceptance.
`recommended_k=null` nếu không đạt targets, không đổi target/mẫu số để lấy pass.

Protocol pin corpus/index, annotations/replay hashes, source hashes, actual code
base `964fbba` với dirty=true vì chạy working tree trước commit. Cases Git giữ
query/gold/rankings; đầy đủ per-case metrics/runs local có hashes trong verification.

Main benchmark vẫn blocked bởi DEC03. Events/projections tương quan, query lặp và
gold chung; cần A/D review query intents/gold đa dạng hơn trước benchmark chính.
Không lấy 13 cases làm 13 thử nghiệm độc lập, không báo kết quả này thay chất lượng
LLM, human pilot hoặc năng suất SOC.
