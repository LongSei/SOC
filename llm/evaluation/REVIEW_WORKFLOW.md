# Quy trình chấm offline Role D — v1.0.0-D

Ngày 02/12/2026. Đề xuất worksheet, **chưa xác nhận rubric/targets**.
Không thay spec, DEC03/06, original packet hoặc người chấm thật.

## 1. Đầu vào và phạm vi

Packet Flash Lite development 30/11/2026:
`artifacts/issue33-flash-lite-20261130/combined-human-review/`.
Cần thêm `combined/protocol.json`, `combined/cases.json`. Năm raw hashes pin ở
`llm/reports/v0.3.0-D-review-packet-20261130/verification.json`.
Model/prompt/corpus/index theo output, không theo default/code mới.

Nhóm cần xác nhận trước chấm: phạm vi JSON/prose/UI, required/core fields,
normalization/epsilon/units, applicability, critical errors và rubric áp dụng.
DEC06 còn open; tool không tự xác nhận. Clarification sau xem development output
phải lưu lý do/version; không gọi đây là blind final evaluation.

## 2. Audit và tạo workspace

Từ root, dùng interpreter venv đã cài theo lockfile:

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.review_workspace audit
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.review_workspace prepare --output-dir artifacts/reviewer-new-workspace
```

Audit không tạo output. Prepare chỉ dùng thư mục mới dưới artifacts/, ngoài run gốc.
Không đọc .env/PDF, gọi provider, chạy lại retrieval/generation hoặc thay packet.
Hash khác phải tìm nguyên nhân/nhận lại snapshot; không normalize/sửa pin.

Tool kiểm full roster protocol/ledger/material, IDs/versions, citation chunks,
manifest và form gốc đầy đủ/trống. Integrity không xác nhận semantic support,
quyền phân phối hoặc human review. Receipt cũng không là chữ ký nguồn cung cấp;
nhóm vẫn cần review provenance.

Mỗi thư mục R1/R2 có:

| File | Cách dùng |
|---|---|
| rubric.csv | Sáu tiêu chí/case trên toàn roster; tên/điểm/reason/evidence trống |
| claims.csv | Thêm từng factual claim, evidence và support verdict cho L01 |
| fields.csv | Thêm từng required/core/applicable field và correctness cho L02 |
| citations.csv | Thêm từng citation-claim và kiểm exists/supports cho L03 |
| steps.csv | Thêm từng checklist step, source/precondition/applicability cho L04 |
| receipt.json | Người nhận tự điền tên/ngày/code/độc lập; ban đầu null |

Worksheets có một dòng khởi đầu/case. Nhân thêm dòng theo số đơn vị thực cần kiểm;
không coi số dòng template là denominator. Các trường chấm là proposal, chưa là
schema executable A duyệt. Không có kết quả tự chấm trong các file này.
Workspace không sao chép raw material; reviewer cần quyền đọc packet gốc theo
ARTIFACT_TRANSFER. Tách thư mục không thay access control.

## 3. Giao và chấm độc lập

Nhóm chỉ định hai người thật, giao riêng qua kênh được phép, không để xem điểm nhau
trước nộp. Không tự gửi file; không kèm .env/key/DB/raw logs/PII. Người không chuyên
chỉ xác nhận điều input/nguồn hỗ trợ; thiếu cơ sở ghi unresolved. Model judge hoặc
agent analysis không thay hai người thật.

Đọc input/prediction và đúng snapshots. Tách observation, prediction, hypothesis,
confirmed evidence. Ví dụ tài liệu không là Event evidence; replay time không là
original time; score không tự là probability. Not flagged chưa chứng minh an toàn;
Unscored chưa có phân loại hợp lệ.

Chấm worksheets trước rubric. Ghi câu brief, field/passage và reason. Schema đúng,
citation tồn tại hoặc exact-match checklist chưa chứng minh support/điều kiện phù hợp.

## 4. Rubric và missing

Theo [rubric v2 đề xuất](v0.4.0-D-rubric-lock.md), sáu axes là evidence,
completeness, citation_support, playbook_adherence, uncertainty, readability.
Không gọi sáu axes là L01–L06. PASS xét từng điều kiện; tổng điểm không bù criterion fail.
Hàm rubric_verdict chỉ áp quy tắc trên điểm/applicability người chấm đã nhập.

Giữ 9 success lịch sử, 2 failures và flow-5 not_run trong roster 12. Thiếu output
không bịa quote/điểm. Refusal đúng báo riêng; failure chưa delivered success, không
mặc nhiên critical hallucination. Timeout/schema/network cũng không tự là critical
nội dung. Critical flag cần quote/evidence cụ thể theo rubric.

Form pilot nhận 0/1/2/unresolved; không sửa gốc để thêm N/A. Applicability/na_reason
lưu sidecar theo quy tắc được thống nhất. Blank, unresolved, N/A khác nhau.
Người chấm ghi critical flag/none rõ theo khả năng áp dụng, không để tool suy hộ.
Phân tích historical candidates bằng guards mới chỉ là diagnostic; không đổi
original status hoặc gọi là live validation code mới.

## 5. Audit và adjudication

Giữ hai phiếu originals/raw hashes. Người tổ chức ghép có kiểm soát vào file mới.
Evaluator A có tool kiểm form:

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m evaluation.brief_reviews --help
```

Tham số và quy trình chi tiết nằm ở
`handoffs/v0.5.0/v0.5.0-D-brief-evaluation-guide-for-A.md`. Tool không tự xác nhận
semantic support hoặc xuất đầy đủ mọi final metrics. Không sửa điểm để làm exit xanh.

Đối soát mọi bất đồng, cả chênh một điểm, applicability và critical flag. Adjudication
riêng ghi case/criterion, hai nhận định gốc, evidence, verdict, người/ngày/lý do.
Không ghi đè originals hoặc tự lấy trung bình. Chưa thống nhất thì unresolved.

## 6. Tổng hợp

L01–L04 từ units/worksheets chi tiết; L05 từ query/gold riêng; L06 trên toàn required
roster. Missing/failure/not_run không biến mất khỏi mẫu số. Chưa đủ grading thì
semantic pass-rate null/pending, không tự là 0% hoặc 100%. Báo delivery/refusal,
critical/missing/unresolved và agreement trước adjudication.

D pin code/run/model/prompt/corpus/index và original hashes; A review aggregation,
C review consumer/UI context. Chưa targets/protocol được duyệt thì chưa có target
verdict. Development grading không thay final evaluation hoặc user study U01–U03.
