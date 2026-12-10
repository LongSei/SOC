# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 29 event; guard gốc v2.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v1 | 192 | 177 | 0.9219 | 0/0 | {"confirmed_intrusion": 1, "hypothesis_not_hedged": 1, "invented_number": 7, "quote_not_substring": 4, "remediation_executed": 1, "short_quote": 2} |
| v2 | 192 | 185 | 0.9635 | 0/0 | {"confirmed_intrusion": 1, "invented_number": 1, "quote_not_substring": 4, "short_quote": 2} |
| v3 | 192 | 168 | 0.875 | 0/0 | {"confirmed_intrusion": 1, "feature_card_mismatch": 17, "invented_number": 1, "quote_not_substring": 4, "short_quote": 2} |
| v4 | 192 | 168 | 0.875 | 0/0 | {"confirmed_intrusion": 1, "feature_card_mismatch": 17, "invented_number": 1, "quote_not_substring": 4, "short_quote": 2, "unhedged_assertion": 1} |
| v5 | 192 | 168 | 0.875 | 0/0 | {"confirmed_intrusion": 1, "feature_card_mismatch": 17, "invented_number": 1, "quote_not_substring": 4, "short_quote": 2} |

| Event | Mục | Lý do v1 | Lý do v2 | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|---|---|
| evt-00824 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Phát hiện bất thường về TTL với giá trị sttl là 254, nằm ngoài ngưỡng phân vị train thông thường. |
| evt-00919 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải lên từ nguồn (sload=100000000.0) nằm trong nhóm phân vị cao nhất (>p90). |
| evt-00916 | limitations | confirmed_intrusion | confirmed_intrusion | confirmed_intrusion | confirmed_intrusion | confirmed_intrusion |  | Các quan sát hiện tại chỉ dựa trên dữ liệu luồng mạng, chưa đủ bằng chứng khẳng định việc hệ thống đã bị xâm nhập. |
| evt-00916 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Giá trị sload cao vượt ngưỡng phân vị p90 và tồn tại trạng thái kết nối 'INT' với quá trình bắt tay không hoàn tất. |
| evt-00837 | limitations | giữ lại | giữ lại | giữ lại | unhedged_assertion | giữ lại |  | The context provided is based on common attack patterns and does not constitute definitive proof of a successful compromise. |
| evt-00784 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility that this flow represents part of a service discovery or remote service interaction, though explicit evidence of exploitation is not confirmed. |
| evt-00832 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The source demonstrates a 'high_rate_source' behavior for sload and shows an 'incomplete_handshake' state (INT). |
| evt-00912 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Chỉ số sload (nguồn gửi dữ liệu) đạt 100.000.000, nằm trong nhóm percentile >p90, biểu thị tốc độ gửi dữ liệu rất cao từ phía nguồn. |
| evt-00348 | observations | invented_number | invented_number | invented_number | invented_number | invented_number |  | Giá trị dttl là 252, nằm ngoài phạm vi phân vị train thường gặp (dttl = 29), gợi ý về đường truyền hoặc hệ điều hành khác biệt. |
| evt-00348 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Kiểm tra log truy cập HTTP/S tại WAF hoặc proxy để xác định nội dung yêu cầu cụ thể, phát hiện dấu hiệu chèn mã độc hoặc khai thác ứng dụng. |
| evt-00902 | observations | short_quote | short_quote | short_quote | short_quote | short_quote |  | Kết nối ghi nhận trạng thái 'INT' (incomplete_handshake), cho thấy quá trình thiết lập kết nối không hoàn tất. |
| evt-00826 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Nguồn thực hiện kết nối với tần suất cao (sload: 266666656.0), vượt xa ngưỡng phân vị p90 của dữ liệu huấn luyện. |
| evt-00911 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng mạng được ghi nhận ở trạng thái INT với thời gian tồn tại rất ngắn (dur: 8e-06), cho thấy một quá trình bắt tay không hoàn tất. |
| evt-00911 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tần suất kết nối giữa cặp nguồn-đích (ct_srv_src: 13, ct_dst_src_ltm: 13) vượt ngưỡng quan sát lịch sử, cho thấy sự lặp lại bất thường. |
| evt-00911 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải từ nguồn (sload: 100000000.0) nằm trong nhóm p90 của phân phối huấn luyện. |
| evt-00911 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Kiểm tra log hệ thống đích (như VPCFlowLogs) để xác định xem có các mẫu kết nối nhanh lặp lại từ IP nguồn này không. |
| evt-00911 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Rà soát cấu hình firewall tại các điểm ranh giới mạng để đảm bảo các kết nối không hợp lệ bị chặn theo chính sách từ chối mặc định. |
| evt-00930 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Giá trị sload của nguồn ở mức rất cao (hơn 133,333,328.0), vượt ngưỡng p90 của dữ liệu huấn luyện. |
| evt-00842 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Lưu lượng được ghi nhận từ nguồn có tốc độ gửi dữ liệu (sload) vượt ngưỡng phân vị thứ 90 (p90). |
| evt-00830 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Phát hiện chỉ số sload ở mức 144,000,000.0, vượt ngưỡng phân vị p90 trong dữ liệu huấn luyện. |
| evt-00937 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Phân tích đặc điểm luồng cho thấy đây là một single_packet_probe với dung lượng tải từ nguồn (sload) ở mức rất cao, vượt ngưỡng p90 của tập dữ liệu huấn luyện. |
| evt-00937 | recommended_checks | remediation_executed | giữ lại | giữ lại | giữ lại | giữ lại |  | Rà soát các quy tắc tường lửa và phân đoạn mạng để đảm bảo các hệ thống quan trọng đã được cách ly hợp lý khỏi các truy cập không mong muốn. |
| evt-00913 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải từ nguồn (sload) đạt 100,000,000.0, vượt ngưỡng phân vị p90 trong tập huấn luyện. |
| evt-00847 | hypotheses | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Có khả năng nguồn đang tiến hành quét các khối IP (Scanning IP Blocks) để tìm kiếm các mục tiêu tiềm năng. |
| evt-00847 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Chỉ số sload (tốc độ gửi của nguồn) nằm trong nhóm cao nhất (>p90), cho thấy tốc độ truyền tải nhanh bất thường từ phía nguồn. |
| evt-00248 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Các giá trị thời gian sống (TTL) của gói tin bao gồm dttl đạt 252 và sttl đạt 254, nằm ngoài phân vị p10-p90 (lần lượt là 29 và 31) trong dữ liệu huấn luyện. |
| evt-00248 | recommended_checks | short_quote | short_quote | short_quote | short_quote | short_quote |  | Kiểm tra log ứng dụng web để tìm kiếm các yêu cầu HTTP bất thường hoặc các nỗ lực khai thác đã được xác định trong kỹ thuật T1190. |
| evt-00377 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Tốc độ gửi dữ liệu từ nguồn (sload) đạt 439200000.0, vượt xa ngưỡng phân vị thứ 90 của dữ liệu huấn luyện. |
| evt-00377 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng mạng có trạng thái INT (incomplete handshake), thời gian tồn tại rất ngắn và không có gói tin phản hồi từ đích (dbytes=0, dpkts=0). |
| evt-00254 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Tốc độ gửi dữ liệu từ nguồn (sload) đạt mức 510,000,000.0, vượt xa phân vị p90 của tập dữ liệu huấn luyện. |
| evt-00254 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng dữ liệu ghi nhận trạng thái kết nối INT (Incomplete) với đặc điểm không có gói tin phản hồi từ phía đích (dbytes=0, dpkts=0). |

Đổi kết quả v3 -> v4: loại thêm {"unhedged_assertion": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.

Đổi kết quả v3 -> v5: loại thêm {}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
