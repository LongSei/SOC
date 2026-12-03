# Role D — kết quả offline 02/12/2026

Task v1.0.0-D. Source được chạy: `3834b62069aa85a2d54e23f8ae8a2da2891af070`;
Git sạch trước/sau runner. Verification cùng thư mục pin commands/logs/source/artifacts.
**INCOMPLETE / in_progress, không acceptance. Provider calls = 0.**

## Thay đổi

Hardening export packet: từ chối roster thiếu/trùng, input khác protocol, result sai
IDs/corpus/index/prompt trước ghi output. Thêm audit/prepare workspace R1/R2,
worksheets L01–L04 trống và raw-hash preflight. README/runbook hiện hành tách khỏi
lịch sử; có workflow chấm, C integration proposal và checklist quyết định cần nhóm.
Giữ nguyên worker generation/prompt/corpus/index/profile/model defaults và backend C.

## Kết quả đã chạy

| Check | Actual |
|---|---|
| D tests, pytest chặn external socket | 382 passed, 17 skipped |
| C/prototype consumer | 185 passed, 2 skipped, 1 failed |
| Metadata unit | 26 tests, 28 errors Windows path |
| Metadata validator | PASS |
| Inventory/synthetic replay/user template | PASS |
| Dependency pins trong venv D | 42/42 khớp; không cài mới trong lượt này |
| Original packet audit | 5/5 raw hashes; 12 cases; 144 blank rubric rows |
| Workspace R1/R2 | Mỗi bên 72 rubric rows, 4 worksheets và receipt trống |
| Raw sources/rebuild | 3/3 raw hashes, 3 documents/122 chunks, corpus pin khớp |
| Retrieval development consistency | 13/13 checks; chưa common-gold approval |
| HTTP smoke | B thật/retrieval thật/generator stub; not_flagged/ready/failed |
| UI TypeScript/Vite build | PASS |
| Edge headless, API fixtures | 12 passed; dùng .venv riêng có Playwright 1.64.1 |
| PACKAGE_MANIFEST trên source commit | 675 Git blobs khớp, 0 mismatch |

Consumer failure là `test_ops_ready_metrics_backup.py::test_cli_exit_codes`:
CLI subprocess dùng isolated Python gặp UnicodeEncodeError trên Windows. Metadata
unit KeyError do Windows path separators. Cả hai đã có trên baseline 429a895;
không sửa ngoài D hoặc che exit tổng1. Không gọi toàn bộ suite xanh.

HTTP run `issue29-source-63a8e456da` kiểm duplicate giữ cùng alert, brief failure
không mất alert và các auth/source statuses 401/403/404/409 đã chọn. Đây là ba
prototype events, không full role matrix/load/durable queue/live provider acceptance.

## Đánh giá output lịch sử bằng guards hiện tại

Chín output success lịch sử: 6 qua guards, 2 bị chặn ERR_LLM_SOURCE_CHARACTERIZATION,
1 bị chặn ERR_LLM_PROTOCOL_ASSERTION. Ba case còn lại không replay success candidate
(2 failures và 1 not_run). Không sửa original packet/status hoặc gọi đây là live
revalidation. 6/9 guard-pass không là semantic rubric pass-rate; giá trị đó vẫn null.
Generic triage cũng Hit@3 10/10 trên gold development cũ; chưa chứng minh event relevance.

## Nơi nhận và điều kiện còn thiếu

Workspace đã chuẩn bị:
`artifacts/role-d-readiness-20261202/supplemental/review-workspace/`.
Không sao chép raw input/brief/source text; reviewer cần quyền đọc packet gốc.
Không có tên/ngày/điểm hoặc independence approval được tạo. Hai thư mục không tự
bảo đảm độc lập; người tổ chức giao phiếu riêng và giữ originals trước adjudication.

R1/R2 cần hai người thật; A/C review protocol/gold/rubric/targets, C xác định editor
nối budget/sink và queue checks; B/C/D chốt DEC05. Final cohort/user study chưa có
acceptance. Budget còn 0; không gọi thêm provider. Không tuning retrieval/model.
Xem handoff `handoffs/v1.0.0/v1.0.0-D-offline-review-readiness-20261202.md`.
