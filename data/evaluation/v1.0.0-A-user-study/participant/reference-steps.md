# Tài liệu nền cho người tham gia: các bước xác minh

Bản chép nguyên văn các bước xác minh trong `llm/corpus/development.md` (playbook development, chưa được chuyên gia duyệt).
Hai điều kiện A và B đọc cùng bản này. Khi trả lời, ghi mã bước (ví dụ `FO-1`) và trường event làm điều kiện.

| Mã | Mục | Bước xác minh (nguyên văn) |
|---|---|---|
| FO-1 | flow-observation | Nếu thiếu IP hoặc thời gian gốc, yêu cầu người cung cấp dữ liệu bổ sung thông tin đó; chưa xác định thiết bị hay chuỗi thời gian khi chưa có dữ liệu. |
| FO-2 | flow-observation | Đối chiếu proto, service, state, dur và số packet chỉ khi trường đó có trong evidence; hỏi lại định nghĩa và đơn vị còn thiếu trước khi diễn giải. |
| BS-1 | byte-statistics | Đối chiếu sbytes và dbytes có trong evidence; nếu thiếu thống kê packet hoặc ngữ cảnh dịch vụ, yêu cầu bổ sung trước khi suy luận mục đích lưu lượng. |
| BS-2 | byte-statistics | Nếu cần đối chiếu log, trước hết yêu cầu xác định thiết bị, khoảng thời gian và quyền truy cập phù hợp; chưa giả định log đã có hoặc có thể truy cập. |
| CC-1 | connection-context | Yêu cầu định nghĩa và đơn vị đã xác nhận của sttl hoặc ct_dst_src_ltm trước khi diễn giải các giá trị đang có; chưa dùng chúng để xác nhận xâm nhập. |
| PL-1 | prediction-limits | Đối chiếu prediction, score và priority với kết quả hệ thống cung cấp; nếu ML lỗi hoặc giá trị null, ghi nhận thiếu kết quả và chuyển thông tin lỗi cho người phụ trách ML, không tự sửa cấu hình. |
| AV-1 | analyst-verification | Trình bày riêng dữ kiện, dự đoán và phần chưa biết để người dùng xem xét; thao tác trạng thái hồ sơ chỉ thực hiện qua ứng dụng có audit và quyền phù hợp. |

Đoạn mô tả của từng mục (đọc khi cần):

- flow-observation: chỉ mô tả các trường có trong evidence (proto, service, state, dur, spkts, dpkts). Không suy ra chuỗi
  tấn công từ một bản ghi. Khi thiếu IP hoặc thời gian gốc, nêu rõ thiếu thông tin. Đơn vị của dur chưa được xác nhận.
- byte-statistics: sbytes/dbytes là thống kê byte theo hướng; không kết luận truyền dữ liệu trái phép chỉ vì byte lớn
  hoặc bất cân xứng.
- connection-context: giá trị TTL hoặc thống kê kết nối không tự chứng minh xâm nhập.
- prediction-limits: prediction và score là kết quả từ mô hình, không phải bằng chứng đã xác nhận. Score không mặc nhiên
  là xác suất hoặc thiệt hại. Priority do policy của ứng dụng quyết định. Not flagged không chứng minh an toàn. Khi ML lỗi
  hoặc không có score thì ghi Unscored.
- analyst-verification: phân biệt quan sát, giả thuyết và bằng chứng đã xác nhận. Không tự chặn IP, sửa firewall hoặc
  thực thi biện pháp xử lý.
