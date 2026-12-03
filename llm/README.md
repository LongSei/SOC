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
| Input | `input_validation.py` | Nested forbidden keys, IDs, priority, prediction types/range, finite JSON; blacklist không chặn mọi leakage trong văn bản |
| Retrieval | `retrieval.py`, `query_scope.py` | BM25 và query từ supported features; score không là confidence |
| Runtime | `runtime_config.py`, `runtime/*.json` | Pin corpus/index/prompt/k/coverage; mismatch gây lỗi, không fallback ngầm |
| Prompt | `prompt.py` | Tách instructions/evidence, loại routing IDs/replay time; model sinh bốn trường nội dung |
| Worker | `worker.py`, `quality.py`, `factuality.py` | Code gắn IDs/versions, kiểm schema/citation/exact checklist và guards hữu hạn |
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

## Bản sửa guard đầu ra ngày 02/12/2026

Task `v1.0.0-D`, branch `v1.0/d-output-hardening`. Xem
[handoff bản sửa](../handoffs/v1.0.0/v1.0.0-D-output-hardening-20261202.md)
và regression `tests/llm/test_output_hardening.py`.

- Profile UNSW hiện tại chưa có trường IP được duyệt. Output IPv4/IPv6 bị chặn;
  IP trong note/evidence text không cấp quyền đưa địa chỉ vào brief.
- Checklist vẫn phải exact-match guidance nguồn. Cùng hành động với citation khác
  nhau bị coi là trùng; các bước có điều kiện/nội dung khác nhau được giữ riêng.
- Guard đối chiếu claim số tường minh cho `spkts/dpkts/sbytes/dbytes/dur` với đúng
  field; mở rộng cách nói về giao thức và chặn một số claim xác nhận intrusion.
  Chỉ nhận số theo dạng JSON với dấu chấm thập phân; không tự đoán dấu phân cách.
- Guard corpus phân biệt khẳng định với phủ định gắn trực tiếp vào claim và không
  coi mọi lần nhắc “legacy development” là mô tả corpus.
- Input prediction không ép string/bool thành nhãn/số. Binary phải là int 0/1
  hoặc null; score hữu hạn trong [0,1] hoặc null; status nếu có là success/error.
  Projection C không có status và input Unscored thiếu prediction vẫn được nhận.
- Retrieval exception trả failure có ID/version, telemetry và attempts=0; không
  log exception/raw evidence. Job sai input vẫn bị reject trước retrieval/provider.

Đây là guard EN/VI hữu hạn, chưa xác minh mọi paraphrase, numeric feature, hostname,
timestamp, phủ định phức tạp hoặc entailment giữa event và playbook. Không có claim
“hết hallucination”. Prompt `source-brief-v7`, corpus/index và cấu hình retrieval
giữ phiên bản hiện tại vì nội dung prompt/corpus chưa đổi. Kết quả mới phải gắn
commit code đã chạy; không gán report live lịch sử cho validator mới.

C vẫn cần nối budget tracker/sink vào queue thật; xem
[checklist tích hợp](evaluation/C_INTEGRATION_CHECKLIST.md).

## Đóng các nhánh lỗi từ audit sâu

Đợt tiếp theo trên PR #83 sửa response shape/attempts/usage, forwarding context
qua wrappers, k evaluator/judge và core prefixes trong recorded result.
Guard bổ sung các cách diễn đạt đã tái hiện và ca đối chứng phủ định.
Xem [handoff audit follow-up](../handoffs/v1.0.0/v1.0.0-D-audit-followup-20261202.md)
và `tests/llm/test_audit_regressions.py` để biết phạm vi, kết quả và giới hạn.

Các lớp bọc provider dùng `generation.py` để giữ deadline/budget/metrics.
Evaluator vẫn chỉ báo structural/development checks, không chấm semantic hoặc human.
Ngày/giờ literal ở free prose bị chặn do profile chưa có original event time;
không dùng timestamp replay hoặc ngày trong ví dụ nguồn để cấp quyền cho claim.

## Pilot recovery và context chấm lại

[Handoff reporting recovery](../handoffs/v1.0.0/v1.0.0-D-reporting-recovery-20261202.md)
ghi bản sửa HTTP bị đứt, pilot cap/recovery và full ledger/context validation.
Pilot có full roster/blank forms trước call, summary khi interrupted và không tự
resume. Judge dùng source IDs đã lưu từ đúng corpus; run thiếu context/protocol
không được tự tái query để coi là bằng chứng run cũ. Không sửa artifact lịch sử.

Review theo event: xem [hướng dẫn](evaluation/EVENT_RELEVANCE_REVIEW.md).
Thí nghiệm xuất hồ sơ local với nguồn/gold/ranking và phiếu relevance trống;
chưa là human review hoặc chứng minh event-specific relevance.

## Phiếu retrieval ẩn hệ/gold — phần 1 (03/12/2026)

Công cụ mới và hướng dẫn: [BLIND_RELEVANCE_REVIEW.md](evaluation/BLIND_RELEVANCE_REVIEW.md).
Chỉ chuẩn bị/đối chiếu hai phiếu; protocol chờ A review, chưa metric quality hoặc
human grading. Không giao packet có gold/rank hay AI_DRAFT trước khi hai người nộp.

## Provenance và đơn vị chấm brief — phần 2 (03/12/2026)

[Workflow chấm brief](evaluation/REVIEW_WORKFLOW.md) nay dùng cùng unit-list đã pin
cho R1/R2 và đánh dấu context thiếu trong hồ sơ dẫn xuất. Judge mặc định vẫn strict;
chế độ audit ghi rõ ca không được chấm. Câu/field là candidates chờ A review,
không tự là semantic denominator. Không mở AI_DRAFT trước khi hai phiếu được nộp.

## Golden Set candidate — Retrieval Evaluation mới (03/12/2026)

[Adapter và metric policy](evaluation/CANDIDATE_RETRIEVAL.md) bổ sung mode
--candidate-gold vào script development; giữ query/BM25/corpus V1. Report mới
ở reports/v1.0.0-D-candidate-retrieval-20261203/, chỉ candidate/dev/approval=false.
Không dùng saved rankings hoặc gán đây là nghiệm thu/human review độc lập.
