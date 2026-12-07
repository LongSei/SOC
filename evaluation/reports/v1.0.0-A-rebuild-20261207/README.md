# Build lại dataset v2 từ raw và khớp hash (07/12/2026)

Mục đích: tái lập độc lập gói dữ liệu A (#46) và có input thật cho `evaluation/ranking_metrics.py`
và monitor drift v2. Gói zip gốc không có trong Git nên dataset được build lại từ raw.

- Raw: 8 file UNSW-NB15 tải từ Kaggle `mrwellsdavid/unsw-nb15`; SHA-256 cả 8 file khớp
  `data/manifests/unsw-nb15-kaggle-v1/file_manifest.csv` (`raw-checksums.txt`, kiểm cả trước khi upload).
- Code: commit `ec43ff0` của branch `v1.0/a-ranking-metrics-drift`, dependency theo
  `data/requirements-prepare-split.txt`, Python 3.11.18, một máy CPU thuê trên cloud (thông tin máy không ghi lại).
- Lệnh: `python -m data.prepare_grouped`, rồi `python -m data.verify_prepared --input-root` (exit 0).

## Kết quả

| Kiểm tra | Kết quả |
|---|---|
| 12 CSV (train/validation/test × features/ids/ground_truth/metadata) so với `data/reports/unsw-nb15-dataset-v2/split_manifest.json` | 12/12 khớp |
| `test_ids`, `test_ground_truth`, `test_metadata` so với hash trong `data/protocols/final-ml-tiered.v2.json` (đã freeze) | 3/3 khớp |
| `validation_ids`, `validation_ground_truth` so với bản B dùng (`ml/reports/v0.4.0-B-error-analysis-fixed/validation/`) | 2/2 khớp |
| Dedup | 2.540.047 → 2.059.414 dòng, như handoff v2 |

Kết luận: dataset v2 tái lập được byte-for-byte từ raw công khai bằng code trên repo. Đây là lần
chạy của tác giả (agent), không thay review độc lập của B.

`run-log.txt` là log toàn bộ lần chạy (build, drift v2, ranking metrics); dataset build ra không lưu vào Git.
