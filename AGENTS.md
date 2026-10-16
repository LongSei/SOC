# SOC Copilot shared agent instructions

Áp dụng cho toàn repo và cả bốn thành viên ngang quyền. Dùng tiếng Việt cho trao đổi, docs và PR trừ khi người dùng yêu cầu khác. Đọc hướng dẫn lồng trong thư mục sẽ sửa nếu có. Không tạo team lead hoặc yêu cầu GitHub Issues để bắt đầu việc.

## 1. Bắt đầu mỗi task

1. Đọc `README.md`, `CONTRIBUTING.md`, `docs/START_HERE.md` và `shared/ownership.v1.yaml`.
2. Xác định version, task ID và thành viên A/B/C/D từ yêu cầu người dùng hoặc task đã gán. Đọc `versions/<version>/spec.yaml`, `docs.md`, `implementation/tasks.yaml` và implementation của thành viên đó. Không đoán vai trò từ tên Git/email hoặc tự nhận việc đã có người khác.
3. Đọc các file được spec tham chiếu, contract/catalog và quyết định liên quan trong `docs/decisions.yaml`. Không đọc toàn bộ mọi version nếu không cần.
4. Kiểm tra Git status, branch hiện tại, remote và base branch mặc định. Giữ nguyên thay đổi có sẵn của người dùng. Không reset, clean, stash hoặc checkout làm mất việc người khác.
5. Nêu ngắn gọn task, vùng được sửa, đầu ra và kiểm tra sẽ chạy rồi thực hiện. Nếu thiếu thông tin quyết định owner/version hoặc shared-file editor, hỏi một câu ngắn; tiếp tục đọc/kiểm tra độc lập trong khi chờ. Không hỏi lại cho các bước thường lệ đã được yêu cầu này cho phép.

## 2. Nhận việc không cần Issues

- `implementation/tasks.yaml` là nguồn theo dõi task; GitHub PR là nơi bàn giao/review. `docs/WEEK4_BACKLOG.md` chỉ phân rã công việc, không phải danh sách Issues phải tạo.
- Task gốc là `v0.1.0-A` ... `v0.1.0-D`. Nếu tách nhỏ, dùng suffix trong tên branch/PR và mục bàn giao; không tự tạo ID/schema mới trong YAML mà chưa thống nhất.
- Ghi đúng người thực hiện vào `assignee` và chuyển task đang làm sang `in_progress`. Chỉ sửa entry của mình; không ghi lại toàn bộ YAML hoặc đổi task của thành viên khác. Cập nhật trạng thái qua branch/PR, không push riêng vào main để "claim".
- Trước khi bắt đầu, kiểm tra task assignment và branch/PR liên quan nếu có quyền đọc remote. Claim trong Git không phải khóa phân tán: nếu hai người cùng nhận task/shared file, làm rõ editor trước khi sửa; không giả định YAML tự ngăn tranh chấp.
- Khi bàn giao PR, task vẫn `in_progress`; ghi PR/commit và việc còn lại vào handoff. Chỉ `done` sau merge và đạt acceptance liên quan. Trong PR triển khai, không đặt `done` trước để né mốc này. Sau merge dùng PR cập nhật trạng thái nhỏ hoặc người review được phép cập nhật; không tự push main.
- Nếu bị chặn, ghi `blocked` kèm dependency, phần đang thiếu và cách kiểm tra lại trong handoff. Dùng mock/fixture đúng contract để làm tiếp phần độc lập; không tự ghi protocol/targets chưa chốt là đã duyệt.

## 3. Ranh giới component

Theo `shared/ownership.v1.yaml` và task manifest hiện hành; bảng này chỉ tóm tắt:

| Owner | Vùng chính | Bàn giao |
|---|---|---|
| A | `data/`, `simulator/`, `evaluation/`, tests tương ứng | Event không nhãn, manifests/split/replay, evaluator |
| B | `ml/`, `tests/ml/` | Prediction, preprocessing/model bundle, policy từ validation |
| C | `app/backend/`, UI shell/alerts/actions, `tests/app/`, `deployment/` | Ingestion/auth, Alert/BriefJob, store/queue/audit, demo |
| D | `llm/`, `app/ui/brief/`, `tests/llm/` | Retrieval/LLM worker, BriefResult, UI brief, rubric |

- C là writer của application state. D trả BriefResult, không ghi đè case/alert/audit; B xuất policy, C áp dụng; A không sửa preprocessing nội bộ B.
- Được thêm tests/docs cần thiết cho task. Thay implementation vùng khác chỉ khi task/yêu cầu đã cho phép, ghi rõ ảnh hưởng và review của owner liên quan. Không tạo thủ tục xin phép cho từng chỉnh sửa thường lệ trong phạm vi đã nhận.
- Shared files (`contracts/`, `shared/`, dependency locks, CI, version spec/task manifest) có một editor cho từng thay đổi và producer/consumer reviewers. Không tự đổi contract để tests của riêng mình xanh.
- Docs, manifests và handoffs đặt tên theo task/version; không để bốn người cùng ghi vào một work log chung. Dùng `handoffs/<version>/<task-id>-<slug>.md` để tách bàn giao, không đưa runtime logs lớn hoặc nhạy cảm vào đó.

## 4. Branch và tích hợp

- Dùng branch ngắn theo version/task, ví dụ `v0.1/a-data-audit`, `v0.1/c-ingestion`, hoặc `docs/shared-agent-workflow`. Không duy trì bốn branch cá nhân lệch nhau suốt dự án.
- Xác minh base mặc định từ remote; tạo branch từ base đã cập nhật khi checkout sạch. Có thể tiếp tục branch task phù hợp đã tồn tại; không tạo branch trùng hoặc ghi đè branch người khác.
- Fetch remote khi có mạng. Cập nhật base bằng merge hoặc rebase theo lịch sử thực tế; rebase chỉ branch cá nhân chưa chia sẻ hoặc được phép viết lại. Không force-push, rewrite shared history hoặc tự giải quyết conflict có ý nghĩa contract/ML/policy bằng cách chọn ours/theirs hàng loạt.
- Với yêu cầu triển khai repo, tự thực hiện các bước thường lệ đã được ủy quyền: sửa → test → kiểm tra diff → commit đúng phạm vi. Push branch task và tạo/cập nhật PR khi người dùng đã yêu cầu bàn giao qua GitHub hoặc quy trình repo này áp dụng cho task triển khai. Không cần Issues. Nếu người dùng chỉ yêu cầu phân tích hoặc bản nháp cục bộ, không tự publish.
- Chỉ stage file của task, không dùng `git add .` khi có thay đổi không liên quan. Kiểm tra secrets, dữ liệu lớn và thay đổi ngoài phạm vi trước commit/push.
- Dùng PR nhỏ; sau cập nhật base chạy lại các kiểm tra chịu tác động. Không push trực tiếp main, tự merge, bật auto-merge, bypass checks hoặc đánh dấu review đã duyệt. Merge/release cần người review độc lập; làm đến bản PR có thể review được trước khi bàn giao.
- Không tạo release/tag hoặc đổi `status: frozen/released` chỉ vì đã đến tuần dự kiến. Không tự đổi GitHub permissions, branch protection hoặc credentials.

## 5. Phát triển không chờ nhau

- Ưu tiên contract + valid/invalid fixtures và adapter trước logic hoàn chỉnh. Consumer dùng mock khi producer chưa xong; sau đó thay adapter, không đổi interface ngầm.
- Tuần 4 nghiệm thu luồng mock; từ mốc yêu cầu producer thật phải chạy thật. Stub LLM trong PR không thay benchmark/demo LLM thật.
- Catalog hiện có thể chỉ là thiết kế. Chỉ gọi schema/mock/test "đã có" sau khi kiểm tra file và chạy kiểm tra liên quan. Không bịa lệnh train/demo cho stack chưa chọn.
- Phụ thuộc protocol/split chặn train/benchmark chính, không chặn dựng adapter/fixtures. Thiếu playbook/query chung chặn benchmark RAG chính, không chặn mock worker và UI.

## 6. Kiểm tra trước bàn giao

Lệnh chạy từ root repo, dùng Python 3.10+ và môi trường riêng theo lockfile nếu có. Nếu chưa có môi trường tooling, tạo venv cục bộ và cài `tooling-requirements.txt`; không sửa Python hệ thống hoặc tự cài dependency sản phẩm không cần thiết. Không cần API key cho kiểm tra metadata.

```sh
python scripts/test_validate_specs.py
python scripts/validate_specs.py
```

- Lệnh thứ hai cần dependency YAML trong `tooling-requirements.txt`. Nếu thiếu dependency/network/compute, ghi chưa chạy và lý do; không dùng kết quả unit tests để thay thế.
- Đây là kiểm tra metadata. Tìm và chạy unit/contract/consumer/integration tests phù hợp khi application code tồn tại. Không tuyên bố có CI/branch protection dựa trên file hướng dẫn.
- Sửa Event/Prediction/BriefJob/BriefResult: chạy tests producer và consumer, schema/version/error/boundary. Sửa workflow: kiểm tra duplicate/conflict, wrong-case actions, Invalid/Unscored và LLM failure giữ alert. Sửa auth: kiểm tra chưa đăng nhập và sai quyền ở backend.
- Sửa feature/model/policy/prompt/corpus: đánh giá phù hợp trên development/validation; không chạy train/full benchmark hay gọi API tốn phí ở mọi PR. Không dùng final test để chọn ngưỡng/prompt.
- Docs-only: kiểm tra đường dẫn, consistency và metadata liên quan; không train model hoặc chạy LLM chỉ để kiểm tra docs.
- Nếu sửa nội dung package có `PACKAGE_MANIFEST.sha256`, cập nhật checksum các file đã đổi/thêm, giữ các entry còn lại và loại manifest tự tham chiếu; kiểm tra hashes trước bàn giao. Không coi checksum là bằng chứng chất lượng.

## 7. Quy tắc dữ liệu và đánh giá bắt buộc

- Bắt buộc UNSW-NB15, binary ML baseline + candidate và simulator; CICIDS2017/multi-class/OOD nâng cao là tùy chọn sau phần chính.
- Preprocessing fit train-only. Chọn model/config/threshold trên validation. Không đưa label/attack_cat/ID tra đáp án vào inference hoặc LLM; ground truth ở evaluator riêng.
- Alert lưu và xem được trước LLM. Lỗi ML hoặc invalid data không trả Normal hợp lệ. LLM không đổi prediction/priority hoặc thực thi remediation.
- Score không mặc nhiên là xác suất/thiệt hại; Not flagged không chứng minh an toàn. Unknown chỉ bật khi rule validation đã khóa. Không bịa IP/time/features hoặc confirmed intrusion.
- Năm nhóm metrics và rubric theo spec; báo đủ denominator/missing/timeout/fallback, rare slices. Fault-mutated records không mặc nhiên giữ nhãn detection. Không giảm mẫu số để tăng điểm.
- Không cần SOC thật hoặc chuyên gia; brief chấm input/playbook và giới hạn, user tasks vẫn cần người thử. Không dùng LLM judge để tự xác nhận năng suất SOC.
- Không commit secrets, API keys, dữ liệu/model lớn hoặc raw runtime logs. Dùng manifests/checksums và vị trí artifact phù hợp; không đưa secret vào prompt/evidence/handoff.

## 8. Spec và bằng chứng theo version

- `spec.yaml` định nghĩa yêu cầu/gates; `docs.md` giải thích; `implementation/tasks.yaml` theo dõi task; `release.yaml` ghi actual acceptance/release. Sửa cùng PR khi ý nghĩa thay đổi, không duy trì kết luận mâu thuẫn.
- Snapshot dependencies và pin hashes khi spec còn proposed, sau đó mới freeze. Không sửa snapshot/reference của version frozen để làm validator xanh; version mới giữ thay đổi và regression evidence.
- Mọi claim pass/done cần kiểm tra đã chạy và bằng chứng gắn commit/run/artifact thật. Metadata checker không chứng minh commit tồn tại trên remote, nội dung report đúng hoặc sản phẩm đã đạt benchmark.
- Chưa đánh giá ghi chưa đánh giá. Kết quả không đạt vẫn lưu report và giới hạn; không đổi target hoặc gán N/A để hợp thức hóa.

## 9. Bàn giao và review

PR nêu task ID/version, phạm vi file, thay đổi contract/artifact, lệnh kiểm tra cùng kết quả, evidence/handoff, reviewer cần xem và lỗi còn lại. Không bắt buộc Issue number. Theo template PR nếu có; đừng ghi pass cho kiểm tra chưa chạy.

Handoff tách theo task chứa: branch/commit, output locations, contract versions, fixtures/run IDs, actual tests/results, consumer integration notes, missing dependencies và next step. Kết quả test thuộc code commit đã chạy; không gán report cũ cho commit mới nếu chưa kiểm tra ảnh hưởng.

Khi review, ưu tiên phát hiện leakage, sai score/priority/state/ID, mất alert khi LLM lỗi, lỗi quyền, contract breaking, sai mẫu số và bằng chứng không khớp. Reviewer không tự sửa rồi tự duyệt PR của mình; human review không được ghi giả.

Kết thúc task bằng kết quả ngắn: đã làm gì, kiểm tra gì, PR/branch/commit, phần còn bị chặn và reviewer tiếp theo. Nếu không có quyền push/PR hoặc công cụ lỗi, giữ local commit/file, báo đúng giới hạn; không nói đã upload khi chưa thành công.
