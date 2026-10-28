# Playbook development cho SOC Copilot

Nguồn: tài liệu tổng hợp do agent soạn cho task v0.3.0-D của HungND, dựa trên ràng buộc trong shared/policy.v1.yaml và docs/reference/approved-project-definition.txt. Chưa được chuyên gia hoặc giảng viên duyệt. Không phải playbook chung và không dùng để công bố benchmark chính.

## flow-observation

Khi đọc network flow, chỉ mô tả các trường có trong evidence: proto, service, state, dur, spkts, dpkts. Xem protocol, dịch vụ, trạng thái, thời lượng và số packet như quan sát đầu vào. Không suy ra chuỗi tấn công từ một bản ghi. Khi thiếu IP hoặc thời gian gốc, nêu rõ thiếu thông tin và yêu cầu nguồn bổ sung; không tự tạo giá trị.

Đơn vị dur của fixture development chưa được xác nhận; không gọi giá trị này là giây hoặc mili giây. Không giả định có thiết bị/server đã định danh hoặc quyền truy cập log khi input không cung cấp.

### Bước xác minh development

- Nếu thiếu IP hoặc thời gian gốc, yêu cầu người cung cấp dữ liệu bổ sung thông tin đó; chưa xác định thiết bị hay chuỗi thời gian khi chưa có dữ liệu.
- Đối chiếu proto, service, state, dur và số packet chỉ khi trường đó có trong evidence; hỏi lại định nghĩa và đơn vị còn thiếu trước khi diễn giải.

## byte-statistics

Các trường sbytes và dbytes mô tả thống kê byte theo hướng của flow. spkts và dpkts mô tả số packet. Đối chiếu byte và packet để đặt câu hỏi xác minh; không kết luận truyền dữ liệu trái phép chỉ vì số byte lớn hoặc bất cân xứng. Cần ngữ cảnh dịch vụ và bằng chứng bổ sung trước khi xác nhận giả thuyết.

### Bước xác minh development

- Đối chiếu sbytes và dbytes có trong evidence; nếu thiếu thống kê packet hoặc ngữ cảnh dịch vụ, yêu cầu bổ sung trước khi suy luận mục đích lưu lượng.
- Nếu cần đối chiếu log, trước hết yêu cầu xác định thiết bị, khoảng thời gian và quyền truy cập phù hợp; chưa giả định log đã có hoặc có thể truy cập.

## connection-context

Các trường sttl và ct_dst_src_ltm chỉ được diễn giải theo feature schema và đơn vị đã xác nhận. Giá trị TTL hoặc thống kê kết nối không tự chứng minh intrusion. Nếu chưa có định nghĩa/đơn vị đáng tin, chỉ ghi nhận giá trị hiện có và yêu cầu kiểm tra protocol; không đặt ngưỡng phát hiện mới trong brief.

### Bước xác minh development

- Yêu cầu định nghĩa và đơn vị đã xác nhận của sttl hoặc ct_dst_src_ltm trước khi diễn giải các giá trị đang có; chưa dùng chúng để xác nhận xâm nhập.

## prediction-limits

Prediction và score là kết quả từ mô hình, không phải confirmed evidence. Score không mặc nhiên là xác suất hoặc thiệt hại. Priority do application policy quyết định; brief không thay đổi prediction, score hay priority. Not flagged không chứng minh an toàn. Khi ML lỗi hoặc không có score, ghi rõ unscored; không gọi đó là Normal hợp lệ.

### Bước xác minh development

- Đối chiếu prediction, score và priority với kết quả hệ thống cung cấp; nếu ML lỗi hoặc giá trị null, ghi nhận thiếu kết quả và chuyển thông tin lỗi cho người phụ trách ML, không tự sửa cấu hình.

## analyst-verification

Checklist là đề xuất cho người dùng xem xét: xác minh dữ kiện có sẵn, yêu cầu bằng chứng còn thiếu và đối chiếu nguồn được phép. Phân biệt observation, hypothesis và confirmed evidence. Người dùng quyết định acknowledge, false positive, close hoặc escalate; mọi thao tác phải qua ứng dụng và audit. Không tự chặn IP, sửa firewall hoặc thực thi remediation.

### Bước xác minh development

- Trình bày riêng dữ kiện, dự đoán và phần chưa biết để người dùng xem xét; thao tác trạng thái hồ sơ chỉ thực hiện qua ứng dụng có audit và quyền phù hợp.
