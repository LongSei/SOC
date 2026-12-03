# Checklist review v0.3.0-D / PR #71

Trạng thái: sẵn sàng review độc lập, chưa approval/acceptance. Source thực thi
`950dc9c`; verification.json pin full SHA và hashes Git blob. Các file evidence
được commit sau source; không gán source_base_commit cũ cho code mới.
Không gọi API, không chạy worker live; model live gemini-3.5-flash-lite, budget 0.

## A — retrieval, nguồn và gold

- [ ] Checkout source commit đã pin; đối chiếu hashes bằng Git blob/LF. File CRLF
  ở checkout khác có thể khác raw-byte hash; không âm thầm cập nhật receipt cũ.
- [ ] Đọc llm/evaluation/event-query-dev.v1.json: spans/quotes đúng nguồn và
  general-triage relevance hợp lý. Xác nhận hoặc ghi yêu cầu sửa; gold chưa duyệt.
- [ ] Kiểm roster 13: 10 answerable/3 no-answer, 10 query unique; projections
  tương quan. Không dùng 13 như số mẫu độc lập hoặc gọi đây là final benchmark.
- [ ] Reproduce các lệnh trong ../v0.3.0-D-retrieval-closure-20261130/README.md;
  output mới. Metrics và source IDs phải khớp retrieval-summary/cases.json.
- [ ] Đọc retrieval-audit.json: prediction probe khác input rỗng, source
  ID/text/hash/guidance khớp, có gold hit ở answerable. PASS là consistency với
  gold đã cho, không chứng minh gold đúng ngữ nghĩa hoặc nguồn đủ cho brief.
- [ ] Kiểm giới hạn baseline: generic triage cũng Hit@3 10/10; không claim cải
  thiện do query builder. Giữ k3/coverage .75/chunk400-overlap60, chưa tuning mới.
- [ ] Ghi riêng DEC03/common corpus/query và quyền chia sẻ artifact còn thiếu.
  Không đánh dấu quyết định đã chốt thay nhóm.

## C — contract và consumer

- [ ] BriefResult v1 giữ nguyên; guard lỗi trả failure/error_code và không trả
  candidate sai như success; core priority không được đưa nhầm vào lời model.
- [ ] Chạy lại consumer brief/failsafe/queue với commands trong verification.
  31 tests này không thay live C integration hoặc chứng minh toàn bộ app đạt.
- [ ] Kiểm source viewer không resolve citation cũ bằng corpus/index mới; auth,
  version mismatch và nguồn không có phải giữ lỗi rõ. Đợt này không sửa backend.
- [ ] Kiểm alert/case/audit của C còn nguyên khi LLM failure; D không ghi state.
- [ ] Lỗi CLI encoding cp1252 của full app suite là mục riêng ở C, không được
  ghi full app suite PASS. Metadata unit lỗi Windows path cũng còn mở.

## R1/R2 — packet và chấm độc lập

Dùng đúng packet `artifacts/issue33-flash-lite-20261130/combined-human-review/`.
Hash material/manifest/form và run protocol/cases có trong verification.json.
Không dùng packet phase 10 cases, hoặc chuyển điểm v6/v7/model cũ sang model3.5.
Phần roster của llm/pilot/RUBRIC.md mô tả cohort lịch sử khác: ở đây dùng roster
12 mới (9 generation success, 2 no-source failures, 1 not_run), không nhập counts cũ.

- [ ] Mỗi người tự xác nhận packet hash, rubric và ngày chấm; slot không phải tên.
- [ ] Mỗi người nhận material + bản sao form trống riêng, chưa đọc điểm R khác.
  Đọc input/result/source_chunks; không cần đọc báo cáo guard trước khi chấm.
- [ ] Sáu criterion 0/1/2/unresolved theo RUBRIC.md. Mỗi điểm có quote, nguồn,
  reason; thiếu cơ sở ghi unresolved, không ép N/A hoặc thiếu output thành pass.
- [ ] Giữ flow-5 not_run và hai no-source failures trong roster; phân biệt fail-safe
  đúng với brief đạt rubric. Không tự điền điểm vào 144 hàng thay người chấm.
- [ ] Lưu hai CSV gốc riêng cùng hashes; chỉ đối soát sau khi cả hai đã nộp.
  Adjudication có receipt/lý do riêng, không ghi đè điểm gốc hoặc lấy trung bình
  để thay quyết định. Không dùng LLM judge làm người chấm.

## Receipt do reviewer tự điền

Ghi task/PR, role, tên, source commit, packet hash (nếu chấm), ngày, lệnh đã chạy,
actual result, phát hiện và quyết định approve/request changes/chưa kết luận.
Để trống người/ngày/approval khi chưa review. Không sửa task done/release hoặc
merge chỉ vì metadata/tests xanh. Live run vẫn INCOMPLETE, task in_progress.

Người dùng cần bố trí A/C và hai người chấm độc lập, cùng quyền đọc packet/PDF
qua kênh artifact nhóm cho phép. D chưa gửi tin nhắn hoặc review request thay bạn.
