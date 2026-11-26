# Clip demo SOC Copilot — từng bước trên UI

**[Xem / tải clip MP4](soc-copilot-step-by-step.mp4)** · [Phụ đề tiếng Việt](captions.vi.vtt) · [Tutorial chạy lại](../TUTORIAL.md)

[![Mở clip demo SOC Copilot](cover.jpg)](soc-copilot-step-by-step.mp4)

Clip dài **2 phút 12,5 giây**, MP4/H.264, 1080 × 1600, có chú thích tiếng Việt trực tiếp trên hình, **không có thuyết minh hoặc nhạc**. Nếu GitHub không phát trực tiếp, chọn **View raw / Download raw file** ở trang MP4 rồi mở bằng trình duyệt hoặc trình phát video.

## Kịch bản cho khách hàng

- Chọn event / xem JSON và nhấn Analyze.
- Xem đủ tám bước: tiếp nhận, validation, ML, policy, lưu alert, retrieval, tạo brief, callback/lưu kết quả.
- Mở summary, checklist, nguồn tham chiếu và chi tiết alert bằng component của C.
- Đối chiếu event không bị gắn cờ, JSON sai bị chặn trước ML và lịch sử đủ các nhánh.

**ML và retrieval chạy thật; brief dùng stub được ghi nhãn.** Score không tự chứng minh mức độ nguy hiểm hoặc xác suất đã hiệu chỉnh. Không phải demo Gemini thật, benchmark hoặc nghiệm thu release. Các nút duyệt bước chỉ xem kết quả; pipeline tự chạy toàn bộ.

## Mốc trong clip

| Thời điểm | Nội dung |
|---|---|
| 00:00 | BẮT ĐẦU — Chọn event mẫu, không cần terminal |
| 00:05 | INPUT — Mở event JSON và kiểm tra 43 features |
| 00:11 | ANALYZE — Gửi event vào pipeline thật |
| 00:18 | TIẾP NHẬN — Event đi vào API ingestion của C |
| 00:23 | VALIDATION — Kiểm tra schema trước khi gọi model |
| 00:28 | VALIDATION OUTPUT — Event hợp lệ được chuyển sang ML |
| 00:33 | ML INPUT — Model nhận features của event, không có nhãn |
| 00:38 | ML OUTPUT — Prediction = 1, score = 0.9306, giữ đúng IDs |
| 00:45 | POLICY — Review Required / Medium theo policy development |
| 00:51 | LƯU TRỮ — Alert được lưu trước khi tạo brief |
| 00:57 | RETRIEVAL — Tìm passages thật từ corpus development |
| 01:04 | BRIEF — Tạo và kiểm tra brief giả lập, chưa gọi Gemini |
| 01:10 | CALLBACK — Kết quả brief được gửi về và lưu vào alert |
| 01:16 | INCIDENT BRIEF — Summary, checklist và nguồn tham chiếu |
| 01:24 | CHI TIẾT ALERT — Kiểm tra flow và IDs trong giao diện C |
| 01:30 | ĐỐI CHIẾU — Analyze evt-0001: không bị gắn cờ |
| 01:37 | BỎ QUA BRIEF — Không tạo alert, không gọi generator |
| 01:41 | KIỂM SOÁT INPUT — Thử JSON thiếu features bắt buộc |
| 01:47 | VALIDATION ERROR — Dữ liệu bị từ chối trước khi gọi ML |
| 01:54 | LỊCH SỬ — Giữ cả cảnh báo, Not flagged và ca bị từ chối |
| 02:00 | XEM LẠI — Mở lại phiên phân tích theo đúng run / event |
| 02:06 | SOC COPILOT — ML & retrieval thật · Brief giả lập có gắn nhãn |

## Nguồn và kiểm tra

Quay ngày 31/10/2026 trên UI localhost:30110, source workspace `45b0dd2` của nhánh `prototype/e2e`; health xác nhận `ml=real`, `retrieval=real`, `llm=stub`. Các màn hình/kết quả lấy từ thao tác UI thực tế; khoảng chờ giữa các phần ghi hình được bỏ, chú thích được thêm sau. Tab được lấy khung hình khoảng 4 fps và xuất MP4 24 fps; thời lượng clip không phải latency pipeline.

- Flagged: `demo-2026-10-31T11-25-46-702Z-d47594c2` / `evt-0013`, score 0.9306, brief ready.
- Not flagged: `demo-2026-10-31T11-28-17-768Z-cefb5976` / `evt-0001`, không alert/brief.
- Invalid: `demo-2026-10-31T11-28-40-491Z-5109ae70` / `demo-invalid-video`, rejected trước ML.
- MP4 đã giải mã kiểm tra toàn bộ không lỗi; đã xem lại frame phần ML, brief và invalid để kiểm chữ/chú thích. Không đưa khóa, SQLite hoặc raw runtime logs vào video/gói này.

SHA256 MP4: `bfc7a390872466fa89a3f66ea2855dc96b02b6c5fc809cbcb6fcefe99e7bb8f6`.
