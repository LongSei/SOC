# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 29 event; guard gốc v2.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v1 | 209 | 193 | 0.9234 | 0/0 | {"confirmed_intrusion": 1, "invented_number": 13, "remediation_executed": 2} |
| v2 | 209 | 207 | 0.9904 | 0/0 | {"confirmed_intrusion": 1, "invented_number": 1} |
| v3 | 209 | 183 | 0.8756 | 0/0 | {"feature_card_mismatch": 25, "invented_number": 1} |
| v4 | 209 | 181 | 0.866 | 0/0 | {"feature_card_mismatch": 24, "invented_number": 1, "number_feature_mismatch": 2, "remediation_command": 1} |
| v5 | 209 | 182 | 0.8708 | 0/0 | {"feature_card_mismatch": 25, "invented_number": 1, "number_feature_mismatch": 1} |

| Event | Mục | Lý do v1 | Lý do v2 | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|---|---|
| evt-00707 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt 114,000,000.0, vượt ngưỡng phân vị p90 của dữ liệu huấn luyện. |
| evt-00978 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi gói tin của nguồn (sload) ở mức rất cao, vượt ngưỡng phân vị thứ 90 so với dữ liệu huấn luyện. |
| evt-00978 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Thời gian tồn tại của luồng rất ngắn và có sự bất thường về giá trị TTL (sttl = 254). |
| evt-00919 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải lên từ nguồn (sload) đạt 100,000,000.0, vượt ngưỡng phân vị p90 trong dữ liệu huấn luyện. |
| evt-00919 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối đến cùng dịch vụ và cùng đích (ct_srv_src, ct_dst_src_ltm) đều đạt 13, vượt quá ngưỡng quan sát thông thường. |
| evt-00916 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải lên từ nguồn (sload) đạt 100,000,000.0, vượt ngưỡng phân vị p90 trong tập dữ liệu huấn luyện. |
| evt-00916 | recommended_checks | confirmed_intrusion | confirmed_intrusion | giữ lại | giữ lại | giữ lại |  | Kiểm tra lại cấu hình phân đoạn mạng (Network Segmentation) để ngăn chặn khả năng di chuyển ngang của kẻ tấn công nếu hệ thống bị xâm nhập. |
| evt-00837 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt 266,666,656.0, vượt ngưỡng phân vị 90 (p90) của tập huấn luyện. |
| evt-00832 | observations | invented_number | giữ lại | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi của nguồn (sload) đạt mức 266666656.0, vượt xa ngưỡng phân vị 90 (p90 = 11156376) của dữ liệu huấn luyện. |
| evt-00912 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tải dữ liệu từ nguồn (sload) ở mức rất cao, vượt ngưỡng phân vị p90 so với dữ liệu huấn luyện. |
| evt-00912 | recommended_checks | giữ lại | giữ lại | giữ lại | remediation_command | giữ lại |  | Rà soát các quy tắc tường lửa hiện tại để đảm bảo tính phân đoạn mạng và chặn các kết nối bất thường từ dải IP này. |
| evt-00348 | observations | giữ lại | giữ lại | giữ lại | number_feature_mismatch | number_feature_mismatch |  | Giá trị dttl là 252 và sttl là 254 nằm ngoài ngưỡng phân vị cao nhất (p90) của dữ liệu huấn luyện (giá trị chuẩn là 29). |
| evt-00902 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tần suất kết nối giữa nguồn và đích (ct_srv_src=13, ct_dst_src_ltm=13) vượt ngưỡng phân vị cao nhất trong tập huấn luyện. |
| evt-00826 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi của nguồn (sload) đạt mức rất cao, vượt ngưỡng p90 của dữ liệu huấn luyện. |
| evt-00911 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Lưu lượng nguồn (sload) đạt mức 100,000,000.0, vượt xa phân vị p90 trong tập dữ liệu huấn luyện. |
| evt-00911 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Phát hiện số lượng kết nối lặp lại giữa nguồn và đích (ct_srv_src, ct_dst_src_ltm) vượt ngưỡng quan sát thông thường. |
| evt-00911 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng mạng ở trạng thái INT với thời gian thực thi (dur) cực ngắn, cho thấy quá trình bắt tay không hoàn tất. |
| evt-00846 | recommended_checks | remediation_executed | giữ lại | giữ lại | giữ lại | giữ lại |  | Rà soát lại cấu hình firewall và danh sách kiểm soát truy cập (ACL) để đảm bảo các phân vùng mạng đã được cô lập hợp lý. |
| evt-00930 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi của nguồn (sload) đạt 133333328.0, vượt ngưỡng phân vị p90 trong dữ liệu huấn luyện. |
| evt-00842 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Lưu lượng nguồn đạt tốc độ rất cao (sload > p90) và có dấu hiệu fan-out kết nối từ cùng một nguồn. |
| evt-00830 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tần suất gửi dữ liệu từ nguồn (sload) đạt mức cao vượt ngưỡng phân vị 90, cho thấy lưu lượng gửi đi dồn dập. |
| evt-00830 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối từ nguồn đến đích (ct_src_dport_ltm, ct_src_ltm) vượt ngưỡng quan sát thông thường, thể hiện hành vi fan-out mạnh từ một nguồn. |
| evt-00830 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Giá trị sttl là 254 nằm ngoài ngưỡng phân vị cao nhất trong tập huấn luyện, gợi ý cấu hình bất thường về TTL. |
| evt-00937 | observations | invented_number | invented_number | invented_number | invented_number | invented_number |  | Tốc độ tải từ nguồn (sload = 133,333,328.0) nằm trong nhóm cao hơn phân vị p90 của tập dữ liệu huấn luyện. |
| evt-00937 | recommended_checks | remediation_executed | giữ lại | giữ lại | giữ lại | giữ lại |  | Rà soát các quy tắc tường lửa hiện tại để đảm bảo các phân đoạn mạng quan trọng đã được cách ly và hạn chế truy cập trái phép. |
| evt-00913 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải từ nguồn (sload) đạt mức 100,000,000.0, vượt ngưỡng phân vị p90 so với dữ liệu huấn luyện. |
| evt-00913 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Quan sát thấy các giá trị ct_srv_src và ct_dst_src_ltm cùng bằng 13, vượt ngưỡng quan sát thông thường. |
| evt-00326 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Lượng dữ liệu gửi đi (sbytes) đạt 1,634,050 byte, vượt xa ngưỡng phân vị 90 (p90=8928) trong tập huấn luyện. |
| evt-00326 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Số lượng gói tin bị mất hoặc truyền lại (sloss) là 624, vượt ngưỡng phân vị 90 (p90=14) và nằm ngoài phạm vi quan sát thông thường. |
| evt-00847 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Dữ liệu đo lường dload là 0 và sload đạt mức 239,999,984.0, vượt xa phân vị p90 của tập train, thể hiện tốc độ truyền tải nguồn rất cao. |
| evt-00838 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt mức rất cao, vượt ngưỡng phân vị p90 của tập dữ liệu huấn luyện. |
| evt-00838 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Phát hiện hành vi thăm dò (single_packet_probe) và các giá trị kết nối lặp lại (ct_src_ltm, ct_src_dport_ltm) vượt ngưỡng quan sát thông thường. |
| evt-00248 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Hoạt động HTTP được ghi nhận với trans_depth vượt ngưỡng quan sát thông thường. |
| evt-00377 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Kết nối sử dụng giao thức UDP, trạng thái INT (incomplete_handshake), không có gói tin phản hồi từ đích (dbytes=0, dpkts=0). |
| evt-00254 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Tốc độ gửi dữ liệu (sload) đạt 510,000,000.0, vượt xa ngưỡng phân vị 90 (p90 = 2,365,542.8) của tập huấn luyện. |

Đổi kết quả v3 -> v4: loại thêm {"number_feature_mismatch": 1, "remediation_command": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 1.

Đổi kết quả v3 -> v5: loại thêm {"number_feature_mismatch": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
