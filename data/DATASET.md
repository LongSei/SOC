# Bộ dữ liệu chuẩn A bàn giao cho B

**Bộ hiện hành: UNSW dataset v2.0.0** — cấu hình tại [protocol v2](protocols/unsw-nb15-prepare-split.v2.yaml). A chốt input này theo yêu cầu người dùng ngày 2026-10-26; consumer dùng đúng artifact/checksum, không tự split lại. Phiên bản dataset không phải phiên bản Event API.

**[Checklist nhận gói, kiểm checksum và readiness v0.1.0](HANDOFF_V010.md)** — có công cụ kiểm ZIP/CSV/helpers, bằng chứng loader và bộ fixture biên riêng cho C.

## Quyết định đã thực hiện

- 4 raw CSV theo source checksum; raw bất biến.
- Exact dedup trên 49 chuỗi cột nguồn, giữ bản đầu: 2.540.047 → 2.059.414 dòng.
- 43 model features, loại srcip/dstip/stime/ltime/label/attack_cat và IDs.
- Port là encoding số của token nguồn; hex→decimal, không parse được/ngoài 0..65535→-1. `-1` là sentinel, không xác nhận đây là transport port lỗi. ICMP/ESP giữ proto và token gốc trong metadata. B áp dụng đúng rule này ở serving, không tự đổi encoding hoặc suy severity từ port.
- Mapping category: trim, Backdoors→Backdoor; label 0 thiếu category→Normal. Binary label không bị đổi. Không gộp/xóa các category khác để làm đẹp chỉ số.
- Missing numeric giữ null/blank; service '-' giữ nguyên. B fit imputer/encoder/scaler chỉ trên train; validation/test/inference dùng pipeline đã lưu.
- **Grouped stratified split, seed 42:** cùng 43 features sau parse/null equality chỉ thuộc một split. Giữ chính xác quota binary label/số dòng 80/10/10 của v1. Không xóa thêm mẫu hoặc gán lại nhãn. Nhóm có binary targets mâu thuẫn hoặc không thể xếp đủ quota thì fail thay vì phá nhóm.
- V1 là lịch sử để đối chiếu, không còn là bộ consumer dùng để train. Split IDs v2 khác v1; không trộn file hai version.

## B nhận và dùng thế nào

Giải nén `SOC-UNSW-v2-for-B.zip` rồi chạy từ root repo với dependency của `data/requirements-prepare-split.txt`:

```python
from pathlib import Path
from data.load_dataset import load_split

root = Path('/path/to/extracted-dataset-v2')
X_train, y_train, train_ids = load_split(root, 'train', with_labels=True)
X_val, y_val, val_ids = load_split(root, 'validation', with_labels=True)
X_test, _, test_ids = load_split(root, 'test')
```

X có đúng 43 cột theo manifest, không ID/metadata/attack_cat. y là binary label. IDs đi riêng để nối predictions. Loader kiểm checksum và alignment; không cấp target test. B giữ nguyên split, không fit transform trên validation/test và không đọc test labels để chọn model/ngưỡng. B tự chọn thuật toán/encoding trong pipeline train-only, giữ interface features và source rule đã chốt.

Mỗi split có features/ids/metadata cùng thứ tự; train và validation có ground_truth riêng. File test_ground_truth chỉ ở gói evaluator A, không có trong gói B. Metadata giữ IP/time/proto/port raw, không đưa vào X. Không coi metadata thời gian là một model time-series; protocol hiện tại phân loại flow records.

## Tái lập và kiểm tra toàn bộ phía A

```sh
python -m data.prepare_grouped --input-root /path/to/raw --output-root /path/to/new-dataset-v2
python -m data.verify_prepared /path/to/new-dataset-v2 --input-root /path/to/raw
python -m unittest discover -s tests/data -p 'test_*.py'
```

Notebook [03_unsw_canonical_dataset_v2.ipynb](notebooks/03_unsw_canonical_dataset_v2.ipynb) lưu output chạy thật. [Handoff v2](../handoffs/v0.1.0/v0.1.0-A-dataset-v2.md) chứa số lượng, hashes và kết quả kiểm tra. Các gói lớn lưu ngoài Git; code, protocol, manifest và evidence lưu trong repo.

Không cần consumer xác nhận lại các rule này để A tiếp tục replay/simulator. Input được chuẩn hóa để dùng trực tiếp; chưa tuyên bố chất lượng ML, final benchmark hoặc milestone tuần 4 đạt. Phần còn lại của A là replay/HTTP simulator/evaluator và integration evidence theo spec.
