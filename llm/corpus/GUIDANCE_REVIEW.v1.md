# Sáu bước checklist cần review — corpus PDF v1

Task `v0.3.0-D`. Bản nháp do Codex đối chiếu với nguồn người dùng cung cấp ngày
05/11/2026; **chưa có người review xác nhận**. Không ghi human-approved bằng kết quả
trích xuất/hash hoặc agent review. Các mục này nằm trong `sources.v1.json` với
`reviewed: false`, chưa được gửi vào prompt làm bước được duyệt.

Đọc điều kiện và hướng dẫn, đối chiếu trang nguồn. Nếu đồng ý, ghi tên người thực sự
review vào metadata; nếu sửa, giữ ý nghĩa nguồn và giới hạn inference của dự án.
Số trang dưới đây là **PDF page vật lý**, không phải số trang in; NIST page 33 là
trang in 25, page 34 là trang in 26, page 37 là trang in 29.

| ID / nguồn | Điều kiện | Hướng dẫn đề xuất |
|---|---|---|
| `deconflict-authorized-activity` — CISA PDF p10, Detection & Analysis | Có quyền và thông tin quản trị liên quan; nếu thiếu phải yêu cầu bổ sung | Đối chiếu lịch thay đổi và hoạt động quản trị được phép trước khi kết luận hoạt động đáng ngờ là sự cố. |
| `preserve-investigation-evidence` — CISA PDF p10, Collect and Preserve Data | Chỉ thu thập dữ liệu được phép và có sẵn; ghi rõ dữ liệu còn thiếu | Lưu input và bằng chứng theo quy trình lưu giữ của nhóm; không thay nội dung hoặc nguồn gốc bằng chứng. |
| `document-findings-timeline` — CISA PDF p11, Correlate Events and Document Timeline | Có mốc thời gian nguồn đáng tin; nếu chưa có phải ghi thiếu dữ kiện | Ghi phát hiện và bước xác minh vào timeline; phân biệt thời gian nguồn, replay và thời gian xử lý. Phân biệt replay là ràng buộc bổ sung của repo, không phải câu trích CISA. |
| `retain-uncertainty` — NIST PDF p33, DE.AE | Mới có anomaly hoặc model gắn cờ | Đối chiếu ngữ cảnh và evidence trước khi kết luận; phân biệt observation/hypothesis/confirmed evidence. Score không phải xác nhận intrusion. |
| `authorized-record-access` — NIST PDF p37, RS.AN-06 | Theo chính sách lưu giữ/phân quyền; không mặc định có quyền đọc hệ thống khác | Lưu hồ sơ đúng vị trí được phép, giới hạn truy cập; không công khai log nhạy cảm. |
| `validate-incident-criteria` — NIST PDF p34, DE.AE-08 | Có tiêu chí sự cố phù hợp; nếu chưa có phải yêu cầu review | Đối chiếu tiêu chí và known false positives; chuyển người có thẩm quyền quyết định, không để D đổi priority. |

Quote nguyên văn nằm trong manifest để kiểm exact source span. Các hướng dẫn tiếng
Việt là diễn giải có điều kiện, không giả làm bản dịch chính thức của nhà xuất bản.
CISA hướng tới FCEB; demo không tự báo cáo cho CISA hoặc áp dụng nghĩa vụ pháp lý
của cơ quan liên bang Mỹ. NIST priority trong bảng là priority của CSF element,
không phải alert priority.

Zeek không có bước checklist được đề xuất: dùng làm field reference riêng. Chưa có
mapping được duyệt từ UNSW sang Zeek; không mượn IP/time/numbers trong ví dụ tài liệu
để điền Event. Các bản PDF và trang render nằm local, không commit vào Git.

## Trạng thái snapshot v1 trước review

- Nguồn: 3 PDF, 101 trang có text, 122 chunks, hash snapshot được pin.
- Đã đối chiếu trực quan 9 trang: CISA 10/11/12, NIST 33/34/37, Zeek 1/7/10.
- CISA hai cột/NIST dạng bảng: text không có cấu trúc bảng đầy đủ; source viewer
  phải cho mở PDF gốc. Zeek có code clipping ngay trong print PDF nguồn.
- Retrieval development có report thật nhưng abstention ngoài phạm vi chưa đạt.
- Chưa có human sign-off, live Gemini v6, semantic rubric hoặc E2E C trên corpus này.
# Cập nhật review ngày 05/11/2026

Người dùng xác nhận **LongSei** là reviewer của sáu bước bên trên. Đã ghi nhận ở
`sources.reviewed.v1.json`; manifest `sources.v1.json` giữ nguyên làm snapshot cũ.
Xác nhận này áp dụng cho guidance, không phải điểm human rubric của actual briefs.
