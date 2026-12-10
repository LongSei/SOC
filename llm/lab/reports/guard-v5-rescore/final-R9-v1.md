# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 28 event; guard gốc v2.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v1 | 173 | 155 | 0.896 | 0/0 | {"invented_number": 6, "quote_not_substring": 3, "remediation_executed": 2, "runtime_guard:ERR_LLM_PROTOCOL_ASSERTION": 1, "short_quote": 6} |
| v2 | 173 | 163 | 0.9422 | 0/0 | {"quote_not_substring": 3, "runtime_guard:ERR_LLM_PROTOCOL_ASSERTION": 1, "short_quote": 6} |
| v3 | 173 | 146 | 0.8439 | 0/0 | {"feature_card_mismatch": 17, "quote_not_substring": 3, "runtime_guard:ERR_LLM_PROTOCOL_ASSERTION": 1, "short_quote": 6} |
| v4 | 173 | 145 | 0.8382 | 0/0 | {"feature_card_mismatch": 16, "number_feature_mismatch": 2, "quote_not_substring": 3, "runtime_guard:ERR_LLM_PROTOCOL_ASSERTION": 1, "short_quote": 6} |
| v5 | 173 | 146 | 0.8439 | 0/0 | {"feature_card_mismatch": 17, "quote_not_substring": 3, "runtime_guard:ERR_LLM_PROTOCOL_ASSERTION": 1, "short_quote": 6} |

| Event | Mục | Lý do v1 | Lý do v2 | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|---|---|
| evt-00931 | observations | short_quote | short_quote | short_quote | short_quote | short_quote |  | Kết nối được phân loại là 'single_packet_probe' do có ít gói tin gửi đi và không nhận được dữ liệu phản hồi. |
| evt-00931 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ truyền tải từ nguồn (sload) đạt mức 133,333,328.0, nằm ngoài phân vị p90 so với dữ liệu huấn luyện. |
| evt-00931 | recommended_checks | remediation_executed | giữ lại | giữ lại | giữ lại | giữ lại |  | Xem xét cấu hình firewall và thiết bị mạng để đảm bảo các phân vùng mạng quan trọng đã được cách ly hợp lý. |
| evt-00917 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối lặp lại giữa nguồn và đích (ct_dst_src_ltm) và kết nối tới dịch vụ (ct_srv_src) đều đạt mức 13, vượt ngưỡng quan sát thông thường. |
| evt-00917 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Trạng thái luồng là INT (incomplete_handshake), kết hợp với sload ở mức 100,000,000.0, cho thấy lưu lượng nguồn gửi đi nhanh bất thường. |
| evt-00845 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi từ nguồn rất cao (sload: 239999984.0), vượt ngưỡng p90 của dữ liệu huấn luyện. |
| evt-00903 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Có sự gia tăng tần suất kết nối giữa nguồn và đích (ct_srv_src: 13, ct_dst_src_ltm: 13), vượt ngưỡng quan sát thông thường. |
| evt-00831 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Quan sát thấy luồng có tốc độ gửi từ nguồn cao (sload > p90) kết hợp với các chỉ số ct_src_dport_ltm và ct_src_ltm đều vượt ngưỡng quan sát thông thường. |
| evt-00831 | observations | short_quote | short_quote | short_quote | short_quote | short_quote |  | Luồng mạng ghi nhận trạng thái 'INT' (incomplete handshake) và đặc điểm 'single_packet_probe' với số lượng gói tin từ nguồn (spkts) là 2. |
| evt-00833 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ truyền từ nguồn ghi nhận ở mức rất cao (sload=144000000.0), vượt ngưỡng phân vị p90 trong tập dữ liệu huấn luyện. |
| evt-00833 | recommended_checks | remediation_executed | giữ lại | giữ lại | giữ lại | giữ lại |  | Rà soát các chính sách phân đoạn mạng (Network Segmentation) để đảm bảo các hệ thống quan trọng đã được cô lập và hạn chế quyền truy cập. |
| evt-00362 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải từ nguồn (sload) đạt mức 20363636.0, vượt ngưỡng phân vị p90 trong phân phối huấn luyện. |
| evt-00362 | observations | short_quote | short_quote | short_quote | short_quote | short_quote |  | Trạng thái luồng là INT (incomplete), kết hợp với cấu hình gói tin đơn lẻ, phù hợp với các hành vi thăm dò. |
| evt-00920 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Quan sát thấy tình trạng mất gói tin tại điểm đích với dloss là 183, nằm ngoài dải phân vị chuẩn. |
| evt-00926 | observations | short_quote | short_quote | short_quote | short_quote | short_quote |  | Trạng thái luồng là INT (incomplete), kết hợp với spkts bằng 2, phù hợp với các hành vi thăm dò một gói tin đơn lẻ. |
| evt-00926 | observations | short_quote | short_quote | short_quote | short_quote | short_quote |  | Giá trị sttl (254) nằm ngoài phân vị cao nhất trong tập dữ liệu huấn luyện, cho thấy bất thường trong cấu hình TTL. |
| evt-00506 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The source initiated traffic at a high rate (sload = 84000000.0), exceeding the 90th percentile of training distributions. |
| evt-00840 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Thông số sload đạt mức 239,999,984.0, vượt ngưỡng p90 của dữ liệu huấn luyện, cho thấy nguồn gửi dữ liệu với tốc độ cao. |
| evt-00840 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Rà soát các quy tắc tường lửa và danh sách kiểm soát truy cập (ACL) tại các phân đoạn mạng liên quan. |
| evt-00936 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ truyền từ nguồn (sload) đạt mức cao, vượt ngưỡng p90 của phân phối huấn luyện. |
| evt-00969 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt mức 200,000,000.0, nằm trong nhóm cao hơn phân vị p90. |
| evt-00264 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Tốc độ gửi dữ liệu từ nguồn (sload) đạt mức 568,000,000.0, vượt xa ngưỡng p90 của phân phối huấn luyện. |
| evt-00264 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng mạng được ghi nhận ở trạng thái 'INT' (incomplete_handshake), không có gói tin phản hồi từ đích (dbytes=0, dpkts=0). |
| evt-00907 | observations | invented_number | giữ lại | giữ lại | number_feature_mismatch | giữ lại |  | Giá trị dttl (252) và sttl (254) trong luồng mạng nằm ngoài dải phân vị p10-p90 (29 và 31) của dữ liệu huấn luyện, điều này có thể phản ánh cấu hình đường truyền, hệ điều hành khác biệt hoặc gói tin đã qua xử lý thủ công. |
| evt-00907 | observations | giữ lại | giữ lại | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent | Hoạt động HTTP được ghi nhận thông qua port 80 với độ sâu giao dịch (trans_depth) vượt ngưỡng phân vị cao nhất trong tập dữ liệu huấn luyện. |
| evt-00881 | recommended_checks | short_quote | short_quote | short_quote | short_quote | short_quote |  | Kiểm tra log truy cập web để xác định nội dung yêu cầu HTTP dẫn đến kích thước phản hồi 3758. |
| evt-00881 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Xem xét triển khai tường lửa ứng dụng web (WAF) để kiểm tra và chặn các lưu lượng HTTP độc hại. |
| evt-00932 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Chỉ số sload đạt 133333328.0, nằm trong nhóm percentile >p90 của tập huấn luyện. |
| evt-00841 | hypotheses | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Có khả năng đây là hoạt động quét khối IP (Scanning IP Blocks) để thu thập thông tin hạ tầng mạng mục tiêu. |
| evt-00841 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Giá trị sload đạt 266666656.0, nằm trong nhóm percentile >p90, phản ánh tốc độ tải từ nguồn rất cao. |
| evt-00968 | hypotheses | runtime_guard:ERR_LLM_PROTOCOL_ASSERTION | runtime_guard:ERR_LLM_PROTOCOL_ASSERTION | runtime_guard:ERR_LLM_PROTOCOL_ASSERTION | runtime_guard:ERR_LLM_PROTOCOL_ASSERTION | runtime_guard:ERR_LLM_PROTOCOL_ASSERTION |  | The incomplete handshake might indicate an attempt to identify active ports without establishing a full TCP connection. |

Đổi kết quả v3 -> v4: loại thêm {"number_feature_mismatch": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 1.

Đổi kết quả v3 -> v5: loại thêm {}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
