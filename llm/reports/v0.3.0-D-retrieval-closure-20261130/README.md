# v0.3.0-D — Bàn giao retrieval development và evidence

Branch `v0.3/d-flash-lite-validation`, source base `0402f99`, PR #71.
Đây là kiểm tra offline mới trên cohort development đã biết, không phải blind test.
Không đổi corpus/profile/query/k/coverage hoặc thuật toán chunking/search.
Không gọi Gemini, không nạp key; model live vẫn gemini-3.5-flash-lite, budget 0.

## Kết quả và mẫu số

13 case: 10 answerable, 3 no-answer, 10 query runtime khác nhau. Các projection
có tương quan, không phải 13 mẫu độc lập. Gold do agent soạn, chưa A review.
Runtime BM25 k=3/coverage=0.75: Hit@3 10/10, macro Recall@3 0.666667,
MRR@3 0.95; abstention 3/3 no-answer. Summary giữ đủ các baseline/k đã khai báo.
Đối chứng query triage chung cũng Hit@3 10/10: chưa chứng minh query builder
vượt baseline này; không suy số liệu thành chất lượng brief hoặc năng suất SOC.

Audit 13/13 kiểm đường đi đạt: source resolve khớp text/hash/guidance, ranking
lặp lại ổn định, thay ID/prediction/priority không đổi hits; các case no-answer
không có nguồn. Đây là consistency, không kiểm semantic của từng passage.
Dựng lại 3 PDF thành 122 chunks cho cùng corpus_sha256 và chunks khớp build cũ.
Ba file PDF local đều khớp source hashes. Cấu hình chunk 400/60 giữ nguyên.

`summary.json`, `audit.json`, `source-inventory.json`, `verification.json` là
báo cáo mới. Không thay báo cáo historical hoặc packet R1/R2. Source inventory
là output công cụ lịch sử task v0.2.0-D; dùng lại để kiểm bytes, không đổi nhãn.

## Reproduce

Python 3.10+, venv riêng, cài `prototype/requirements.lock.txt` và
`llm/requirements-corpus.txt`. Chạy từ root, output phải mới.
Source-only clone kiểm fixture tổng hợp bằng:

```sh
python -X utf8 -m pytest tests/llm -q -p no:cacheprovider
```

Run với corpus thật cần ba PDF local đúng path/hash trong
`llm/corpus/sources.reviewed.v1.json`. Không đưa raw/build vào Git hoặc tự tải
bản hiện hành thay snapshot. Quyền phân phối CISA vẫn chờ xác nhận; dùng vị trí
artifact được nhóm cho phép, không coi URL hoặc checksum là giấy phép.

```sh
python -X utf8 -m llm.corpus_build --manifest llm/corpus/sources.reviewed.v1.json --output-dir artifacts/retrieval-review-rebuild --max-words 400 --overlap-words 60
python -X utf8 -m llm.compare_job_retrieval --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --annotations llm/evaluation/event-query-dev.v1.json --retrieval-config llm/runtime/public-pdfs-reviewed.v1.json --env-file artifacts/absent-offline.env --output-dir artifacts/retrieval-review-comparison
python -X utf8 -m llm.audit_retrieval_development --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --annotations llm/evaluation/event-query-dev.v1.json --retrieval-config llm/runtime/public-pdfs-reviewed.v1.json --env-file artifacts/absent-offline.env --output artifacts/retrieval-review-audit.json
```

Hai lệnh runtime cần build tại path đã pin trong profile:
`artifacts/corpus/builds/public-pdfs-reviewed-v1/corpus.json`. Nếu chưa có, dựng
vào path đó bằng lệnh build trên (output phải chưa tồn tại); không ghi đè build
cũ hoặc sửa profile chỉ để qua kiểm. Rebuild ở path mới dùng để đối chiếu digest.
Không đặt biến D_CORPUS_PATH/D_RETRIEVAL_MIN_COVERAGE; CLI chỉ định config và
file env không tồn tại, không đọc `.env` có key. Environment retrieval vẫn được
kiểm như runtime. Không gọi worker live/demo khi reproduce offline.

So sánh metrics/source IDs/input hashes; commit/path metadata có thể khác ở
checkout khác. Verify source hashes trong verification trước khi gán evidence.

## Kiểm tra và phần còn chờ

LLM: 272 passed, 13 skipped. Consumer brief/failsafe/queue: 31 passed.
Metadata validator đạt; metadata unit 26 tests lỗi 28 errors/subtest errors do
Windows path KeyError trong synthetic loader, chưa sửa ngoài D scope.

Phần kỹ thuật retrieval development có evidence để review; chưa acceptance.
A cần review gold/span/query/denominator và DEC03; C review consumer/source
viewer/failure giữ alert. R1/R2 chấm packet brief gốc độc lập. Run live giữ
INCOMPLETE, task in_progress, chưa release hoặc tích hợp live C mới.

Backlog sau bàn giao: chunk boundaries/overlap, ranking/top-k, semantic search
nếu cần. Chốt protocol/gold development trước thí nghiệm, lưu cả kết quả không
đạt, không dùng final test để tuning hoặc thay targets sau khi thấy kết quả.


## Bản rà bàn giao tiếp theo

Xem ../v0.3.0-D-review-packet-20261130/REVIEW_CHECKLIST.md và verification.json.
Audit cũ phía trên chưa thay prediction rỗng bằng giá trị khác; không dùng nó để
khẳng định prediction invariance. Audit mới source 950dc9c bổ sung probe khác,
kiểm gold hit/source ID và tests phát hiện metadata-driven retrieval. Evidence
cũ giữ nguyên để đối chiếu; số liệu retrieval không đổi. Bộ LLM + 31 consumer
liên quan hiện đạt 307 passed, 13 skipped. Chưa human/common acceptance.
