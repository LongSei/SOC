# Role D — candidate offline, cập nhật 02/12/2026

Task v0.4.0-D/v0.5.0-D/v0.6.0-D/v1.0.0-D, assignee HungND-flocus.
Candidate nền `v1.0/d-offline-reconciliation` (PR #74), base Flash Lite e76423d/PR #71;
đợt workspace tiếp nối trên `v1.0/d-offline-review-readiness`;
reviewer C, A cho nguồn/gold/metrics. **INCOMPLETE / in_progress, chưa acceptance.**

## Candidate và lịch sử

- Giữ guard priority/protocol/corpus của #67–#71, Unscored không dùng stale binary.
- Tích hợp counts/auth smoke từ #66, monitoring/deadline/fallback UI #58,
  inventory/gallery #59; không nhập decisions locked hoặc task A/B/C từ branch cũ.
- #55/#57 có conflict với main; candidate mới port riêng thay đổi D, sửa semantics
  rubric/protocol và giữ code C hiện hành. Không merge/close PR cũ hoặc rewrite branch.
  Reviewer đối chiếu provenance, chọn đường tích hợp; không nhập lại cả patch cũ lên candidate này.
- Gallery, verification cũ và pilot JSON vẫn là lịch sử. Correction pilot ở
  `llm/reports/v0.5.0-D-evaluation/pilot-reconciliation.v2.json`.
- Inventory mới format2 hash text chuẩn LF để Windows CRLF/clone LF cùng nhận diện;
  không dùng normalization cho raw PDF/corpus/packet hashes. Không đổi corpus pins.

## Model, ngân sách và packet hiện hành

Model live đã chạy: `gemini-3.5-flash-lite`; budget còn **0 requests**.
Không đọc/chia sẻ key, không gọi thêm provider, không chuyển điểm model cũ.
Settings giữ compatibility default lịch sử; vận hành cần model explicit qua cấu hình
đã được owner duyệt, không suy default là model của live receipt.
Model mới chưa có cấu hình giá: cost=null/unknown, không áp giá model khác.
Usage thiếu không là 0; provider modelVersion ghi riêng khi có. Giá cấu hình cũ
chỉ estimate, không invoice. Monetary cap thiếu rate từ chối trước request;
usage thiếu sau call chặn call token/cost-limited kế tiếp. Counter trong RAM,
không là daily/hard billing cap; DEC05 còn mở.

Packet chấm duy nhất cho lượt hiện tại:
`artifacts/issue33-flash-lite-20261130/combined-human-review/`.
Roster 12: 9 generation success, 2 no-source failures, flow-5 not_run; form 144 hàng.
Không sửa packet. R1/R2 còn chờ, không tự lấy 6/9 guard-pass làm semantic quality.
Kiểm hash từ `llm/reports/v0.3.0-D-review-packet-20261130/verification.json`;
request/usage receipts lịch sử không được cộng như các mẫu độc lập.

## Việc còn cần con người/nhóm

| Dependency | Người phối hợp | Đầu vào và cách kiểm lại |
|---|---|---|
| DEC03 | A+D | Common sources/query/gold dev-final; duyệt gold/rights, pin manifests, ghi xác nhận thật |
| DEC05 | B+C+D | Tải, deadline end-to-end, retries/budget, queue/callback metrics; cost rates do owner xác nhận |
| DEC06 | A+D, C consumer | Duyệt rubric/metrics/targets/units/applicability trước final test; proposal chưa freeze |
| DEC07 | D+C, A mẫu | Duyệt matched tasks/targets/biên U02/U03; tuyển người, consent, session thật |
| R1/R2 | Hai người thật | Nhận packet đúng hash, chấm độc lập, nộp phiếu gốc, adjudication riêng |
| C integration | C reviewer | Budget/sink trong worker queue thật, lease/restart/stale callback, UI nguồn/auth và demo live |
| Final evidence | A/C/D | Final manifests, live outputs, L01–L06/U01–U03 và peer review; chưa chạy vì thiếu prerequisites/budget |

Tool offline `llm.evaluation_rules` không tự chấm hoặc xác nhận reviewer.
Chunking/search nâng cao để sau, không tuning trên final test.
Metadata Windows path và CLI encoding thuộc A/C; giữ báo lỗi thật, không sửa shared tooling ở D.

Handoff run và kết quả mới: `handoffs/v1.0.0/v1.0.0-D-offline-reconciliation-20261201.md`.

## Cập nhật offline 02/12/2026

README hiện hành tách lịch sử để tránh dùng nhầm hướng dẫn cũ. Export packet kiểm
full roster/job/result/version trước ghi output. `llm.review_workspace` kiểm năm
raw hashes và tạo R1/R2 riêng cùng worksheets L01–L04 trống. Không sửa packet gốc,
không tạo tên/điểm/approval. Workflow và việc cần người tham gia nằm trong
`llm/evaluation/REVIEW_WORKFLOW.md`, `DECISION_REVIEW.md`, `C_INTEGRATION_CHECKLIST.md`.

Budget/sink vẫn chưa nối trong BriefRunner C; wiring proposal chưa là implementation.
Không đổi prompt/corpus/index/model defaults, không provider call hoặc user session.
Checks mới gắn source commit trong
`handoffs/v1.0.0/v1.0.0-D-offline-review-readiness-20261202.md`.

## Candidate sửa lỗi sau audit sâu

Branch hiện hành `v1.0/d-output-hardening`, PR draft
https://github.com/LongSei/SOC/pull/83, tiếp nối baseline `389eafb`.
7 findings được theo dõi tại
`handoffs/v1.0.0/v1.0.0-D-audit-followup-20261202.md`.
Bản sửa thêm regression cho provider envelope/usage/budget, wrappers deadline,
guard claim/phủ định, k evaluator/judge và core prefixes.
Kết quả cuối gắn commit code trong handoff/report follow-up; các số liệu/report
trước trong tài liệu này giữ nguyên mốc lịch sử, không là kết quả validator mới.
INCOMPLETE/in_progress; không có provider call, human approval hoặc release mới.

Kết quả follow-up trên code `991ac865f445624778a82b52ee883bf41c68075e`:
61 regression mới, full D517 passed/17 skipped; 20 probe đạt expected behavior.
Consumer185 passed/2 skipped/1 baseline CLI Unicode failure; metadata unit26 tests/
28 Windows path errors; validator/inventory PASS. Provider calls0. Receipt mới
`artifacts/role-d-audit-fixes-20261202/final/`, report Git
`llm/reports/v1.0.0-D-audit-fixes-20261202/verification.json`.
7 findings được sửa theo ca tái hiện, vẫn pending independent review và các gates
chất lượng/integration/human/live; không chuyển task sang done hoặc release.

## Reporting/recovery follow-up

Tiếp nối `21dee1d` trên cùng PR83: HTTP truncation typed error, Python pilot cap,
full roster khi interrupted, judge ledger validation và saved retrieval context.
Handoff: `handoffs/v1.0.0/v1.0.0-D-reporting-recovery-20261202.md`.
Success run thiếu saved context không được judge dựng lại từ query hiện tại.
Artifact/gates lịch sử giữ nguyên; chưa provider/human/user/acceptance mới.

Kết quả reporting follow-up trên `c99afc85445aabc181bed6f17992fe4291edc4df`:
full D552 passed/17 skipped,35 regression mới;20 probe cũ và7 reporting cases đã đối
chiếu. Consumer185/2skip/1baselinefail; metadata unit26tests/28path errors,
validator/inventory PASS. Report
`llm/reports/v1.0.0-D-reporting-recovery-20261202/verification.json`.
Legacy generation ledger qua; combined flow-1 thiếu saved context, cần đối soát,
không tự dựng context hoặc sửa packet gốc. Không provider/human/acceptance mới.

## Hồ sơ relevance theo event (02/12/2026)

Code1f8f885: 563 tests D pass/17 skipped; zero provider calls. Thí nghiệm xuất60
cặp review cho13 ca/6 event, phiếu đều trống. Gold answerable chỉ1 tập, Hit runtime
và generic hòa10/10; chưa chứng minh event-specific quality. Xem
llm/evaluation/EVENT_RELEVANCE_REVIEW.md và handoff v1.0.0-D-event-relevance-review-20261202.
Metadata unit Windows vẫn lỗi baseline; validator/inventory PASS. Không acceptance.

## Nhận phiếu relevance (02/12/2026)

Code97c5277:597 tests D pass/17 skipped,45 focused gồm34 mới. Module
llm.relevance_feedback kiểm hash/full roster/quote/feature và tách missing,
insufficient_context theo từng ca/hệ. Template local60 cặp vẫn trắng;0 đã chấm.
Hướng dẫn EVENT_RELEVANCE_REVIEW.md; handoff v1.0.0-D-relevance-feedback-20261202.md.
Không semantic/human identity verification, không runtime change/API/acceptance.
Metadata validator/inventory PASS; unit Windows baseline vẫn lỗi28.
