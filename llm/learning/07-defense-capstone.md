# 7. Vấn đáp, glossary, nghiên cứu nâng cao và capstone

[Flow học](README.md) · Trước: [Lab](06-offline-labs.md).

## 7.1 Trả lời kỹ thuật bằng năm phần

Một câu trả lời tốt có: **kết luận → cơ chế → vị trí code → evidence thực tế → giới hạn/bước kiểm tiếp**. Không nói “AI hiểu rồi” hoặc “tests pass” như lời giải thích.

Ví dụ hỏi “D có đổi priority không?”:
- Contract: D không có quyền quyết định/ghi lại priority.
- Cơ chế: priority từ C; model được yêu cầu không tự phân loại; core summary_context trình bày ngữ cảnh; priority prose guard từ chối một số cách gán mức ưu tiên.
- Code: prompt.py, quality.py, worker.py; C là state writer.
- Evidence: tests/failure consumer kiểm IDs và score/priority giữ nguyên.
- Giới hạn: guard finite có thể bỏ sót paraphrase; cần semantic grading, không chứng minh mọi prose đều đúng.

Đó là cách trả lời có thể kiểm, không hứa tuyệt đối.

## 7.2 Bộ câu hỏi và khung đáp án

### Nhóm A — Bài toán và dữ liệu

1. **D khác B ở đâu?** B phân loại/score; D trình bày dữ kiện, truy nguồn, đề xuất xác minh. Nhãn thật đánh giá B, không làm input D.
2. **Tại sao model gắn cờ chưa xác nhận intrusion?** Prediction là output thống kê theo protocol; thiếu evidence về hành vi/hệ thống thực. Không suy successful compromise từ binary flag.
3. **Score .87 có phải 87%?** Chưa nếu semantics/calibration chưa chứng minh; giữ score_type và mô tả đúng output B.
4. **Không có original time thì dùng replay time được không?** Chỉ dùng như thời gian replay/tiếp nhận nếu hiển thị đúng loại; không đổi thành thời gian sự cố.
5. **D cần thành chuyên gia SOC không?** Cần hiểu network/playbook đủ đối chiếu và giới hạn; không tự xác nhận chuyên môn hoặc bước tối ưu ngoài nguồn.

### Nhóm B — Retrieval

6. **Không có vector DB có phải RAG không?** Có truy xuất passage vào generation; repo lexical BM25. Hiệu quả phải đo, tên công nghệ không thay relevance.
7. **Tại sao chọn k3/.75?** Là cấu hình dev được pin có lịch sử selection, chưa là giá trị tối ưu phổ quát/target chung đã duyệt. Đọc protocol/report cụ thể.
8. **BM25 cao có là confidence?** Không, là lexical ranking theo công thức/tokenizer/corpus. Không chuyển thẳng score thành probability.
9. **Hit@3=100% sao brief vẫn sai?** Relevant source trong top-k chỉ một điều kiện; passage có thể quá chung, generation sai hoặc chấm gold chưa tốt.
10. **Khi nào dùng dense/hybrid/reranking?** Khi error analysis và dev comparison cho thấy lexical miss/semantic mismatch đáng kể; cân quality, latency, rights và reproducibility. Đây là extension, chưa runtime hiện tại.
11. **Nguồn thật tại sao vẫn cần human review?** Authenticity/provenance khác semantic support, applicability và rights.
12. **Gold thay chunking thế nào?** Remap từ source spans có kiểm tra, version mới; không giữ IDs cũ hoặc sửa gold theo ranking để làm điểm cao.

### Nhóm C — LLM và kiểm tra

13. **JSON/schema pass chứng minh gì?** Output cấu trúc hợp lệ theo validation đã chạy; chưa là factuality/grounding.
14. **Checklist exact-match giải quyết hết hallucination?** Giảm bước ngoài allowed set; vẫn cần kiểm relevance/preconditions và prose.
15. **Tại sao không cho model sửa priority?** Authority thuộc B/C, giữ trace và tránh narrative suy diễn thay policy.
16. **Prompt injection xử lý bằng system prompt đủ chưa?** Không; giảm quyền/dữ liệu, validation nhiều boundary và consumer controls. Không đưa key/GT vào context.
17. **Guard mới reject output cũ có phải model cải thiện?** Là validation regression trên saved output; chưa là live generation mới hay semantic pass.
18. **Thêm nhiều source vào context luôn tốt?** Không; noise/mâu thuẫn/token cost tăng, có thể lẫn ví dụ với Event. Đo cả retrieval và generation.

### Nhóm D — Vận hành

19. **Timeout khác deadline?** IO wait vs budget tổng theo boundary; cancellation là cơ chế khác nữa. Repo cooperative, chưa hard end-to-end cancel.
20. **Retry callback có cần gọi LLM lại?** Không mặc định; kiểm job/result/delivery state trước, tránh generation và phí trùng.
21. **Giữ IDs đúng đã chống stale result chưa?** Chưa; cần C kiểm job state/version/attempt theo implementation và atomic mutation phù hợp.
22. **BudgetTracker đã là daily cost cap?** Không, RAM counters, token/cost sau usage, concurrent overshoot có thể xảy ra; missing rates/usage giữ unknown.
23. **UI giấu nút có thay auth không?** Không, backend kiểm credential/role/object; source viewer cũng có boundary auth/version.
24. **p95 từng phase cộng ra p95 chung?** Không; đo request-level end-to-end distribution, giữ correlation IDs.

### Nhóm E — Evaluation và research

25. **L01 và evidence rubric có giống nhau?** L01 claim support ratio; rubric evidence0–2 có value-match/core requirements. Không đổi tên sáu rubric axes thành L01–L06.
26. **Citation có thật nhưng không support?** L03 không đạt; rubric citation bị ảnh hưởng; critical hay không cần flag/evidence theo rule.
27. **Timeout có tính hallucination?** Không tự động. Delivery fail giữ denominator L06; không có câu bịa thì không gọi là fabricated content.
28. **Tổng11/12 có PASS?** Không nếu một axis bắt buộc chưa đạt; critical fail không được bù.
29. **Hai người đồng ý cao là đúng?** Agreement đo nhất quán; có thể cùng sai nguồn. Cần evidence/adjudication và gold quality.
30. **N/A khác unresolved?** Không áp dụng theo protocol vs chưa đủ cơ sở chấm. Blank là chưa chấm; không tự gán thành điểm.
31. **U03 đo tự tin?** Không, đúng căn cứ của câu trả lời trên tất cả yêu cầu support được giao.
32. **Kết quả B condition tốt hơn chứng minh LLM riêng tốt hơn?** User design bắt buộc đo cả dashboard+brief+checklist; muốn isolate LLM cần controlled study khác.
33. **Không lỗi critical trên12 case là an toàn tuyệt đối?** Không; n/sampling/dependency giới hạn, báo observed errors và limitations.
34. **Tại sao chưa done dù CI xanh?** Tests/build là evidence kỹ thuật; thiếu approvals/protocol/final/human/user/integration liên quan.
35. **A hỏi đóng LLM gate được chưa?** Đối chiếu report+manifest+peer review và spec; nêu chính xác những mục còn pending, không trả lời từ một con số success.

Không học thuộc nguyên văn. Người hỏi cần đổi input, k, trạng thái hoặc deadline để kiểm bạn hiểu cơ chế. Mọi con số dự án phải truy run/source thật, không lấy ví dụ synthetic làm evidence.

## 7.3 Glossary cần dùng chính xác

| Thuật ngữ | Ý nghĩa trong việc học |
|---|---|
| Grounding | Nội dung được hỗ trợ bởi dữ liệu/nguồn được phép |
| Provenance | Nguồn gốc, phiên bản và đường truy vết dữ liệu |
| Relevance | Mức phù hợp của tài liệu với nhu cầu truy xuất |
| Entailment/support | Nguồn thực sự hỗ trợ một claim cụ thể |
| Calibration | Quan hệ giữa giá trị confidence/probability và tần suất đúng theo đánh giá |
| Abstention | Từ chối trả lời/truy xuất khi thiếu cơ sở theo rule |
| Hallucination | Nội dung không có căn cứ/sai; cần định nghĩa chấm rõ |
| Schema | Cấu trúc, kiểu và ràng buộc của dữ liệu |
| Invariant | Điều phải giữ xuyên các nhánh thành công/lỗi |
| Idempotence | Lặp thao tác theo semantics đã định không tạo tác động trùng |
| Lease | Quyền xử lý công việc có thời hạn theo queue implementation |
| Deadline | Giới hạn tổng theo boundary đã định |
| Timeout | Giới hạn chờ thao tác theo implementation |
| Cancellation | Cơ chế yêu cầu/dừng công việc thực tế |
| Fixture | Input synthetic/được kiểm soát cho tests |
| Stub/fake | Thay component để kiểm wiring/logic |
| Gold | Annotation tham chiếu được tạo/review theo protocol |
| Cohort | Tập đối tượng được chọn cho một phép đánh giá |
| Denominator | Toàn bộ đơn vị phải được tính theo định nghĩa metric |
| Ablation | Thay/loại một yếu tố để đo đóng góp trong thiết kế có đối chứng |
| Confounder | Yếu tố khác làm khó quy kết chênh lệch cho treatment |
| Adjudication | Đối soát có evidence sau các ratings độc lập |
| Artifact pin | Ghi đúng version/hash để giữ khả năng tái hiện |
| Acceptance | Đủ tiêu chí/evidence/review theo spec, khác build success |

## 7.4 Đường học nâng cao sau các gate cốt lõi

### Nhánh IR research

Học inverted index/postings, BM25 variants, synonym/translation/domain vocabulary, dense encoders, approximate nearest neighbor và candidate reranking. Với mỗi cơ chế, hỏi precision/recall/latency/index update/deletion/version ảnh hưởng ra sao.

Bài thiết kế: lexical baseline vs candidate hybrid trên dev set mới chưa nhìn outputs; khóa annotation/retrieval unit; ghi failure taxonomy. Không tự triển khai vào production candidate.

### Nhánh LLM engineering

Học tokenization và context budgets; decoding/sampling; structured output constraints; caching theo full request/config identity; model alias/version drift; prompt compression và source attribution. Mỗi optimization cần chứng minh không làm lẫn case, stale source hoặc giảm semantic support.

Cache đúng key nhưng lưu raw sensitive prompt vẫn có privacy risk; cache hit không là live provider output mới. Không thêm chain-of-thought vào evidence như ground truth; người review cần claims và sources kiểm được.

### Nhánh systems

Học transaction/isolation, queue claims/lease/recovery, backpressure, bounded concurrency, distributed traces, durable budgets/reservations và idempotent delivery. Bài quan trọng: at-least-once delivery với exactly-once DB effect không đồng nghĩa external API exactly-once billing.

### Nhánh evaluation science

Học annotation design, hierarchical sampling, bootstrap/paired tests, measurement validity, inter-rater agreement và power/sample planning. Chọn statistical unit theo cách data được tạo; không coi36 answers từ3 users là36 users.

Các nhánh này không tự là acceptance bắt buộc của SOC. Đi tiếp theo lỗi có thật và ưu tiên sản phẩm, không mở scope chỉ vì thuật ngữ mới.

## 7.5 Nguồn đọc gốc, câu hỏi và giới hạn

Các trang ngoài được kiểm tra làm tài liệu học ngày01/12/2026; không pin chúng như snapshot corpus hoặc provider pricing.

| Nguồn | Đọc để trả lời |
|---|---|
| [IR textbook](https://nlp.stanford.edu/IR-book/information-retrieval-book.html) | Ranking và đánh giá IR dựa trên test collection thế nào? |
| [RAG paper](https://arxiv.org/abs/2005.11401) | Retrieval và generation kết hợp ra sao; khác application pipeline repo ở đâu? |
| [Transformer paper](https://arxiv.org/abs/1706.03762) | Q/K/V, scaled dot-product attention là gì? |
| [RRF original author copy](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf) | Rank fusion tránh cộng raw scores khác scale thế nào? |
| [OWASP Prompt Injection](https://genai.owasp.org/glossary/prompt-injection/) | Input/source chưa tin có thể ảnh hưởng instructions thế nào? |
| [Python mock](https://docs.python.org/3/library/unittest.mock.html) | Thay dependency và assert calls đúng boundary thế nào? |
| [Pydantic Models](https://docs.pydantic.dev/latest/concepts/models/) | Validation/model config đảm bảo gì, không đảm bảo gì? |
| [Little's Law — MIT](https://betterworld.mit.edu/spectrum/issues/summer-2006/john-little/) | Quan hệ L=lambda W và ý nghĩa capacity/queue |
| [Assessing agreement on classification tasks](https://arxiv.org/abs/cmp-lg/9602004) | Vì sao agreement cần định nghĩa cẩn thận? |
| [Rule of three — bài nghiên cứu](https://doi.org/10.1080/00031305.1997.10473947) | Vì sao zero observed events không chứng minh zero rate? |

Nguồn ngoài để học nguyên lý; không copy targets vào shared policy, không nâng library theo latest nếu không có task/dependency review. Không cần mua khóa học hay dùng paid API để hoàn thành chương cốt lõi.

## 7.6 Capstone: từ một brief sai đến đề xuất sửa có thể review

**Bối cảnh synthetic:** một input UDP/Unscored, có replay timestamp nhưng không original time/IP; fake candidate viết TCP, priority thấp và thời gian xảy ra sự cố từ replay. Một source có bước xác minh có điều kiện, một source không có guidance.

### Deliverables

1. Problem statement và requirement/contract map.
2. Trace Event/job/payload/candidate/result/UI, phân biệt dữ kiện giả lập.
3. Error taxonomy: input/retrieval/generation/validation/consumer.
4. Tối thiểu sáu fault cases: nested label, no source, unsupported citation, wrong protocol, timeout và duplicate/late result.
5. Dùng actual tests/fakes xác minh phạm vi; không fake provider receipts.
6. Metrics tính tay và bằng helper: Hit/Recall/MRR, rubric verdict, đủ L06 roster.
7. Bản đề xuất thí nghiệm dev để chọn fix, baseline/variables/targets proposed và final isolation.
8. Runbook tái hiện offline với environment/commit/fixtures/hashes.
9. Report limitations và việc cần A/C/R1/R2, không tự approve.
10. Thuyết trình10 phút, vấn đáp20 phút với input biến thể.

Không sửa backend/contract/shared policy để vượt bài. Nếu cần code change thực tế, mở task đúng ownership, fixture/regression và PR riêng. Workbook cá nhân không vào runtime packet.

### Tiêu chí học đề xuất

| Năng lực | Bằng chứng đạt |
|---|---|
| Correctness | Không nhầm IDs, labels, score/priority, units/time |
| Diagnosis | Có phép thử phân biệt hypotheses, tìm đúng boundary |
| Measurement | Công thức/mẫu số/gold/applicability đúng |
| Reliability | Failure giữ alert, retry/deadline/budget được giải thích |
| Reproducibility | Người khác tái hiện được offline |
| Communication | Kết luận có code/evidence và giới hạn rõ |

Nếu còn lỗi cốt lõi leakage/state/denominator thì quay lại chương tương ứng dù demo đẹp. “Đạt capstone” là kết quả học cần reviewer thực tế, không là acceptance/release sản phẩm.

## 7.7 Sau mỗi câu hỏi chưa trả lời được

Ghi vào knowledge backlog: câu hỏi; assumptions; source/code cần đọc; thí nghiệm nhỏ không tốn API; actual result; câu trả lời cập nhật; giới hạn còn lại. Tuần sau người khác hỏi lại bằng biến thể.

Bạn không cần hứa trả lời mọi thứ ngay. Bạn cần có phương pháp đưa vấn đề chưa biết thành điều có thể kiểm tra, và giữ ranh giới kết luận trung thực.
