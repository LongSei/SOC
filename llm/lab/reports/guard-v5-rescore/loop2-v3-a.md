# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 29 event; guard gốc v3.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v3 | 228 | 198 | 0.8684 | 0/0 | {"confirmed_intrusion": 1, "feature_card_mismatch": 27, "invented_number": 1, "remediation_executed": 1, "runtime_guard:ERR_LLM_SERVICE_ASSERTION": 1} |
| v4 | 228 | 197 | 0.864 | 0/0 | {"confirmed_intrusion": 1, "feature_card_mismatch": 26, "invented_number": 1, "number_feature_mismatch": 2, "remediation_executed": 1, "runtime_guard:ERR_LLM_SERVICE_ASSERTION": 1} |
| v5 | 228 | 197 | 0.864 | 0/0 | {"confirmed_intrusion": 1, "feature_card_mismatch": 27, "invented_number": 1, "number_feature_mismatch": 1, "remediation_executed": 1, "runtime_guard:ERR_LLM_SERVICE_ASSERTION": 1} |

| Event | Mục | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|
| evt-00707 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00978 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00919 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00919 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00916 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00837 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00837 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00784 | hypotheses | runtime_guard:ERR_LLM_SERVICE_ASSERTION | runtime_guard:ERR_LLM_SERVICE_ASSERTION | runtime_guard:ERR_LLM_SERVICE_ASSERTION |  |  |
| evt-00784 | observations | giữ lại | number_feature_mismatch | number_feature_mismatch |  |  |
| evt-00784 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00832 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00836 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00912 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00912 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00902 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00911 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00844 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00846 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00930 | observations | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent |  |
| evt-00842 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00830 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00937 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00913 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00913 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00326 | observations | invented_number | invented_number | invented_number |  |  |
| evt-00326 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00847 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00838 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00377 | limitations | confirmed_intrusion | confirmed_intrusion | confirmed_intrusion |  |  |
| evt-00377 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00377 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00254 | recommended_checks | remediation_executed | remediation_executed | remediation_executed |  |  |

Đổi kết quả v3 -> v4: loại thêm {"number_feature_mismatch": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 1.

Đổi kết quả v3 -> v5: loại thêm {"number_feature_mismatch": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
