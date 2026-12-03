# Những mục cần con người xác nhận — Role D, 02/12/2026

Task v1.0.0-D; checklist review, **không là confirmation hoặc frozen protocol**.
`docs/decisions.yaml` vẫn là decision log. Không cần key/ngân sách mới để làm offline.

| Mục | Tôi chuẩn bị được | Người cần tham gia | Đầu vào còn thiếu |
|---|---|---|---|
| R1/R2 | Audit packet, phiếu/worksheets riêng, hướng dẫn | Hai người thật do nhóm chỉ định | Tên, quyền đọc material, phiếu độc lập và adjudication |
| DEC03 | Corpus pins/rights/query/gold development | A+D | Common playbook, rights, relevant gold, manifests dev/final |
| DEC05 | Worker budget/deadline/telemetry, wiring proposal | B+C+D | Scope cap/attempts, load/hardware, end-to-end boundary, rates nếu áp tiền |
| DEC06 | Rubric v2, metric mapping, worksheets | A+D; C consumer | Fields/core, units/epsilon, applicability, critical rules, targets |
| DEC07 | Protocol A/B, allocation/form, tool tổng hợp | D+C; A mẫu/đáp án | Matched final cases, margins/targets, người thử/consent/session thật |
| Backend wiring | Interface và acceptance matrix | C editor/reviewer | Ai sửa backend, branch/commit tích hợp |
| Live | Run plan/request cap/receipt format | Người dùng/owner ngân sách | Số requests tối đa, model/config explicit, key local nếu thiếu |
| Merge/release | Code/tests/PR/handoff trung thực | Reviewer độc lập | Review/merge và acceptance đầy đủ |

## Cần trả lời trước mắt

1. Hai người nào làm R1/R2, ai A/C review gold/rubric/integration?
2. C có đang sửa brief_worker/queue/config không, ai editor phần nối budget/sink?
3. Có common playbook/query/gold/final cohort đã duyệt chưa? Cần vị trí/version và
   confirmation evidence, không chỉ tên người trong manifest.

Budget hiện 0. Khi cần live mới đề nghị request cap và model được phép; không gửi
key qua chat hoặc gọi provider trước được cấp ngân sách mới. Không tự liên hệ
người khác hoặc chia sẻ material thay người dùng.

## Cách xác nhận

Reviewer tự ghi role/tên, ngày, source commit, mục review, hashes/version, verdict,
lý do và evidence. Decision chung cập nhật qua PR do editor đã thống nhất; không
confirmed/locked từ tests hoặc lời agent. Người sửa cần reviewer khác cho phần mình.

Được chỉ định chưa chứng minh đã chấm. Receipt trống/null không là approval.
Hai thư mục không tự chứng minh độc lập; người tổ chức quản lý quyền và giao riêng.

## Thứ tự tiếp theo

Offline docs/tests/reproduction/workspace → chấm development và đối soát → chốt
protocol/cohort trước final → C wiring và live có budget → user sessions thật.
Giữ failures/missing/unresolved, không đổi targets sau thấy final results.
Advanced retrieval/chunking/model experiments để sau các gates hiện thiếu.
