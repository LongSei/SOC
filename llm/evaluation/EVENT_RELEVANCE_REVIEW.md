# Review relevance theo từng event — v1.0.0-D

> Trước khi giao người chấm mới: dùng [phiếu ẩn hệ/gold](BLIND_RELEVANCE_REVIEW.md).
> Hồ sơ đầy đủ và công cụ một phiếu bên dưới dành cho organizer/đối soát lịch sử;
> không đưa gold/rank/rationale cho R1/R2 trước khi nộp. Protocol mới chờ A review.

## Mục đích và giới hạn

`llm.retrieval_development` nay xuất thêm `event-review.json`. Hồ sơ chứa toàn bộ
event/projection của bộ development, kể cả no-answer; không gọi provider, không
đổi corpus, gold, query builder runtime, k hoặc coverage. Chưa chứng minh event-specific
relevance cho đến khi người review đọc và đánh giá từng cặp event/source.

Mỗi ca có features đã qua validate_job, run/event ID, query runtime/focused,
gold/span/rationale đề xuất, rankings của runtime/generic/focused và metrics tính
lại từ gold/rankings. Mỗi source thuộc hợp của gold và ba rankings có text nguyên
trong corpus, document/page/offset/hash và vị trí ở từng hệ. Nguồn gold không được
trả về vẫn được đưa vào để người review thấy miss; nguồn trả về ngoài gold vẫn
được đọc để phát hiện gold thiếu. Không tái truy vấn để dựng hồ sơ.

File chứa đoạn nguồn nên chỉ lưu local theo quyền của corpus; không commit/upload
event-review.json hoặc raw text. Report tóm tắt không chứa đoạn nguồn có thể bàn giao.

## Cách đọc chẩn đoán

- case_count là tất cả ca; answerable/no_answer giữ riêng.
- unique_events đếm cặp run_id/event_id; correlated_extra_projections cho biết số
  projection bổ sung cùng event. Không coi tất cả ca là mẫu độc lập.
- distinct_positive_gold_sets cho thấy gold có phân biệt tình huống hay chủ yếu
  cùng triage chung. Giá trị thấp là giới hạn thiết kế, không là lỗi ranking.
- same_runtime_generic_order đếm thứ tự hoàn toàn trùng, gồm cả hai danh sách rỗng.
- runtime_hit_wins/ties/losses chỉ trên ca có gold; đây là chênh Hit trên gold đề
  xuất, chưa là kết luận usefulness. Jaccard hai tập rỗng là null.
- reviewed_pairs luôn bằng0 khi tạo hồ sơ; không tính phiếu trống là đã review.

## Người review thực hiện

Trong reviews, mỗi cặp case_id/source_id có reviewer, relevance, rationale,
source_quote để trống; supporting_feature_keys và missing_context là danh sách rỗng.
Có công cụ nhận phiếu riêng ở phần dưới; không tự biến phiếu thành điểm nghiệm thu.

1. Với bản ẩn, chỉ đọc features và nguồn. Gold rationale chỉ mở ở bước đối soát
   sau khi cả hai phiếu đã nộp; scope/no-answer cần đánh giá cấp case riêng.
2. Đọc text và metadata nguồn; xác minh quote trong đoạn và điều kiện áp dụng.
3. Chọn irrelevant, general_triage, event_specific hoặc insufficient_context.
   Chỉ dùng event_specific nếu nêu rõ feature có thật và lý do đoạn nguồn phù hợp
   với quan sát ấy. Protocol TCP/UDP tự nó không chứng minh loại tấn công.
4. Điền rationale và quote, chỉ ra feature keys hỗ trợ, context thiếu như IP/time/
   log/đơn vị. Không điền dữ kiện không có trong input.
5. Ghi reviewer thật; giữ bản gốc và lưu bản review riêng, kèm hashes/commit và
   lý do nếu muốn sửa gold trong một version development mới.
6. A/D đối chiếu gold và nguồn, C review consumer nếu có đề xuất đổi runtime.
   Không dùng kết quả đã nhìn để gọi bộ này blind final hoặc tự chọn winner.

Hồ sơ hiển thị gold và tên hệ truy vấn; không phải blind review. Nguồn được trích
khớp không tự chứng minh relevance hoặc chuyên môn SOC. Human review/targets/common
benchmark vẫn pending. Tool này không sửa provenance thiếu của smoke flow-1.

## Chạy

Giữ lệnh của RETRIEVAL_DEVELOPMENT.md với output directory mới và --env-file trỏ
file trống hoặc không tồn tại để tránh đọc .env mặc định. Xem event-review.json
và summary.json:event_review. Source hash của module review được ghi trong protocol.
Không ghi đè artifact hoặc phiếu cũ. Không promote cấu hình theo report này.

## Nhận và tổng hợp phiếu đã điền

Module `llm.relevance_feedback` tạo submission riêng, pin SHA256 byte-for-byte của
packet gốc. Giữ nguyên packet, điền submission rồi xuất summary mới:

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.relevance_feedback template --packet artifacts/role-d-event-relevance-20261202/experiment/event-review.json --output artifacts/role-d-event-relevance-20261202/my-reviews.json

& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.relevance_feedback summarize --packet artifacts/role-d-event-relevance-20261202/experiment/event-review.json --submission artifacts/role-d-event-relevance-20261202/my-reviews.json --output artifacts/role-d-event-relevance-20261202/my-review-summary.json
```

Dùng output chưa tồn tại; parent directory phải có. Tool không ghi đè, không sửa
packet, submission hoặc dữ liệu cũ, không đọc env/key và không gọi provider.

Chỉ sửa các trường đánh giá, giữ đủ mọi cặp case_id/source_id kể cả chưa chấm.
Phiếu trắng hợp lệ khi bốn trường scalar là null, hai danh sách là []. Phiếu đang
điền dở sẽ bị từ chối; lưu nháp riêng hoặc để cả hàng trắng trước khi tổng hợp.
Mỗi hàng đã điền cần reviewer, relevance, rationale, quote nguyên văn trong source.
event_specific cần supporting_feature_keys có thật; insufficient_context cần ít
nhất một mục missing_context. Không lấy nhãn ML hoặc dữ kiện suy đoán làm feature.
Các JSON duplicate key/NaN/Infinity bị từ chối thay vì nhận giá trị cuối ngầm.

Summary giữ total/submitted/missing/unresolved và bốn nhãn, tách từng ca và hệ.
insufficient_context vẫn unresolved dù đã có phiếu. Nguồn chưa chấm không bị bỏ khỏi
mẫu số. Ca không có source pairs được liệt kê riêng, chưa có đánh giá scope/no-answer.
Hệ không trả nguồn có total_pairs0; không được diễn giải là precision100%.
Không tự biến nhãn thành điểm pass, sửa gold, promote runtime hoặc nghiệm thu.

declared_reviewers chỉ là tên người nộp khai báo, reviewer_identity_verified=false.
Tool không xác minh người thực sự chấm, độc lập R1/R2 hoặc semantic correctness.
SHA256 đối chiếu sự toàn vẹn với packet đã chọn, không tự xác minh nguồn gốc:
đối chiếu hash packet với verification.json của lượt sinh trước khi review.
Hồ sơ có tên hệ/gold nên không blind; projections vẫn tương quan.
Không gộp báo cáo này với điểm rubric brief hoặc productivity user tasks.

Các output có quote/rationale/tên reviewer giữ local theo quyền nguồn và dữ liệu
người dùng. Không commit raw phiếu hoặc dùng synthetic fixtures làm điểm thật.
