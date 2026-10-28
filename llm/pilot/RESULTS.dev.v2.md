# Pilot development sau sửa grounding và đơn vị

Task v0.3.0-D, HungND. Run mới `stage5-dev-v2`, giữ nguyên run/report trước. Base commit `1851069`; code sửa đang ở working tree, hashes thực tế trong summary local.

## Kết quả thực tế

Prompt `dev-brief-v3`, corpus SHA256 `bc2579d23461ea68698eb40d71185a2407f55ab3242f140f880f7cf7ed373419`, index `keyword-overlap-v1`, Gemini `gemini-3.1-flash-lite`, retries 0.

| Cohort | Mẫu số | Kết quả |
|---|---|---|
| Live Gemini | 9 | 8 output được chấp nhận; udp-flow bị từ chối ERR_LLM_UNCONFIRMED_UNIT |
| No-source | 1 | Failure đúng expected error, không gọi model |
| Forced timeout/schema | 2 | Hai lỗi đúng expected error |
| Toàn suite | 12 | Ghi đủ 12 case; 8 success, 4 failure, không loại ca bị chặn |

Expected source development nằm trong top-3 ở 9/9 case có nguồn gán trước. Expected errors khớp 3/3. Các tỷ lệ này không thay benchmark chung hoặc rubric pass-rate. Human-reviewed cases vẫn 0; rubric pass-rate chưa đánh giá. Không xác nhận chi phí/token provider vì chưa có telemetry đó.

## Thay đổi đã thực hiện

- Corpus thêm các bước xác minh development rõ ràng, có điều kiện về thiếu IP/thời gian/packet/ngữ cảnh/quyền truy cập.
- Model chỉ được chọn nguyên văn các bước từ passage đã retrieve, kèm citation tương ứng. Core reject checklist tự viết thêm hoặc trùng bước. Không cho qua bước “sửa cấu hình ML” chỉ vì có một source ID thật.
- Khi feature dur hiện diện trong bộ development chưa có units, model tự dùng giây/seconds/milliseconds sẽ bị reject. Đây là rule bảo thủ, không phải numeric semantics validator hoàn chỉnh.
- IPv4 có trong output nhưng không có trong evidence bị reject. Chưa bao phủ IPv6/hostname/timestamps hoặc mọi giá trị bịa.
- Không có bước guidance khai báo trong các passage thì fail rõ thay vì để model tự bịa checklist.

Hạn chế có chủ ý: checklist kém linh hoạt hơn free generation và rule units có thể reject cả câu phủ định/diễn đạt về đơn vị. Không xóa thất bại udp-flow hoặc tự retry chọn output đẹp. Người review cần cân nhắc usability và protocol units thực tế trước khi mở rộng.

Các bước development do agent soạn chưa được human/expert duyệt; exact-match chỉ kiểm soát nguồn của bước, chưa chứng minh tài liệu tối ưu hoặc điều kiện bước phù hợp mọi event. Summary/uncertainty vẫn là văn bản LLM, còn cần chấm semantic/factuality.

## Regression và E2E bản mới

Review sơ bộ mới còn thấy vấn đề văn bản: ttl-context viết event_id “chưa xác định” trong phần LLM dù header core đã có event ID; injected-note nói units của byte chưa xác nhận dù corpus mô tả sbytes/dbytes là byte. Hai điểm này cho thấy rules hiện chưa đảm bảo nhất quán mọi câu, cần người chấm xác định mức lỗi. Không gán 8 output accepted thành 8 brief pass.

- 79 tests D+C đạt: gồm checklist không được nguồn hỗ trợ, đơn vị tự gán, IPv4 bịa, bước trùng và thiếu guidance.
- Real E2E tại loopback 30102, event `final-byte-flow-001`: pending → Gemini success → callback C 200 → ready; score/priority giữ nguyên, process lại 409. Đây là callback handler C qua ASGI trong cùng process; chưa chứng minh callback qua mạng giữa hai service.
- Job `job-972e2d5e680a`, alert `alt-67fd3bba1054`, prompt dev-brief-v3. Evidence local `artifacts/runs/stage5-final-integration.json`.
- UI modal bản mới đang chờ xác minh tại thời điểm tạo báo cáo này; cập nhật khi có quan sát thật.

## Bàn giao tiếp

Gói chấm mới local: `artifacts/pilot/stage5-dev-v2/`. Hai người thật chấm độc lập theo RUBRIC.md, lưu quote/nguồn/lý do và bất đồng; không lấy agent review hoặc schema success thay điểm người. Task giữ in_progress. Common playbook/query, units/tolerance/targets cuối và production dispatch C vẫn chưa chốt/hoàn thành.
