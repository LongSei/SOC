# Chấm lại offline bằng guard v2 (phát lại, không gọi API)

Khai báo trước: `llm/lab/generation-guard.v2.json`. Variant R9, 30 event.

Kiểm tra phát lại: v1 tái tạo đúng kết quả gốc = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Loại theo lý do |
|---|---|---|---|---|
| v1 | 190 | 173 | 0.9105 | {"hypothesis_not_hedged": 1, "invented_number": 6, "quote_not_substring": 5, "remediation_executed": 1, "short_quote": 4} |
| v2 | 190 | 181 | 0.9526 | {"quote_not_substring": 5, "short_quote": 4} |

| Event | Mục | Lý do v1 | Kết quả v2 | Nội dung |
|---|---|---|---|---|
| evt-00876 | observations | invented_number | giữ lại | Các giá trị sttl (254) và dttl (252) nằm ngoài phạm vi phân phối huấn luyện thông thường (p10-p90 đều là 31 và 29 tương ứng), gợi ý về khả năng khác biệt về độ dài đường truyền hoặc gói tin được chế tạo. |
| evt-00876 | recommended_checks | quote_not_substring | quote_not_substring | Xem xét cấu hình tường lửa để giới hạn các kết nối không xác định nếu xác định được đây là nguồn gây nhiễu hoặc tấn công. |
| evt-00879 | recommended_checks | quote_not_substring | quote_not_substring | Kiểm tra nhật ký hệ thống tại đích để xác định tiến trình nào đang phản hồi các kết nối TCP trên cổng 179. |
| evt-00487 | observations | invented_number | giữ lại | Giá trị Destination to source TTL (dttl) là 252 và Source to destination TTL (sttl) là 62, cả hai đều nằm ngoài các giá trị phổ biến trong tập huấn luyện (thường là 29). |
| evt-00487 | recommended_checks | quote_not_substring | quote_not_substring | Đánh giá các quy tắc lọc lưu lượng trên Firewall và WAF để đảm bảo các kết nối HTTP/S đang được kiểm soát chặt chẽ. |
| evt-00971 | observations | short_quote | short_quote | The connection is categorized as a single_packet_probe with no response from the target host. |
| evt-00859 | recommended_checks | quote_not_substring | quote_not_substring | Xem xét áp dụng các quy tắc lọc lưu lượng dựa trên giao thức để chặn các hành vi quét cổng không cần thiết trên hệ thống mục tiêu. |
| evt-00966 | observations | invented_number | giữ lại | Giá trị dttl là 252, nằm ngoài dải phân phối thông thường (p10-p90 là 29) trong tập dữ liệu huấn luyện. |
| evt-00554 | observations | invented_number | giữ lại | Giá trị dttl (Destination to source time to live) là 252, nằm ngoài dải phân vị thường thấy trong tập dữ liệu huấn luyện (p10-p90 là 29). |
| evt-00554 | recommended_checks | short_quote | short_quote | Kiểm tra nhật ký máy chủ web để xác định nội dung phản hồi có kích thước 1724 bytes và kiểm tra các yêu cầu HTTP liên quan. |
| evt-00554 | recommended_checks | quote_not_substring | quote_not_substring | Xem xét cấu hình tường lửa ứng dụng web (WAF) để lọc các yêu cầu HTTP bất thường hoặc nỗ lực khai thác. |
| evt-00918 | observations | invented_number | giữ lại | Tỷ lệ tải từ nguồn (sload) đạt 100,000,000.0, nằm trong nhóm cao hơn phân vị p90 so với dữ liệu huấn luyện. |
| evt-00970 | observations | short_quote | short_quote | The packet count and duration are very low, identifying this as a single-packet probe or a short flow. |
| evt-00843 | observations | invented_number | giữ lại | Tải gửi từ nguồn (sload = 266666656.0) vượt ngưỡng phân vị thứ 90, cho thấy lưu lượng gửi đi bất thường từ nguồn này. |
| evt-00843 | recommended_checks | remediation_executed | giữ lại | Kiểm tra phân đoạn mạng để đảm bảo các hệ thống quan trọng đã được cô lập khỏi các kết nối không xác định. |
| evt-00827 | hypotheses | hypothesis_not_hedged | giữ lại | There is a possibility of a scanning operation targeting IP blocks to identify accessible network services. |
| evt-00368 | recommended_checks | short_quote | short_quote | Kiểm tra log truy cập HTTP để tìm kiếm các yêu cầu bất thường hoặc dấu hiệu khai thác dịch vụ công khai. |
