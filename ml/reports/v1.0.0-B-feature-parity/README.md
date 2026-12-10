# v1.0.0-B: audit đồng nhất danh sách feature (C13, 37 so với 43)

Task C13 (ưu tiên 1). A làm thay phần ML theo cho phép của người dùng; B là owner `ml/` và quyết định cuối, C review phần adapter. Báo cáo chỉ đọc artifact đã có, không train, không đổi model, preprocessing, ngưỡng hay `docs/decisions.yaml`.

Câu hỏi: `ml/bundle/manifest.json` (production, `v0.2.0_f2_optimized`) có 37 cột, DEC04 ghi "baseline 43-feature bundle". Chênh 6 cột là cột nào, có giải thích được không, có rủi ro leakage hay mã hóa không, và cách khóa để không lệch lại.

## 1. Luật chấp nhận (khai báo trước kết quả)

Khai báo trong `protocol.v1.json`, commit `6d71813` trước khi chạy audit và chấm lại:

- A1: với mỗi bundle, `manifest.model_feature_columns` == `model.feature_names_in_` == `PredictionAdapter.model_feature_columns`, cùng thứ tự; input preprocessor == `adapter.event_feature_columns`; bundle 43 cột có cột event == `split_manifest.feature_columns` == `event.schema.json` required. Số chênh không giải thích được phải bằng 0.
- A2: không danh sách nào chứa srcip, dstip, stime, ltime, label, attack_cat, record_id.
- A3: điểm không đổi (chênh tuyệt đối 0,0) khi đảo thứ tự cột hoặc gửi payload theo thứ tự chữ cái.
- A4: chấm lại validation bằng adapter trên bundle seed 42 tại t_R = 0.617296224162088 (luật `score >= t_R`) tái tạo đúng V_A FN 4, FP 1.359; V_B FN 8, FP 1.350; tổng FN 12, FP 2.709 trên 205.941 dòng.
- A5: joblib khớp sha256 manifest; JSON chỉ được lệch kiểu LF/CRLF (lỗi đã biết, #116).

## 2. Nguồn đã so sánh

| Nguồn | Số cột | Ghi chú |
|---|---:|---|
| `data/reports/unsw-nb15-dataset-v2/split_manifest.json` `feature_columns` (canonical A, DEC01 "allowlist 43 features") | 43 | thứ tự gốc |
| `data/fixtures/unsw-v2-development/runtime/event.schema.json` `features.required` | 43 | trùng thứ tự canonical |
| `contracts/v1/catalog.yaml` Event | - | chỉ có trường `features`, không liệt kê cột |
| Bundle DEC04 baseline seed 42: manifest `event_feature_columns`, `model_feature_columns` | 43 / 43 | trùng canonical |
| Seed 42: `model.feature_names_in_`, input preprocessor, cột adapter | 43 | trùng manifest, adapter strict (từ chối cột lạ) |
| `ml/bundle` production: manifest `model_feature_columns` | 37 | `unused_A_features` ghi đúng 6 cột còn lại |
| Production: `model.feature_names_in_`, input preprocessor (`fill_values`), cột adapter | 37 | trùng manifest, adapter không strict (bỏ qua cột thừa) |
| Bundle baseline seed 43/44, candidate seed 42/43/44 | 43 | trùng canonical |
| Thẻ feature KB (`llm/`) trên main | - | không có danh sách cột; `llm/corpus/development.md` chỉ nhắc sttl, ct_dst_src_ltm. Nhánh chưa merge có bảng phân vị riêng (#131: 43 cột; #135: 36 cột, loại sport, dsport, stcpb, dtcpb vì là định danh/ngẫu nhiên), không phải danh sách feature của model |

Bảng đầy đủ từng cột, vị trí theo từng nguồn và từng bundle: `feature-parity.json` (sinh bằng `python -m ml.feature_parity audit --output ...`).

## 3. Sáu cột chênh

Production thiếu đúng 6 cột so với seed 42; production không có cột nào ngoài 43 cột canonical; 37 cột chung giữ nguyên thứ tự tương đối.

| Cột | Nhóm | Vì sao production không có (kiểm được trong code) |
|---|---|---|
| sport | cổng nguồn | `Preprocessor.LEGACY_FORBIDDEN_COLUMNS` (preprocessor mặc định của `ml/train.py`) bỏ cổng, coi là định danh |
| dsport | cổng đích | như trên |
| sjit | jitter nguồn | `ml/train.py` `drop_cols`, bỏ trước khi fit |
| djit | jitter đích | như trên |
| sintpkt | thời gian giữa gói nguồn | như trên |
| dintpkt | thời gian giữa gói đích | như trên |

Lịch sử bundle production (git): commit `d582769` có model 41 cột (43 trừ sport, dsport). Commit `5c329b9` (là `bundle_source_commit` trong manifest) thêm `drop_cols = ['sjit', 'djit', 'sintpkt', 'dintpkt']` vào `ml/train.py` và thay `model.joblib` cùng lúc, còn 37 cột. Code và artifact khớp nhau. Commit không ghi lý do bỏ 4 cột thời gian. `model_version` vẫn là `v0.2.0_f2_optimized` qua hai lần train khác nhau (41 rồi 37 cột), nên chỉ tên version không đủ để biết model nào.

Kết luận: chênh 37 so với 43 giải thích được hoàn toàn bằng code. Số chênh không giải thích được = 0. DEC04 ghi "43-feature" là **đúng** cho bundle seed 42 mà DEC04 dùng; con số 37 là của bundle production cũ, không phải bundle DEC04. Hai bundle khác nhau, ngưỡng DEC04 (t_R, t_H) không áp được cho bundle 37 cột.

## 4. TTL và 3 cột FTP/HTTP có nằm trong 6 cột chênh không

Không. Nhóm TTL (sttl, dttl, ct_state_ttl) và 3 cột FTP/HTTP (ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd) có trong **cả hai** bundle. Đổi production sang seed 42 không thêm hay bớt các cột này, nên rủi ro dấu vết đợt ghi đã biết của chúng (TTL giải thích FP; 3 cột FTP/HTTP trống ở đợt P2, ghi 0 ở P1, xem #115 và nhánh ablation `v1.0/a-ml-ablation`) vẫn y như cũ. Báo cáo này không đánh giá lại rủi ro đó.

## 5. Rủi ro leakage và mã hóa

- Không có cột cấm (A2 đạt) ở mọi bundle: không IP, thời gian gốc, nhãn, attack_cat, record_id.
- Cổng trong seed 42: là số (không phải category trong model, `is_categorical_` chỉ đúng cho proto, state, service). Dataset v2 đã chuẩn hóa cổng (hex sang thập phân, ngoài 0..65535 hoặc token lạ thành -1). Runtime `Preprocessor.normalize_port_value` dùng cùng luật và không đổi giá trị đã chuẩn hóa, nên không lệch train/serve. Lưu ý: preprocessor seed 42 được pickle từ code commit `0c7d4f3` (chưa có chuẩn hóa cổng); code hiện tại áp chuẩn hóa cho nó lúc serve. Với dữ liệu dataset v2 kết quả giống hệt (A3, A4 kiểm). Cổng nguồn là số tạm thời của client, model học được thứ tự số của nó; đây là nguy cơ học tắt, không phải leakage nhãn, và đang được đo ở nhánh ablation.
- 4 cột thời gian (sjit, djit, sintpkt, dintpkt) là đặc trưng flow hợp lệ, không chứa nhãn. Chưa đánh giá chúng có mang dấu vết đợt ghi hay không.
- Category: cả hai model mã hóa proto/state/service bằng `OrdinalEncoder` lưu trong model (135/16/13 giá trị, giống nhau), giá trị lạ đi vào nhánh unknown. Việc `transform_for_model` đổi object sang category cho từng event không làm lệch mã vì sklearn ánh xạ theo giá trị, không theo mã category của pandas.
- Ô trống: cả hai preprocessor là định dạng cũ (`fill_values` = 0 cho mọi cột), điền 0 cả lúc train và lúc serve, nên không lệch train/serve.
- Alias: production có alias `response_body_len`, `smean`, `dmean`; seed 42 không có. Event của A dùng tên canonical, nên không ảnh hưởng luồng hiện tại; client nào gửi tên alias sẽ bị seed 42 từ chối (lỗi rõ, không ra Normal giả).

## 6. Test CI

`tests/ml/test_feature_parity.py` (khoảng 7 giây, chạy trong bước `pytest tests` và `tests/ml` của `.github/workflows/ci.yml`, không cần dữ liệu hay mạng):

- Tự tìm bundle đăng ký: `ml/bundle`, mọi `ml/reports/*/bundles/*/seed-*`, và `bundle_dir` trong `ml/registry/models.v1.json` khi file đó có (sau #127). Bundle mới tự được kiểm.
- Với từng bundle: manifest == `feature_names_in_` == cột adapter (cùng thứ tự), preprocessor == cột event của adapter, cột model là dãy con đúng thứ tự của 43 cột canonical, không cột cấm; bundle 43 cột phải trùng `split_manifest` và `event.schema.json`; bundle ít cột hơn phải khai đúng cột bỏ trong `unused_A_features` và mỗi cột có lý do.
- Khóa chênh production/seed 42 đúng 6 cột trên, và lý do còn trong code (`LEGACY_FORBIDDEN_COLUMNS`, `drop_cols`).
- DEC04 `model_bundle` phải nhắc 43 và bundle seed 42 phải có 43 cột.
- Điểm 50 event replay không đổi khi đảo thứ tự cột, theo thứ tự chữ cái, và qua `predict()` từng event.
- `feature-parity.json` đã commit phải khớp artifact hiện tại.
- Kết quả chấm lại đã commit (`vast-20261210/rescore-validation.json`) phải khớp TP/FN/FP/TN seed 42 trong `selection.json` của DEC04.
- Byte: joblib phải khớp sha256 (sai là fail). JSON metadata/receipt của 6 bundle v0.4.0 hiện chỉ khớp sau khi đổi LF thành CRLF: test byte **skip có lý do** (#116 khôi phục seed 42; seed khác chưa có PR). Test cột không skip: nó chạy trên bản sao đã khôi phục CRLF và kiểm lại hash, nên chạy được trên main mà không phụ thuộc #116. Khi #116 merge, test byte của seed 42 tự chuyển sang chạy thật.
- Joblib chỉ được unpickle sau khi sha256 khớp manifest.

## 7. Chấm lại validation (A4)

Chạy trên máy thuê Vast (CPU 28 nhân, 31 GB RAM, Python 3.11.18, scikit-learn 1.9.1, pandas 2.3.0, numpy 2.2.6 theo `prototype/requirements.lock.txt`), code commit `3ca1427`. Dataset v2 dựng lại từ raw bằng `python -m data.prepare_grouped`: 12/12 file khớp sha256 trong `split_manifest.json` (`vast-20261210/rebuild-hash-check.json`). File `test_*` chỉ được băm để kiểm việc dựng lại rồi xóa trước khi chấm, không đọc nội dung. Lệnh: `python -m ml.feature_parity rescore --data-dir <dataset-v2> --output ...`, đi qua `PredictionAdapter` trên bản sao bundle seed 42 đã khôi phục đúng byte.

| Nửa | Dòng | Attack | Benign | TP | FN | FP | TN | Kỳ vọng (selection.json) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| V_A | 103.124 | 4.947 | 98.177 | 4.943 | 4 | 1.359 | 96.818 | FN 4, FP 1.359 |
| V_B | 102.817 | 5.017 | 97.800 | 5.009 | 8 | 1.350 | 96.450 | FN 8, FP 1.350 |
| Tổng | 205.941 | 9.964 | 195.977 | 9.952 | 12 | 2.709 | 193.268 | FN 12, FP 2.709 |

**A4 đạt**: tái tạo đúng từng số nguyên. Chấm lại với thứ tự cột đảo ngược trên toàn validation: chênh điểm tối đa 0,0. Test `tests/ml/test_feature_parity.py` trên máy thuê: 13 passed, 6 skipped (cùng lý do CRLF). Kết quả: `vast-20261210/rescore-validation.json`, log `vast-20261210/run-log.txt`. Chi phí khoảng 7 phút máy, dưới 0,01 USD; instance đã hủy.

## Tổng hợp luật chấp nhận

| Luật | Kết quả |
|---|---|
| A1 không chênh không giải thích được | Đạt: 7/7 bundle, chênh duy nhất là 6 cột ở mục 3, đều có lý do trong code |
| A2 không cột cấm | Đạt |
| A3 không phụ thuộc thứ tự cột | Đạt: 50 event replay (cả hai bundle) và toàn validation (seed 42), chênh 0,0 |
| A4 tái tạo FN 12, FP 2.709 | Đạt |
| A5 byte | Joblib đạt 7/7. JSON của 6 bundle v0.4.0 chỉ lệch LF/CRLF (đúng loại cho phép); cần #116 cho seed 42 và PR riêng cho 5 bundle còn lại nếu muốn khớp byte |

## 8. Đề xuất sửa tài liệu (không tự sửa shared file)

- `docs/decisions.yaml` DEC04 `value.model_bundle`: "baseline 43-feature bundle" đúng về số cột nhưng không chỉ rõ bundle nào (có 3 seed baseline). Đề xuất ghi `v0.2.0-baseline-seed-42` (43 feature, `ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42`, manifest sha256 `0a74d868...`), và ghi chú bundle `ml/bundle` (`v0.2.0_f2_optimized`, 37 feature) không thuộc DEC04. Người sửa: editor của decisions (A+B).
- `ml/bundle/manifest.json`: nên ghi lý do bỏ 4 cột thời gian (B xác nhận) và đổi `model_version` khi train lại; hiện không sửa vì là artifact lịch sử.

## 9. Giới hạn

- Audit kiểm tên và thứ tự cột, không kiểm chất lượng model hay ngưỡng.
- Lý do bỏ 4 cột thời gian không được ghi ở đâu; báo cáo chỉ xác nhận chúng bị bỏ có chủ đích trong code.
- Rủi ro học tắt từ cổng, TTL và 3 cột FTP/HTTP không được đo ở đây.
