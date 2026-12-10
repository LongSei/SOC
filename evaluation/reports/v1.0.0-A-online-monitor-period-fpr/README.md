# Online monitor: production/shadow theo registry và FPR theo đợt ghi P1/P2 (11/12/2026)

Protocol khai báo trước: `data/protocols/online-monitor-registry-period-fpr.v1.json` (commit `a1b1ddc`, trước code).
Điều kiện C3 và C4c của #132. Kết quả dưới đây là run CI `online-monitor` `48627121310` (push) ở commit `06f35d1`
(`ci-48627121310/`). Server log thô chỉ có trong artifact của run, không commit.

## C3: production và shadow theo registry

- Registry ở commit này: production `v0.2.0_f2_optimized` (`ml/bundle`, ngưỡng 0,85 từ metadata, không override),
  shadow `v0.2.0-baseline-seed-42` (t_R 0,617296224162088, override vì metadata bundle không có ngưỡng).
- Server chạy đúng bundle production của registry: acceptance mới `served_model_version_matches_registry` đạt
  (mọi prediction success mang `v0.2.0_f2_optimized`). Parity 1.000/1.000 event mỗi cohort, chênh score 0,0.
- Seed 42 load từ checkout (không cần pin `40b792c` nữa vì #116 đã merge).
- Run `model-promotion` `48627361724` (pull_request, merge commit `0d1c8e7`): nhánh shadow chạy với `--registry` của
  gate, `eligible_for_promotion_pr`, R1-R5 đạt, R6 đạt (`production_changed: false`).

## C4c: FPR theo đợt ghi (cohort demo, evaluator)

Đợt ghi lấy từ `stime` trong `evaluator/ground_truth.csv`: trước 2015-02-01 UTC là P1, từ đó là P2. Event runtime
không có `stime`. Benign không có prediction tính là không gắn cờ và vẫn trong mẫu số (ở run này bằng 0).

| Model | Đợt | Benign (mẫu số) | FP | FPR | Wilson 95% | Benign thiếu prediction | Attack | Recall |
|---|---|---:|---:|---:|---|---:|---:|---:|
| Production `v0.2.0_f2_optimized` (0,85) | P1 | 0 | 0 | không tính được | - | 0 | 0 | - |
| Production `v0.2.0_f2_optimized` (0,85) | P2 | 737 | 15 | 2,035% | 1,237-3,331% | 0 | 263 | 0,9962 |
| Shadow `v0.2.0-baseline-seed-42` (t_R) | P1 | 0 | 0 | không tính được | - | 0 | 0 | - |
| Shadow `v0.2.0-baseline-seed-42` (t_R) | P2 | 737 | 23 | 3,121% | 2,088-4,639% | 0 | 263 | 1,0000 |

Unknown: 0 dòng. Tổng 1.000 dòng, tất cả thuộc P2.

## Đọc kết quả và giới hạn

- **FPR P1 không tính được trên cohort này**: cohort demo là cửa sổ `stime` 18/02/2015, toàn bộ là P2, đúng như
  protocol đã khai báo trước. Không đổi cohort để có số P1. Muốn có FPR P1 online cần một cohort có nhãn từ đợt P1
  (fixture mới dựng từ dataset). Việc đó chưa làm.
- FPR P2 của cả hai model trên cohort này (2,0% và 3,1%) cao hơn nhiều so với trần 0,25% của DEC04. Cohort là cửa sổ
  1.000 event nhiều tấn công (26,3%), lấy từ validation đã dùng để chọn model và ngưỡng, nên số chỉ mô tả, không
  phải benchmark và không so trực tiếp được với FPR toàn validation. FPR theo đợt không phải acceptance và không
  vào gate.
- Hướng chênh FPR giữa hai model (seed 42 tại t_R gắn cờ thêm 8 benign) khớp với bảng shadow của #121 trên cùng
  cohort.
