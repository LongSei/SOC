# Vòng đời model của SOC Copilot

Tài liệu này nối các mảnh đã có thành một vòng: train, đăng ký, chạy shadow, gate, nâng model, theo dõi, phát hiện dịch phân phối rồi train lại. Mỗi bước ghi rõ ai làm, công cụ nào, bằng chứng nằm ở đâu.

| Bước | Ai | Công cụ / file | Bằng chứng |
|---|---|---|---|
| 1. Train trên máy thuê | B | `ml/train_compare.py`, preprocessing fit train-only, chọn ngưỡng trên V_A, xác nhận trên V_B | `training_receipt.json`, `manifest.json` trong bundle; báo cáo ngưỡng (ví dụ `ml/experiments/v0.4.0-B-threshold-sweep-v1/selection.json`) |
| 2. Đăng ký | B | PR thêm entry `stage: experiment` hoặc `shadow` vào `ml/registry/models.v1.json` (bundle_dir, manifest_sha256, threshold, validation_evidence) | `python -m evaluation.promotion_gate validate` trong CI |
| 3. Chạy shadow | A | `evaluation/online_pipeline.py` (workflow `online-monitor`, `model-promotion`): sản phẩm chạy model production, candidate chỉ ghi điểm bên ngoài | `online-report.json`: parity, bảng đồng thuận, Spearman, đánh giá có nhãn trên cohort demo |
| 4. Gate | A | `evaluation/promotion_gate.py`, protocol `data/protocols/model-promotion.v1.json` (R1-R6) | `promotion-decision.json` trong artifact của workflow `model-promotion` |
| 5. Nâng model | B đề xuất, C duyệt | PR đổi stage trong registry (shadow -> production, production cũ -> retired/shadow) và cấu hình server (`SOC_ML_BUNDLE_DIR`, `SOC_ML_THRESHOLD_OVERRIDE`) | Workflow `model-promotion` chặn PR nếu R6 không đạt |
| 6. Triển khai | C | Image Docker (`deployment/Dockerfile`, workflow `container`) | Smoke test container: ingest, trace, brief stub, dữ liệu còn sau restart |
| 7. Theo dõi | C + A | `GET /metrics` (Prometheus), `GET /api/v1/runs/{run_id}/events`, monitor drift của A | Report monitor theo cửa sổ: PSI, chất lượng dữ liệu, KPI vận hành |
| 8. Dịch phân phối và train lại | A báo, B quyết | Alarm drift; đánh giá theo thời gian `evaluation/temporal_shift.py` | Issue mở cho B kèm report; train lại quay về bước 1 |

## Nguyên tắc

- Gate không tự sửa registry và không tự deploy. Mọi thay đổi production là PR có người duyệt.
- Không model nào lên production mà không qua shadow trong sản phẩm thật (cùng backend, cùng simulator, cùng API reader).
- Ngưỡng chọn trên validation (V_A), xác nhận trên V_B; không dùng test để chọn.
- LLM không đổi prediction hay priority; nhánh shadow và monitor chỉ đọc.
- Gate kiểm vận hành và không thay đánh giá khoa học: cohort demo lấy từ validation, nên R5 không chứng minh model tốt hơn trên dữ liệu mới.

## Trạng thái hiện tại (2026-12-09)

- Production trên `main`: `v0.2.0_f2_optimized` (`ml/bundle`, ngưỡng 0,85). Recall validation 0,986, thấp hơn recall_target 0,995 của DEC04.
- Shadow: `v0.2.0-baseline-seed-42` với t_R = 0.617296224162088 (DEC04). Bundle trên `main` chưa load được vì lệch byte CRLF; #116 sửa.
- Experiment: tầng 2 phân loại loại tấn công (#122, #123), chưa có bundle trong repo.

## Đề xuất nâng model (2026-12-10, PR draft, chưa duyệt)

- Bản ghi: `ml/registry/promotions/dec04-seed42-binary-review.v1.json` (phiếu tư vấn, số liệu, điều kiện, rollback).
- Registry trong PR: `v0.2.0-baseline-seed-42` lên production, chỉ `binary-review` tại t_R, t_H tắt; `v0.2.0_f2_optimized` sang shadow để rollback. `ml/bundle` không bị xóa hay sửa.
- Cấu hình runtime: `SOC_ML_BUNDLE_DIR` và `SOC_ML_THRESHOLD_OVERRIDE` trong `deployment/server.env.example`. Rollback: đặt `SOC_ML_BUNDLE_DIR=ml/bundle` và `SOC_ML_THRESHOLD_OVERRIDE=` (trống = ngưỡng 0,85 trong metadata bundle), không xóa 2 dòng vì compose dùng bundle DEC04 khi biến vắng mặt, rồi restart, sau đó PR đổi stage ngược lại (`deployment/RUNBOOK.md` mục 7). Override không thuộc mục registry của bundle đang nạp thì `/ready` 503 và event Unscored.
- Thứ tự merge: #116, #121, #127, rồi PR đề xuất. Trạng thái trên chỉ đổi khi PR đề xuất được B và C duyệt và merge.
