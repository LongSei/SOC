# Chấm lại offline bằng guard v2 (phát lại, không gọi API)

Khai báo trước: `llm/lab/generation-guard.v2.json`. Variant R0, 30 event.

Kiểm tra phát lại: v1 tái tạo đúng kết quả gốc = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Loại theo lý do |
|---|---|---|---|---|
| v1 | 194 | 183 | 0.9433 | {"hypothesis_not_hedged": 3, "invented_number": 4, "quote_not_substring": 1, "remediation_executed": 1, "short_quote": 2} |
| v2 | 194 | 190 | 0.9794 | {"quote_not_substring": 1, "remediation_executed": 1, "short_quote": 2} |

| Event | Mục | Lý do v1 | Kết quả v2 | Nội dung |
|---|---|---|---|---|
| evt-00876 | hypotheses | hypothesis_not_hedged | giữ lại | There is a possibility that the activity represents a vulnerability scan attempting to identify exploitable configurations or services. |
| evt-00879 | recommended_checks | quote_not_substring | quote_not_substring | Rà soát lại các log tường lửa và hệ thống phát hiện xâm nhập để đối chiếu với các mẫu lưu lượng bất thường hoặc quét cổng liên tục. |
| evt-00487 | hypotheses | hypothesis_not_hedged | giữ lại | There is a possibility of active reconnaissance where an adversary probes infrastructure via network traffic to gather target information. |
| evt-00487 | recommended_checks | short_quote | short_quote | Analyze the HTTP request structure for anomalous syntax or patterns that do not conform to standard web traffic. |
| evt-00465 | observations | invented_number | giữ lại | Lượng dữ liệu gửi đi (sbytes: 17671) vượt ngưỡng phân vị 90, cho thấy hoạt động truyền tải dữ liệu dung lượng lớn. |
| evt-00970 | observations | invented_number | giữ lại | Tải gửi từ nguồn (sload) đạt 200,000,000.0, nằm trong nhóm percentile >p90, vượt xa mức thông thường. |
| evt-00165 | observations | short_quote | short_quote | Giá trị ttl của gói tin gửi đi (sttl=62) và gói tin nhận về (dttl=252) nằm ngoài các mốc phân vị quan sát được, cho thấy dấu hiệu bất thường về cấu trúc định tuyến. |
| evt-00843 | observations | invented_number | giữ lại | Tốc độ tải lên từ nguồn (sload) ở mức rất cao vượt ngưỡng phân vị 90, trong khi chỉ số TTL ở mức 254 là một điểm bất thường. |
| evt-00634 | hypotheses | hypothesis_not_hedged | giữ lại | There is a possibility that this traffic represents automated scanning activity originating from the source host. |
| evt-00851 | observations | invented_number | giữ lại | Phát hiện lưu lượng tải lên đáng kể với kích thước gói tin gửi đi vượt ngưỡng phân vị 90 (sbytes: 301397). |
| evt-00035 | recommended_checks | remediation_executed | remediation_executed | Kiểm tra log xác thực của máy chủ FTP để xác định danh tính người dùng và các lệnh đã thực thi sau khi đăng nhập. |
