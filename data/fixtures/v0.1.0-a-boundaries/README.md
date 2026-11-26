# A — Bộ fixture biên v0.1.0

18 ca dựa trên Event development 43 features đã có của A; schema và replay nguồn được pin bằng SHA256 trong `manifest.json`. Không thay shared contracts/policy.

**Các ca invalid là fault fixtures riêng, chứa forbidden keys/giá trị synthetic có chủ đích.** Không đưa cases.json vào simulator/replay bình thường hoặc dùng ca đã sửa để tính detection metrics; không có nhãn thật trong gói này.

| Ca | Loại | HTTP mong đợi | Mục đích |
|---|---|---|---|
| `valid` | valid | 201 | Unmodified tracked A development Event, no labels. |
| `identical-retry` | retry | 201 → 200/201 | Identical full Event: keep alert/job and count. |
| `changed-features` | conflict | 201 → 409 | Same IDs, changed features must conflict. |
| `changed-timestamp` | conflict | 201 → 409 | Same IDs, changed timestamp is not an identical payload. |
| `top-label` | invalid | 422 | Explicit negative fixture; value is synthetic, not dataset ground truth. |
| `top-attack_cat` | invalid | 422 | Explicit negative fixture; value is synthetic, not dataset ground truth. |
| `top-ground_truth` | invalid | 422 | Explicit negative fixture; value is synthetic, not dataset ground truth. |
| `top-target` | invalid | 422 | Explicit negative fixture; value is synthetic, not dataset ground truth. |
| `nested-label-dict` | invalid | 422 | Labels in nested object must never reach prediction/worker. |
| `nested-label-list` | invalid | 422 | Recursive no-label must include arrays. |
| `empty-features` | invalid | 422 | Not a valid A development fixture; do not infer a score. |
| `missing-feature` | invalid | 422 | Required feature missing under the referenced A development schema. |
| `wrong-numeric-type` | invalid | 422 | Reject invalid type before inference, not 500. |
| `boolean-numeric` | invalid | 422 | Boolean is not numeric evidence. |
| `unsupported-version` | invalid | 422 | Reject unsupported Event schema version. |
| `invalid-timestamp` | invalid | 422 | Timestamp requires a parseable timezone-aware value. |
| `out-of-range-port` | invalid | 422 | Port encoding is -1 sentinel or 0..65535 under A development schema. |
| `extra-root-label` | invalid | 422 | No extra root fields; reject instead of silently dropping a label. |

## Cách kiểm

Chạy tại root repo với môi trường Python có dependencies A/simulator:

```sh
python -c 'from simulator.boundaries import verify_offline; print(verify_offline())'
python -m pytest tests/simulator/test_boundary_fixtures.py -q
```

Đối chiếu app C snapshot bằng SQLite tạm, không chạm server hoặc database đang dùng:

```sh
python tests/simulator/check_app_boundaries.py --source-ref origin/main --output artifacts/a-boundaries-check-01.json
```

Lệnh thứ hai trả exit **1** nếu consumer chưa đáp ứng; đọc `cases[].checks` trong báo cáo. Dùng output path mới mỗi lần. Không xfail hoặc làm mềm expected để tests xanh. Tool chạy app mock trong TestClient, không gọi model/LLM thật, không truy cập nhãn test. Cần Git và dependencies FastAPI/httpx của app.

Baseline `33a166c`: **7/18 pass, 11 chưa đạt**, xem [báo cáo](../../reports/v0.1.0-A-readiness/app-boundary-verification.json). Đây là matrix theo schema development A hiện hành: các ràng buộc 43 features cần producer/consumer thống nhất khi C nhận bộ A, không tự coi là đã freeze mọi fixture chung của v0.1.0.

Retry hợp lệ cho phép 200 hoặc 201 để không tự đổi API response convention. Chỉ payload giống toàn bộ mới là retry; đổi features/timestamp cùng IDs mong đợi 409. Invalid mong đợi 422 và không tạo prediction/job/alert. Công cụ kiểm cả state, không chỉ status code; no-label kiểm đệ quy cả dict/list của evidence.
