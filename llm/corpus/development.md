# Playbook development cho SOC Copilot

Nguồn: tài liệu tổng hợp do agent soạn cho task v0.3.0-D của HungND, dựa trên ràng buộc trong shared/policy.v1.yaml và docs/reference/approved-project-definition.txt. Chưa được chuyên gia hoặc giảng viên duyệt. Không phải playbook chung và không dùng để công bố benchmark chính.

## flow-observation

Khi đọc network flow, chỉ mô tả các trường có trong evidence: proto, service, state, dur, spkts, dpkts. Xem protocol, dịch vụ, trạng thái, thời lượng và số packet như quan sát đầu vào. Không suy ra chuỗi tấn công từ một bản ghi. Khi thiếu IP hoặc thời gian gốc, nêu rõ thiếu thông tin và yêu cầu nguồn bổ sung; không tự tạo giá trị.

## byte-statistics

Các trường sbytes và dbytes mô tả thống kê byte theo hướng của flow. spkts và dpkts mô tả số packet. Đối chiếu byte và packet để đặt câu hỏi xác minh; không kết luận truyền dữ liệu trái phép chỉ vì số byte lớn hoặc bất cân xứng. Cần ngữ cảnh dịch vụ và bằng chứng bổ sung trước khi xác nhận giả thuyết.

## connection-context

Các trường sttl và ct_dst_src_ltm chỉ được diễn giải theo feature schema và đơn vị đã xác nhận. Giá trị TTL hoặc thống kê kết nối không tự chứng minh intrusion. Nếu chưa có định nghĩa/đơn vị đáng tin, chỉ ghi nhận giá trị hiện có và yêu cầu kiểm tra protocol; không đặt ngưỡng phát hiện mới trong brief.

## prediction-limits

Prediction và score là kết quả từ mô hình, không phải confirmed evidence. Score không mặc nhiên là xác suất hoặc thiệt hại. Priority do application policy quyết định; brief không thay đổi prediction, score hay priority. Not flagged không chứng minh an toàn. Khi ML lỗi hoặc không có score, ghi rõ unscored; không gọi đó là Normal hợp lệ.

## analyst-verification

Checklist là đề xuất cho người dùng xem xét: xác minh dữ kiện có sẵn, yêu cầu bằng chứng còn thiếu và đối chiếu nguồn được phép. Phân biệt observation, hypothesis và confirmed evidence. Người dùng quyết định acknowledge, false positive, close hoặc escalate; mọi thao tác phải qua ứng dụng và audit. Không tự chặn IP, sửa firewall hoặc thực thi remediation.
