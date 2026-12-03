# Retrieval development — kết quả 02/12/2026

Task v1.0.0-D, source 475117631e8cd60f9e19e03a9da11855c60c3451. INCOMPLETE/in_progress; zero provider calls, không promote runtime. Suite/gold/thiết kế commit trước lượt ranking; đã biết nguồn và development cũ, không blind final.

## Cải thiện đã thực hiện

- Tách Event-derived query và query trực tiếp có investigation intent; EN/VI báo riêng.
- Audit gold cũ: 10 answerable nhưng chỉ một tập spans. Suite mới 12 answerable có sáu tập spans, cộng bốn no-answer EN. Gold proposed, không tự gán A/D approval.
- Thêm focused query candidate, RRF candidate và counterfactual/invariance checks, giữ baseline hiện hành.
- Corpus audit: CISA 58 chunks/3 guidance IDs, NIST 53/3, Zeek 11/0. Sáu guidance chung, không có service-specific checklist được approved trong metadata này.

## Event track — cùng corpus/k/coverage

| Hệ | Hit@3 | Recall@3 | MRR@3 | False abstention | No-answer từ chối đúng |
|---|---:|---:|---:|---:|---:|
| runtime | 10/10 | 0.667 | 0.950 | 0/10 | 3/3 |
| generic | 10/10 | 0.667 | 0.500 | 0/10 | 3/3 |
| focused | 5/10 | 0.167 | 0.200 | 1/10 | 3/3 |

Focused giảm mạnh chất lượng trên gold chung hiện hành, nên bị loại khỏi đề xuất promote. Bỏ bớt từ chung không mặc nhiên là cải thiện. Gold chung vẫn chưa chứng minh mức phù hợp riêng từng event.

## Direct intent track — không phải event understanding

### en

| Hệ | Hit@3 | Recall@3 | MRR@3 | False abstention | False retrieval / no-answer |
|---|---:|---:|---:|---:|---:|
| query | 3/6 | 0.500 | 0.417 | 0/6 | 0/4 |
| query_no_coverage | 3/6 | 0.500 | 0.417 | 0/6 | 0/4 |
| generic | 2/6 | 0.333 | 0.139 | 0/6 | 4/4 |
| rrf | 3/6 | 0.417 | 0.306 | 0/6 | 0/4 |
### vi

| Hệ | Hit@3 | Recall@3 | MRR@3 | False abstention | False retrieval / no-answer |
|---|---:|---:|---:|---:|---:|
| query | 0/6 | 0.000 | 0.000 | 6/6 | 0/0 |
| query_no_coverage | 1/6 | 0.167 | 0.167 | 3/6 | 0/0 |
| generic | 2/6 | 0.333 | 0.139 | 0/6 | 0/0 |
| rrf | 0/6 | 0.000 | 0.000 | 6/6 | 0/0 |

False retrieval là nonempty ranking khi gold no-answer, không phải câu trả lời LLM. No-answer denominator=0 ở VI nghĩa chưa đo abstention VI, không phải đạt 100%. EN/VI là paraphrases có tương quan, không gộp thành mẫu độc lập.

## Diễn giải và quyết định

- English query theo intent trúng 3/6 so generic 2/6: bộ đo mới phân biệt được baseline, chưa đủ chất lượng để nghiệm thu.
- RRF không tăng Hit và làm MRR/Recall thấp hơn BM25 query trên EN. Không promote.
- VI query hiện hành từ chối 6/6 positive; coverage0 chỉ trúng 1/6 và vẫn mất nguồn đúng. Hạ coverage không giải quyết cross-language retrieval; giữ kết quả xấu, không thay pins để làm đẹp.
- Runtime sinh English query từ features, khác direct VI query stress test. Không suy brief tiếng Việt đang lỗi chỉ vì search VI yếu.
- Bảy protocol counterfactuals làm focused query/ranking đổi; invariance note/ID đạt. Ranking đổi là sensitivity, không chứng minh relevance hoặc detection.
- Giữ runtime hiện hành. Giá trị đợt này là benchmark phân biệt tốt hơn, corpus gap audit và loại các candidate giảm chất lượng; chưa có runtime candidate tốt hơn được chứng minh.

## Backlog có căn cứ cần A/D/C review

| Nhu cầu | Hiện có | Cần bổ sung trước khi claim |
|---|---|---|
| Hướng dẫn riêng DNS/service | Triage chung, field reference | Playbook được phép, source quotes/conditions và gold reviewer thật |
| Zero destination packets / asymmetric bytes | Observations trong record | Không suy nguyên nhân; source có bước xác minh thích hợp và condition rõ |
| Timeline/units/original IP | Có nguyên tắc uncertainty và timeline | Telemetry/protocol thật; không tra nguồn để bịa fact thiếu |
| Direct query tiếng Việt | Corpus nguồn English | Nghiên cứu cross-language trên dev khác sau review; không đổi gold theo run này |
| Benchmark chính | Gold proposed và bộ nhỏ/tương quan | A/D xác nhận common queries/gold, relevance units, dev/final và targets trước final |

## Kiểm tra

394 tests D passed, 17 skipped. Consumer 185 passed/2 skipped/1 baseline failure CLI encoding; metadata unit 26 tests/28 baseline Windows path errors; validator/inventory/synthetic replay/user template PASS. Runner giữ exit1 vì baseline failures, không gọi toàn bộ suite xanh.
12 focused tests gồm full synthetic experiment, leakage, bad gold, invariance, separate denominators, deterministic fusion và no overwrite. Lỗi Path serialization được tìm/sửa trước commit đã chạy. 42/42 pins trong venv có sẵn; không cài mới dependency hoặc chạy provider.
Raw per-case queries/rankings giữ local artifacts/role-d-retrieval-dev-20261202/experiment/. Verification cùng thư mục report pin source/config/input/log/output hashes. Không đổi runtime/prompt/corpus/index, contract, state C, decisions/targets/frozen/release.


Lượt consumer ban đầu gặp ổ tạm C đầy: 155 passed/14 failed/2 skipped/17 errors,
sau đó crash; log gốc được giữ, không lấy làm kết quả 185 passed. Đã chạy lại bằng
TEMP/TMP và basetemp mới dưới artifacts trên D: 185 passed/2 skipped/1 failed CLI
encoding baseline. Lúc rerun chỉ evidence/docs dirty; application source được đối
chiếu nguyên với commit 4751176. Receipt rerun riêng, không ghi đè lượt đầu.
