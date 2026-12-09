# v1.0.0: kế hoạch merge và tình trạng sẵn sàng release (A, 2026-12-09)

`main` đứng yên từ 2026-12-04 (`f17c793`), CI trên `main` đỏ vì checksum (#118 sửa), `versions/v1.0.0/release.yaml` còn trống. Tài liệu này đề xuất thứ tự merge đã thử, và tổng hợp bằng chứng hiện có cho từng tiêu chí v1.0.0. A không tự merge, không sửa `release.yaml` (versions/ có một editor), không đánh dấu pass thay người review.

## 1. Thứ tự merge đề xuất (đã mô phỏng)

Mô phỏng: worktree tạm từ `origin/main` `f17c793`, merge `--no-ff` lần lượt theo bảng; nếu conflict chỉ nằm ở `PACKAGE_MANIFEST.sha256` thì gộp danh sách file và tính lại hash từ cây đã merge. Sau đó chạy đúng các bước của `.github/workflows/ci.yml` trên máy cá nhân (không chạy thí nghiệm).

| # | PR / branch (SHA đã thử) | Owner, reviewer | Base | Kết quả merge |
|---|---|---|---|---|
| 1 | #118 `fix/manifest-sync-100` (`c3e131f`) | A; C, B | main | sạch |
| 2 | #116 `fix/b-ml-runtime-configuration` (`b425418`) | B; A | main | sạch |
| 3 | #123 vào #122, rồi #122 (`6ab3e5e`) | B; A | #116 | sạch |
| 4 | #119 vào #117, rồi #117 (`8506c35`) | D; A, C | main | sạch |
| 5 | #113 `v1.0/a-ranking-metrics-drift` (`d32c4a5`) | A; B, C | main | sạch |
| 6 | #114 `v1.0/a-e2e-scenarios` (`d60baba`) | A; C, D | main | chỉ conflict manifest |
| 7 | #115 `v1.0/a-demo-cohort-encoding` (`6ee80be`) | A; B, C | main | chỉ conflict manifest |
| 8 | #121 `v1.0/a-online-monitor` (`0d62397`), đổi base sang main sau #115 | A; B, C | #115 | chỉ conflict manifest |
| 9 | `v1.0/c-container` (`833f814`) | đề xuất cho C | main | chỉ conflict manifest |
| 10 | `v1.0/c-metrics-events-api` (`ce2bee9`) | đề xuất cho C | main | chỉ conflict manifest |
| 11 | `v1.0/a-temporal-shift` (`2262fb8`; commit kết quả `d327f7b` chỉ thêm report) | A; B | main | chỉ conflict manifest |
| 12 | `v1.0/a-model-promotion` (`fe555ce`), xếp chồng trên #121 | A; B, C | #121 | chỉ conflict manifest |

Kết quả trên cây đã gộp (commit mô phỏng, không push):

- `sha256sum -c PACKAGE_MANIFEST.sha256`: đạt (sau khi tính lại).
- `scripts/test_validate_specs.py`: OK. `scripts/validate_specs.py`: Planning metadata valid.
- Test theo thư mục: app 175 passed; data 43; llm 970 passed, 31 skipped; ml 85; prototype 30; simulator 26; evaluation 248. Không có test fail.

Cách giải conflict manifest khi merge thật: giữ hợp các dòng của hai bên, tính lại hash cho mọi file trong danh sách từ cây sau merge, rồi chạy `sha256sum -c`. Không chọn ours/theirs cả file.

Không merge: #96 (báo cáo cuối kỳ, chờ quyết định riêng), #55-#59 (stack D cũ, D tự quyết đóng hay rebase).

## 2. Tình trạng từng tiêu chí v1.0.0

Cột "Bằng chứng A biết" chỉ liệt kê file/run A đã thấy; owner của từng mục tự xác nhận. Không mục nào được ghi pass ở đây.

| Tiêu chí | Owner | Tình trạng theo A | Bằng chứng A biết | Còn thiếu |
|---|---|---|---|---|
| v1.0.0-A: người khác tái chạy evaluator | A | pending | `evaluation/rerun.py`, handoff reproducible-evaluator; dataset dựng lại từ raw khớp 12/12 hash trong mỗi lần chạy trên máy thuê (07/12, 08/12, 09/12) | Một thành viên khác A tái chạy và ghi tên/ngày/commit |
| v1.0.0-B: truy được commit/seed/artifact | B | B xác nhận | `training_receipt.json` trong bundle; #116; registry `ml/registry/models.v1.json` (đề xuất) | Bundle `bundles/*/seed-*` lệch byte CRLF trên main (5/6 chưa sửa) |
| v1.0.0-C: demo end-to-end thật | C | C xác nhận | #114 kịch bản e2e ghi hình trên hệ thống thật; smoke container (đề xuất) | Review của C |
| v1.0.0-D: nguồn và nhận định truy được | D | D xác nhận | #117/#119 brief dự phòng | Quyết định mã lỗi deadline/budget |
| INTEGRATION | C | chưa đủ | schema_fixture_test_report: CI `ci`; integration_run_report: workflow `online-monitor` (run 48046224061, backend + bundle + simulator + reader API) và e2e #114; cohort_reconciliation: online-report đếm gửi/nhận/alert/Unscored | peer_review_record |
| OUTCOME (Recall@K, Precision@K) | A | reported_pending_review | `evaluation/reports/v0.5.0-A-final-ml/`, `data/protocols/final-ml-tiered.v2.json`; #113 thêm chỉ số xếp hạng thay Recall@50 đã chạm trần | Review của B |
| GUARDRAILS | A | fail | FPR@t_H 0,262-0,276% > 0,25% (test, chạy một lần); brief critical errors bị chặn bởi DEC06 | Không đổi target; ghi fail và giới hạn |
| SYSTEM_USER | C | C xác nhận | KPI vận hành trong online-report (synthetic analyst, không phải người thật) | U01-U03 với người thật, DEC05 |
| ML | B | B xác nhận | `ml/experiments/v0.4.0-B-threshold-sweep-v1/`, final ML report; đánh giá dịch theo thời gian (đề xuất) | Review của A trên báo cáo B |
| LLM | D | D xác nhận | handoff D 01-03/12 | Review |

## 3. Giới hạn cần đưa vào release (bổ sung so với release-input 03/12)

- Đánh giá dịch theo thời gian (`evaluation/reports/v1.0.0-A-temporal-shift/`): train P1 rồi chạy trên P2 thì recall giảm còn 98,31%, ngưỡng không mang sang được. FPR trên đợt 17-18/02 khoảng 2,5% với bundle hiện tại, so với 0,32% trên đợt 22/01. Số gộp che chênh lệch này.
- Ba cột FTP/HTTP mã hóa khác nhau giữa hai đợt (ô trống và 0); model có thể học dấu vết cách ghi dữ liệu.
- Monitor drift (#121) báo alarm ngay cả với cohort demo vì reference là train trộn hai đợt; cần reference từ luồng bình thường gần đây.
- Smoke/fault với ML thật: workflow `online-monitor` đã chạy với `SOC_ML_ADAPTER=bundle` (worker brief vẫn là stub).
- Production trên main (`v0.2.0_f2_optimized`, ngưỡng 0,85) có recall validation 0,986, thấp hơn recall_target 0,995 của DEC04; #116 chuyển sang baseline seed-42 với t_R.

## 4. Việc cần người khác làm để release

1. C, B review và merge #118 trước để CI main xanh lại.
2. B merge #116 (bundle đúng byte và cấu hình DEC04), sau đó A chạy lại workflow `online-monitor` trên main.
3. Một thành viên khác A tái chạy evaluator (v1.0.0-A).
4. Editor của `versions/v1.0.0` chép các mục A trong `evaluation/reports/v1.0.0-A-release-input/release-input.yaml` cùng giới hạn ở mục 3 vào `release.yaml`, với code_commit_sha là commit sau merge.
