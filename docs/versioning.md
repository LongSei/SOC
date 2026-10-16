# SOC Copilot đặc tả theo phiên bản

Bộ hồ sơ để bốn thành viên triển khai song song từ tuần 4 đến tuần 10. Đây là kế hoạch đề xuất dựa trên bản team spec, chưa phải code sản phẩm hoặc release đã nghiệm thu. Không thay đổi yêu cầu đã thống nhất với giảng viên.

## Cách đọc

1. Đọc `shared/policy.v1.yaml` để biết phạm vi và điều kiện bất biến.
2. Đọc `shared/ownership.v1.yaml` và `contracts/v1/catalog.yaml` để biết boundary.
3. Mở `versions/<version>/spec.yaml`, `docs.md` và implementation của mình.
4. Chốt giá trị còn thiếu bằng decision log trước benchmark; không tự xem null là đã đạt.

Mỗi phiên bản có spec.yaml, docs.md, release.yaml và implementation/A.md đến D.md. Version là mốc năng lực, tuần là lịch dự kiến. Không tạo phiên bản mới chỉ vì sang tuần nếu mốc chưa đạt. Các mốc sau có thể phát triển trên nhánh riêng bằng mock trong khi mốc trước chưa release.

## Ba loại version

- Spec/release: v0.1.0 đến v1.0.0 thể hiện năng lực dự kiến.
- Contract: v1, chỉ đổi khi interface/semantics thay đổi. Breaking change cần version mới và migration.
- Artifacts: model, preprocessing, policy, prompt, corpus/index có version/hash riêng. Release manifest pin đúng từng artifact; không dùng latest.

Git giữ lịch sử chỉnh sửa. Trước freeze có thể sửa hồ sơ đề xuất qua PR. Sau freeze, nội dung đã duyệt được giữ bằng tag/commit; thay đổi yêu cầu cần version spec mới và changelog. docs.md mô tả yêu cầu/thiết kế của mốc, không giả là ghi nhận runtime đã chạy. release.yaml lưu trạng thái và bằng chứng thực tế.

## Nguồn sự thật

`spec.yaml` kiểm soát phạm vi và gates của mốc. Shared policy được pin bằng path/hash lúc freeze. docs.md giải thích, implementation phân công; cả ba phải được sửa cùng PR khi ý nghĩa thay đổi. Nếu bất đồng, ghi rõ trong task/handoff hoặc PR và giải quyết trước merge; không để YAML âm thầm ghi đè yêu cầu giảng viên. Contract catalog hiện là thiết kế: cần chuyển thành schema/fixture máy kiểm tra được trong tuần 4.

## Làm song song

A làm dữ liệu/simulator/evaluator; B làm ML; C làm app/backend và UI shell/alerts/actions; D làm RAG cùng UI brief. Dùng adapter và fixture theo contract. C chỉ ghi application state; D trả result, không ghi database app. B tạo policy artifact; C áp policy, không tự chọn threshold. A không sửa preprocessing B.

PR chạm contract cần producer và consumer review. Shared paths giao một người sửa trong từng PR; không đồng nghĩa có team lead. Không có file YAML nào tự giải quyết merge conflict hoặc bảo đảm code đúng.

## CI và nghiệm thu

Đưa các kiểm tra vào CI theo thứ tự: parse YAML → kiểm tra tham chiếu/version/ownership → validate schemas/fixtures → unit/contract/integration → build/smoke. Quality ML/LLM chạy đúng development/validation hoặc benchmark đã khóa, không train/full test mỗi PR. CI PR dùng LLM stub; benchmark LLM dùng dịch vụ thật và chấm rubric.

Bộ này chưa cài CI/CD hoặc tạo application tests. Mỗi criterion là việc nhóm phải hiện thực hóa thành test/evidence. `release.yaml` để null cho commit, digests và results; chỉ release khi các trường bắt buộc có bằng chứng và reviewer xác nhận. Ghi Chưa đánh giá/Không đạt đúng thực tế.

## Việc cần chốt đầu tuần 4

Gán tên cho A–D; xác nhận protocol/split/features, playbook/queries, nguồn lực và hạn môn học; chốt contract types/errors cùng fixture; chọn stack và môi trường demo. Targets/cỡ mẫu còn thiếu chốt sau pilot trước test. Không cần SOC/chuyên gia; user tasks vẫn cần người thử đóng vai analyst và đáp án từ input/playbook.

## Danh sách mốc

| Version | Tuần | Năng lực cần bàn giao |
|---|---|---|
| v0.1.0 | 4 | Contract và luồng mock |
| v0.2.0 | 5 | ML thật và alert |
| v0.3.0 | 6 | End-to-end thật gồm RAG/LLM |
| v0.4.0 | 7 | Feature-complete và khóa đánh giá |
| v0.5.0 | 8 | Benchmark và deployment demo |
| v0.6.0 | 9 | Monitoring và diễn tập phục hồi |
| v1.0.0 | 10 | Demo và engineering review |

Lịch giả định 12–15 giờ/người/tuần, dự phòng khoảng 20%; nhóm chưa xác nhận nguồn lực. Nếu trễ v0.3.0, dừng mở rộng. Không cắt auth, evaluator, fallback, audit hoặc user evaluation để giữ lịch. CICIDS2017 là tùy chọn sau phần bắt buộc.

## Kiểm tra metadata trong CI

```sh
python -m pip install -r tooling-requirements.txt
python scripts/validate_specs.py
```

Validator kiểm tra đường dẫn, chuỗi version, đủ bốn implementation, ownership không overlap và evidence khi khai báo released. Nó từ chối frozen spec thiếu protocol bắt buộc của stage, references/hash thay đổi, contract chưa có schemas/test evidence, hoặc release thiếu pass/evidence/hash liên quan. Package ban đầu hợp lệ ở trạng thái proposed; điều đó không có nghĩa sản phẩm đạt yêu cầu. Nhóm vẫn phải viết application tests và nối lệnh này vào CI của repo. Dependency tooling cần được lock khi tích hợp.


## Định dạng evidence cho release

Mỗi acceptance result chứa id, status và evidence. Ví dụ dưới đây chỉ minh họa cấu trúc; không dùng giá trị minh họa để gắn nhãn pass.

```yaml
id: v0.1.0-INTEGRATION
status: pass
evidence:
  path: evidence/v0.1.0/integration-report.json
  sha256: <SHA256 thực tế của file report>
  code_commit_sha: <commit thực tế đã kiểm tra>
```

Đường dẫn evidence tính từ root package/repo. Validator kiểm tra file tồn tại, SHA256 khớp và commit trong evidence giống release. environment_manifest và review_record cũng dùng record dạng này. Artifact digests dùng SHA256; N/A chỉ áp dụng artifact tùy stage, có lý do. author/reviewer là ID A–D khác nhau; task assignee lưu tên thật.

Freeze pins gồm policy, ownership, contract catalog, docs, tasks và bốn implementation. Khi catalog được freeze, schemas là mapping tên contract → path/sha256, path tính từ thư mục catalog; schema_fixture_test_evidence là danh sách evidence records. Chuyển status không tự tạo schema hoặc test.

Checker metadata chưa xác minh commit tồn tại trên Git remote, thẩm định nội dung report hay chạy schema tests/product tests. CI repository phải kiểm tra commit thực tế, chạy tests và con người review. Report có hash đúng vẫn có thể chứa kết luận sai. Không gọi việc checker xanh là đã nghiệm thu sản phẩm.


Quy tắc snapshot: tạo snapshot trước khi chuyển spec sang frozen, gồm toàn bộ file phụ thuộc cần thiết (policy, ownership, catalog, schemas/fixtures). Cập nhật references và tính hashes khi spec còn proposed. Sau freeze không sửa snapshot/reference của mốc cũ; mốc mới dùng shared version mới. Không đợi shared file đã đổi mới tìm cách sửa spec cũ để qua kiểm tra.

Chạy kiểm thử metadata bằng `python scripts/test_validate_specs.py`. Đây là tests của checker, không phải tests của sản phẩm SOC.
