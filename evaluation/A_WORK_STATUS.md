# Công việc A / LongSei — cập nhật 03/12/2026

Mục tiêu: khép toàn bộ phần A trong ngày 03/12. Phần nào cần người khác thì ghi owner
và việc còn thiếu, không tự điền thay. Đây là chỉ mục tiến độ, không thay task manifest,
acceptance hay peer review. Chỉ mục evidence đầy đủ: `evaluation/reports/v1.0.0-A-evidence-index/index.md`.

## Trạng thái theo version

| Version / issue | Đã xong phía A | Còn chờ (owner) |
|---|---|---|
| v0.1 / #16 | Protocol, ZIP hashes, loader, replay, 18 boundary cases | — |
| v0.2 / #26 | Evaluator ML/ranking đủ mẫu số, paired validation adapter, intake CLI | — |
| v0.3 / #30 | Reconciliation/latency HTTP, giữ alert khi LLM lỗi, retry/restart | Phiếu R2 thật (D) |
| v0.4 / #34 | Công cụ audit gần trùng (#76); DEC01 **confirmed** (`docs/decisions.yaml`); DEC04 B ghi `locked` trong #79 (`15694c8`), cùng giá trị với protocol của A; protocol final ML frozen (`data/protocols/final-ml-tiered.v2.json`, thay v1); ma trận DATA-01–05 cập nhật; quy tắc mẫu số brief/retrieval cho DEC03/06. 8 key DEC01/DEC04 đã ghi vào `shared/policy.v1.yaml` (DEC04 có hiệu lực khi #79 merge). Handoff `v0.4.0-A-protocol-freeze-20261203.md` | B giải thích `split_manifest.json` cục bộ `92249537`; DEC03/06 (D), DEC05 (B+C+D), DEC07 (D+C) |
| v0.5 / #38 | `evaluation/final_ml.py` + 10 test: final test một lần, missing trong N, Wilson, lát hiếm, verdict; **Recall@K/Precision@K theo batch 10.000 event (P01), độ nhạy K, đối chứng candidate và thứ tự ngẫu nhiên** (acceptance OUTCOME). Protocol v2 chốt luật batch trước khi có score | **Đã chạy final test (03/12)** trên score B (`a8311ca`): recall đạt, **FPR@t_H 0,262–0,276% không đạt 0,25%**; Recall@50 = 6,52% chạm trần, hoà đối chứng (`evaluation/reports/v0.5.0-A-final-ml/`). Chờ B review kết quả. Lỗi brief nghiêm trọng (GUARDRAILS) chờ phiếu D |
| v0.6 / #42 | `evaluation/drift.py` + báo cáo drift (6/6 kịch bản alarm đúng; phát hiện 3 cột thiếu theo giai đoạn); HTTP smoke trên main `83acdfa` pass (sửa harness); 18/18 ca biên pass | Load đúng quy mô cần DEC05; chạy lại khi C bật bundle thật |
| v1.0 / #46 | Chỉ mục evidence 12 artifact kèm hash và lệnh tái chạy; rerun recipes; phần A cho release record điền trước (`evaluation/reports/v1.0.0-A-release-input/release-input.yaml`: dataset digest, 3 acceptance A/OUTCOME/GUARDRAILS kèm evidence và việc còn thiếu) | Một thành viên khác tái chạy độc lập; người giữ release record (#48) chép sang `versions/v1.0.0/release.yaml` |

## Việc đã làm cùng B/D (01–03/12)

| Issue / PR | Kết quả |
|---|---|
| #76 | Công cụ audit gần trùng; B đã chạy trên dữ liệu chuẩn (#79) |
| #77 / #79 | B-1 **no-go** ở K=50 (lợi 1,2–3,8 điểm %); B đã tính độ nhạy K và sửa MisdisposedAttack. A review: https://github.com/LongSei/SOC/pull/79#issuecomment-7345980760 |
| #75 | Bảng quét ngưỡng B-2 → t_R = 0,6173, t_H = 0,9496 (cap FPR 0,25%) |
| #85 (vào branch #79) | Ghi A review vào prereg; chứng minh 7/7 file dữ liệu B dùng = bản gốc đổi sang CRLF |
| #80, #84 | `.gitattributes`; sửa `validate_specs` chạy trên Windows |
| #78 | D-1 prereg: chờ D trả lời |
| #81, #82, #83 | A review phần roster/đơn vị chấm/mẫu số, gold/intent, relevance/provenance |

## Cách chạy tiếp

1. Final ML (khi có score B): xem `handoffs/v0.5.0/v0.5.0-A-final-ml-evaluator.md`.
2. Drift: `python -m evaluation.drift --source <dataset v2 hoặc zip> --output-dir <mới>`.
3. Smoke/fault trên backend C: `PYTHONPATH=. python tests/simulator/c_http_smoke.py ...` và
   `python tests/simulator/check_app_boundaries.py --source-ref origin/main --output <mới>/report.json`
   (môi trường cần starlette 1.10.0 như lockfile; xem handoff v0.6).
4. Worksheet D: `python -m evaluation.brief_reviews`; giữ full roster, missing/unresolved.

## Giới hạn

- DEC01 được ghi confirmed dựa trên việc B đã dùng gói v2 và đối soát CRLF; B phản đối thì revert. DEC04 do B khoá trong #79; #87 không sửa khối DEC04 để tránh conflict.
- Chưa chạy final test (chưa có score test). Không chạy final trên dữ liệu giả.
- Smoke/fault chạy với ML/brief mock của C; không phải đo chất lượng detection hay LLM.
