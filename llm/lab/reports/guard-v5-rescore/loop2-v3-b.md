# Chấm lại offline theo nhiều phiên bản guard (phát lại, không gọi API)

Khai báo: `llm/lab/generation-guard.v5.json`. Variant R9, 29 event; guard gốc v3.

Kiểm tra phát lại: guard gốc tái tạo đúng kết quả = **True**.

| Guard | Claim đề xuất | Claim giữ lại | Tỷ lệ giữ lại | Cite sai thẻ feature (trong claim giữ lại) | Loại theo lý do |
|---|---|---|---|---|---|
| v3 | 215 | 191 | 0.8884 | 0/0 | {"feature_card_mismatch": 23, "remediation_executed": 1} |
| v4 | 215 | 189 | 0.8791 | 0/0 | {"feature_card_mismatch": 22, "number_feature_mismatch": 1, "remediation_command": 2, "remediation_executed": 1} |
| v5 | 215 | 191 | 0.8884 | 0/0 | {"feature_card_mismatch": 23, "remediation_executed": 1} |

| Event | Mục | Lý do v3 | Lý do v4 | Lý do v5 | Ghi chú | Nội dung |
|---|---|---|---|---|---|---|
| evt-00707 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00919 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00919 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00919 | recommended_checks | giữ lại | remediation_command | giữ lại |  |  |
| evt-00916 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00916 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00832 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00912 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00902 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00826 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00911 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00911 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00911 | recommended_checks | remediation_executed | remediation_executed | remediation_executed |  |  |
| evt-00844 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00844 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00846 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00846 | recommended_checks | giữ lại | remediation_command | giữ lại |  |  |
| evt-00842 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00830 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00937 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00913 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00913 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00847 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00838 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00377 | observations | feature_card_mismatch | feature_card_mismatch | feature_card_mismatch | card_absent |  |
| evt-00254 | observations | feature_card_mismatch | number_feature_mismatch | feature_card_mismatch | card_absent |  |

Đổi kết quả v3 -> v4: loại thêm {"remediation_command": 2}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 1.

Đổi kết quả v3 -> v5: loại thêm {}; giữ lại thêm (lý do v3) {}; cùng bị loại nhưng đổi lý do 0.
