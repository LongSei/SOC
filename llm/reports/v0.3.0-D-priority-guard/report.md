# v0.3.0-D — guard lời model tự gán priority (#33)

Ngày 30/11/2026; branch `v0.3/d-brief-decision-guard`, base main `7008b0a`.
Code commit `45d857f`; task HungND-flocus giữ in_progress, reviewer C/xhatsu.
PR này xử lý một lỗi development đã quan sát, chưa hoàn tất acceptance #33.

## Trigger và thay đổi hành vi

Báo cáo lịch sử `llm/reports/v0.3.0-D-live-v7/report.md` có ca Unscored/ML error
nhưng model viết “Mức ưu tiên: Thấp”; state không đổi nhưng người đọc có thể hiểu sai.
Reproducer synthetic dùng cùng job/generator xác định và baseline validate_quality
từ main để so trước/sau; không gọi provider hoặc dùng test cuối.

- Trước: result success, summary có cả “chưa có kết quả phân loại đầy đủ” và “Mức ưu tiên: Thấp”.
- Sau: result failure, error_code `ERR_LLM_PRIORITY_ASSERTION`, không có checklist/citations.
- Validator kiểm free prose summary/uncertainty sau NFKD/casefold/bỏ dấu và punctuation;
  chặn các cách gán mức ưu tiên EN/VI được liệt kê trong regression tests, kể cả mức
  trùng với priority của job. Prompt v7 vốn đã cấm model lặp câu priority.
- Không sửa/xóa câu sai rồi coi output đạt. Không retry để chọn output đẹp.
- Core không trình bày binary còn sót như kết quả hợp lệ khi prediction.status=error,
  priority=Unscored hoặc binary thiếu; dữ liệu đầu vào và state C được giữ nguyên.

## Boundary và phạm vi

BriefJob/BriefResult vẫn v1.0.0; error_code là chuỗi typed failure trong schema hiện có.
Không sửa prompt/corpus/index, query/search/chunking, policy/threshold, schema, backend C,
UI hoặc các PR #55/#57/#58/#59. Không thay rubric/targets hoặc điểm human đã lưu.
Guard gọi từ validate_quality nên evaluator kiểm recorded result cũng áp dụng rule mới;
không ghi đè report lịch sử, không gán metric cũ cho implementation mới.

Rule là lexical hữu hạn: có thể bỏ sót diễn đạt khác/ngôn ngữ khác, hoặc từ chối cả
trích dẫn/phủ định chứa cấu trúc gán priority. Câu nói chung “mức ưu tiên do hệ thống
quản lý” và quan sát bytes cao hơn vẫn được chấp nhận. Không tuyên bố guard bắt mọi
mâu thuẫn prediction/score, hallucination, lặp phân loại hay confirmed intrusion.
Checklist chỉ qua exact-match guidance riêng; guard mới tập trung free prose của model.

## Kiểm tra thực tế

| Lệnh/phạm vi | Kết quả |
|---|---|
| priority prose + worker + quality + demo | 59 passed |
| tests/llm trên code commit | 262 passed, 13 browser opt-in skipped |
| tests/llm + tests/app + tests/prototype, cùng source bytes | 447 passed, 1 failed, 15 skipped |
| scripts/validate_specs.py | Pass |
| scripts/test_validate_specs.py | 26 tests, 28 errors/subtest errors Windows/POSIX |

Một failure consumer là `test_cli_exit_codes`, UnicodeEncodeError khi subprocess
`python -I deployment/soc_db.py` in tiếng Việt trên Windows; đã có trên baseline main
được kiểm trong lượt #29. Không sửa component C/shared tooling để che lỗi.
13 D skips là browser opt-in; UI không đổi nên không chạy browser/build local.
CI Linux có kết quả riêng trên PR, không dùng để nói lỗi Windows đã được sửa.

31 regression cases mới gồm 18 cách gán priority ở summary/uncertainty, 5 matching
priorities vẫn bị từ chối, 4 đối chứng hợp lệ, 3 ca core với status error/Unscored
và binary còn sót, 1 callback C. Consumer dùng app/SQLite/API handler C thật qua
ASGI transport development: callback200, brief failed có code, đúng bốn IDs,
prediction/score/priority/case giữ nguyên; process lặp409 và không gọi generator lần hai.
Đây không phải network/deployment/queue restart acceptance.

## Evidence và tái hiện

`reproduction.json`: before/after synthetic và SHA256 baseline validator.
`verification.json`: code/base commit, source hashes, environment, argv/exit codes,
XML/log hashes. Raw local logs/XML ở `artifacts/issue33-priority-20261130/`.
Không có key, raw PDF, DB hay raw production data trong gói Git.

Từ root, dùng venv D/C đã có, output/basetemp mới:

```powershell
.venv/Scripts/python.exe -B -X utf8 -m pytest tests/llm/test_priority_prose.py tests/llm/test_worker.py tests/llm/test_quality.py tests/llm/test_demo.py -q -p no:cacheprovider --basetemp=D:/temp/<new-focused-run>
.venv/Scripts/python.exe -B -X utf8 -m pytest tests/llm tests/app tests/prototype -q -p no:cacheprovider --basetemp=D:/temp/<new-consumer-run>
.venv/Scripts/python.exe -B -X utf8 scripts/test_validate_specs.py
.venv/Scripts/python.exe -B -X utf8 scripts/validate_specs.py
```

## Việc cần người dùng và reviewer

- C review typed failure/summary fallback/IDs và không thay state; kiểm cách UI hiện mã lỗi.
- R1/R2 chấm độc lập packet đúng version và adjudicate; agent không điền điểm thay.
- Live revalidation chỉ làm sau khi có budget mới được xác nhận; không tái dùng budget lịch sử.
- DEC03/common corpus/query, live integration và acceptance pilot #33 vẫn chưa khép.
- Nếu guard từ chối nhầm, lưu case development/version riêng rồi review; không nới rule
  trên final test hoặc thay nội dung report cũ để báo pass.
