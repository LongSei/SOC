# Kiến trúc và ranh giới trách nhiệm

Một repository, bốn component logic; không bắt buộc bốn microservice. Ingestion nhận HTTP, nội bộ có thể dùng module/worker tùy stack đã chốt.

| Component | Sở hữu | Đầu ra cho component khác |
|---|---|---|
| A | Data preparation, simulator, evaluator | Event không nhãn; split/replay manifests; evaluator reports |
| B | Features/preprocessing, train và serving | Prediction; model bundle; policy chọn trên validation |
| C | Ingestion, auth, validation, store, queue, UI shell/alerts/actions | Alert và BriefJob; API đọc/UI; audit |
| D | RAG/LLM, output validation, UI brief | BriefResult; passage/source references và fallback |

C là writer duy nhất của event/alert/case/audit. D không ghi app database; B không tự đổi app state. A giữ ground truth ngoài runtime. UI brief thuộc D, shell/alerts/actions thuộc C; props/API phải thống nhất để tránh sửa cùng file.

Luồng: A simulator → C ingestion → B inference → C policy/store → UI. Sau alert, C gửi BriefJob → D retrieval/LLM → C kiểm tra BriefResult/lưu → UI brief. A evaluator join ID với nhãn riêng.

Contracts hiện là catalog đề xuất. Task tuần 4 phải bổ sung executable schema, feature allowlist/unit, errors và fixture tests. Schema pass chưa xác nhận đúng chuyên môn hay model tốt.
