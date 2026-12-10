# v1.0.0-A: hiệu chỉnh lại ngưỡng monitor theo DEC04

**Trạng thái: đã chạy trên máy thuê, đúng commit `2efd6e9` (công cụ) và protocol `ea7a345`. R1, R2, R4, R5, R7 đạt.
R3, R6 không đạt. Theo protocol, điều kiện đề xuất ngưỡng mới đạt (`adopt_new_thresholds = true`).** Hai file ngưỡng mới
`thresholds.drift.dec04.v1.json` và `thresholds.ttl.dec04.v1.json` nằm trong thư mục này. Ngưỡng monitor đang dùng vẫn là
`thresholds.v3.json` và `thresholds.ttl.v1.json`. PR này không sửa hai file đó và không nối file mới vào monitor (xem mục
"Bước sau").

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

## Kết quả (V_B, held-out)

Chi tiết đầy đủ ở `summary.md` và `recal-report.json`. Cửa sổ null là `null-windows.csv`, log chạy là `run-log.txt`.

- **Dữ liệu:** dataset v2 dựng lại từ raw trên máy thuê. 8/8 file train_* và validation_* khớp hash của
  `data/reports/unsw-nb15-dataset-v2/split_manifest.json` (`rebuild-hash-check.json`). Các file test_* bị xóa ngay sau
  bước dựng, không hash và không đọc. Dòng `test_files_removed 0` trong `run-log.txt` là số file test_* còn lại sau khi
  xóa. Công cụ chỉ nạp validation: V_A 103.124 dòng, V_B 102.817 dòng.
- **Model trạng thái:** DEC04 (`v0.2.0-baseline-seed-42`, t_R 0,617296224162088, manifest `0a74d868...`), 0 lỗi chấm.
  Tỷ lệ flagged: V_A 0,0611, V_B 0,0618.
- **Kiểm tra trên máy thuê:** `pytest tests/evaluation -q` cho 264 passed, ở cùng commit.
- **Thứ tự khóa:** hai file ngưỡng ghi ra lúc 118 giây, trước mọi tính toán trên V_B. sha256 của hai file trong
  `recal-report.json` (`frozen_threshold_files_sha256`) khớp với file trong thư mục này.
- **Cửa sổ:** mỗi tập có 66 run (33 ở P1, 33 ở P2), tức 264 cửa sổ null.

### Luật chấp nhận

| Luật | Kết quả trên V_B | Mức | Kết quả |
|---|---|---|---|
| R1 v3 null any_alarm | 3/264 = 0,0114 (Wilson 95% [0,0039; 0,0329]; bootstrap cụm run [0; 0,0265]) | <= 0,05, >= 20 cửa sổ | đạt |
| R2 ttl_drift null | 0/264 = 0 (Wilson 95% [0; 0,0143]; bootstrap cụm run [0; 0]) | <= 0,01, >= 200 cửa sổ | đạt |
| R3 v3 S1-S4 | S1 264/264 = 1; S2 183/264 = 0,693; S3 264/264 = 1; S4 5/264 = 0,019 | mỗi dịch >= 0,80 | **không đạt** (S2, S4) |
| R4 v3 P1->P2 thật | 132/132 = 1 | >= 0,80 | đạt |
| R5 ttl hop -1, p = 1,0 | 264/264 = 1 | >= 0,95 | đạt |
| R6 ttl benign 31/29/0, p = 1,0 | 116/264 = 0,439 | >= 0,95 | **không đạt** |
| R7 độ nhạy không giảm quá 0,05 | 17/17 trường hợp đạt. Giảm lớn nhất: benign p = 0,2, -0,015 (0,174 -> 0,159) | từng trường hợp | đạt |

Đề xuất dùng ngưỡng mới (R1, R2, R4, R5, R7 cùng đạt): **có**. R3 và R6 không đạt, đúng như ngưỡng cũ (S2 0,697, S4
0,008, benign 0,447). Protocol không hạ mức hai luật này và không dùng chúng để chặn đề xuất. Vì vậy monitor vẫn **không**
bắt được dịch S4 (nhiễu tỷ lệ 0,5) và TTL benign 31/29/0 ở mức yêu cầu. S2 (bytes x2) chỉ bắt được khoảng 69%.

### Ngưỡng nào đổi

| Kênh | Tham số | Cũ (ml/bundle, 0,85) | Mới (DEC04) |
|---|---|---|---|
| v3 | biến thể drift | not_flagged/global | not_flagged/global |
| v3 | drift T | 2,35 | 2,35 |
| v3 | capture_trace T_miss | 0,15 | 0,15 |
| v3 | data_quality | 0,20 (không chọn lại) | 0,20 |
| ttl_drift | oos_triple / oos_state_triple | 0,02 / 0,02 | 0,02 / 0,02 |
| ttl_drift | psi_sttl | 0,5 | 0,5 |
| ttl_drift | **psi_dttl** | **1,75** | **2,45** |
| ttl_drift | flagged_in_support | 0,75 | 0,75 |
| ttl_drift | hi_ttl_share | tắt | tắt |

Chỉ `psi_dttl` đổi. Lý do: cực trị null trên V_A với reference DEC04 là 1,626 (cũ 1,164), và luật biên 1,5 x E cho
2,45. `flagged_in_support` chỉ tính được trên 150/264 cửa sổ null V_A. Các cửa sổ còn lại có dưới 10 event flagged.

### So sánh mô tả (không thuộc luật)

- Ngưỡng cũ áp lên cửa sổ DEC04 của V_B: v3 null 3/264 (giống ngưỡng mới, vì ngưỡng v3 không đổi), ttl_drift null 1/264
  = 0,0038. Mức này vẫn dưới 0,01, nhưng ngưỡng mới cho 0/264.
- Báo động giả v3 trên V_B dồn ở P1: 3/132, còn P2 0/132. Kênh gây báo động là drift (feature hàng đầu: `service` 2 lần,
  `ct_srv_dst` 1 lần). capture_trace và data_quality đều 0/264.
- Dose-response, P2->P1, hop +1 và hop -10 nằm ở bảng "Mô tả thêm" của `summary.md`. Hop -10 bắt được 264/264 ở cả ba
  mức p. Hop +1 bắt được 0,66 / 0,60 / 0,42.

## Giới hạn của kết quả

- R7 so ước lượng điểm của hai lần dựng cửa sổ khác nhau, vì vị trí cửa sổ đổi theo trạng thái model. Đây không phải
  cặp cửa sổ trùng nhau.
- Null là các cửa sổ liên tiếp trên validation, mật độ khoảng 5% luồng gốc, như v3. Validation đã dùng để chọn model và
  t_R. Ở đây validation chỉ dùng cho monitor không nhãn.
- Ngưỡng gắn với DEC04 tại t_R. Nếu production đổi model hoặc ngưỡng thì phải hiệu chỉnh lại.

## Cách chạy lại

Đã chạy theo đúng các lệnh dưới đây, từ root repo ở commit `2efd6e9`. Sau bước dựng, xóa test_* và chỉ kiểm
hash 8 file train_*/validation_*:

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

Các file trên, log chạy và kết quả kiểm hash dataset đã được chép vào thư mục này. Hai file ngưỡng mới cũng được chép,
vì `adopt_new_thresholds` là true.

## Bước sau: dùng ngưỡng mới (PR sau, cần B review)

PR này chỉ ghi kết quả và đề xuất file ngưỡng mới. Không sửa file ngưỡng mà monitor đang dùng. Việc đưa hai file mới vào
`monitor_follow` (#183) và compose (#185) là bước sau. Bước đó cần B review trạng thái DEC04/t_R trước khi làm.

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
