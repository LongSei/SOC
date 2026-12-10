# Bộ user study DEC07 v1.0.0 (pilot formative, chưa tuyển người)

Kit cho protocol `llm/evaluation/v1.0.0-A-user-study-protocol.md` cùng hai sửa đổi sau khai báo
`llm/evaluation/v1.0.0-A-user-study-protocol-amendment-1.md` và `llm/evaluation/v1.0.0-A-user-study-protocol-amendment-2.md`. Trạng thái: **proposed, chờ duyệt**. DEC07 trong
`docs/decisions.yaml` vẫn `open`; kit không đổi DEC07 và chưa sẵn sàng tuyển người
(`evaluator/acceptance-record.v1.json` = pending).

## Cấu trúc

| Đường dẫn | Ai được xem | Nội dung |
|---|---|---|
| `participant/instructions.md` | Người tham gia | Hướng dẫn chung |
| `participant/reference-steps.md` | Người tham gia (cả A và B) | Bước xác minh chép nguyên văn từ `llm/corpus/development.md` |
| `participant/questions.v2.json` | Người tham gia | Ngân hàng câu hỏi Q1-Q3 và M đang hiệu lực (có placeholder); `questions.v1.json` là bản khai báo, giữ nguyên |
| `participant/cases.json` | Người tham gia / dựng giao diện | 4 slot UC-01..UC-04: event không nhãn, kết quả ML, cách hiện brief ở điều kiện B, câu hỏi đã điền |
| `evaluator/key-templates.v2.json` | Người chấm | Mẫu đáp án và kiểu hiểu sai đang hiệu lực, khớp questions v2; `key-templates.v1.json` là bản khai báo, giữ nguyên |
| `evaluator/answer-keys.json` | Người chấm | Đáp án từng case, sinh tất định từ mẫu + `cases.json` |
| `evaluator/rubric.v1.md` | Người chấm | Rubric chấm Q1-Q3, M và đồng thuận |
| `evaluator/case-truth.json` | Evaluator | Vai trò, label, attack_cat của từng slot (không đưa người tham gia) |
| `evaluator/selection-run.v1.json`, `selection-run.v2.json` | Evaluator | Kết quả chạy luật chọn v1 (unfilled) và v2 |
| `evaluator/acceptance-record.v1.json` | Owner | Mẫu ghi duyệt, dry-run, pilot nội bộ |
| `selection-rule.v1.json`, `selection-rule.v2.json` | Owner | Luật chọn khai báo trước (v2 đang hiệu lực) |
| `user_tasks.json` | Owner | Manifest theo schema cohort plan `soc-cohort-plan-dev-v1` (bản v0.4.0 ở `data/evaluation/v0.4.0-A-proposed/` giữ nguyên) |

Chỉ giao thư mục `participant/` (hoặc giao diện dựng từ đó) cho người tham gia.

## Lệnh

Từ root repo, không gọi LLM/provider, không train:

```sh
python -m evaluation.user_study_kit check
python -m pytest tests/evaluation/test_user_study_kit.py -q -p no:cacheprovider
# Chọn lại case (chỉ suy luận bằng bundle đã có; cần fixture unsw-v2-demo-val từ #115):
python -m evaluation.user_study_kit select --fixture data/fixtures/unsw-v2-demo-val
```

## Thay case khi đóng băng lại

Theo sửa đổi số 2 (R10/prompt v4 không được promote, #164 giữ A0): sau khi DEC04 production vào `main` và D + C xác
nhận cấu hình brief điều kiện B, khai báo luật chọn version mới nếu bundle/fixture đổi (file mới, commit
trước khi chạy), chạy `select`, rồi `check`. Slot UC-01..UC-04, câu hỏi, rubric và protocol giữ nguyên; event id,
`cases.json`, `answer-keys.json`, `case-truth.json` và hash trong `user_tasks.json` được sinh lại. Brief điều kiện B cho
UC-01..UC-03 sinh trước một lần bằng cấu hình đã xác nhận và pin hash; UC-04 dùng BriefResult failure tất định. Acceptance
record version mới phải pin sha256 kit đã đóng băng (`frozen_kit`); `acceptance_ready(record, root)` kiểm lại trên đĩa.
