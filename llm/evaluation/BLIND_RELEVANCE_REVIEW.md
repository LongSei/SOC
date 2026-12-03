# Phiếu retrieval ẩn hệ/gold — phần 1, v1.0.0-D

Trạng thái: công cụ development; protocol **proposed, chờ A review** theo PR83.
Không khóa DEC03/06, không tạo điểm người chấm hoặc nghiệm thu.
Phần này xử lý event/source pool hiện có; intent pooling của PR82, unitization
brief L01–L04 của PR81 và provenance flow-1 là các phần tiếp theo.

## Người tổ chức chuẩn bị

Dùng venv pin sẵn có, từ root repo:

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.blind_relevance prepare --packet artifacts/role-d-event-relevance-20261202/experiment/event-review.json --workspace artifacts/role-d-blind-review-new
```

Output phải mới dưới artifacts/, ngoài thư mục packet gốc. Tool kiểm full roster
và SHA256 packet, dùng nguồn/ranking đã lưu, không retrieval/generation hoặc đọc .env.
So hash packet với verification của lượt tạo trước khi giao; hash không xác thực
nguồn gốc. Input và phiếu cũ giữ nguyên.

R1 và R2 mỗi bên có material.json và submission.json. Chỉ giao thư mục của từng
người qua kênh được phép; **không giao organizer/**, packet gốc, AI_DRAFT hoặc
reports/rankings/gold trước khi cả hai phiếu được nộp. Tool không gửi file hoặc
thiết lập quyền truy cập. Cùng máy/repo không tạo tính độc lập tự động.

Material dùng mã unit ngẫu nhiên và xáo thứ tự từng slot; chỉ có features,
source text và metadata nguồn. Không có case/source routing ID, query, hệ, rank,
gold/rationale hoặc no-answer kỳ vọng. Nội dung nguồn vẫn có thể nhận ra;
ẩn metadata không bảo đảm mù nếu từng xem hồ sơ cũ. Đây là development đã biết
nguồn, không phải blind final benchmark.

Ca không có nguồn vẫn xuất hiện trong contexts_without_sources; chưa có đơn vị
event/source để chấm. Không tự kết luận scope/no-answer từ phiếu thiếu nguồn.

## Người chấm

Chưa bắt đầu chấm cho đến khi A và người tổ chức thống nhất protocol/nhãn.
Mỗi người đọc features và source_text, không suy IP/time/attack type còn thiếu.

Giữ nguyên header/hash/unit_id và đủ mọi hàng; chỉ điền receipt và các trường chấm.
receipt ghi tên tự khai và việc đã xem AI_DRAFT/hồ sơ không ẩn (true/false).
Tên trong từng hàng đã chấm phải khớp receipt. Hai slot không được cùng tên tự khai;
tool không xác minh danh tính hoặc độc lập thực tế.

Bốn nhãn:
- irrelevant: không hỗ trợ nhu cầu của event.
- general_triage: hữu ích cho xác minh chung, chưa đặc thù event.
- event_specific: nêu feature có thật và cách đoạn nguồn hỗ trợ nhu cầu riêng.
- insufficient_context: không đủ cơ sở; ghi missing_context.

Hàng đã chấm cần reviewer/relevance/rationale/source_quote; quote nguyên văn từ
đúng source_text. event_specific cần supporting_feature_keys có trong features.
insufficient_context cần missing_context. Hàng chưa chấm để scalar null và lists [].
Phiếu điền một phần hàng không hợp lệ; hoàn tất hàng hoặc giữ nguyên trắng.
Không đổi nhận định dưới tên người khác.

## Đối chiếu hai phiếu

Sau khi cả hai người nộp, người tổ chức chạy:

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.blind_relevance compare --packet artifacts/role-d-event-relevance-20261202/experiment/event-review.json --workspace artifacts/role-d-blind-review-new --r1 artifacts/role-d-blind-review-new/R1/submission.json --r2 artifacts/role-d-blind-review-new/R2/submission.json --output artifacts/role-d-blind-review-new/organizer/comparison.json
```

Tool kiểm hash material và đối chiếu lại features/text với packet gốc, ánh xạ mã
ẩn danh, tái dùng validator quote/features/full roster. Output chỉ dành organizer:
counts từng case/event, missing/unresolved, agreement trên cặp đã được cả hai chấm
và mọi bất đồng với ô adjudication trống. Cùng chọn insufficient_context là trùng
nhãn nhưng vẫn unresolved. Blank agreement trả null. Không dùng kappa ở mẫu nhỏ.
Không ghi đè file, tự lấy trung bình hoặc chọn nhãn thắng. Chưa nhập adjudication;
giữ originals và xử lý bất đồng bằng người review ở bước tiếp theo.

By-event gộp counts cặp theo run/event để lộ projections tương quan, chưa phải
macro quality hoặc các quan sát độc lập. Báo cả case_count và unique_events;
không coi 60 cặp hay 13 projections là 60/13 event độc lập.

## Đề xuất mapping metric cần A thống nhất trước chấm

- relevant = general_triage hoặc event_specific; event_specific báo riêng.
- insufficient_context/missing/disagreement chưa đối soát = unresolved.
- Precision@k dùng số relevant / số đoạn thực trả về trong top-k; trả rỗng = null,
  báo abstention riêng. Không biến unresolved thành irrelevant.
- Hit@k = có relevant trong top-k; nếu chưa có relevant nhưng còn unresolved
  thì chưa kết luận miss. Không lọc ca chưa chấm khỏi mẫu số một cách im lặng.
- Recall/MRR theo pool chỉ là pooled judgments, không biết mọi relevant source
  trong corpus. Pool có gold proposed; membership không tự là nhãn đúng.
- No-answer/scope cần đánh giá cấp case riêng, không suy từ toàn nhãn irrelevant.
- Sau review phải báo theo projection và event, rule gộp do A/D thống nhất trước
  tính chất lượng; không chọn rule sau khi thấy phiếu.

Phần 1 chỉ xuất agreement/coverage, retrieval_quality_metrics=null. Chưa tính
Hit/Precision/Recall/MRR từ phiếu hoặc promote runtime. Không gọi kết quả proposed
là metric chính thức. Các quyết định ở docs/decisions.yaml vẫn mở.

Raw material/phiếu/comparison chứa nguồn và tên người: chỉ local theo quyền corpus,
không commit/upload. Hai người thật, A review protocol và C review code vẫn cần.
