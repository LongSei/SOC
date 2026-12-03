# Thí nghiệm retrieval development v1 — v1.0.0-D

Đề xuất offline ngày 02/12/2026, không là common benchmark/frozen protocol hoặc approval.
Module riêng `llm.retrieval_development` không được import vào worker/runtime.
Giữ corpus/index/prompt/k/coverage hiện hành; không dùng eval/final hoặc gọi provider.

## Câu hỏi và thiết kế trước lượt ranking mới

1. Bộ gold event hiện hành có đủ phân biệt? Audit distinct gold sets, giữ cả projections.
2. Tìm nguồn theo mục đích cụ thể có khác generic triage không? Suite mới 16 queries:
   6 guidance intents × EN/VI + 4 no-answer EN. Hai ngôn ngữ/paraphrases có tương quan.
3. Candidate giảm từ chung và thêm quan sát zero destination packets có giúp event track?
4. Candidate fusion query/generic trên direct queries có làm hỏng specificity không?

Nguồn/gold mới lấy từ metadata guidance/source_quote đã có, khai báo trước ranking
của lượt thí nghiệm này. Nguồn/tác vụ đã biết; agent-authored, chưa A/D review;
không gọi là blind test. Quote tồn tại không tự chứng minh relevance nên vẫn cần review.
Không tune lại query/threshold/gold sau thấy kết quả. Không chọn winner tự động.

## Hai track riêng

Event track dùng replay và annotations dev hiện hành, prediction fixture rỗng/Unscored.
Ba hệ: runtime, generic cố định (chỉ khi có supported query evidence), focused candidate.
Focused giảm generic triage, giữ protocol/service/feature observations, mô tả trong record
không có destination packets khi counts xác nhận. Không suy tấn công, nguyên nhân hoặc label.

Intent track query trực tiếp từ nhu cầu đã khai báo, không giả BriefJob tự suy ra nhu cầu đó.
Bốn hệ: BM25 runtime coverage, BM25 coverage0, generic cố định, RRF query+generic (c=60,
depth10). RRF không cứu query đã bị coverage từ chối; generic direct baseline cố ý không
nhìn query nên sẽ không abstain được. Coverage0 và RRF chỉ thí nghiệm, không đổi pins.

Metrics Hit/Recall/MRR, false abstention, false answer và denominators tách theo
track/language. Bốn negatives chủ yếu probe scope guard có sẵn, chưa là hard semantic
no-answer benchmark. Không gộp EN/VI để che lỗi hoặc gộp intent/event thành một claim.

## Corpus coverage cần hiểu đúng

| Nguồn | Vai trò hiện có | Giới hạn |
|---|---|---|
| CISA | 3 approved-metadata guidance IDs: authorized activity, preservation, timeline | Triage chung, có điều kiện; không tự áp quy trình liên bang vào demo |
| NIST | 3 guidance IDs: uncertainty, authorized access, false-positive criteria | Không hiệu chỉnh ML score hoặc thay policy alert |
| Zeek | Field reference | Không checklist guidance được duyệt, không mapping UNSW đã xác nhận |

Chưa có approved-metadata checklist đặc thù theo service hoặc incident type trong
sáu bước này. Điều đó không khẳng định mọi trang PDF thiếu kiến thức service; chỉ
nêu giới hạn guidance đã được phép dùng. Event giống nhau có thể đúng khi cùng dùng
nguồn chung; không thưởng ranking đổi chỉ để trông cá nhân hóa.

## Counterfactual và invariant

Đổi protocol TCP/UDP trong bản sao job để đo query/ranking sensitivity. Đây là
synthetic mutation, không detection case có nhãn và không gán gold mới cho nó.
Đổi routing ID/note không được đổi focused query. Tăng sensitivity không tự là relevance.

## Chạy

Dùng venv D có pins đúng; chuẩn bị file env trống và output mới dưới artifacts/:

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.retrieval_development --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --annotations llm/evaluation/event-query-dev.v1.json --intents llm/evaluation/source-intents-dev.proposed.v1.json --env-file artifacts/retrieval-dev-empty.env --output artifacts/retrieval-dev-new
```

Thiếu corpus đúng pin phải nhận/build snapshot đúng, không sửa profile cho khớp.
Tool validate trước ghi output; protocol ghi source/config/input hashes trước ranking.
Output protocol/cases/summary tách biệt, không ghi đè folder cũ hoặc state C.
A/D review intent/gold/source rights và corpus gaps; C review consumer nếu sau này
muốn promote. Phiên bản này không promote hoặc đổi rubric/targets/decisions.
