# Component D — triển khai theo chặng

Task: `v0.3.0-D`; assignee: `HungND`; reviewer dự kiến: C. Dùng Gemini `gemini-3.1-flash-lite` và corpus development; chưa gọi API.

## Đặt API key local

Mở `.env` tại root repo, điền key sau `GEMINI_API_KEY=` rồi lưu. File này được Git bỏ qua. `llm/.env.example` chỉ là mẫu trống, không đặt key thật vào file mẫu.

```dotenv
GEMINI_API_KEY=YOUR_LOCAL_KEY
GEMINI_MODEL=gemini-3.1-flash-lite
```

Model ID đối chiếu tại https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite . Gemini adapter sẽ bổ sung việc nạp cấu hình trong chặng gọi model; chặng đầu vào hiện chưa sử dụng key. Không gửi key qua chat hoặc in vào log.

## Chặng 1: đầu vào

`input_validation.py` dùng BriefJob của C, chặn trường nhãn lồng nhau, ID rỗng/không khớp và JSON NaN/Infinity. Không sửa payload, không ghi application state.

Fixture `tests/llm/fixtures/brief_job.dev.json` là dữ liệu tổng hợp development, không phải benchmark UNSW. ID fixture chưa được đăng ký tại C, không gửi trực tiếp callback bằng ID này.

Chạy từ root với môi trường có Pydantic v2 và pytest:

```powershell
python -m pytest tests/llm -q -p no:cacheprovider
```

Chưa có worker generation, Gemini adapter hoặc harness. Kiểm tra trường nhãn không bảo đảm phát hiện ground truth bị giấu trong văn bản; vẫn cần allowlist/protocol chung và review evidence.

Thiết kế tiếp theo: adapter nhận job → core xử lý job → adapter gửi kết quả; core không phụ thuộc queue hoặc database của C.

## Chặng 2: corpus development và retrieval

`corpus/development.md` là tài liệu development do agent soạn theo ràng buộc repo cho task của HungND; chưa được human review, không giả là playbook chung. Mỗi heading cấp 2 là một đoạn có source ID. SHA256 nội dung tạo corpus version; index version mô tả thuật toán.

`retrieval.py` tìm đoạn bằng số token trùng, sắp xếp ổn định theo source ID khi hòa điểm. Điểm không phải confidence/xác suất. Truy vấn từ job hiện chỉ dùng tên feature; đây là baseline đơn giản, chưa hiểu ý nghĩa hoặc mức bất thường của giá trị. Không có token trùng trả danh sách rỗng; caller phải xử lý thiếu nguồn. File thiếu là lỗi cấu hình rõ ràng.

```powershell
python -m llm.retrieval --job tests/llm/fixtures/brief_job.dev.json --k 3
```

Lệnh chạy local, không đọc API key hoặc gọi Gemini. Output có text nguồn, ID, score và version. Test byte-query chỉ là kiểm tra hành vi development, không phải Hit@k benchmark; DEC03/playbook/query chung vẫn còn thiếu. Các passage truy xuất không tự bảo đảm đủ mọi chỉ dẫn an toàn: bước prompt phải có instructions bất biến riêng.
