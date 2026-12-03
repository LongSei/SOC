# Chấm brief offline — phần 2, v1.0.0-D

Cập nhật 03/12/2026 theo A review PR81/83. Protocol **proposed/chờ A review**,
không khóa DEC03/06 hoặc targets. Không chấm thay người, không gọi provider.

## Input và provenance

Packet gốc Flash Lite:
artifacts/issue33-flash-lite-20261130/combined-human-review/.
Kèm combined/protocol.json và combined/cases.json; năm raw hashes đã pin tại
llm/reports/v0.3.0-D-review-packet-20261130/verification.json.
Model/prompt/corpus/index theo run, không theo defaults/code mới.

Giữ roster12:9 success lịch sử,2 failures,flow-5 not_run.
flow-1 tái dùng từ smoke thiếu saved retrieved_source_ids: audit tạo cờ
provenance_incomplete và reason missing_saved_retrieval_context trong roster/
ledger dẫn xuất/report. **Không sửa packet/ledger lịch sử hoặc dựng lại context.**
Citation chunks vẫn có thể đọc để đối chiếu, nhưng không là toàn bộ context đã
gửi model. Cờ false chỉ nói không thiếu metadata context theo rule này, không
xác minh request gốc, authenticity hay semantic support.

Báo delivery/coverage cả với flow-1 và bỏ flow-1 ở phân tích độ nhạy, giữ12 là
mẫu số chính. Không âm thầm bỏ case. Các kết quả cũ vẫn thuộc evaluator/run cũ;
mỗi số mới phải ghi code commit, evaluator version, hashes và config.

## Chuẩn bị cùng danh sách đơn vị

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.review_workspace audit
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.review_workspace prepare --output-dir artifacts/reviewer-brief-units-new
```

Output phải mới dưới artifacts/, ngoài run gốc. Kiểm năm hashes, full roster,
IDs/versions, citation chunks và form gốc trống trước ghi. Không đọc .env/PDF,
query lại, generation hoặc sửa raw hashes. Thiếu/sai snapshot thì nhận lại đúng bản.

unit-list.json có rule version brief-unit-candidates-v1 và danh sách cố định.
Raw SHA256 được ghi vào verification/receipt. Code tạo đơn vị và hash danh sách
cần lưu trong handoff trước giao chấm. Không dùng123 annotations/72 verdict AI
làm đáp án hoặc tự coi các annotation đó là đơn vị đã duyệt.

| Worksheet | Đơn vị đề xuất được tạo | Phần vẫn cần A/người chấm |
|---|---|---|
| claims.csv | Các span câu/đoạn từ summary,uncertainty,checklist | Câu có thể có nhiều claim hoặc không là factual claim; xác nhận granularity |
| fields.csv | Các field JSON thực có trong BriefResult success | Chưa là danh sách required/core/applicable hoặc đầy đủ scope UI/input |
| citations.csv | Từng citation [source_id] trong prose/checklist | Chốt occurrence/claim scope; danh sách source_references là field riêng |
| steps.csv | Từng checklist item nguyên văn | Chấm hỗ trợ, điều kiện và applicability |
| rubric.csv | Sáu tiêu chí/case, đủ roster12 | Không đồng nhất sáu axes với L01–L06 |

Chỉ success đã delivered có units L01–L04; failure/not_run ở case-roster.json và
rubric, không bịa quote/claim cho chúng. Unit_id/field_path/offset/quote và cờ
provenance giống nhau ở R1/R2, chỉ slot khác. Không thêm/xóa/sửa rows tùy người.
proposed_missing_unit là chỗ đề xuất thiếu; chưa thay mẫu số. Chốt bổ sung/tách/
scope bằng version danh sách/quy tắc mới trước grading hoặc adjudication có lý do.
Không dùng số candidate rows trực tiếp làm semantic denominator.

Giữ unit-list/raw quotes local theo quyền corpus. Workspace không sao chép input
features/PDF/key; reviewer đọc input/output/source trong packet được phép.
Tách thư mục không bảo đảm độc lập/access control.

## Chấm độc lập và receipt

A xác nhận units/scope/rubric, normalization/epsilon/units, required fields,
applicability/critical rules và mẫu số trước chấm. Chưa chốt thì chưa giao chấm.
Nhóm chọn hai người thật và giao riêng R1/R2; không tự gửi file.

**Không mở AI_DRAFT hoặc phiếu của người kia trước khi cả hai người nộp.**
receipt.json thêm saw_ai_draft (null khi chưa khai, true/false khi có phiếu).
Nếu đã xem, khai thật; không tự đổi thành false để gọi độc lập. Tên/độc lập tự khai,
tool không xác minh danh tính. Hai slot không được khai cùng người.
AI-assisted analysis chỉ mở sau nộp để so AI với người; không thành human R1/R2.

Mỗi worksheet giữ reviewer_name, reference_evidence, reason và proposed_missing_unit.
Cột đánh giá để trống ban đầu. Tập giá trị executable:
- is_factual/required/core/applicable/exists: yes,no,unresolved,not_checkable.
- supported/supports: supported,contradicted,unresolved,not_checkable.
- correct: correct,incorrect,unresolved,not_checkable.

Các vocabularies là đề xuất của tooling, chưa được A duyệt làm shared contract.
Không ép unresolved/not_checkable thành sai hoặc đúng. Validator đếm completed rows
về cấu trúc, không xác nhận support/semantic verdict. Phiếu draft vẫn draft.
Rubric vẫn0/1/2/unresolved; N/A/applicability theo proposal v2, không sửa form gốc.

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.review_workspace audit-worksheets --output-dir artifacts/reviewer-brief-units-new
```

Audit kiểm cùng units/quotes/hashes, full roster, enums, receipt/exposure và cờ
provenance; không tính L01–L06 hoặc ghép hai người thành điểm chung.
evaluation.brief_reviews của A vẫn dùng cho rubric theo interface hiện có;
validator worksheet mới thuộc D, chưa sửa consumer A hoặc đổi shared schema.

## Mẫu số và tổng hợp cần chốt

| Phép đo | Mẫu số | Missing/giới hạn |
|---|---|---|
| Delivery |12 inputs cần brief |9 success/2 failure/1 not_run; không gọi failure là success |
| L01–L04 |Đơn vị đúng scope trên9 success, sau khi A chốt |Báo kèm delivery; không tự tạo claim cho case không output |
| L05 |Query answerable có gold riêng |Không suy từ worksheet brief |
| L06/rubric case |12 required inputs |not_run là missing, không pass; refusal theo applicability |
| Độ nhạy provenance |Báo thêm subset11 bỏ flow-1 |Không thay mẫu số chính12 hoặc hợp thức hóa context thiếu |

Chưa có grading: semantic rates=null/pending, không tự0% hoặc100%.
Chấm worksheets trước rubric theo input/playbook; không coi schema/citation tồn tại
là support. Score không tự probability; replay time không là original time;
Not flagged chưa an toàn và Unscored chưa có phân loại hợp lệ.

Giữ originals/hashes. Agreement % theo từng criterion/unit và danh sách bất đồng,
không kappa ở mẫu nhỏ. Đối soát mọi bất đồng/applicability/critical flag, ghi
adjudicator/ngày/evidence/reason riêng; không overwrite originals hoặc lấy trung bình.
Adjudication ingestion và final semantic aggregation chưa triển khai trong phần2.

## Judge audit thiếu context

Mặc định llm.judge vẫn reject trước output/provider nếu success thiếu saved context.
--audit-incomplete-context là opt-in: giữ case, gắn provenance_incomplete, không gọi
scorer cho case đó, ghi skipped count và coverage including/excluding.
Context có IDs rỗng/trùng/sai/không resolve vẫn bị reject, không được miễn.
Đây là audit, không là quyền gọi provider hoặc acceptance. Offline dùng
recorded_responses={} qua Python không chấm ca nào và luôn0 provider calls.
Chưa đủ điểm thì status incomplete, không pass bằng cách giảm eligible denominator.

Development grading không thay common corpus/gold/final cohort, user U01–U03
hoặc đánh giá chuyên môn SOC. Runtime/alert/priority và ngân sách API0 giữ nguyên.
