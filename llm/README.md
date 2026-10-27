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

Chưa có worker generation, retrieval, Gemini adapter hoặc harness. Kiểm tra trường nhãn không bảo đảm phát hiện ground truth bị giấu trong văn bản; vẫn cần allowlist/protocol chung và review evidence.

Thiết kế tiếp theo: adapter nhận job → core xử lý job → adapter gửi kết quả; core không phụ thuộc queue hoặc database của C.
