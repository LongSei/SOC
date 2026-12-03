# Smoke model mới — dừng sau HTTP503, ngày 30/11/2026

Task v0.3.0-D / #33; source commit3e4b873, branch v0.3/d-new-model-validation.
Người dùng xác nhận ngân sách mới tối đa10 request:1smoke trước, nếu thành công
mới dùng tối đa9request còn lại. Không retry/judge. Runtime không đổi; key/model
do người dùng đổi trong file local được Git ignore.

## Actual result

- Model cấu hình: gemini-3.8-flash.
- Đã thực hiện1HTTP attempt, provider trả503, error.status=UNAVAILABLE.
- Provider báo model đang có nhu cầu cao, đề nghị thử lại sau.
- Adapter trả ERR_LLM_HTTP_503, smoke_success=false; không có brief generation mới.
- Đã dừng, không retry, không thực hiện9request tiếp theo. Budget đã dùng1/10, còn9.
- Trong roster12cases development dự kiến, chỉ flow-1 được smoke;11case chưa chạy.
  Đây là connectivity smoke thất bại, không phải full evaluation và không tính quality rate.
- Không có usage/modelVersion từ generation thành công; không suy ra token cost/invoice,
  không kết luận key/model sai hoặc khả dụng hoàn toàn chỉ từ lỗi này.

## Evidence và giới hạn

authorization/receipt/http-ledger được lưu rút gọn trong smoke-evidence.json;
hashes local result/driver/config-source code nằm trong verification.json.
Không publish key, header, body request, raw features hoặc secret .env.
Recording wrapper có thể để file candidate rỗng khi request lỗi; không coi là output.
Không tạo packet human review mới từ failed smoke. Packet của lượt10request model
gemini-3.1-flash-lite trong PR#69 vẫn giữ nguyên và là tập chấm riêng.

Candidate chưa A/C review; không freeze/release/done/đóng #33.
Metadata/checksums có kết quả riêng, không thay phép gọi provider đang thất bại.

## Bước tiếp

Chờ provider hồi phục. Khi người dùng yêu cầu thử lại, đối soát9request còn lại
trước gọi; không reset thành10 hoặc tự đổi model/key. Một lượt manual retry mới
khác retry tự động trong adapter, vẫn phải ghi ngân sách/case/run mới.
Nếu muốn đổi model khác, cập nhật config local rồi chốt phạm vi chạy, giữ reports riêng.
Trong lúc chờ có thể sửa regression offline hoặc chấm packet đã có; không cần API.
