# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 29 event; guard gốc v2.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v1 | 197 | 173 | 0.8782 | 0/0 | {"confirmed_intrusion": 2, "hypothesis_not_hedged": 11, "invented_number": 7, "quote_not_substring": 4} |
| v2 | 197 | 185 | 0.9391 | 0/0 | {"confirmed_intrusion": 2, "hypothesis_not_hedged": 6, "quote_not_substring": 4} |
| v3 | 197 | 184 | 0.934 | 0/0 | {"feature_card_mismatch": 9, "quote_not_substring": 4} |
| v4 | 197 | 184 | 0.934 | 0/0 | {"feature_card_mismatch": 9, "quote_not_substring": 4, "unhedged_assertion": 3} |
| v5 | 197 | 183 | 0.9289 | 0/0 | {"feature_card_mismatch": 9, "number_feature_mismatch": 1, "quote_not_substring": 4} |

| Event | Mục | Lý do v1 | Lý do v2 | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|---|---|
| evt-00455 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Giá trị dttl là 252, nằm ngoài phạm vi phổ biến p10-p90 là 29 trong dữ liệu huấn luyện. |
| evt-00978 | hypotheses | hypothesis_not_hedged | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại |  | The flow may represent an active scanning attempt directed at identifying open services or vulnerabilities on the target infrastructure. |
| evt-00978 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility of network service discovery where an adversary is probing for available services across the network segment. |
| evt-00978 | summary | giữ lại | giữ lại | giữ lại | unhedged_assertion | giữ lại |  | The network flow exhibits an incomplete handshake with a high transmission rate from the source and an absence of destination response. These characteristics are consistent with reconnaissance or scanning activities. |
| evt-00919 | summary | giữ lại | giữ lại | giữ lại | unhedged_assertion | giữ lại |  | The network flow exhibits signs of incomplete communication and repeated connection attempts to a single destination. These patterns are often associated with reconnaissance activity targeting network services. |
| evt-00916 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility of a port scanning attempt aimed at identifying non-responsive or unauthorized infrastructure within the segment. |
| evt-00837 | hypotheses | hypothesis_not_hedged | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại |  | The activity may represent network service discovery where the source is attempting to identify reachable services or open ports. |
| evt-00837 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility of active reconnaissance through scanning IP blocks to identify live hosts or network topology. |
| evt-00832 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The source is showing high activity with a 'sload' value of 266666656.0, which exceeds the 90th percentile of the training distribution. |
| evt-00832 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Inspect firewall and ACL logs to verify if traffic from this source is being denied or if it is successfully reaching internal systems. |
| evt-00912 | hypotheses | hypothesis_not_hedged | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại |  | The activity may represent a network service discovery attempt where the source is scanning for open ports or services. |
| evt-00912 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | The source load is observed at 100,000,000.0, which is significantly high, placing it above the 90th percentile of the training distribution. |
| evt-00912 | observations | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | The flow shows an incomplete handshake with a state of 'INT' and high frequency of repeated connections between the source and destination. |
| evt-00902 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Số lượng kết nối tới dịch vụ đích (ct_srv_src) đạt mức 13, vượt quá ngưỡng phân vị cao nhất trong tập dữ liệu huấn luyện. |
| evt-00902 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Rà soát các chính sách phân đoạn mạng và quy tắc ACL trên tường lửa để ngăn chặn khả năng lan truyền trái phép. |
| evt-00826 | hypotheses | hypothesis_not_hedged | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại |  | The activity may represent an instance of network reconnaissance or scanning IP blocks where an attacker identifies active services. |
| evt-00826 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility that this traffic constitutes a network service discovery effort to find vulnerable systems. |
| evt-00826 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The source initiated high-frequency traffic with a sload value of 266666656.0, which is classified as high_rate_source in the profile observations. |
| evt-00911 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The source initiated a connection with a high transmission rate, with sload exceeding the 90th percentile of the training distribution. |
| evt-00846 | hypotheses | hypothesis_not_hedged | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại |  | The activity may represent network reconnaissance or service discovery scanning directed at various endpoints. |
| evt-00930 | hypotheses | hypothesis_not_hedged | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại |  | The flow may represent a reconnaissance attempt using active scanning techniques to probe for active services or open ports. |
| evt-00930 | observations | invented_number | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The source load sload value of 133,333,328.0 exceeds the 90th percentile of the training distribution. |
| evt-00830 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The source initiated connections with a high frequency (sload > p90) and showed a pattern of fanout activity where the same source connected to multiple destinations and ports. |
| evt-00830 | recommended_checks | confirmed_intrusion | confirmed_intrusion | giữ lại | giữ lại | giữ lại |  | Verify if network segmentation policies are correctly applied to prevent unauthorized lateral movement if a host is successfully compromised. |
| evt-00937 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | The source load is measured at 133,333,328.0, placing it above the p90 threshold of the training distribution. |
| evt-00913 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | The source demonstrates a high transmission rate (sload) exceeding the 90th percentile of the train distribution. |
| evt-00913 | recommended_checks | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring | quote_not_substring |  | Inspect boundary firewall and network intrusion detection logs for unauthorized traffic patterns originating from the source IP. |
| evt-00838 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Nguồn gửi đi dữ liệu với lưu lượng sload (239999984.0) nằm ngoài phân vị p90 so với dữ liệu huấn luyện. |
| evt-00838 | recommended_checks | confirmed_intrusion | confirmed_intrusion | giữ lại | giữ lại | giữ lại |  | Rà soát các chính sách phân đoạn mạng (Network Segmentation) để hạn chế khả năng quét và di chuyển ngang nếu hệ thống bị xâm nhập. |
| evt-00248 | observations | giữ lại | giữ lại | giữ lại | giữ lại | number_feature_mismatch |  | Các giá trị dttl (252) và sttl (254) đều nằm ngoài ngưỡng phân vị cao nhất (p90=29 cho dttl và p90=31 cho sttl) trong dữ liệu huấn luyện. |
| evt-00248 | observations | giữ lại | giữ lại | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent | Hoạt động mạng ghi nhận lưu lượng HTTP với chiều sâu giao dịch (trans_depth) vượt ngưỡng phân vị cao nhất. |
| evt-00377 | hypotheses | hypothesis_not_hedged | giữ lại | giữ lại | giữ lại | giữ lại |  | There is a possibility that this traffic represents a DoS-related attempt to exhaust endpoint resources. |
| evt-00377 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | The source is pushing traffic at a rate of 439,200,000.0 bits per second, which exceeds the 90th percentile of the training distribution. |
| evt-00254 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | The source initiated traffic at a rate of 510,000,000.0 bits per second, which is significantly above the 90th percentile of the training distribution. |
| evt-00254 | summary | giữ lại | giữ lại | giữ lại | unhedged_assertion | giữ lại |  | The network flow exhibits an unusually high transmission rate from the source host with no corresponding response from the destination. This pattern is characteristic of rapid probing activity. |
| evt-00396 | observations | invented_number | giữ lại | giữ lại | giữ lại | giữ lại |  | Giá trị dttl (252) nằm ngoài ngưỡng phân phối huấn luyện (p10-p90 đều là 29), gợi ý về lộ trình mạng hoặc hệ điều hành khác biệt. |

Đổi kết quả v3 -> v4: loại thêm {"unhedged_assertion": 3}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.

Đổi kết quả v3 -> v5: loại thêm {"number_feature_mismatch": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
