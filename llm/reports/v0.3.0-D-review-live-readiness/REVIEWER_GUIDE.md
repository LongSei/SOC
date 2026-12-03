# Hướng dẫn chọn packet và chấm độc lập

## 1. Chọn đúng đối tượng cần đánh giá

Có ba việc khác nhau:
1. Hoàn tất pilot v6 lịch sử: R1 xác nhận exact packet v6, R2 chấm cùng packet.
2. Chấm v7 lịch sử: dùng packet v7 riêng; R1/R2 chấm v7, không chuyển điểm v6 sang.
3. Kiểm guard #67 mới: cần actual run mới sau khi được phép; chưa có output để người chấm.

V6 local `artifacts/pilot/live-reviewed-20261105/human-review/`.
V7 local `artifacts/pilot/live-v7-compatible-20261105/human-review/`.
Packet material giữ input, result và source_chunks nhúng; đọc offline đúng snapshot.
Index lịch sử 38549f… khác runtime bdde79…; không mở source mới rồi coi là nguồn của run cũ.
Không tái export packet cũ bằng retriever/index mới để che mismatch.

## 2. R1 xác nhận provenance trước đối soát

Đối chiếu `manifest.json`, `review-material.json`, hashes protocol/cases trong
packet-audit.json. Ghi một receipt riêng gồm: packet label, material/manifest/protocol/
cases SHA256, CSV SHA256 đã chấm, rubric version, reviewer tự ghi tên/ngày và phạm vi.
Không sửa CSV lịch sử hoặc đặt ngày/approval thay người chấm. Nếu không xác nhận được,
để binding unconfirmed; tạo bộ scoring mới từ đúng packet, giữ bản cũ.

R2 dùng template trống và material, chưa đọc điểm/lý do R1 trước khi tự chấm.
Không gửi CSV R1 đã điền làm mẫu hướng dẫn R2. Hai người có thể khác kết luận;
tên slot R1/R2 không chứng minh independence.

## 3. Chấm sáu trục bằng input/playbook, không dùng nhãn dataset

- evidence: mỗi giá trị/claim đối chiếu input/prediction thực, không coi ML label là GT.
- completeness: kiểm trường cốt lõi/áp dụng theo rubric đã thống nhất cho packet.
- citation_support: trích câu brief và source span hỗ trợ, không chỉ source ID.
- playbook_adherence: bước và preconditions phải được nguồn/input hỗ trợ.
- uncertainty: không biến score/binary thành confirmed intrusion, không tự gán priority.
- readability: có dễ tìm quan sát/prediction/giới hạn/bước tiếp, có lặp/mâu thuẫn không.

Mỗi rating ghi quote, reference evidence, reason và trạng thái critical_error theo
schema CSV đang có. Chưa đủ cơ sở dùng unresolved và lý do, không mặc nhiên đạt.
Schema hiện nhận 0/1/2/unresolved/rỗng, không nhận N/A: nếu cần N/A theo rubric,
ghi ghi chú áp dụng riêng để A+D thống nhất schema/version; không ép N/A thành 2
hoặc sửa evaluator A trong task này.

No-source/timeout/bad JSON vẫn trong roster/mẫu số; không có output không phải
hallucination. Báo fail-safe đúng riêng với brief thành công đạt rubric.

## 4. Đối soát sau khi hai bên đã nộp độc lập

Lưu hai bản gốc có hashes, không ghi đè điểm gốc để làm đẹp agreement.
Tính agreement từng criterion cùng n cặp thực chấm; missing/unresolved báo riêng.
Adjudication có quote/nguồn/lý do và điểm cuối riêng, không tự lấy trung bình.
Chỉ khi đủ bằng chứng mới tổng hợp pass-rate; tool audit hiện không cấp semantic pass.

Lệnh kiểm form hiện có (output mới, roster lấy độc lập từ protocol/suite thực):
```powershell
.venv/Scripts/python.exe -B -X utf8 -m evaluation.brief_reviews --cases <roster.json> --reviews <scoring.csv> --output artifacts/<new-audit>/forms.json
```
Exit2 khi phiếu chưa đủ là báo missing dự kiến, không sửa điểm để đổi exit code.
CLI nhận roster có cases[] hoặc case_plan[]; nếu lấy suite briefs[], trích case_id
theo đầy đủ suite trước, không chỉ chọn các case success.
