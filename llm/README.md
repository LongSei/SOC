# Component D — triển khai theo chặng

Task: `v0.3.0-D`; assignee: `HungND`; reviewer dự kiến: C. Dùng Gemini `gemini-3.1-flash-lite` và corpus development. Chặng 3 đã có một case gọi Gemini thật thành công; chưa tích hợp callback/dashboard hoặc đạt rubric pilot.

## Đặt API key local

Mở `.env` tại root repo, điền key sau `GEMINI_API_KEY=` rồi lưu. File này được Git bỏ qua. `llm/.env.example` chỉ là mẫu trống, không đặt key thật vào file mẫu.

```dotenv
GEMINI_API_KEY=YOUR_LOCAL_KEY
GEMINI_MODEL=gemini-3.1-flash-lite
```

Model ID đối chiếu tại https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite . `Settings.load()` đọc `.env` root bằng python-dotenv, ưu tiên biến môi trường nếu có. Không gửi key qua chat hoặc in vào log.

## Chặng 1: đầu vào

`input_validation.py` dùng BriefJob của C, chặn trường nhãn lồng nhau, ID rỗng/không khớp và JSON NaN/Infinity. Không sửa payload, không ghi application state.

Fixture `tests/llm/fixtures/brief_job.dev.json` là dữ liệu tổng hợp development, không phải benchmark UNSW. ID fixture chưa được đăng ký tại C, không gửi trực tiếp callback bằng ID này.

Chạy từ root với môi trường có Pydantic v2 và pytest:

```powershell
python -m pytest tests/llm -q -p no:cacheprovider
```

Chưa có harness. Kiểm tra trường nhãn không bảo đảm phát hiện ground truth bị giấu trong văn bản; vẫn cần allowlist/protocol chung và review evidence.

Thiết kế tiếp theo: adapter nhận job → core xử lý job → adapter gửi kết quả; core không phụ thuộc queue hoặc database của C.

## Chặng 2: corpus development và retrieval

`corpus/development.md` là tài liệu development do agent soạn theo ràng buộc repo cho task của HungND; chưa được human review, không giả là playbook chung. Mỗi heading cấp 2 là một đoạn có source ID. SHA256 nội dung tạo corpus version; index version mô tả thuật toán.

`retrieval.py` tìm đoạn bằng số token trùng, sắp xếp ổn định theo source ID khi hòa điểm. Điểm không phải confidence/xác suất. Truy vấn từ job hiện chỉ dùng tên feature; đây là baseline đơn giản, chưa hiểu ý nghĩa hoặc mức bất thường của giá trị. Không có token trùng trả danh sách rỗng; caller phải xử lý thiếu nguồn. File thiếu là lỗi cấu hình rõ ràng.

```powershell
python -m llm.retrieval --job tests/llm/fixtures/brief_job.dev.json --k 3
```

Lệnh chạy local, không đọc API key hoặc gọi Gemini. Output có text nguồn, ID, score và version. Test byte-query chỉ là kiểm tra hành vi development, không phải Hit@k benchmark; DEC03/playbook/query chung vẫn còn thiếu. Các passage truy xuất không tự bảo đảm đủ mọi chỉ dẫn an toàn: bước prompt phải có instructions bất biến riêng.

## Chặng 3: generation và core worker

Dependencies trực tiếp trong `llm/requirements.txt`; môi trường hiện có Pydantic v2 và python-dotenv. Không cài vào Python hệ thống; nếu cần setup mới, dùng venv và requirements của D cùng dependencies backend C.

`BriefWorker.process(job)` validate → retrieval → prompt → generator → validate JSON/citation → BriefResult. Không gọi callback hoặc ghi state C. `Generator` là interface có thể thay bằng fake trong tests; Gemini adapter gọi REST `generateContent` bằng urllib chuẩn Python.

```powershell
python -X utf8 -m llm.worker --job tests/llm/fixtures/brief_job.dev.json --env-file llm/.env --output artifacts/runs/stage3-gemini-brief.json
```

Lệnh trên gọi API thật khi có key. Default 30 giây timeout cho mỗi request, 0 retries và tối đa 2048 output tokens. Cấu hình qua `D_LLM_TIMEOUT_SECONDS`, `D_LLM_MAX_RETRIES`, `D_LLM_MAX_OUTPUT_TOKENS`; retry tối đa 2, chỉ lỗi transport/HTTP tạm thời. Timeout là timeout I/O của urllib, không phải hard deadline toàn job. Timeout không chứng minh provider đã hủy generation; retry có thể phát sinh thêm chi phí.

Không có passage thì trả failure mà không gọi model. Input prompt giới hạn 60.000 bytes; response giới hạn 1 MB. Output bị cắt, blocked hoặc sai schema/citation trả failure rõ. Mỗi checklist phải chứa `[source_id]`; nguồn khai báo phải khớp nguồn dùng và thuộc tập retrieval. Điều này không chứng minh grounding ngữ nghĩa hoặc chặn mọi hallucination/injection: cần pilot/human review.

ID/version do code gắn, model chỉ trả summary/checklist/uncertainty/source_references. Extra fields (ví dụ priority) bị reject. Chưa có validator ngữ nghĩa chứng minh summary không diễn giải sai score hoặc bịa dữ kiện; prompt và review vẫn cần thiết. Không log key hoặc HTTP response body.

`--env-file` chọn file cấu hình; không truyền thì đọc `.env` root. Ví dụ trên dùng `llm/.env` local của HungND; file này được Git bỏ qua. Không đưa giá trị key vào command line.

API reference: https://ai.google.dev/api/generate-content ; structured output: https://ai.google.dev/gemini-api/docs/structured-output . Một run thật đã trả success và giữ đúng ID/citation; JSON/evidence ở artifacts local. Review sơ bộ: dữ kiện fixture khớp, có uncertainty, chưa trình bày ML output và chưa nêu giới hạn corpus development. Đây chưa phải rubric pass hoặc human pilot; không dùng unit tests thay real run.
