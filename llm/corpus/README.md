> Cập nhật retrieval development #29 ngày 30/11/2026: [report và hướng dẫn tái hiện](../reports/v0.2.0-D-retrieval-update-20261130/report.md). Bản này kiểm lại trên main tích hợp, không đổi chunking/search hoặc thay common benchmark DEC03.

# Corpus có nguồn và đánh giá tự động — v0.3.0-D

Snapshot mới nhất: `sources.reviewed.v1.json`, sáu guidance được LongSei review
theo xác nhận trực tiếp của người dùng ngày 05/11/2026. Build local ở
`artifacts/corpus/builds/public-pdfs-reviewed-v1/`; kết quả Gemini thật và các lỗi
ở `llm/reports/v0.3.0-D-live-reviewed/report.md`. Các mục unreviewed bên dưới mô tả
snapshot lịch sử `sources.v1.json`, không phải trạng thái snapshot mới.

Pipeline: file local → extraction → section/page → chunks → BM25 → BriefWorker/Gemini
→ BriefResult v1. Không ghi database C và không thay contract. Corpus legacy vẫn ở
`development.md`; source build chỉ được bật khi cấu hình rõ, không tự giả là corpus thật.

## Bản sửa no-answer — issue #29, ngày 19/11/2026

`llm/query_scope.py` áp dụng `soc-reference-scope-v1` trước ranking cho cả source
build và Markdown. Corpus tham khảo không được dùng để trả dữ kiện IP/thời gian
của event hiện tại, lệnh remediation cho hệ thống, ánh xạ priority NIST sang alert,
mapping/đơn vị UNSW chưa duyệt hoặc xác suất/thiệt hại được suy từ score.
Quy tắc EN/VI có ca đối chứng cho câu hỏi hướng dẫn chung. Query bị chặn trả `[]`;
worker giữ `ERR_RETRIEVAL_NO_EVIDENCE`, không gọi generator, không tạo citation.

Scope version được đưa vào index version; corpus/prompt không đổi. Coverage vẫn là
lexical heuristic, không chứng minh passage đủ trả lời. Scope guard cũng chỉ là
quy tắc bảo thủ hữu hạn, có thể bỏ sót cách diễn đạt/ngôn ngữ khác hoặc từ chối nhầm;
không phải semantic entailment, không thay review/common benchmark theo DEC03.

Bằng chứng mới: `llm/reports/v0.3.0-D-query-scope/`; dev Hit@3=7/8, OOS=2/2;
v2 **regression đã quan sát** Hit@3=12/12, OOS=6/6. Không đổi reports cũ hoặc gọi
v2 là blind test sau bản sửa này. Cấu hình coverage mặc định và source viewer là
các phần tiếp theo, chưa được sửa trong bản này.

## Snapshot PDF người dùng đã cung cấp

`sources.v1.json` pin ba file nhận ngày 05/11/2026: CISA tháng 11/2021, NIST
SP 800-61r3 tháng 04/2025, và bản in `conn.log` của Zeek 9.0.1. Tổng 101 trang,
122 chunks với config 400/60 words. Không commit PDF/chunks; người nhận cần ba file
đúng tên và SHA256 trong manifest. URL CISA trả 403 khi kiểm, nên không khẳng định
bytes local trùng bản hiện hành trên mạng. Tên/phiên bản lấy từ PDF và nguồn chính thức.

```powershell
# Dùng folder output mới; tên v1 dưới đây đã có trong workspace hiện tại.
.venv/Scripts/python.exe -X utf8 -m llm.corpus_build --manifest llm/corpus/sources.v1.json --output-dir artifacts/corpus/builds/public-pdfs-v1 --max-words 400 --overlap-words 60
.venv/Scripts/python.exe -X utf8 -m llm.prepare_evaluation --spans llm/evaluation/public-pdfs-spans.v1.json --corpus artifacts/corpus/builds/public-pdfs-v1/corpus.json --output artifacts/corpus/suites/public-pdfs-dev-v1.json --partition dev
.venv/Scripts/python.exe -X utf8 -m llm.prepare_evaluation --spans llm/evaluation/public-pdfs-spans.v1.json --corpus artifacts/corpus/builds/public-pdfs-v1/corpus.json --output artifacts/corpus/suites/public-pdfs-eval-v1.json --partition eval
.venv/Scripts/python.exe -X utf8 -m llm.evaluate --suite artifacts/corpus/suites/public-pdfs-dev-v1.json --corpus artifacts/corpus/builds/public-pdfs-v1/corpus.json --mode offline --output-dir artifacts/evaluation/public-pdfs-dev-v1
.venv/Scripts/python.exe -X utf8 -m llm.evaluate --suite artifacts/corpus/suites/public-pdfs-eval-v1.json --corpus artifacts/corpus/builds/public-pdfs-v1/corpus.json --mode offline --output-dir artifacts/evaluation/public-pdfs-eval-v1
```

Actual report: `llm/reports/v0.3.0-D-public-pdfs-v1/`. Dev Hit@3=7/8; eval=8/8.
**Cả hai fail** vì out-of-scope abstention=0/2 mỗi tập. Một ca Zeek packet fields
dev cũng miss. Giữ report và mẫu số; không sửa targets để xanh. Cả hai tập đã được
quan sát, không tiếp tục gọi eval v1 là blind test khi tuning sau này.
Queries khác nhau nhưng cùng tài liệu/tác giả/chủ đề, không chứng minh generalization.

Sau baseline, protocol `llm/evaluation/coverage-protocol.v1.json` thử coverage
0/0.25/0.5/0.75 **chỉ trên dev**, chọn ngưỡng nhỏ nhất đạt các gates dev đã có:

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.calibrate_retrieval --suite artifacts/corpus/suites/public-pdfs-dev-v1.json --corpus artifacts/corpus/builds/public-pdfs-v1/corpus.json --protocol llm/evaluation/coverage-protocol.v1.json --output-dir artifacts/evaluation/public-pdfs-coverage-dev-v1
```

Đề xuất development: `min_query_coverage=0.75`, Hit@3 vẫn 7/8, abstention 2/2 trên
dev. Cả bốn kết quả được giữ, gồm các lần fail. **Chưa đánh giá độc lập ngưỡng này**;
không dùng eval v1 để chọn hoặc công bố holdout pass. Một ca dev miss vẫn còn.
Coverage là tỷ lệ từ query xuất hiện đâu đó trong corpus, không chứng minh đoạn top-k
trả lời được câu hỏi; có thể bỏ sót truy vấn hợp lệ hoặc nhận sai câu ngoài phạm vi.

Chọn cấu hình rõ khi thử nghiệm: `Retriever(path, min_query_coverage=0.75)` hoặc CLI
retrieval với path và `--min-query-coverage 0.75`. Từ bản sửa runtime 19/11/2026,
server dùng profile pin cấu hình, không nhận override `D_RETRIEVAL_MIN_COVERAGE`.
Evaluator lấy `retrieval_config.min_query_coverage` từ suite (mặc định 0), bỏ qua
environment server để giữ protocol tái lập. Index hash pin coverage và corpus.

Sáu guidance draft vẫn `reviewed: false`; đọc `GUIDANCE_REVIEW.v1.md` trước khi
ghi nhận người review thật. Worker với build này sẽ fail no-guidance, không âm thầm
dùng legacy hoặc gọi Gemini với bước chưa review. Chưa có brief live trên corpus mới.

Metadata `document_role`/`usage_limits` đi kèm passages/resolver. Zeek chỉ là field
reference, không xác nhận mapping/units UNSW; IP/time/commands trong tài liệu là ví dụ.
Prompt `source-brief-v6` nêu rõ giới hạn này và không dùng priority trong bảng NIST
để thay priority alert. Đây là kiểm soát prompt, không phải bằng chứng semantic safety.

## 1. Đặt file và khai báo nguồn

Đặt PDF/DOCX/MD/TXT/HTML trong `artifacts/corpus/raw/` (được Git ignore). Không sửa
bytes nguồn. Sao chép `sources.example.json` thành manifest riêng, thay mọi placeholder.
`path` tương đối với thư mục chứa manifest. Hash nguồn lấy bằng:

```powershell
Get-FileHash -Algorithm SHA256 artifacts/corpus/raw/your-playbook.pdf
```

Ghi publisher, URL chính thức, revision, ngày nhận và SHA256 thật. Có tài liệu không
đồng nghĩa được quyền chia sẻ nguyên bản; raw và build ở artifacts, chỉ commit metadata
được phép. Ví dụ JSON cố ý chưa hợp lệ để build, không phải tài liệu đã nhập.

Với PDF, cài dependency riêng trong venv D:

```powershell
.venv/Scripts/python.exe -m pip install -r llm/requirements-corpus.txt
```

Để chạy toàn bộ tests D, dùng `llm/requirements-test.txt` (dependencies trực tiếp,
chưa phải lock toàn môi trường). Consumer prototype/ML cần requirements B riêng.

Pypdf trích text, không OCR ảnh; extraction có thể sai bảng/thứ tự. Phải đọc
`extracted.json` và đối chiếu trang nguồn. Tham khảo [pypdf extraction](https://pypdf.readthedocs.io/en/stable/user/extract-text.html).
PDF page là trang vật lý 1-based, không phải số trang in. DOCX/HTML/TXT không đoán page.

## 2. Build rồi review guidance

Lần đầu để `guidance: []` để xem extraction/chunks trước. Không giữ quote placeholder.

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.corpus_build --manifest llm/corpus/sources.local.json --output-dir artifacts/corpus/builds/review-001 --max-words 400 --overlap-words 60
```

Đây là **whitespace words**, không phải tokens. Chunks không vượt section/page; ưu tiên
ranh giới câu/đoạn khi chia cửa sổ. Mỗi chunk giữ offset trong extracted section, URL,
source hash và text hash; IDs ổn định với cùng bytes/config. Build mới không ghi đè cũ.
`empty_sections` cho biết các trang/section không có text: cần kiểm blank/scan, không tự
coi là đã OCR đầy đủ. Bước kiểm tính toàn vẹn không chứng minh extraction đúng nghĩa.

Để có checklist từ nguồn, thêm guidance: `step_id`, `source_quote` nguyên văn nằm
trong một chunk, `instruction` (có thể chuyển ngữ), `conditions`. Đọc nguồn và điều kiện
áp dụng trước khi điền `reviewed: true` và **tên người review thật**. Không tự ghi human
approval bằng agent. Cờ này chỉ ghi nhận metadata được cung cấp, không xác minh danh tính.
Quote sai hoặc cắt qua nhiều chunk bị từ chối; điều chỉnh chunking hoặc chọn span gọn,
không bịa quote. Giữ điều kiện/quyền của bước, không chuyển thành lệnh remediation.

Build lại vào folder mới sau review. Chỉ guidance đã review được đưa vào prompt.
Không có guidance → `ERR_RETRIEVAL_NO_GUIDANCE`, không gọi provider.

## 3. Tìm nguồn và nối worker

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.retrieval --corpus artifacts/corpus/builds/review-001/corpus.json --query "incident evidence analysis" --k 3
.venv/Scripts/python.exe -X utf8 -m llm.retrieval --corpus artifacts/corpus/builds/review-001/corpus.json --resolve "your-playbook#CHUNK_ID"
```

BM25 không cần vector DB/API. Scores là lexical relevance, không confidence. Query
builder cho job dùng proto/service được allowlist và observations numeric; không dùng
labels, routing IDs, priority hoặc văn bản note tự do để đoán attack category.
Hiện abstain khi không có token trùng; chưa có ngưỡng semantic relevance đã hiệu chỉnh.
Tiếng Việt không tự dịch: query builder dùng vocabulary tiếng Anh cho tài liệu Anh;
nguồn tiếng Việt cần benchmark/mapping phù hợp trước khi kết luận retrieval đạt.

Core Python cho C giữ interface cũ:

```python
from llm.retrieval import Retriever
from llm.worker import BriefWorker

retriever = Retriever("artifacts/corpus/builds/review-001/corpus.json")
worker = BriefWorker(retriever, generator)  # GeminiGenerator với key local
result = worker.process(job)              # BriefResultInput v1; C lưu state
source = retriever.resolve(result.source_references[0])  # chỉ khi success, có refs
```

Runtime dùng `llm.runtime_config.runtime_retriever(env_file)` hoặc `Retriever()`
(đọc `.env` root). Mặc định chọn `llm/runtime/public-pdfs-reviewed.v1.json`: corpus
reviewed đã pin SHA256, index `bm25-v1:bdde7901b6efcc3e`, prompt v7, coverage=.75,
k=3. Thiếu build hoặc sai version/hash/mode/config thì lỗi ngay, không fallback.

`D_RETRIEVAL_CONFIG` chọn profile khác trong environment hoặc `.env` đã chỉ định;
environment ưu tiên file. Path profile tương đối root repo; path corpus tương đối
thư mục profile. `D_CORPUS_PATH` và `D_RETRIEVAL_MIN_COVERAGE` cũ phải bỏ khỏi
environment/`.env`, tránh hai nguồn cấu hình mâu thuẫn. Không ghi đè secret local.
CLI worker đổi `--corpus` thành `--retrieval-config`; constructor có path ở ví dụ
trên chỉ dành cho tools/DI, không tự nạp runtime config/environment.

Kiểm profile offline, không cần API key:

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.runtime_config
# Chọn legacy tường minh nếu chỉ chạy demo development không có PDFs:
.venv/Scripts/python.exe -X utf8 -m llm.runtime_config --config llm/runtime/legacy-development.v1.json
```

Chạy demo legacy: đặt `D_RETRIEVAL_CONFIG=llm/runtime/legacy-development.v1.json`
trong `.env` được chọn hoặc environment trước start. Profile legacy pin cùng nội
dung cho hai dạng LF/CRLF để clone Windows/Linux đều kiểm bytes đúng. Hai profile
đều là development, không chứng minh corpus chung hoặc nghiệm thu DEC03.
Profile có k khác sẽ được worker dùng qua `for_job()`; evaluator vẫn dùng suite riêng.

`resolve()` trả chunk/URL/section/page từ snapshot đã nạp. Từ bản bàn giao #29 ngày
19/11/2026, app C và prototype có `GET /api/v1/source-references` với query
`source_id`, `corpus_version` bắt buộc và `index_version` nếu có trong brief.
Sai corpus/index trả 409; source không tồn tại trả 404; corpus chưa nạp được trả
503, không trả path local. Không tự resolve citation cũ bằng snapshot mới.

UI brief có nút mở từng citation: hiển thị đoạn nguyên văn, publisher/revision,
section/PDF page và giới hạn. Nội dung chỉ render dạng text, không HTML/Markdown.
Link tài liệu gốc chỉ HTTPS của publisher allowlist; server không tải URL từ input.
Mock reference không tồn tại báo thiếu nguồn, không được biến thành citation thật.
Adapter D ở `llm/reference_api.py` nhận dependency quyền đọc từ C. Bản branch này
dùng guard `require_api_key` hiện có của C; khi ghép nhánh role #51, C truyền
`require_reader` để reader đọc được mà ingest/worker không có quyền đọc nguồn.
Không thay backend security/state trong phần D.

Kiểm inventory offline và các bytes PDF local:

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.audit_sources --verify-files --output artifacts/source-inventory-new/report.json
```

Thư mục/file output phải mới. Không có PDFs local có thể bỏ `--verify-files` để
kiểm metadata; report khi đó ghi `source_bytes_verified=false`, không giả đã đọc
bytes. Xem `source-rights.v1.json` cho attribution/quyền dùng từng nguồn và
`v0.2.0-D-DEC03-blockers.md` cho đầu vào còn thiếu/người cung cấp/cách kiểm lại.
Không sửa manifest/build/profile cũ để thêm rights metadata; nhờ vậy giữ nguyên
corpus/index đã đo. Raw/build không phân phối qua Git; CISA copyright clearance
vẫn chưa được xác nhận chỉ từ nhãn TLP:WHITE.

## 4. Khóa suite và đánh giá

Lượt sau chọn cấu hình: `public-pdfs-spans.v2.json` giữ coverage 0.75, 18 câu mới,
Hit@3=12/12 nhưng abstention=3/6 nên **FAIL**. Report v2 được giữ riêng; không chỉnh
threshold/gold theo các ca này hoặc gọi lại là blind test. Đây là các câu do agent
soạn cùng nguồn, chưa thay tập đánh giá chung/independent human labels.

Sao chép `EVALUATION.example.json`, pin chính xác `corpus_version` từ build và gán
relevant chunk IDs bằng cách đọc nguồn **trước khi xem ranking**. Đánh giá nhiều relevant
chunks dùng Recall@k trên toàn gold. Không lấy top-k của retriever làm gold. Dùng suite
dev riêng để chỉnh query/chunks; eval riêng sau khi khóa. Rebuild đổi version phải remap.
Các target example là đề xuất development, không phải target shared/giảng viên.

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.evaluate --suite llm/corpus/queries.local.json --corpus artifacts/corpus/builds/review-001/corpus.json --mode offline --output-dir artifacts/evaluation/offline-001
```

Offline chỉ retrieval và brief `recorded_result` nếu suite có. Brief không có output
được giữ `not_run`, suite fail; không tạo brief giả để tính pass. Muốn chỉ đánh giá
retrieval thì `briefs: []`, report ghi brief denominator=0, không tuyên bố brief đã đạt.

Brief case có `case_id`, `job` đúng BriefJob, `expected_status`, `expected_error` khi
failure; optional `recorded_result` đúng BriefResultInput. Cần thêm case IDs/faults
theo dữ liệu thực, ví dụ no-source, timeout, citation/ID sai. Live dùng Gemini thật:

```powershell
# Có phí: chỉ chạy khi đã cho phép budget/key local; không phải lệnh offline.
.venv/Scripts/python.exe -X utf8 -m llm.evaluate --suite llm/corpus/queries.local.json --corpus artifacts/corpus/builds/review-001/corpus.json --mode live --max-requests 5 --env-file llm/.env --output-dir artifacts/evaluation/live-001
```

Retry=0 bắt buộc cho CLI live. Calls lỗi cũng tính budget; hết budget tạo failure rõ,
không giảm mẫu số. Không gọi lại để chọn output đẹp. No-source/no-guidance không gọi
provider. Không dùng fault generator của tests làm bằng chứng provider outage.

Output: `protocol.json` trước run, incremental `cases.json`, `summary.json`, `report.md`.
Ghi commit + dirty flag + source hashes, corpus/index/prompt versions, case counts,
Hit/Recall/MRR@k, abstention, error/not_run, per-case checks và brief latency. CLI exit 1
khi gate fail. Ctrl+C vẫn tổng hợp phần đã chạy và các case not_run, đánh fail.
Latency worker hoàn tất tính cả success/failure, timeout nằm trong case result; không
thay HTTP ingestion→alert SLO hoặc evaluator toàn hệ thống của A/C.

Checks xác minh cấu trúc, citations resolve, step/source mapping, IDs, versions và các
rules an toàn hiện có. **Chưa có kết quả chấm semantic/numeric factuality toàn văn.**
Đã thêm judge model hỗ trợ ở `llm/judge.py`, chưa gọi provider; không gán schema pass
hoặc điểm judge thành hallucination-free/human approval.
Pilot hai người, common playbook/query và integration acceptance vẫn cần làm riêng.

## 5. Chuẩn bị pilot và gói chấm — chưa gọi API

Sau khi build corpus đã ghi nhận review thật, có thể chuẩn bị 12 ca ở boundary D:

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.prepare_pilot --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --corpus <reviewed-build>/corpus.json --output artifacts/corpus/suites/pilot-new-run.json --run-id <new-run-id>
```

Lệnh này cần requirements ML của B để chạy inference thật, không gọi provider và
không sửa B. Quét đủ replay, fail nếu model lỗi hoặc có nhãn/NaN; không đổi ngưỡng
để tạo đủ flagged cases. Suite pin replay/bundle hashes, ghi rõ ca biên tổng hợp.
Chỉ dùng live khi `ready_for_live=true`, source/guidance đã review và budget được phép.
Pilot IDs không tồn tại ở C; không dùng làm callback của app.

Sau actual live/recorded evaluation, xuất input/output/source và CSV rubric trống:

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.review_packet --run-dir <actual-evaluation-run> --corpus <same-build>/corpus.json --output-dir artifacts/pilot-review/new-packet
```

Tool không tự chấm hoặc điền tên reviewer. Source/index khác actual run bị từ chối;
case chưa có output vẫn ghi not_run và không được coi là brief đã review.

## 6. Judge ngữ nghĩa hỗ trợ

`python -m llm.judge --help` mô tả CLI. Chỉ chạy sau actual generator run, cùng
corpus/index và budget còn lại được phép. Judge có instruction/schema riêng,
sáu tiêu chí 0–2/null, quote validation, critical error, incremental reports và
accounting failures/not_scored. `report.md`/`summary.json` là judge-assisted assessment,
không phải điểm human. Model sinh/chấm có thể cùng bias; chưa có canary/model accuracy
evaluation hoặc human calibration nên không coi đây là thước đo chuẩn đã kiểm định.

Giới hạn tổng requests phải bao gồm cả generator và judge; không dùng hai budget
riêng để vượt tổng người dùng cho phép. Xem báo cáo trình bày đầy đủ ở
`handoffs/v0.3.0/v0.3.0-D-BAO-CAO-CHO-THAY.md`.
