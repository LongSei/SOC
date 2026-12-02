# Role D — RAG/LLM và UI brief

Task hiện hành `v1.0.0-D`, kế thừa v0.3–v0.6. Assignee `HungND-flocus`;
reviewer C, A review nguồn/gold/cohort và phép đo.
**INCOMPLETE / in_progress; chưa acceptance hoặc release.**

## Điểm bắt đầu

- [Trạng thái và phụ thuộc](handoff/v1.0.0/CURRENT_STATUS.md).
- [Runbook](RUNBOOK.md) và [nhận artifact đúng snapshot](handoff/v1.0.0/ARTIFACT_TRANSFER.md).
- [Quy trình chấm offline](evaluation/REVIEW_WORKFLOW.md).
- [Checklist tích hợp gửi C](evaluation/C_INTEGRATION_CHECKLIST.md).
- [Các quyết định cần nhóm xác nhận](evaluation/DECISION_REVIEW.md).
- [Giáo trình Role D](learning/README.md).
- [Lịch sử triển khai trước đợt cập nhật này](history/implementation-through-20261201.md).

Các report cũ thuộc đúng commit/run/model của chúng. Không chuyển điểm hoặc gán
report lịch sử cho code mới; thư mục v1.0.0 không có nghĩa đã đạt nghiệm thu.

## Ranh giới và luồng xử lý

C lưu alert trước LLM, tạo BriefJob và quản lý queue/state/auth. D trả BriefResult:

```text
BriefJob -> validate_job -> retrieval -> checklist candidates -> payload
         -> generator -> schema/citation/quality checks -> BriefResult
C kiểm IDs/lease/result -> lưu -> dashboard và UI brief
```

D sở hữu `llm/`, `app/ui/brief/`, `tests/llm/`. C ghi application state;
A giữ ground truth/evaluator; B cung cấp ML/preprocessing/policy artifacts.
Không label/attack_cat/ground_truth/target vào job; không tự thay score/priority.
Unscored chưa có phân loại hợp lệ; Not flagged chưa chứng minh an toàn.

| Lớp | File | Bảo đảm và giới hạn |
|---|---|---|
| Input | `input_validation.py` | Nested forbidden keys, IDs, priority, finite JSON; blacklist không chặn mọi leakage trong văn bản |
| Retrieval | `retrieval.py`, `query_scope.py` | BM25 và query từ supported features; score không là confidence |
| Runtime | `runtime_config.py`, `runtime/*.json` | Pin corpus/index/prompt/k/coverage; mismatch gây lỗi, không fallback ngầm |
| Prompt | `prompt.py` | Tách instructions/evidence, loại routing IDs/replay time; model sinh bốn trường nội dung |
| Worker | `worker.py`, `quality.py` | Code gắn IDs/versions, kiểm schema/citation/exact checklist và guards hữu hạn |
| Provider | `gemini.py`, `config.py` | REST adapter, timeout/retry/deadline hữu hạn; không log key/response body |
| Monitoring | `telemetry.py` | Timings/attempts/usage/cost; cần C nối sink/budget vào queue thật |
| UI | `IncidentBrief.tsx`, `SourceReference.tsx` | Mock/failure/uncertainty/versions và nguồn đúng snapshot; checkbox không tự ghi audit |
| Review | `review_packet.py`, `review_workspace.py` | Full roster và phiếu trống R1/R2; không tự chấm ngữ nghĩa |

## Cấu hình và evidence hiện hành

Profile mặc định `runtime/public-pdfs-reviewed.v1.json` pin k=3, coverage=0.75,
prompt `source-brief-v7`, corpus và index cụ thể. Coverage là độ phủ từ vựng,
không chứng minh query có đáp án. Build nguồn cần exact local artifacts:
3 documents/122 chunks theo handoff. Clone Git không tự có PDF/build.
Chữ reviewed trong profile không thay approval common playbook/gold hoặc brief quality.

Legacy Markdown phục vụ development/DI hoặc profile legacy được chọn rõ ràng.
Không sửa pins để khớp artifact khác, không tune bằng final test.

Model live gần nhất **theo receipt repo**: `gemini-3.5-flash-lite`; budget còn **0**.
Settings giữ default lịch sử `gemini-3.1-flash-lite` cho compatibility.
Default không là model của live receipt hoặc quyền gọi tiếp. Không cần key cho
các lệnh offline; không dùng lệnh live trong tài liệu lịch sử để học thử.

Packet development hiện hành:
`artifacts/issue33-flash-lite-20261130/combined-human-review/`.
Roster 12 = 9 success lịch sử + 2 no-source failure + 1 not_run; form 144 hàng.
Chưa có R1/R2. Success/guard-pass không là rubric PASS. Output cũ chưa được sinh
lại trên guards mới. Generic triage cũng Hit@3 10/10 trên bộ dev hiện có, nên chưa
chứng minh retrieval phù hợp riêng từng Event.

## Môi trường và kiểm tra offline

Từ root repo, dùng venv riêng Python 3.10+; môi trường đã ghi evidence lịch sử
là Windows/Python 3.12. Pins ở `prototype/requirements.lock.txt` và
`llm/requirements-corpus.txt`. Hướng dẫn tạo venv mới tại
[fresh-install runbook](reports/v0.3.0-D-lock-reproduce-20261130/README.md).
Không cài vào Python hệ thống hoặc tự nâng package.

Các lệnh sau dùng venv local sẵn có; thay interpreter nếu venv ở chỗ khác:

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m pytest tests/llm -q -p no:cacheprovider -p tests.llm.offline_network_guard
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 scripts/test_validate_specs.py
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 scripts/validate_specs.py
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.handoff_bundle verify --manifest llm/handoff/v1.0.0/artifact-manifest.json
```

Full offline runner lưu exit/log riêng dưới output mới:

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 tests/llm/run_offline_review_check.py --output artifacts/reviewer-new-run
```

Runner không che lỗi consumer/metadata. Lỗi baseline Windows path và CLI encoding
được giữ trong receipt; không coi handoff lịch sử là test mới. Pytest network guard
chặn external socket và cho loopback; không là sandbox toàn subprocess/browser.

## Chuẩn bị người chấm

Kiểm năm raw hashes trong verification đã commit, rồi tạo workspace mới:

```powershell
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.review_workspace audit
& artifacts/role-d-lock-venv-20261130/Scripts/python.exe -X utf8 -m llm.review_workspace prepare --output-dir artifacts/reviewer-new-workspace
```

Thiếu/sai artifact hoặc form gốc đã đổi: nhận lại snapshot hợp lệ; không sửa hash
để qua checks. Tool không đọc .env/PDF, không gọi provider, không sửa packet gốc.
R1/R2 có phiếu và worksheets riêng, chưa tên/điểm/independence. Worksheet là đề xuất,
không tự khóa protocol; nhóm cần thống nhất đơn vị chấm trước dùng.

## Điều kiện còn thiếu

DEC03 nguồn/query/gold/rights; DEC05 tải/deadline/budget; DEC06 rubric/targets;
DEC07 user protocol vẫn mở. C cần review queue/sink/budget cùng candidate;
hai người thật cần chấm và adjudicate. Final evaluation và user study cần
prerequisites riêng, người thử thật và budget mới khi cần generation.
Không dùng stub, metadata/integrity PASS hoặc agent analysis thay human review.
