# Clip demo SOC Copilot — Gemini thật, từng bước trên UI

**[Xem / tải clip MP4](soc-copilot-step-by-step.mp4)** · [Phụ đề tiếng Việt](captions.vi.vtt) · [Tutorial chạy lại](../TUTORIAL.md) · [Bằng chứng rút gọn](provenance.json)

[![Mở clip demo Gemini thật](cover.jpg)](soc-copilot-step-by-step.mp4)

Clip dài **1 phút 57,25 giây**, MP4/H.264, **1080 × 1216**, có chú thích tiếng Việt trực tiếp trên hình, không có thuyết minh hoặc nhạc. Nếu GitHub không phát trực tiếp, chọn **View raw / Download raw file** ở trang MP4.

Bản này thay clip stub bằng **ML thật, retrieval thật và Gemini thật** (`gemini-3.1-flash-lite`, prompt `dev-brief-v4`). Video mới nằm trên nhánh `fix/gemini-key-config`, bàn giao tại [PR #20](https://github.com/LongSei/SOC/pull/20); nhánh `prototype/e2e` chỉ nhận bản mới sau khi PR được review và merge.

## Kịch bản cho khách hàng

- Xem event JSON không nhãn, nhấn Analyze và theo dõi đủ tám bước.
- Xem ML score 0.9306, policy Medium, alert được lưu trước brief và tài liệu truy xuất.
- Xem kết quả Gemini thành công, callback HTTP 200, summary 4 câu, checklist tương tác và chi tiết alert bằng component của C.
- Đối chiếu event không bị gắn cờ, features rỗng bị chặn trước ML và lịch sử các kết quả.

Các nút duyệt bước chỉ xem kết quả; pipeline tự chạy toàn bộ. Score không tự chứng minh mức độ nguy hiểm hoặc xác suất đã hiệu chỉnh. Corpus/policy vẫn là development; đây là clip minh họa, chưa phải benchmark, human pilot hay nghiệm thu release.

## Mốc trong clip

Mốc hiển thị đến giây, phụ đề VTT giữ thời điểm chính xác.

| Thời điểm | Nội dung |
|---|---|
| 00:00 | SOC COPILOT — Gemini thật · ML thật · Retrieval thật |
| 00:04 | CHUẨN BỊ EVENT — Xem JSON development với 43 features, không có nhãn |
| 00:09 | BẮT ĐẦU ANALYZE — Gửi event qua ML và Gemini thật; chờ kết quả |
| 00:21 | TIẾP NHẬN EVENT — API nhận event với run/event ID xuyên suốt |
| 00:24 | KIỂM TRA DỮ LIỆU — Validate schema trước khi gọi model |
| 00:27 | ML INPUT — Model nhận features, không nhận nhãn ground truth |
| 00:31 | ML OUTPUT — Score 0.9306 từ bundle thật; giữ nguyên model version |
| 00:35 | ĐÁNH GIÁ CẢNH BÁO — Review Required / Medium theo policy development |
| 00:40 | LƯU ALERT TRƯỚC BRIEF — Event, prediction và alert được lưu cùng IDs |
| 00:44 | TRUY XUẤT TÀI LIỆU — Các đoạn playbook được retrieve từ corpus development |
| 00:48 | GEMINI THẬT — Brief được tạo bằng Gemini, prompt dev-brief-v4 |
| 00:53 | MODEL & VERSION — gemini-3.1-flash-lite · status success · prompt v4 |
| 00:57 | CALLBACK VỀ APP — Kết quả được lưu qua HTTP; trạng thái brief chuyển ready |
| 01:01 | TÓM TẮT CHO KHÁCH HÀNG — Tóm tắt ngắn, checklist kiểm tra và nguồn tham chiếu |
| 01:10 | CHECKLIST TƯƠNG TÁC — Người xem đánh dấu từng bước kiểm tra |
| 01:13 | CHI TIẾT ALERT — Alert giữ kết quả ML và liên kết brief đã tạo |
| 01:18 | EVENT ĐỐI CHIẾU — Chọn evt-0001 để kiểm nhánh không bị gắn cờ |
| 01:22 | KHÔNG BỊ GẮN CỜ — ML chạy thật; không tạo alert và không gọi Gemini |
| 01:29 | BỎ QUA GEMINI — Không bị gắn cờ: bước tạo brief được bỏ qua |
| 01:32 | KIỂM SOÁT INPUT — Thử event có features rỗng |
| 01:36 | DỮ LIỆU BỊ TỪ CHỐI — Validation chặn trước ML; không gọi Gemini |
| 01:42 | LỊCH SỬ PHÂN TÍCH — Giữ cả kết quả thành công, bỏ qua và bị từ chối |
| 01:46 | XEM LẠI KẾT QUẢ — Mở lại đúng run đã tạo brief Gemini thành công |
| 01:51 | SOC COPILOT · GEMINI THẬT — Từ event đến brief và checklist để người dùng xem xét |

## Nguồn và kiểm tra

Quay ngày **05/11/2026** trên UI localhost:30113, source commit **`2b400d8`**. Health xác nhận `ml=real`, `retrieval=real`, `llm=gemini`, `llm_configured=true`. Các thao tác và kết quả lấy từ UI thực tế, không thay output bằng kết quả dựng sẵn. Lượt Analyze flagged được quay là một lượt mới, sau đó các bước và lịch sử đọc lại cùng run.

Tab được lấy khung hình khoảng 4 fps, ghép 469 frame và xuất MP4 24 fps; bỏ các khoảng chờ giữa cảnh và thêm chú thích. Thời lượng video không phải latency pipeline. Bước Gemini trong trace thành công mất **3112.637 ms**, callback **13.123 ms**; các số này chỉ thuộc một event development.

| Nhánh | Run / event | Kết quả |
|---|---|---|
| Gemini thành công | `demo-2026-11-05T03-05-17-101Z-c601284e` / `evt-0013` | `brief_ready`, score 0.9306, callback 200 |
| Không bị gắn cờ | `demo-2026-11-05T03-13-12-454Z-b06fd264` / `evt-0001` | Không alert/brief; không gọi Gemini |
| Dữ liệu sai | `demo-2026-11-05T03-13-44-288Z-633878bc` / `demo-invalid-gemini-video` | Features rỗng bị từ chối trước ML/LLM |

**Lịch sử quay:** lượt ngày 04/11 (`demo-2026-11-04T13-14-37-580Z-85dccdc2`) gặp `ERR_LLM_HTTP_503`; alert vẫn được giữ. Sau khi người dùng cho phép riêng đúng một lượt bổ sung, lượt 05/11 thành công và được dùng trong clip này. Hai lượt flagged của phiên quay: **1 thành công / 1 lỗi 503**, không tự retry nhà cung cấp. Kết quả lỗi vẫn nằm trong lịch sử và `provenance.json`; không đưa footage lỗi vào clip giới thiệu. Các lượt kiểm prompt trước đó được ghi riêng tại [handoff summary v4](../../handoffs/v0.1.0/v0.1.0-prototype-summary-v4.md).

MP4 đã được giải mã toàn bộ không lỗi; đã xem frame phần ML, brief Gemini, summary và validation để kiểm chữ/chú thích. Không đưa key, SQLite hoặc raw runtime logs vào gói Git này.

SHA256 MP4: `5822752159dbab576109e56023f0669ca34e51976818e39c256201e051c3d2f1`.
