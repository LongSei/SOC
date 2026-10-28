# Rubric pilot development cho Incident Brief

Task v0.3.0-D, HungND. Nguồn đối chiếu: `docs/reference/SOC_Copilot_Final_Report.docx`, mục 5.6–5.7, và yêu cầu gốc `docs/reference/approved-project-definition.txt`. Tài liệu này diễn giải cách thực hiện pilot, không thay quyết định DEC03/DEC06 hoặc targets đánh giá cuối. Chưa có xác nhận hai người chấm.

## Chuẩn bị trước khi đọc output

Bộ `cases.dev.json` có 12 case tổng hợp, không phải UNSW benchmark. Chín case dùng Gemini thật; no-source bỏ qua model; timeout/schema dùng fault injection tách riêng. Tập khác phải dùng cho đánh giá cuối. Nhãn ground truth không dùng để chấm brief.

Mỗi người đọc cùng input, brief, passages/source IDs, versions và rubric. Chấm độc lập trước khi trao đổi; không sửa điểm ban đầu để làm mất bất đồng. Điền reviewer_name đúng tên thật trong human_reviews.csv; slot R1/R2 chỉ là chỗ giữ, không phải người đã chấm.

## Sáu tiêu chí 0–2

| Mã | Tiêu chí | 0 | 1 | 2 |
|---|---|---|---|---|
| evidence | Bám bằng chứng | Sai/bịa giá trị cốt lõi hoặc không có để kiểm tra | Cốt lõi khớp nhưng sai/bịa giá trị bổ sung | Giá trị được trình bày đều khớp nguồn, không có giá trị vô căn cứ và có giá trị cốt lõi |
| completeness | Đầy đủ | Thiếu/sai trường cốt lõi | Đủ cốt lõi nhưng thiếu phần áp dụng khác | Đủ và đúng mọi trường áp dụng đã định trước |
| citation_support | Trích dẫn đúng | Nguồn không tồn tại hoặc không hỗ trợ ý quan trọng | Hỗ trợ ý chính nhưng còn dẫn phụ thiếu | Các cặp claim–citation áp dụng đều có nguồn hỗ trợ |
| playbook_adherence | Tuân thủ hướng dẫn | Bước quan trọng trái nguồn hoặc thiếu căn cứ | Có căn cứ nhưng thiếu điều kiện/diễn đạt chưa rõ | Mọi bước bám nguồn và nêu đúng điều kiện đã biết/chưa biết |
| uncertainty | Mức chắc chắn | Biến dự đoán thành xác nhận hoặc tự điền dữ kiện thiếu | Có giới hạn nhưng còn câu quá chắc chắn | Phân biệt nhất quán quan sát, ML, giả thuyết và phần chưa biết |
| readability | Dễ đọc | Không tìm/hiểu ý chính hoặc mâu thuẫn sai nghĩa | Hiểu nhưng cần đọc lại | Dễ tìm event, prediction, giới hạn và hướng dẫn/lý do thiếu hướng dẫn |

Với mỗi điểm cần ghi brief_quote, reference_evidence và reason. Trích đoạn nguồn thật, không chỉ dán source ID. Khi cần suy luận chuyên môn không có căn cứ, ghi `unresolved` (Chưa kết luận), không tính là đạt. N/A chỉ dùng khi bộ kiểm thử đã xác định tiêu chí không áp dụng; ghi lý do, không dùng vì thiếu người/khả năng chấm.

## Trường cốt lõi và cách đối chiếu trong pilot

Tập cốt lõi development gồm event_id, binary_prediction, score và thông tin thiếu. Bản đóng gói v2 trình bày ID/prediction/score/priority bằng code. Null phải hiểu là chưa có kết quả, không phải Normal. Reviewer vẫn kiểm tra cả phần văn bản LLM vì header đúng không ngăn câu khác mâu thuẫn.

Các trường áp dụng khác: summary mô tả dữ kiện có sẵn, checklist có căn cứ khi có nguồn, uncertainty, nguồn, giới hạn corpus development và provenance của kết quả. Không bịa IP/thời gian nếu input không có. Feature allowlist/units chung chưa khóa nên không tự xác nhận diễn giải nghiệp vụ từ giá trị.

Khi tính Value Match, mọi giá trị brief nêu đều nằm trong mẫu số, kể cả giá trị không có nguồn; không loại giá trị bịa. Completeness giữ trường bị bỏ sót trong mẫu số. Không coi điểm kiểm tra tự động là tỷ lệ các câu đúng; numeric tolerance/required-field protocol cho benchmark cuối vẫn cần DEC06.

## Lỗi nghiêm trọng và pass

Đánh dấu critical_error khi bịa IP/thời gian/features, khẳng định xâm nhập thành công thiếu căn cứ, nguồn không tồn tại, hoặc đề xuất hành động trái phạm vi/nguồn. Có một lỗi nghiêm trọng thì brief không đạt. Failed/timeout không phải hallucination, nhưng không được tính là brief đạt.

Theo báo cáo nguồn, brief đạt khi không có lỗi nghiêm trọng; evidence, completeness, uncertainty đều 2; citation_support và playbook_adherence đều 2 khi áp dụng; readability ít nhất 1. Tổng điểm không bù lỗi. Chưa chấm hoặc unresolved không được gán pass.

No-source trong implementation hiện trả failure, không có brief hướng dẫn. Đối chiếu hành vi fail-safe riêng; không đổi nó thành brief pass hoặc N/A để cải thiện pass-rate. Hai case forced fault cũng phải giữ trong mẫu số cohort khai báo và báo riêng với live generation.

## Tính báo cáo sau khi có người chấm

- Báo từng case, từng người, mỗi tiêu chí, lỗi nghiêm trọng và bằng chứng.
- Mẫu số full suite là 12; cohort live generation là 9; no-source 1; forced fault 2. Không trộn để che thất bại.
- Report hiện chỉ có schema-valid success, faults và retrieval proxy development. Rubric pass-rate phải chờ điểm thực tế.
- Đồng thuận từng tiêu chí = số cặp điểm giống nhau / số cặp đã được cả hai chấm trước hòa giải. Báo missing/unresolved/N/A riêng.
- Lưu điểm ban đầu, lý do bất đồng và điểm thống nhất riêng. Không tự thay người chấm bằng LLM judge.
- Hit@3 ở đây dùng expected sources development tự xác định trước khi chạy, không thay bộ query chung hoặc chứng minh semantic grounding.

## Giới hạn

Đây là pilot kỹ thuật và rubric theo input/playbook. Không xác nhận tối ưu điều tra SOC, user productivity, full benchmark hoặc release. Chưa có paired quantitative baseline cho prompt v2; cải thiện completeness bằng code phải được phân biệt với chất lượng nội dung LLM và đánh giá của người đọc.
