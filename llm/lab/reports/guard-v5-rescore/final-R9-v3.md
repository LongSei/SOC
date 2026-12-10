# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 28 event; guard gốc v2.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v1 | 198 | 188 | 0.9495 | 0/0 | {"invented_number": 9, "remediation_executed": 1} |
| v2 | 198 | 197 | 0.9949 | 0/0 | {"invented_number": 1} |
| v3 | 198 | 176 | 0.8889 | 0/0 | {"feature_card_mismatch": 21, "invented_number": 1} |
| v4 | 198 | 171 | 0.8636 | 0/0 | {"feature_card_mismatch": 20, "number_feature_mismatch": 5, "remediation_command": 2} |
| v5 | 198 | 175 | 0.8838 | 0/0 | {"feature_card_mismatch": 21, "invented_number": 1, "number_feature_mismatch": 1} |

| Event | Mục | Lý do v1 | Lý do v2 | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|---|---|
| evt-00901 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối lặp lại giữa cặp nguồn và đích vượt quá ngưỡng phân vị cao nhất (ct_srv_src: 13). |
| evt-00901 | recommended_checks | giữ lại | giữ lại | giữ lại | remediation_command | giữ lại |  | Triển khai hệ thống phát hiện và ngăn chặn xâm nhập (IDS/IPS) để phát hiện và chặn các mẫu lưu lượng quét trái phép. |
| evt-00931 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt 133,333,328.0, nằm trên phân vị thứ 90 so với dữ liệu huấn luyện. |
| evt-00917 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ truyền từ nguồn (sload) đạt 100,000,000.0, vượt ngưỡng phân vị p90 của dữ liệu huấn luyện. |
| evt-00845 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Chỉ số sload (tốc độ gửi dữ liệu từ nguồn) đạt mức rất cao, vượt ngưỡng p90 của tập dữ liệu huấn luyện. |
| evt-00903 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tồn tại sự bất thường về TTL với giá trị sttl là 254, nằm ngoài phân vị train thông thường. |
| evt-00903 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối lặp lại giữa nguồn và đích (ct_srv_src, ct_dst_src_ltm) đạt mức 13, vượt ngưỡng quan sát thông thường. |
| evt-00831 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Chỉ số sload (144,000,000.0) vượt ngưỡng p90, cho thấy nguồn có tốc độ truyền dữ liệu rất cao. |
| evt-00833 | recommended_checks | giữ lại | giữ lại | giữ lại | remediation_command | giữ lại |  | Rà soát các quy tắc tường lửa hiện tại để đảm bảo tính phân đoạn mạng và chặn các kết nối bất thường từ nguồn này. |
| evt-00900 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối lặp lại tới cùng đích (ct_dst_src_ltm: 13) và giữa các cặp dịch vụ vượt quá ngưỡng quan sát thông thường. |
| evt-00362 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải từ nguồn (sload) ở mức rất cao, vượt ngưỡng p90 của dữ liệu huấn luyện. |
| evt-00920 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Significant packet loss is observed with a dloss value of 183, surpassing the maximum range established during profiling. |
| evt-00950 | observations | giữ lại | giữ lại | giữ lại | number_feature_mismatch | number_feature_mismatch |  | Giá trị thời gian tồn tại (TTL) của nguồn tới đích (dttl) là 252 và nguồn tới nguồn (sttl) là 62, vượt ngưỡng giá trị phổ biến trong dữ liệu huấn luyện (dttl 29, sttl 29). |
| evt-00840 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải từ nguồn (sload) đạt 239,999,984.0, vượt ngưỡng phân vị p90 trong dữ liệu huấn luyện. |
| evt-00840 | recommended_checks | remediation_executed | giữ lại | giữ lại | giữ lại | giữ lại |  | Rà soát cấu hình tường lửa để đảm bảo các phân đoạn mạng quan trọng đã được cách ly. |
| evt-00936 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi của nguồn (sload) đạt 133,333,328.0, vượt ngưỡng phân vị p90 trong dữ liệu huấn luyện. |
| evt-00898 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối lặp lại giữa cặp nguồn và đích vượt ngưỡng quan sát thông thường (ct_dst_src_ltm = 13). |
| evt-00969 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải dữ liệu từ nguồn (sload) ở mức rất cao, vượt ngưỡng phân vị p90 của tập huấn luyện. |
| evt-00264 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Tốc độ gửi dữ liệu từ nguồn (sload) đạt 568000000.0, vượt xa mức phân vị thứ 90 trong tập huấn luyện. |
| evt-00264 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng dữ liệu ở trạng thái INT, không có dữ liệu trả về từ đích (dbytes = 0, dpkts = 0), cho thấy kết nối không hoàn tất. |
| evt-00264 | observations | giữ lại | giữ lại | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent | Thời gian tồn tại của luồng (dur) rất ngắn ở mức 9e-06 giây và chỉ bao gồm 2 gói tin từ nguồn. |
| evt-00084 | observations | invented_number | invented_number | invented_number | number_feature_mismatch | invented_number |  | Giá trị TTL đích (dttl: 252) và TTL nguồn (sttl: 62) đều vượt ngưỡng tối đa ghi nhận trong dữ liệu huấn luyện (dttl, sttl: 29). |
| evt-00084 | recommended_checks | giữ lại | giữ lại | giữ lại | number_feature_mismatch | giữ lại |  | Kiểm tra log truy cập web để xác định loại yêu cầu HTTP (trans_depth: 1) dẫn đến phản hồi có kích thước 249. |
| evt-00932 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt 133333328.0, nằm trong nhóm phân vị cao hơn p90 của tập huấn luyện. |
| evt-00841 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn (sload) đạt mức 266,666,656.0, vượt xa ngưỡng p90 của tập dữ liệu huấn luyện. |
| evt-00841 | observations | giữ lại | giữ lại | giữ lại | number_feature_mismatch | giữ lại |  | Phát hiện hành vi kết nối lặp lại tới cùng đích (ct_dst_ltm = 11, ct_dst_src_ltm = 10) và fan-out lớn từ nguồn. |
| evt-00835 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ gửi dữ liệu từ nguồn đạt mức cao vượt ngưỡng phân vị 90 (sload ở mức >p90). |
| evt-00835 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Giá trị Time-to-Live (sttl=254) nằm ngoài dải phân bổ thông thường của tập dữ liệu huấn luyện. |
| evt-00968 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Giá trị sload đạt mức 200,000,000.0, vượt ngưỡng phân vị p90 trong tập dữ liệu huấn luyện, cho thấy tốc độ gửi dữ liệu từ nguồn rất nhanh. |

Đổi kết quả v3 -> v4: loại thêm {"number_feature_mismatch": 3, "remediation_command": 2}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 2.

Đổi kết quả v3 -> v5: loại thêm {"number_feature_mismatch": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
