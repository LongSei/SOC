# A — Nhận dữ liệu và kiểm lại bàn giao v0.1.0

Đây là hướng dẫn nhận **dataset v2.0.0** cho input ML và fixture/replay A phục vụ v0.1.0. Dataset version không phải Event schema version hoặc milestone release. Task A vẫn `in_progress`, chờ review của B và consumer C. Theo dõi việc đã làm/chưa làm tại **[Issue #16](https://github.com/LongSei/SOC/issues/16)**; checklist snapshot nằm trong handoff A.

## Gói cần nhận

| Gói | Ai nhận | Byte | SHA256 |
|---|---|---:|---|
| `SOC-UNSW-v2-for-B.zip` | B | 224840469 | `affc2dcf9acee26e76cae1f943166647b2deb098cb23e263787db5e0ec1db77f` |
| `SOC-UNSW-v2-evaluator-A.zip` | A giữ riêng | 958181 | `1d269410fb4ac93d98f55563876d253654dac192688d2c81d3df6d077ed2aa08` |

Gói B chứa features/ids/metadata train-validation-test, targets train/validation, manifest, consumer helpers và ví dụ load. **Không chứa `test_ground_truth.csv`.** Gói evaluator A giữ nhãn test, không gửi kèm B. Các ZIP lớn không commit lên GitHub; cần chuyển file cho người nhận bằng kênh nhóm chọn. Chưa có URL tải remote được xác minh, nên không giả ghi “đã upload dataset”.

Manifest/cấu hình: [DATASET.md](DATASET.md), [protocol v2](protocols/unsw-nb15-prepare-split.v2.yaml), [checksum gói](reports/unsw-nb15-dataset-v2/bundle_checksums.json).

## Kiểm gói trước khi giải nén

Tại root repo, dùng Python 3.13 và môi trường riêng. Công cụ kiểm ZIP chỉ cần Python stdlib. Để load CSV bằng pandas cần dependencies A ở `data/requirements-prepare-split.txt`. Để chạy fixture/tests và consumer TestClient, cài thêm tooling riêng:

```sh
python -m pip install -r data/requirements-handoff-test.txt
```

Đây là các phiên bản trực tiếp đã kiểm, không phải dependency lock đầy đủ của sản phẩm và không thay lock của B/C.

```sh
python -m data.verify_handoff --consumer-bundle /path/to/SOC-UNSW-v2-for-B.zip --output artifacts/a-delivery-check.json
```

A có thể thêm `--evaluator-bundle /path/to/SOC-UNSW-v2-evaluator-A.zip` để kiểm gói riêng. Lệnh chỉ đọc ZIP, không giải nén hoặc train. Sai checksum, lẫn nhãn test, header/count/ID alignment sai hoặc helper không khớp source thì dừng bằng lỗi.

Sau khi pass, giải nén **gói B** vào một thư mục mới, không trộn v1/v2. Chạy `load_example.py` đi kèm hoặc dùng loader của repo:

```python
from pathlib import Path
from data.load_dataset import load_split

root = Path('/path/to/extracted-dataset-v2')
X_train, y_train, train_ids = load_split(root, 'train', with_labels=True)
# Fit preprocessing chỉ trên train. IDs để nối kết quả, không đưa vào features.
X_val, y_val, val_ids = load_split(root, 'validation', with_labels=True)
X_test, _, test_ids = load_split(root, 'test')
```

Kết quả đã kiểm lại:

| Split | Rows | Features | Targets qua loader |
|---|---:|---:|---|
| train | 1647531 | 43 | Có |
| validation | 205941 | 43 | Có |
| test | 205942 | 43 | Không |

`load_split(..., 'test', with_labels=True)` phải báo lỗi. Metadata/IP/time, labels/category và IDs tách khỏi X. Model B có thể project 37 features của bundle bên trong adapter; không sửa gói A hoặc tự chia lại split để khớp model.

Lần kiểm đầu dùng môi trường tích hợp sklearn 1.9.1, được giữ trong báo cáo lịch sử. Lượt bổ sung đã cài sạch đúng requirements prepare gốc với **sklearn 1.9.0**, Python 3.13.9, pandas 2.3.0, numpy 2.2.6, pyarrow 25.0.0; load cả ba split và chặn nhãn test đạt. Không train hoặc dùng test targets để chọn cấu hình.

Để tái lập đúng môi trường A đã kiểm, có thể dùng profile khóa cả dependencies gián tiếp (đã thử trên macOS arm64 / Python 3.13.9, chưa kiểm hệ điều hành khác):

```sh
python3.13 -m venv artifacts/venvs/a-handoff
artifacts/venvs/a-handoff/bin/python -m pip install -r data/requirements-handoff-clean.lock.txt
artifacts/venvs/a-handoff/bin/python -m pip check
artifacts/venvs/a-handoff/bin/python -m pytest tests/data tests/simulator -q
```

Đây là môi trường riêng cho A, không thay dependencies sản phẩm B/C. Kết quả: **50 tests + 9 subtests đạt**, metadata **26 tests đạt**, validator valid và pip check không có lỗi dependency.

## Replay và fixture biên cho C

- Runtime replay không nhãn: `data/fixtures/unsw-v2-development/runtime/replay.jsonl`, 50 Event development, schema Event `1.0.0`.
- [Bộ 18 ca biên riêng](fixtures/v0.1.0-a-boundaries/README.md) gồm valid, retry, conflict, no-label lồng dict/list, missing/type/version/timestamp/port và extra-field.
- Invalid cases chứa forbidden keys/giá trị synthetic có chủ đích; không trộn vào replay hoặc lấy nhãn detection của dòng gốc để chấm các ca đã sửa.

```sh
python -c 'from simulator.boundaries import verify_offline; print(verify_offline())'
python tests/simulator/check_app_boundaries.py --source-ref origin/main --output artifacts/a-boundaries-check-01.json
```

Boundary runner lấy snapshot app từ Git và dùng SQLite tạm/TestClient riêng; không gửi vào server demo, không sửa C, không gọi model/LLM thật. Dùng report path mới. **Exit 1 là consumer chưa đạt**, không phải lý do bỏ ca hoặc sửa expected cho xanh. Baseline `33a166c` hiện **7/18 pass**, 11 ca chờ C review; không tự áp đặt schema A 43 features cho mọi fixture v0.1 chưa thống nhất.

## HTTP smoke và đối soát

Sau khi C sửa và publish commit, fetch rồi chạy (thay `C_COMMIT` bằng SHA thực tế):

```sh
PYTHON=python bash simulator/test_http.sh artifacts/a-http-check-01 C_COMMIT
```

Script dùng server/SQLite tạm, không chạm server người dùng. Đối soát đủ run/event IDs, payload/features, retry/conflict và brief IDs. Harness hiện tại pin kỳ vọng luồng **mock v0.1** tạo alert/brief cho 50 Event; nếu consumer đã chuyển policy Not flagged thì cần thống nhất evaluator/outcome tương ứng, không ép tạo alert hoặc giảm mẫu số để làm pass.

Baseline smoke `33a166c` đã đạt 50 Event + gửi lặp, DB giữ 50 alerts/briefs đúng ID, không missing/extra/duplicate; không đại diện cho chất lượng detection/brief. Các kiểm thử biên mới được báo riêng, không dùng happy-path smoke để che các ca chưa đạt.

## Hồ sơ và việc còn chờ

- [Kiểm delivery ZIP/CSV/helpers](reports/v0.1.0-A-readiness/delivery-verification.json).
- [Kiểm loader ba split và chặn nhãn test](reports/v0.1.0-A-readiness/consumer-loader-verification.json).
- [Kiểm cài đặt sạch, tests A và loader với sklearn 1.9.0](reports/v0.1.0-A-readiness/clean-environment-verification.json).
- [Boundary actual vs expected](reports/v0.1.0-A-readiness/app-boundary-verification.json).
- [HTTP smoke baseline](reports/v0.1.0-A-readiness/baseline-http-smoke.json).
- [Handoff readiness](../handoffs/v0.1.0/v0.1.0-A-acceptance-readiness.md).

A đã chuẩn bị/check được các artifact trên; chưa có peer approval và chưa chuyển task/release sang done. Cần B nhận gói/review producer, C sửa và review consumer, rồi A chạy lại trên commit đã sửa. Không cần benchmark/ranking đầy đủ hoặc Gemini thật để kết thúc v0.1.0.
