# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 30 event; guard gốc v1.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v1 | 190 | 173 | 0.9105 | 0/0 | {"hypothesis_not_hedged": 1, "invented_number": 6, "quote_not_substring": 5, "remediation_executed": 1, "short_quote": 4} |
| v2 | 190 | 181 | 0.9526 | 0/0 | {"quote_not_substring": 5, "short_quote": 4} |
| v3 | 190 | 165 | 0.8684 | 0/0 | {"feature_card_mismatch": 16, "quote_not_substring": 5, "short_quote": 4} |
| v4 | 190 | 162 | 0.8526 | 0/0 | {"feature_card_mismatch": 16, "number_feature_mismatch": 2, "quote_not_substring": 5, "remediation_command": 1, "short_quote": 4} |
| v5 | 190 | 163 | 0.8579 | 0/0 | {"feature_card_mismatch": 16, "number_feature_mismatch": 2, "quote_not_substring": 5, "short_quote": 4} |

| Event | Mục | Lý do v1 | Lý do v2 | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|---|---|
| evt-00876 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Các giá trị sttl (254) và dttl (252) nằm ngoài phạm vi phân phối huấn luyện thông thường (p10-p90 đều là 31 và 29 tương ứng), gợi ý về khả năng khác biệt về độ dài đường truyền hoặc gói tin được chế tạo. |
| evt-00876 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối giữa nguồn và đích (ct_dst_src_ltm) đạt mức 10, vượt ngưỡng phân vị cao nhất trong tập dữ liệu huấn luyện. |
| evt-00876 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Xem xét cấu hình tường lửa để giới hạn các kết nối không xác định nếu xác định được đây là nguồn gây nhiễu hoặc tấn công. |
| evt-00259 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Lưu lượng dữ liệu tải xuống (dbytes: 67248) được hệ thống ghi nhận là lớn so với ngưỡng phân vị thông thường. |
| evt-00879 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Quan sát thấy số lượng kết nối lặp lại giữa cặp địa chỉ nguồn và đích (ct_dst_src_ltm) đạt mức 7, vượt ngưỡng quan sát tối đa của dữ liệu lịch sử. |
| evt-00879 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Kiểm tra nhật ký hệ thống tại đích để xác định tiến trình nào đang phản hồi các kết nối TCP trên cổng 179. |
| evt-00487 | observations | invented_number | giữ lại | giữ lại | number_feature_mismatch | number_feature_mismatch |  | Giá trị Destination to source TTL (dttl) là 252 và Source to destination TTL (sttl) là 62, cả hai đều nằm ngoài các giá trị phổ biến trong tập huấn luyện (thường là 29). |
| evt-00487 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Đánh giá các quy tắc lọc lưu lượng trên Firewall và WAF để đảm bảo các kết nối HTTP/S đang được kiểm soát chặt chẽ. |
| evt-00971 | observations | short_quote | short_quote | short_quote | short_quote | short_quote |  | The connection is categorized as a single_packet_probe with no response from the target host. |
| evt-00971 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The traffic exhibits a high source load (sload) exceeding the 90th percentile of the training distribution. |
| evt-00923 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Hoạt động HTTP được ghi nhận với trans_depth vượt ngưỡng quan sát cao nhất (max_edge). |
| evt-00977 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Phát hiện các đặc điểm của single_packet_probe với sload đạt mức 200000000.0, vượt ngưỡng p90 của phân phối huấn luyện. |
| evt-00465 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The source byte count (sbytes) of 17671 is significantly high, falling into the >p90 percentile band compared to the training dataset. |
| evt-00859 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối từ cùng nguồn đến cùng đích (ct_dst_src_ltm: 8) và kết nối từ nguồn đến cổng đích (ct_src_dport_ltm: 3) vượt ngưỡng quan sát định mức. |
| evt-00859 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Xem xét áp dụng các quy tắc lọc lưu lượng dựa trên giao thức để chặn các hành vi quét cổng không cần thiết trên hệ thống mục tiêu. |
| evt-00966 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Giá trị dttl là 252, nằm ngoài dải phân phối thông thường (p10-p90 là 29) trong tập dữ liệu huấn luyện. |
| evt-00554 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Giá trị dttl (Destination to source time to live) là 252, nằm ngoài dải phân vị thường thấy trong tập dữ liệu huấn luyện (p10-p90 là 29). |
| evt-00554 | recommended_checks | short_quote | short_quote | short_quote | short_quote | short_quote |  | Kiểm tra nhật ký máy chủ web để xác định nội dung phản hồi có kích thước 1724 bytes và kiểm tra các yêu cầu HTTP liên quan. |
| evt-00554 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Xem xét cấu hình tường lửa ứng dụng web (WAF) để lọc các yêu cầu HTTP bất thường hoặc nỗ lực khai thác. |
| evt-00918 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tỷ lệ tải từ nguồn (sload) đạt 100,000,000.0, nằm trong nhóm cao hơn phân vị p90 so với dữ liệu huấn luyện. |
| evt-00834 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tần suất kết nối từ nguồn đến các đích khác nhau (ct_dst_ltm=11, ct_src_ltm=10) vượt quá ngưỡng quan sát thông thường. |
| evt-00834 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng mạng ở trạng thái INT với thời gian tồn tại rất ngắn (dur=5e-06), cho thấy quá trình thiết lập kết nối không hoàn tất. |
| evt-00897 | recommended_checks | giữ lại | giữ lại | giữ lại | remediation_command | giữ lại |  | Thiết lập hoặc kiểm tra các signature trên IDS/IPS để phát hiện và chặn các mẫu lưu lượng liên quan đến hành vi quét mạng (T1046). |
| evt-00829 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng gói tin từ nguồn (spkts = 2) cùng với trạng thái 'INT' (Incomplete) cho thấy dấu hiệu của một đợt dò quét đơn lẻ. |
| evt-00970 | observations | short_quote | short_quote | short_quote | short_quote | short_quote |  | The packet count and duration are very low, identifying this as a single-packet probe or a short flow. |
| evt-00392 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng dữ liệu sử dụng dịch vụ HTTP với các đặc tính về độ sâu truyền tải (trans_depth) nằm ngoài phạm vi quan sát thông thường. |
| evt-00843 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tải gửi từ nguồn (sload = 266666656.0) vượt ngưỡng phân vị thứ 90, cho thấy lưu lượng gửi đi bất thường từ nguồn này. |
| evt-00843 | recommended_checks | remediation_executed | giữ lại | giữ lại | giữ lại | giữ lại |  | Kiểm tra phân đoạn mạng để đảm bảo các hệ thống quan trọng đã được cô lập khỏi các kết nối không xác định. |
| evt-00634 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Quan sát thấy ct_dst_src_ltm là 6, vượt ngưỡng phân vị cao nhất trong hồ sơ quan sát. |
| evt-00035 | observations | giữ lại | giữ lại | giữ lại | number_feature_mismatch | number_feature_mismatch |  | Giá trị dttl là 252 và sttl là 62, cả hai đều vượt quá dải phân vị p10 đến p90 (giá trị 29) trong dữ liệu huấn luyện. |
| evt-00827 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility of a scanning operation targeting IP blocks to identify accessible network services. |
| evt-00368 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối giữa cặp nguồn-đích (ct_dst_src_ltm=9) vượt mức quan sát thông thường của hệ thống. |
| evt-00368 | recommended_checks | short_quote | short_quote | short_quote | short_quote | short_quote |  | Kiểm tra log truy cập HTTP để tìm kiếm các yêu cầu bất thường hoặc dấu hiệu khai thác dịch vụ công khai. |

Đổi kết quả v3 -> v4: loại thêm {"number_feature_mismatch": 2, "remediation_command": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.

Đổi kết quả v3 -> v5: loại thêm {"number_feature_mismatch": 2}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
