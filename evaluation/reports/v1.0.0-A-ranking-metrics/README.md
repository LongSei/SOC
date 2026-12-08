# Chỉ số xếp hạng bổ sung (#110): baseline thật (07/12/2026)

Công cụ `evaluation/ranking_metrics.py` (sha `5cb395782b65…`), định nghĩa trong
`data/protocols/ranking-metrics.v1.proposed.json` (chưa được B duyệt). Dữ liệu build lại từ raw,
hash khớp (xem `../v1.0.0-A-rebuild-20261207/`). Ngưỡng t_R/t_H lấy nguyên từ `final-ml-tiered.v2`.
Score: validation từ `ml/reports/v0.4.0-B-error-analysis-fixed/validation/scores/`, test từ
`ml/reports/v0.5.0-B-final-test-scores/`; baseline và đối chứng (candidate) seed 42/43/44.

- `validation/`: dùng để so model. Lưu ý t_R/t_H được chọn trên V_A, là một nửa validation, nên
  các chỉ số có ngưỡng trên validation một phần là in-sample.
- `test-post-hoc/`: mô tả bổ sung cho bundle đã chạy final test một lần (03/12). Không chọn lại
  ngưỡng, K hay model từ kết quả này.

## Số chính (21 batch × 10.000 event theo stime, 13 batch có attack)

| | Validation (seed 42/43/44) | Test post-hoc (seed 42/43/44) |
|---|---|---|
| FP tại t_R, tổng 21 batch | 2.709 / 2.700 / 2.689 | 2.812 / 2.811 / 2.796 |
| FP tại t_R mỗi batch có attack (13 batch), trung vị / max | 215-217 / 259-263 | 228-229 / 264-266 |
| FP tại t_R ở 8 batch không có attack | 0 | 0 |
| FP tại t_H, tổng | 494 / 504 / 500 | 514 / 526 / 540 |
| FP xen giữa trước khi bắt 90% attack, tổng 13 batch | 439 / 434 / 447 | 521 / 519 / 532 |
| Batch không đạt 90% tại t_R | 0 | 0 |
| AP macro (batch có attack), baseline | 0,98696 / 0,98691 / 0,98676 | 0,98495 / 0,98485 / 0,98491 |
| AP macro, đối chứng | 0,98710 / 0,98695 / 0,98696 | 0,98516 / 0,98495 / 0,98506 |
| Baseline so với đối chứng theo batch, AP thắng/hòa/thua | 4/0/9, 6/0/7, 4/0/9 | 4/0/9, 5/0/8, 4/0/9 |

- Khác Recall@50 (hòa 12-13/13 batch), các chỉ số này **phân biệt được** hai model: đối chứng nhỉnh
  hơn baseline về AP ở đa số batch, nhưng chênh rất nhỏ (0,00004-0,00021 AP) và batch liền
  thời gian tương quan, nên chỉ mô tả, không kết luận ý nghĩa thống kê.
- Tải FP thật của analyst tại t_R: trung vị khoảng 215-230 alert sai mỗi batch 10.000 event có
  attack, và 0 ở batch không có attack. (Cột trung vị trong `summary.md` tính trên cả 21 batch, gồm
  8 batch bằng 0, nên thấp hơn: 159-163 validation, 181-183 test.) Trung vị số FP analyst gặp trước khi bắt đủ 90% attack của batch là 28-31 (validation) và 34-39 (test).
- FP tổng tại t_R khớp `final-ml-report.json` (ví dụ seed 42: 12.759 alert − 9.947 TP = 2.812).
- Recall theo loại tấn công nằm trong `summary.md`; Fuzzers recall@t_H khoảng 60,5% như report v0.5.

Chưa có target cho các chỉ số này; chỉ số chính để chọn model cần B và A chốt trước khi chấm model mới.
