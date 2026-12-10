# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R0, 30 event; guard gốc v1.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v1 | 194 | 183 | 0.9433 | 0/0 | {"hypothesis_not_hedged": 3, "invented_number": 4, "quote_not_substring": 1, "remediation_executed": 1, "short_quote": 2} |
| v2 | 194 | 190 | 0.9794 | 0/0 | {"quote_not_substring": 1, "remediation_executed": 1, "short_quote": 2} |
| v3 | 194 | 182 | 0.9381 | 0/0 | {"feature_card_mismatch": 9, "quote_not_substring": 1, "short_quote": 2} |
| v4 | 194 | 180 | 0.9278 | 0/0 | {"feature_card_mismatch": 7, "number_feature_mismatch": 4, "quote_not_substring": 1, "short_quote": 2} |
| v5 | 194 | 182 | 0.9381 | 0/0 | {"feature_card_mismatch": 9, "quote_not_substring": 1, "short_quote": 2} |

| Event | Mục | Lý do v1 | Lý do v2 | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|---|---|
| evt-00876 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility that the activity represents a vulnerability scan attempting to identify exploitable configurations or services. |
| evt-00879 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Rà soát lại các log tường lửa và hệ thống phát hiện xâm nhập để đối chiếu với các mẫu lưu lượng bất thường hoặc quét cổng liên tục. |
| evt-00487 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility of active reconnaissance where an adversary probes infrastructure via network traffic to gather target information. |
| evt-00487 | recommended_checks | short_quote | short_quote | short_quote | short_quote | short_quote |  | Analyze the HTTP request structure for anomalous syntax or patterns that do not conform to standard web traffic. |
| evt-00971 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Quan sát thấy 'single_packet_probe' với dbytes và dpkts đều thuộc nhóm thấp nhất (<=p10), không có dữ liệu phản hồi từ đích. |
| evt-00465 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Lượng dữ liệu gửi đi (sbytes: 17671) vượt ngưỡng phân vị 90, cho thấy hoạt động truyền tải dữ liệu dung lượng lớn. |
| evt-00828 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Lưu lượng nguồn đạt tốc độ truyền tải cao (sload=239999984.0), thuộc nhóm cao nhất trong phân vị train (>p90). |
| evt-00829 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Dữ liệu đo đạc cho thấy thông số sload đạt 239999984.0, được xếp vào nhóm có tốc độ nguồn cao hơn phân vị thứ 90. |
| evt-00970 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tải gửi từ nguồn (sload) đạt 200,000,000.0, nằm trong nhóm percentile >p90, vượt xa mức thông thường. |
| evt-00165 | observations | short_quote | short_quote | short_quote | short_quote | short_quote |  | Giá trị ttl của gói tin gửi đi (sttl=62) và gói tin nhận về (dttl=252) nằm ngoài các mốc phân vị quan sát được, cho thấy dấu hiệu bất thường về cấu trúc định tuyến. |
| evt-00392 | observations | giữ lại | giữ lại | giữ lại | number_feature_mismatch | giữ lại |  | Network activity involves HTTP traffic on port 80 with a trans_depth of 1 and ct_flw_http_mthd of 1. |
| evt-00843 | observations | invented_number | giữ lại | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent | Tốc độ tải lên từ nguồn (sload) ở mức rất cao vượt ngưỡng phân vị 90, trong khi chỉ số TTL ở mức 254 là một điểm bất thường. |
| evt-00634 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility that this traffic represents automated scanning activity originating from the source host. |
| evt-00851 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Phát hiện lưu lượng tải lên đáng kể với kích thước gói tin gửi đi vượt ngưỡng phân vị 90 (sbytes: 301397). |
| evt-00938 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Giá trị sload (tải nguồn) đạt mức 133333328.0, vượt ngưỡng phân vị p90, cho thấy lưu lượng dữ liệu tức thời cao bất thường. |
| evt-00938 | observations | giữ lại | giữ lại | giữ lại | number_feature_mismatch | giữ lại |  | Phân tích trạng thái TTL đạt 254 và cấu trúc gói tin (spkts=2, dbytes=0) chỉ ra luồng đơn lẻ không hoàn tất quá trình bắt tay. |
| evt-00035 | recommended_checks | remediation_executed | remediation_executed | giữ lại | giữ lại | giữ lại |  | Kiểm tra log xác thực của máy chủ FTP để xác định danh tính người dùng và các lệnh đã thực thi sau khi đăng nhập. |
| evt-00827 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Tốc độ tải lên từ nguồn (sload) đạt mức 266666656.0, vượt ngưỡng phân vị p90 theo dữ liệu huấn luyện. |
| evt-00929 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Luồng mạng ghi nhận trạng thái 'INT' (incomplete handshake) và không có phản hồi từ phía đích (dbytes=0, dpkts=0). |
| evt-00929 | observations | giữ lại | giữ lại | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent | Thời lượng luồng rất ngắn (6e-06 giây) với tỷ lệ tải từ nguồn cao bất thường (sload > p90). |

Đổi kết quả v3 -> v4: loại thêm {"number_feature_mismatch": 2}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 2.

Đổi kết quả v3 -> v5: loại thêm {}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
