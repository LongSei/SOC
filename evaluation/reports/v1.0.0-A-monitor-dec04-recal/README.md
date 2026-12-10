# v1.0.0-A: hiệu chỉnh lại ngưỡng monitor theo DEC04

**Trạng thái: protocol đã khai báo và commit, công cụ đã có test. Chưa chạy hiệu chỉnh, nên chưa có kết quả, chưa có
pass/fail và chưa có ngưỡng mới.** Ngưỡng đang dùng vẫn là `thresholds.v3.json` và `thresholds.ttl.v1.json`.

## Vì sao cần

Ngưỡng của monitor v3 (#153) và kênh ttl_drift (#160) được chọn với trạng thái `not_flagged`/`flagged` từ model cũ
`ml/bundle` (`v0.2.0_f2_optimized`, ngưỡng 0,85). Production v1.0.0 là DEC04 (`v0.2.0-baseline-seed-42`, 43 feature,
t_R 0,617296224162088, binary-review). README của #177 và known_limitations của #169 đã ghi điểm này.

## Kênh nào phụ thuộc trạng thái model

Mọi run của v3 và ttl-drift.v1 lấy reference là 500 event `not_flagged` đầu run, rồi đặt 4 cửa sổ sau event đóng
reference. Vì vậy trạng thái model ảnh hưởng tới ngưỡng theo ba mức:

| Mức | Kênh / ngưỡng (giá trị cũ) | Lý do |
|---|---|---|
| Trực tiếp | v3 drift, biến thể `not_flagged/global`, T = 2,35 | PSI chỉ trên event `not_flagged` |
| Trực tiếp | v3 chọn biến thể | theo tỷ lệ phát hiện dịch tổng hợp trên V_A, cửa sổ dịch được model chấm lại |
| Trực tiếp | ttl `flagged_in_support`, 0,75 | tính trên event flagged, cần ít nhất 10 event |
| Qua reference | v3 capture_trace, T_miss = 0,15 | so với tỷ lệ thiếu của reference `not_flagged` |
| Qua reference | ttl `psi_sttl` 0,5, `psi_dttl` 1,75 | PSI so với reference `not_flagged` |
| Chỉ vị trí cửa sổ | ttl `oos_triple` 0,02, `oos_state_triple` 0,02, `hi_ttl_share` (tắt) | thống kê chỉ dùng feature và support train; vị trí cửa sổ phụ thuộc trạng thái |
| Không phụ thuộc | v3 data_quality 0,20 | hằng số từ v2, không hiệu chỉnh; không chọn lại |
| Không phụ thuộc | `ttl-support.v1.json` | đếm khóa TTL trên train, không dùng model; dùng lại nguyên file |

Protocol chạy lại toàn bộ luật chọn ngưỡng cũ với trạng thái DEC04, kể cả nhóm "chỉ vị trí cửa sổ". Lý do: báo động giả
của kênh OR phải đo trên cửa sổ dựng theo DEC04. Report sẽ ghi riêng ngưỡng nào đổi, ngưỡng nào giữ nguyên.

## Protocol `data/protocols/monitor-dec04-recal.v1.json`

Protocol được commit riêng trước mọi lần chạy. Tóm tắt:

- **Dữ liệu:** chỉ validation của dataset v2 dựng lại từ raw (12/12 hash). V_A (parity 0, 103.124 dòng) dùng để chọn
  ngưỡng. V_B (parity 1, 102.817 dòng) là tập held-out đo báo động giả và độ nhạy. Công cụ ghi file ngưỡng trước khi tính
  bất kỳ thống kê nào trên V_B. Không nạp train, không nạp test, không đọc nhãn.
- **Model trạng thái:** bundle DEC04 đúng byte (manifest sha256 `0a74d868...`, như commit `5a1dc0d`). Công cụ từ chối
  chạy nếu sai manifest, sai `model_version` hoặc sai ngưỡng.
- **Luật chọn ngưỡng:** giữ nguyên luật của v3 và ttl-drift.v1 (lưới, mục tiêu 0,03/0,01, biên 1,5 x E, thứ tự hòa).
  Chỉ trạng thái model thay đổi.
- **Biến đổi:** S1-S4 chính và các liều mô tả, dịch đợt P1->P2 thật (P2->P1 chỉ mô tả). Với TTL: hop -1/-2/-5, hop +1
  (mô tả), hop -10 (mô tả, mới thêm) và TTL benign 31/29/0. Mỗi biến đổi chạy với p = 1,0, 0,5 và 0,2.
- **Luật chấp nhận:**
  - R1 v3 null any_alarm <= 0,05. R2 ttl null <= 0,01 (mức của protocol cũ).
  - R3 S1-S4 >= 0,80 và R6 TTL benign >= 0,95 giữ nguyên, không hạ.
  - R4 P1->P2 >= 0,80. R5 hop -1 >= 0,95.
  - R7: độ nhạy V_B không giảm quá 0,05 so với kết quả cũ, xét từng biến đổi.
  - Chỉ đề xuất ngưỡng mới khi R1, R2, R4, R5 và R7 cùng đạt. R3 và R6 báo đúng kết quả (ngưỡng cũ cũng không đạt hai
    luật này). Không đạt thì giữ ngưỡng cũ và ghi không đạt.

## Vì sao chưa chạy

Muốn chạy phải dựng lại dataset v2 từ raw (`data.prepare_grouped`, khoảng 3 phút trên 14 lõi, đọc khoảng 2,5 triệu dòng).
Sau đó phải chấm DEC04 trên validation và các cửa sổ biến đổi, tổng khoảng 4 triệu dòng. Lần hiệu chỉnh v3 và
ttl-drift.v1 trên máy thuê mất khoảng 10 phút cho mỗi phần. Quy tắc của dự án không cho chạy thí nghiệm cỡ này trên máy
cá nhân. Task này cũng không được dùng máy thuê. Workflow CI hiện có chỉ dùng fixture nhỏ, không tải raw UNSW-NB15. Vì
vậy phần chạy đang chờ người dùng duyệt chỗ chạy (máy thuê có trần chi phí, hoặc cách khác).

## Cách chạy khi được duyệt

Chạy từ root repo, ở commit đã push của branch này:

    python -m data.prepare_grouped --input-root RAW --output-root DS_V2
    git archive 5a1dc0d ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42 | tar -x -C BUNDLE_ROOT
    python -m pytest -p no:cacheprovider tests/evaluation -q
    python -m evaluation.monitor_dec04_recal --dataset-root DS_V2 \
        --bundle-dir BUNDLE_ROOT/ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42 \
        --output-dir OUT --commit "$(git rev-parse HEAD)"

Đầu ra trong `OUT`:

- Hai file ngưỡng ghi trước khi đụng V_B: `thresholds.drift.dec04.v1.json` và `thresholds.ttl.dec04.v1.json`. sha256 của
  hai file nằm trong report.
- `recal-report.json`, `null-windows.csv` và `summary.md`. `summary.md` có bảng ngưỡng cũ/mới, báo động giả và độ nhạy
  từng biến đổi kèm Wilson 95%, pass/fail R1-R7 và so sánh với kết quả cũ. Report còn có bảng ngưỡng cũ áp lên cửa sổ
  DEC04 (chỉ để so sánh).

Sau khi chạy, chép `summary.md`, `recal-report.json`, `null-windows.csv`, log và kết quả kiểm hash dataset vào thư mục này.
Chỉ chép hai file ngưỡng mới vào thư mục này khi `adopt_new_thresholds` là true.

## Nếu đạt: cách dùng ngưỡng mới (để PR sau làm)

- Giữ nguyên `thresholds.v3.json` và `thresholds.ttl.v1.json`. Hai file mới có `state_model` DEC04.
- `monitor_live` sẽ chọn file ngưỡng có `state_model.model_version` và `threshold` khớp model production phân giải từ
  registry. Không có file khớp thì monitor ghi rõ "ngưỡng hiệu chỉnh với model khác" thay vì dùng âm thầm.
- `monitor-status.v1` đã đọc đường dẫn file ngưỡng từ report của monitor (`thresholds_v3`,
  `descriptive_ttl.thresholds_file`). Vì vậy nó sẽ ghi đúng file mới mà không phải đổi schema.
- Cập nhật S12 trên branch tích hợp: chạy lại job `s12` và ghi số thật. Không chỉnh ngưỡng theo phiên S12.

## Kiểm tra đã có

`tests/evaluation/test_monitor_dec04_recal.py` kiểm các điểm sau:

- Protocol khớp DEC04, các file ngưỡng/report cũ chưa bị sửa (so sha256), support train giữ nguyên.
- Bundle sai byte bị từ chối.
- Luật R1-R7 và điều kiện đề xuất chạy đúng, đọc kết quả cũ từ report đã commit.
- Chạy đầu-cuối trên dữ liệu giả với scorer giả. Ngưỡng ghi trước V_B, và đổi mạnh V_B không làm đổi ngưỡng.
