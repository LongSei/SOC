# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 29 event; guard gốc v2.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v1 | 212 | 203 | 0.9575 | 0/0 | {"confirmed_intrusion": 1, "invented_number": 7, "remediation_executed": 2} |
| v2 | 212 | 211 | 0.9953 | 0/0 | {"confirmed_intrusion": 1, "remediation_executed": 1} |
| v3 | 212 | 186 | 0.8774 | 0/0 | {"confirmed_intrusion": 1, "feature_card_mismatch": 25, "remediation_executed": 1} |
| v4 | 212 | 185 | 0.8726 | 0/0 | {"confirmed_intrusion": 1, "feature_card_mismatch": 25, "number_feature_mismatch": 1, "remediation_executed": 1} |
| v5 | 212 | 185 | 0.8726 | 0/0 | {"confirmed_intrusion": 1, "feature_card_mismatch": 25, "number_feature_mismatch": 1, "remediation_executed": 1} |

| Event | Mục | Lý do v1 | Lý do v2 | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|---|---|
| evt-00707 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt mức rất cao, vượt ngưỡng phân vị p90 so với dữ liệu huấn luyện. |
| evt-00707 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Thời gian tồn tại của luồng (dur) rất ngắn, chỉ ở mức 4e-06 giây, thuộc nhóm luồng ngắn (short_flow). |
| evt-00978 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt ngưỡng rất cao so với phân vị p90 của dữ liệu huấn luyện. |
| evt-00919 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải dữ liệu từ nguồn (sload) ở mức 100,000,000.0, vượt ngưỡng phân vị p90 trong tập huấn luyện. |
| evt-00919 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tần suất kết nối giữa cặp nguồn-đích (ct_srv_src, ct_dst_src_ltm) đạt mức 13, vượt ngưỡng quan sát thông thường. |
| evt-00919 | recommended_checks | remediation_executed | remediation_executed | remediation_executed | remediation_executed | remediation_executed |  | Kiểm tra cấu hình tường lửa để đảm bảo các quy tắc phân đoạn mạng (M1030) đã được thực thi nhằm hạn chế kết nối từ các nguồn không xác định. |
| evt-00916 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi của nguồn đạt ngưỡng cao (sload > p90), vượt mức phân vị train thông thường. |
| evt-00916 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Có sự lặp lại của kết nối giữa cặp nguồn và đích (ct_srv_src và ct_dst_src_ltm bằng 13), vượt mức quan sát bình thường. |
| evt-00837 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi của nguồn (sload) ở mức rất cao, vượt ngưỡng p90 của tập dữ liệu huấn luyện. |
| evt-00832 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn rất cao (sload > p90 so với phân phối train). |
| evt-00912 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải dữ liệu từ phía nguồn (sload) đạt 100,000,000.0, vượt ngưỡng phân vị p90 so với dữ liệu huấn luyện. |
| evt-00348 | observations | giữ lại | giữ lại | giữ lại | number_feature_mismatch | number_feature_mismatch |  | Giá trị dttl (252) và sttl (254) của luồng mạng nằm ngoài dải phân vị thường gặp (p10-p90 là 29), gợi ý về cấu trúc gói tin hoặc lộ trình mạng khác biệt. |
| evt-00902 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Các chỉ số kết nối liên tục (ct_srv_src, ct_dst_src_ltm) đạt giá trị 13, vượt ngưỡng phân vị cao nhất trong dữ liệu huấn luyện. |
| evt-00902 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Giá trị sttl (254) nằm ngoài phân vị quan sát được trong tập huấn luyện, gợi ý sự bất thường về cấu trúc gói tin. |
| evt-00826 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ truyền dữ liệu từ nguồn (sload) đạt mức rất cao, vượt ngưỡng p90 của tập huấn luyện. |
| evt-00911 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt 100,000,000.0, vượt ngưỡng phân vị p90 trong dữ liệu huấn luyện. |
| evt-00911 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tần suất kết nối giữa nguồn và dịch vụ đích (ct_srv_src) cũng như giữa đích và nguồn (ct_dst_src_ltm) đều đạt 13, vượt mức phân vị biên của hệ thống. |
| evt-00846 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu (sload) từ nguồn đạt mức rất cao, vượt ngưỡng phân vị p90 của tập huấn luyện. |
| evt-00930 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt 133,333,328.0, nằm trong nhóm cao hơn phân vị thứ 90 so với dữ liệu huấn luyện. |
| evt-00930 | recommended_checks | remediation_executed | giữ lại | giữ lại | giữ lại | giữ lại |  | Kiểm tra cấu hình tường lửa và các quy tắc lọc mạng tại biên để đảm bảo các kết nối không được phép đã bị chặn. |
| evt-00842 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt mức cao vượt ngưỡng phân vị p90 của dữ liệu huấn luyện. |
| evt-00830 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi của nguồn (sload) đạt ngưỡng rất cao, vượt mốc phân vị p90 trong dữ liệu huấn luyện. |
| evt-00913 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải từ nguồn (sload) đạt 100000000.0, vượt ngưỡng phân vị p90 so với dữ liệu huấn luyện. |
| evt-00913 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối đến cùng dịch vụ và cùng đích (ct_srv_src, ct_dst_src_ltm) đạt giá trị 13, vượt mức ghi nhận cao nhất trong cấu hình hồ sơ. |
| evt-00326 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Giá trị sbytes (1,634,050) vượt ngưỡng phân vị thứ 90 trong tập huấn luyện. |
| evt-00326 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Quan sát thấy các giá trị TTL (sttl: 62, dttl: 252) nằm ngoài phạm vi phân bổ thông thường. |
| evt-00847 | limitations | confirmed_intrusion | confirmed_intrusion | confirmed_intrusion | confirmed_intrusion | confirmed_intrusion |  | Thiếu thông tin về ngữ cảnh mạng để xác định liệu địa chỉ IP nguồn là thiết bị hợp lệ hay thiết bị đã bị chiếm quyền điều khiển. |
| evt-00847 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải dữ liệu từ nguồn (sload) ở mức rất cao, vượt ngưỡng phân vị p90 trong dữ liệu huấn luyện. |
| evt-00377 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Tốc độ gửi dữ liệu từ nguồn đạt 439,200,000.0 bps, vượt ngưỡng phân vị p90 (2,365,542.8) trong tập huấn luyện. |
| evt-00377 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng kết nối ngắn, không có phản hồi từ đích (dpkts=0, dbytes=0) và ở trạng thái INT, cho thấy quá trình bắt tay không hoàn tất. |
| evt-00377 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tần suất kết nối giữa nguồn và đích (ct_dst_src_ltm=7) vượt mức phân vị cao nhất, cho thấy sự lặp lại trong giao tiếp. |
| evt-00254 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Luồng mạng ghi nhận tốc độ truyền dữ liệu từ nguồn (sload) đạt 510,000,000.0, vượt xa phân vị p90 trong dữ liệu huấn luyện. |

Đổi kết quả v3 -> v4: loại thêm {"number_feature_mismatch": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.

Đổi kết quả v3 -> v5: loại thêm {"number_feature_mismatch": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
