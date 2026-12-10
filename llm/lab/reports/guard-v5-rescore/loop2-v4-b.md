# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 29 event; guard gốc v3.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v3 | 205 | 185 | 0.9024 | 0/0 | {"feature_card_mismatch": 17, "placeholder_invalid": 1, "remediation_executed": 1, "runtime_guard:ERR_LLM_PROTOCOL_ASSERTION": 1} |
| v4 | 205 | 175 | 0.8537 | 0/0 | {"feature_card_mismatch": 15, "number_feature_mismatch": 11, "placeholder_invalid": 1, "remediation_command": 1, "remediation_executed": 1, "runtime_guard:ERR_LLM_PROTOCOL_ASSERTION": 1} |
| v5 | 205 | 185 | 0.9024 | 0/0 | {"feature_card_mismatch": 17, "placeholder_invalid": 1, "remediation_executed": 1, "runtime_guard:ERR_LLM_PROTOCOL_ASSERTION": 1} |

| Event | Mục | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|
| evt-00824 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00824 | observations | runtime_guard:ERR_LLM_PROTOCOL_ASSERTION | runtime_guard:ERR_LLM_PROTOCOL_ASSERTION | runtime_guard:ERR_LLM_PROTOCOL_ASSERTION |  |  |
| evt-00707 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00455 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00919 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00916 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00837 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00832 | observations | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent |  |
| evt-00832 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00836 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00912 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00912 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00902 | observations | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent |  |
| evt-00911 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00911 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00911 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00846 | recommended_checks | remediation_executed | remediation_executed | remediation_executed |  |  |
| evt-00930 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00842 | hypotheses | placeholder_invalid | placeholder_invalid | placeholder_invalid | unknown_feature |  |
| evt-00842 | recommended_checks | giữ lại | remediation_command | giữ lại |  |  |
| evt-00937 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00913 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00913 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00847 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00847 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00838 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00838 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00838 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00377 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00396 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |

Đổi kết quả v3 -> v4: loại thêm {"number_feature_mismatch": 9, "remediation_command": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 2.

Đổi kết quả v3 -> v5: loại thêm {}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
