# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 29 event; guard gốc v3.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v3 | 201 | 180 | 0.8955 | 0/0 | {"feature_card_mismatch": 20, "remediation_executed": 1} |
| v4 | 201 | 171 | 0.8507 | 0/0 | {"feature_card_mismatch": 18, "number_feature_mismatch": 10, "remediation_command": 1, "remediation_executed": 1} |
| v5 | 201 | 180 | 0.8955 | 0/0 | {"feature_card_mismatch": 20, "remediation_executed": 1} |

| Event | Mục | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|
| evt-00824 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00707 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00978 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00978 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00978 | recommended_checks | remediation_executed | remediation_executed | remediation_executed |  |  |
| evt-00919 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00916 | observations | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent |  |
| evt-00784 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00832 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00836 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00836 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00912 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00912 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00348 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00826 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00846 | observations | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent |  |
| evt-00930 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00842 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00842 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00830 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00830 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00937 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00913 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00326 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00838 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00377 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00377 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00254 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |
| evt-00254 | recommended_checks | giữ lại | remediation_command | giữ lại |  |  |
| evt-00396 | observations | giữ lại | number_feature_mismatch | giữ lại |  |  |

Đổi kết quả v3 -> v4: loại thêm {"number_feature_mismatch": 8, "remediation_command": 1}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 2.

Đổi kết quả v3 -> v5: loại thêm {}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
