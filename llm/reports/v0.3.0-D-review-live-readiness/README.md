# v0.3.0-D — hồ sơ sẵn sàng review và kế hoạch live đề xuất

Task #33, HungND-flocus; ngày 30/11/2026. Nhánh `v0.3/d-review-live-readiness`
xếp trên #67, không sửa implementation của #67 hoặc các PR #55–#59/#66.
Đây là công việc chuẩn bị độc lập trong lúc chờ review; không phải acceptance.

## Đầu ra đã thực hiện

- [packet-audit.json](packet-audit.json): kiểm protocol/cases hashes, input/result và
  nguồn nhúng của hai packet v6/v7; audit cấu trúc R1/R2 bằng evaluator A hiện có.
- [live-plan.proposed.json](live-plan.proposed.json): suite/config/hashes, roster,
  budget request đề xuất và blockers; không có raw features hoặc API key.
- [Hướng dẫn chấm độc lập](REVIEWER_GUIDE.md): chọn đúng packet, giữ điểm gốc,
  N/A/unresolved và adjudication.
- [Runbook chuẩn bị/live](LIVE_PLAN.md): lệnh đã có, preflight và điểm cần người dùng xác nhận.
- [Ảnh hưởng nhánh](BRANCH_IMPACT.md) + [branch-impact.json](branch-impact.json):
  overlap và preview chỉ đọc; không tự merge/rebase hoặc sửa protocol mốc sau.

## Kết quả packet

| Mục | v6 reviewed | v7 compatible |
|---|---|---|
| Prompt | source-brief-v6 | source-brief-v7 |
| Corpus | source-sha256:40eb… | source-sha256:40eb… |
| Index lịch sử | bm25-v1:38549f79ce088a3f | bm25-v1:38549f79ce088a3f |
| Success/failure | 5 / 7 | 9 / 3 |
| Cases và phiếu template | 12 / 144 dòng | 12 / 144 dòng |
| Manifest → protocol/cases | Hash khớp | Hash khớp |
| Material → input/result thực | Khớp | Khớp |
| Source IDs/text hashes nhúng | Khớp | Khớp |

Corpus và index đầy đủ/hashes trong JSON. Nguồn tồn tại/hash khớp chưa chứng minh
claim được hỗ trợ. Đây không phải chấm điểm ngữ nghĩa hoặc xác minh danh tính reviewer.

Phiếu R1 Git: 12 form đã nộp, 5 numeric-complete, 42 unresolved cells.
R2: 0 form, thiếu 72 cells. Paired-complete 0/12; semantic_pass_rate=null.
Cả hai packet có cùng roster nên audit form không thể xác định R1 đã đọc output nào.
Không có manifest gắn CSV R1 hiện hành với exact packet; cần R1 xác nhận hashes.

Kiểm exact substring trên 17 brief_quote R1 không rỗng: 7 khớp v6, 5 khớp v7.
Đây chỉ là tín hiệu kiểm tra: quote có thể bị rút gọn/paraphrase. Không dùng số này
để tự gán packet, bác điểm R1 hoặc suy diễn reviewer chưa đọc tài liệu.

## Kế hoạch development mới

Đã chạy prepare_pilot bằng replay A 50 Event và model B local: 5 flagged/45 not_flagged,
chọn 5 flagged đầu theo thứ tự replay và các ca component boundary có sẵn. Không đọc GT.
Suite có 12 ca: 10 dự kiến gọi generator, 2 no-evidence không gọi. Có reviewed guidance
cho các ca cần sinh; validate_suite trên runtime profile hiện tại đạt.

Suite local: `artifacts/issue33-readiness-20261130/suite.proposed.json`.
Tất cả job và suite được pin hashes, raw input không đưa vào Git.
`technical_guidance_ready=true` chỉ nói preflight; status vẫn
`proposed_not_authorized`, approved_max_requests=null, provider_calls=0.
Không dùng case design đã quan sát làm blind/final cohort, không khóa DEC03/05/06 thay nhóm.

## Acceptance còn thiếu

C review #67/failure consumer; A/C review #66/source/gold; R1 xác nhận packet,
R2 chấm độc lập, adjudication; budget mới và candidate snapshot trước live.
Common corpus/query DEC03 và live C integration vẫn là gate riêng.
User study không được thay bằng packet/LLM judge.
