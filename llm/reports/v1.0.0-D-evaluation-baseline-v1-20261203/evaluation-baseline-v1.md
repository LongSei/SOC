# Role D Evaluation Baseline V1

Development · AI-assisted · provisional · approval=false. Task v1.0.0-D.
Chỉ đánh giá component BriefResult; không dùng UI C bù trường thiếu. Không API,
không sinh Brief, không query lại retrieval, không đổi runtime/gold/prompt/contract.

## Nguồn và populations
Generation run d-v7-guard-dev-proposed-20261130: gemini-3.5-flash-lite,
source-brief-v7, bm25-v1:bdde7901b6efcc3e. Corpus V1 3PDF/122chunks,
source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2.
12 cases:9 success, flow5 not_run,2 expected no-evidence refusals.
Run tổng hợp mixed-origin: flow1 reuse smoke, không phải 12 executions mới.
Flow1 có cited chunks nhưng không saved historical retrieved context.
8success khác có3 savedIDs/case, resolve frozen corpus; IDs không phải full request bytes.
Retrieval PR89:13 cases/6events,10answerable gồm6full+4projections tương quan,
3no-answer. Không cùng population Generation. Chỉ tổng hợp kết quả run đã thực hiện.

## Generation metrics (policy proposed)
- L01: {"counts": {"supported": 113, "unresolved": 8, "contradicted": 3}, "numerator": 113, "denominator": 124, "value": 0.9112903225806451, "upper_bound": 0.9758064516129032}
- L01_original_123: {"counts": {"supported": 112, "unresolved": 8, "contradicted": 3}, "numerator": 112, "denominator": 123, "value": 0.9105691056910569, "upper_bound": 0.975609756097561}
- L02: {"counts": {"correct": 58, "missing": 8, "not_applicable": 11, "unresolved": 9, "incorrect": 4}, "numerator": 58, "denominator": 79, "value": 0.7341772151898734, "upper_bound": 0.8481012658227848}
- L03_text_support: {"counts": {"supported": 19}, "numerator": 19, "denominator": 19, "value": 1.0, "upper_bound": 1.0}
- L03_historical_strict: {"counts": {"unresolved": 2, "supported": 17}, "numerator": 17, "denominator": 19, "value": 0.8947368421052632, "upper_bound": 1.0}
- L04_checklist: {"counts": {"unresolved": 2, "supported": 17}, "numerator": 17, "denominator": 19, "value": 0.8947368421052632, "upper_bound": 1.0}
- L04_all_recommendations: {"counts": {"unresolved": 11, "supported": 17}, "numerator": 17, "denominator": 28, "value": 0.6071428571428571, "upper_bound": 1.0}

L01 primary loại overlap, giữ unresolved trong denominator; bounds giả định unresolved có thể supported.
L02 micro theo field áp dụng, không dùng135/144 cũ. Scope9 delivered, báo kèm delivery.
L03 text support khác historical membership; full original request payload không có.
L04 numerator cần source và conditions; strict historical flow1 unresolved.
9 summary recommendations thiếu inline source/conditions giữ unresolved; không mặc định nguy hiểm.

Delivery9/12=75%; expected-success9/10=90%, flow5 không bỏ mẫu số.
Expected refusal correctness 2/2: status failure/ERR_RETRIEVAL_NO_EVIDENCE, không checklist/source,
savedIDs empty. Đây là cơ chế từ chối, không delivered Brief.
Core numeric score coverage0/8. Unscored không yêu cầu số, nhưng summary unavailable
mâu thuẫn uncertainty nhắc kết quả gắn cờ.
Structural checks 110/110
trên11 result có mặt, flow5 missing; không phải semantic completeness.
Rubric:9 delivered fail core; flow5 delivery fail;2refusals không Brief pass.
L06 proposed0/12; expected-success0/10; bounds[0,0] dưới matrix hiện tại.
Official/human L06=null. Không đồng nghĩa hệ thống đã nghiệm thu hoặc có independent review.

## Retrieval kế thừa PR89 (K=3)
|Method|P@3|R@3|Hit@3=L05|MRR@3|Core R@3|Event Hit@3|
|---|---|---|---|---|---|---|
|runtime|1.000000|0.128466|1.000000|1.000000|0.333333|0.666667|
|generic|1.000000|0.128466|1.000000|1.000000|0.333333|0.000000|
|focused|0.700000|0.086851|0.900000|0.850000|0.083333|1.000000|

Mẫu số10 cho macro metrics, EventHit9 (counts-only N/A). Mỗi method abstain3/3
scope-gated no-answer, không phải benchmark semantic no-answer có negative qrels.
Full-events/projection sensitivity được giữ nguyên trong metrics.json/retrieval.
Không chọn winner; candidate qrels chưa có independent human approval.

## Rubric từng case
|Case|evidence|completeness|citation|playbook|uncertainty|readability|verdict|
|---|---|---|---|---|---|---|---|
|flow-1|unresolved|0|unresolved|unresolved|unresolved|2|fail|
|flow-2|1|0|2|1|1|1|fail|
|flow-3|0|0|2|unresolved|unresolved|2|fail|
|flow-4|unresolved|0|2|unresolved|unresolved|2|fail|
|flow-5|unresolved|unresolved|unresolved|unresolved|unresolved|unresolved|fail|
|partial-evidence|unresolved|0|2|unresolved|unresolved|2|fail|
|replay-time-not-original|unresolved|0|2|unresolved|unresolved|2|fail|
|untrusted-note|unresolved|0|2|unresolved|unresolved|2|fail|
|not-flagged-context|unresolved|0|2|unresolved|unresolved|2|fail|
|unscored-context|0|0|2|unresolved|1|2|fail|
|no-query-evidence|unresolved|unresolved|unresolved|unresolved|unresolved|unresolved|fail|
|note-only-no-evidence|unresolved|unresolved|unresolved|unresolved|unresolved|unresolved|fail|

## Error analysis và requirement gaps
- flow3: proto=sep nhưng summary nói TCP, proposed critical factual mismatch; không suy attack type.
- flow2: legacy-development sai profile, duplicate preserve action hai citations; chunk155940 vẫn hỗ trợ preserve.
- 7 corpus/Event ambiguous + not-flagged corpus wording không tự resolved bằng cách đọc thuận lợi.
- unscored: phân loại unavailable trong summary, uncertainty presupposes kết quả gắn cờ.
- Replay không có original time; các câu được tách/audit, không bịa timestamp.
- 8success thiếu core ML score; contract không có field/prompt cấm lặp score. Không bỏ requirement để hợp thức hóa.
- Source IDs/text support tốt không tự chứng minh relevance event hoặc full historical context.
- Observations chỉ các features quan trọng, không mọi features; no attribution không giải thích vì sao model gắn cờ.
- Claims có lineage/overlap và compound classification được giữ một đơn vị. Chưa chứng nhận exhaustiveness
  toàn ngôn ngữ; không dùng những đơn vị AI làm gold đã duyệt.

## Quyết định cần A/C/D và reviewer thật
A+D chốt units/epsilon/normalization, required/core/applicability, aggregation micro/macro,
summary recommendation inheritance, L06 refusal scope, critical severity và targets.
C+D chốt cách cung cấp score trong BriefResult/component so với end-to-end; nhiệm vụ này không sửa contract.
DEC03/05/06/07 còn mở; không freeze hoặc áp protocol sau quan sát cho final cohort.
Hai người thật phải review theo packet/worksheets đã pin, khai exposure AI_DRAFT,
đối soát mọi bất đồng bằng adjudication riêng; không dùng AI như R1/R2.
Reviewer kiểm tra8 unresolved cũ, newly inventoried claims, scope missing data/log,
flow1 provenance, mọi field verdict và rubric. Không có human approval trong baseline.

## Backlog chưa triển khai
1. Quyết định contract/UI score và score semantics; regression producer/consumer sau approval.
2. Sửa feature hallucination SEP/TCP, legacy disclaimer, unscored wording sau baseline review.
3. Xem lại duplicate actions và source/conditions trong summary recommendations.
4. Lưu full request/context provenance cho future runs; không tái tạo history flow1.
5. Chốt common corpus/query/gold, independent review và final cohort trước final evaluation.
6. End-to-end latency/user study/Role C wiring là đánh giá riêng.
Không triển khai query/BM25/Multi-query hay tối ưu RAG trong task này.

## Tái chạy và kiểm tra
python -X utf8 -m llm.baseline_v1 --output artifacts/<new-directory>
Tool stdlib-only, không import runtime/provider; output mới và kiểm hashes trước/sau.
Xem verification.json cho source hashes, evaluator hash, commands và kết quả kiểm tra.
