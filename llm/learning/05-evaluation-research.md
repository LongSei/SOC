# 5. Evaluation, đo lường và tư duy thí nghiệm

[Flow học](README.md) · Trước: [Reliability](04-reliability-integration.md) · Sau: [Lab](06-offline-labs.md).

Tài liệu nghiệp vụ chi tiết: [hướng dẫn evaluation gửi A](../../handoffs/v0.5.0/v0.5.0-D-brief-evaluation-guide-for-A.md). Chương này đào sâu lý do của các quy tắc và thiết kế thí nghiệm. Các số dưới là synthetic trừ nơi ghi rõ lịch sử candidate.

## 5.1 Bắt đầu bằng claim cần chứng minh

“Code chạy”, “tìm được nguồn”, “brief đúng”, “người dùng tốt hơn” là bốn claims khác nhau. Một phép đo chỉ hỗ trợ claim trong phạm vi thiết kế của nó.

Trước thí nghiệm, viết:
- Đối tượng: query, required brief input, factual claim hay user task?
- Population/cohort: lấy từ đâu, chọn ra sao, n bao nhiêu?
- Treatment/baseline: yếu tố nào đổi, yếu tố nào giữ?
- Outcome/denominator: đo công thức nào, timeout/missing thế nào?
- Decision: target/guardrail và ai duyệt trước khi thấy final result?

Không bắt đầu bằng “muốn một số đẹp để báo cáo”.

## 5.2 L01–L06 tính thế nào?

| Metric | Công thức | Failure mode chính |
|---|---|---|
| L01 | Supported claims / checked factual claims | Bỏ claims bịa khỏi denominator |
| L02 | Correct required fields / applicable required fields | Có field nhưng sai vẫn tính đúng |
| L03 | Existing supporting citations / checked citations | Chỉ kiểm URL/source ID tồn tại |
| L04 | Supported steps with valid/explicit conditions / proposed steps | Bỏ preconditions của playbook |
| L05 | Answerable queries with relevant top-k / answerable queries with gold | Gold quá rộng hoặc dùng no-answer làm hit |
| L06 | Passing briefs / all required inputs | Chỉ lấy successful generation làm denominator |

Các ratios có denominator 0 phải null/N/A phù hợp, không tự thành 1. Unresolved không được tính supported. L06 chưa có đủ grading thì pending/null và báo số lượng; không tự ấn định mọi case chưa chấm là semantic fail rồi tuyên bố final result.

Delivery failure vẫn không đạt delivered pass; nó khác với verdict nội dung khi chưa có output.

## 5.3 Worked example retrieval

Ba query answerable:
- q1: gold {A,B}, top3 [C,A,D].
- q2: gold {E}, top3 [E,F,G].
- q3: gold {H,I,J}, top3 [K,L,M].

Hit=[1,1,0] → Hit@3=2/3.
Recall=[1/2,1,0] → macro Recall@3=.5.
Reciprocal rank=[1/2,1,0] → MRR@3=.5.
Micro recall nếu định nghĩa tổng gold found/tổng gold=2/6=.3333; không gọi nó macro .5.

Thêm q4 no-answer, top3 rỗng: abstention đúng 1/1. Không đổi Hit thành 3/4 vì q4 không có gold answerable.

Gold spans có thể ánh xạ nhiều overlapping chunks. Đếm từng chunk relevant có thể làm Recall nhạy với chunking. Cần quyết định relevance unit là chunk/span/document theo protocol, không đổi sau xem điểm.

## 5.4 Worked example micro/macro claims

Brief A có 1/1 supported claims. Brief B có 1/9.
Macro mean của hai ratios=(1+1/9)/2=.5556.
Pooled/micro support=(1+1)/(1+9)=.2.

Hai kết quả trả lời câu hỏi khác: chất lượng trung bình theo brief và theo claim. Repo yêu cầu ghi tử/mẫu và cách aggregate; không chọn macro chỉ vì cao hơn. Báo per-case giúp phát hiện brief dài/sai nhiều.

## 5.5 Rubric là quy tắc quyết định, không là tổng điểm

Sáu axes: evidence, completeness, citation_support, playbook_adherence, uncertainty, readability. PASS cần evidence/completeness/uncertainty=2; citation/playbook=2 khi áp dụng; readability>=1; không critical error và delivery phù hợp.

Một brief [2,2,1,2,2,2] có tổng11/12 nhưng FAIL vì citation=1 khi áp dụng. Một brief [2,2,N/A,N/A,2,1] có thể đủ logic axes nếu N/A thật sự hợp lệ theo expectation, nhưng không tự chuyển BriefResult failure thành delivered success.

Required/core fields và phạm vi chấm prose/structured/UI cần thống nhất trước. Nếu prompt không lặp score ở summary, reviewer không tự bỏ score khỏi requirement; phải chấm đúng hồ sơ/phần metadata được xác định.

## 5.6 Ground truth và annotation quality

Gold query-source được người review tạo từ nhu cầu thực và nguồn, không từ danh sách top hits của retriever đang đánh giá. Nếu chỉ đánh dấu top hits là gold, hệ có thể tự xác nhận.

Dùng source quote/section/version để kiểm gold mapping. Gold tồn tại không chứng minh relevance; A/D cần review. Không đưa gold/labels vào runtime query hoặc prompt.

Annotation guidelines cần examples đúng/sai/ambiguous, rule tách claim, epsilon/units, applicability, critical flags và adjudication. Đánh giá nhất quán của annotators trước final, giữ original ratings.

Hai người không chuyên có thể chấm consistency/support rõ trong input/nguồn; thiếu chuyên môn không được dùng N/A tùy tiện. Ghi unresolved cho phần không đủ cơ sở.

## 5.7 Agreement không là truth

Ví dụ 10 cặp rating cho evidence: 8 giống → exact agreement=.8, denominator=10 cặp đã chấm. Nếu expected12 nhưng thiếu2 cặp, báo missing2 riêng; không gọi coverage đủ.

Cohen kappa có dạng (p_o-p_e)/(1-p_e), dùng khi thiết kế và loại labels phù hợp; có thể bị ảnh hưởng bởi prevalence/imbalance. Weighted kappa cho ordinal scores cần chốt weights trước. Đây là kiến thức nâng cao; evaluator hiện chưa tự xuất mọi thống kê này. Đọc [Assessing agreement on classification tasks](https://arxiv.org/abs/cmp-lg/9602004) và [nghiên cứu về agreement cao/kappa thấp](https://pubmed.ncbi.nlm.nih.gov/2348207/) để hiểu giới hạn diễn giải.

Hai người đồng ý cao vẫn có thể cùng hiểu sai nguồn. Agreement đo consistency; evidence adjudication đo cơ sở quyết định. Không lấy trung bình để “giải quyết” critical disagreement.

## 5.8 Sampling, leakage và final-test discipline

Development/pilot dùng để sửa code/prompt/rubric. Final giữ riêng để kiểm cấu hình đã chốt. Nhìn một tập để chỉnh rồi gọi nó blind holdout là sai dù tên file còn eval.

Query khác chữ nhưng cùng template/source/topic có thể không là independent generalization. Nếu nhiều variants cùng Event/source, cần ghi dependency/group và chọn split hợp lý. Không khẳng định mọi sample independent chỉ vì case_id khác.

Không dùng test cuối chọn k/coverage/prompt/model. Không thay target hoặc loại cases lỗi sau khi thấy kết quả. Có thể báo fail và giới hạn trung thực.

Cohorts detection/performance/faults/brief/user riêng. Fault mutate có thể đổi ý nghĩa nhãn detection; không mặc nhiên giữ label để chấm classification.

## 5.9 Uncertainty và sample size

Ví dụ synthetic quan sát 0 critical errors trên n=12 không chứng minh tỷ lệ lỗi population=0. “Rule of three” xấp xỉ cận trên 95% là 3/n khi có các assumptions Bernoulli độc lập, cùng phân phối và sample phù hợp; với n=12, xấp xỉ25%. Không áp máy móc cho curated adversarial suite hoặc correlated cases. Xem [A Look at the Rule of Three](https://doi.org/10.1080/00031305.1997.10473947) cho điều kiện của xấp xỉ này.

Mục đích ví dụ là thấy sức mạnh evidence phụ thuộc n và sampling, không dùng làm confidence bound chính thức của dự án.

Paired bootstrap có thể resample đơn vị độc lập phù hợp để mô tả uncertainty của chênh lệch; nếu nhiều cases cùng participant, không coi mỗi response là participant độc lập. Báo seed, resampling unit, method và limitations; không thêm thống kê để trang trí.

Không có p-value hoặc CI nào sửa được gold sai, leakage hay denominator bị bỏ.

## 5.10 Ablation và attribution

Muốn chứng minh query builder tốt hơn, giữ corpus/index/k/cohort và so query baseline. Muốn chứng minh model tốt hơn, giữ input/prompt/retrieval/budget và xem nhiều cases/runs phù hợp. Nếu cùng lúc đổi model/prompt/guards thì chỉ biết cấu hình tổng khác.

Ablations học tập:
1. Generic triage vs evidence-derived query.
2. Coverage off vs .75 trên dev.
3. Guard diagnostic trên saved output, tách khỏi generation.
4. Same sources với template vs model-generated summary.
5. UI có/không brief nếu nghiên cứu riêng hiệu quả LLM; ngoài mandatory user design.

Chưa cần chạy live để viết experiment proposal. Những experiments chưa làm phải ghi proposed; không phát sinh API/compute chỉ để có một bảng số.

## 5.11 User A/B và causal interpretation

A=raw features+ML; B=dashboard+brief+checklist. Giữ input/policy, tài liệu nền và hướng dẫn tương đương; matched cases/counterbalance để giảm ảnh hưởng order/learning.

U01 thời gian mở→nộp, median/p95 cùng completion/missing/timeout.
U02 correct/all assigned.
U03 correct answer có đúng supporting event/passage / all assigned requiring support.
U03 không phải self-reported confidence.

Ví dụ 4 tasks, mỗi task3 câu cần support: denominator12 dù một task không nộp. Nếu 8 đúng và 6 có căn cứ đúng: U02=8/12, U03=6/12. Không dùng6/8 làm U03 chính theo định nghĩa này.

B nhanh hơn nhưng accuracy/support giảm không tự là cải thiện. Phải có margins/targets trước test. Với sample nhỏ, báo từng người/case và limitations; không suy năng suất SOC hoặc effect riêng LLM.

## 5.12 Failure analysis và reporting

Tạo error taxonomy: input/protocol, extraction, retrieval, guidance, generation factuality, schema, safety validation, provider, delivery, reviewer unresolved. Một case có thể có nhiều tags; đếm unique cases và tags riêng để không cộng nhầm.

Report cần roster, per-case states, numerators/denominators, metrics, agreement/adjudication, cost/latency/completion, commit/artifact/config versions và reviewer evidence. README hoặc CI green không là peer_review_record.

Candidate hiện 9 generation successes, 2 no-source,1 not_run; semantic pass-rate chưa có. 6/9 qua guards mới không thành6/12 rubric PASS. Biết nói đúng “chưa đánh giá” là một kỹ năng kỹ thuật.

## 5.13 Gate evaluation

Tự tính ví dụ metrics, giải thích micro/macro và no-answer; chấm synthetic brief bằng worksheet; thiết kế paired comparison không leakage; chỉ ra một claim không thể rút từ report.

Đọc [evaluation_rules.py](../evaluation_rules.py), [evaluate.py](../evaluate.py), [brief_reviews.py](../../evaluation/brief_reviews.py). Liệt kê metric/check nào có code, metric nào cần người chấm, thống kê nào mới là bài học mở rộng.

Nguồn nguyên lý IR: [Evaluation in information retrieval](https://nlp.stanford.edu/IR-book/html/htmledition/evaluation-in-information-retrieval-1.html). Các công thức/định nghĩa L01–L06 và U01–U03 theo spec dự án, không lấy từ tên metric trên framework ngoài.
