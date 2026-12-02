> Lưu trữ hướng dẫn trước đợt cập nhật offline 02/12/2026. Các lệnh live và kết luận theo chặng dưới đây là lịch sử. Đọc [README hiện hành](../README.md) trước khi thao tác.

> Trạng thái hiện hành 01/12/2026: [candidate offline Role D](../handoff/v1.0.0/CURRENT_STATUS.md), [nhận artifact/review](../handoff/v1.0.0/ARTIFACT_TRANSFER.md). Model live đã chạy gemini-3.5-flash-lite, API budget 0, INCOMPLETE/in_progress. Rubric/protocol là đề xuất chờ A/C; các chặng dưới đây mô tả lịch sử, không thay acceptance hiện hành.

# Component D — triển khai theo chặng

**Cập nhật 05/11/2026:** đã nhập 3 PDF người dùng cung cấp, tạo 122 chunks và chạy
baseline retrieval + chọn coverage trên dev. Xem [runbook corpus](../corpus/README.md),
[sáu guidance draft cần review](../corpus/GUIDANCE_REVIEW.v1.md) và
[handoff PDF](../../handoffs/v0.3.0/v0.3.0-D-public-pdf-ingestion.md).
Nguồn thật đã build nhưng guidance chưa được người review duyệt; chưa gọi Gemini
v6 với corpus mới. Các chặng/pilot Gemini bên dưới là lịch sử, không phải kết quả v6.

Task: `v0.3.0-D`; assignee: `HungND`; reviewer dự kiến: C. Dùng Gemini `gemini-3.1-flash-lite` và corpus development. Chặng 3 đã có một case gọi Gemini thật thành công; chưa tích hợp callback/dashboard hoặc đạt rubric pilot.

## Đặt API key local

Mở `.env` tại root repo, điền key sau `GEMINI_API_KEY=` rồi lưu. File này được Git bỏ qua. `llm/.env.example` chỉ là mẫu trống, không đặt key thật vào file mẫu.

```dotenv
GEMINI_API_KEY=YOUR_LOCAL_KEY
GEMINI_MODEL=gemini-3.1-flash-lite
```

Model ID đối chiếu tại https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite . `Settings.load()` đọc `.env` root bằng python-dotenv, ưu tiên biến môi trường nếu có. Không gửi key qua chat hoặc in vào log.

## Chặng 1: đầu vào

`input_validation.py` dùng BriefJob của C, chặn trường nhãn lồng nhau, ID rỗng/không khớp và JSON NaN/Infinity. Không sửa payload, không ghi application state.

Fixture `tests/llm/fixtures/brief_job.dev.json` là dữ liệu tổng hợp development, không phải benchmark UNSW. ID fixture chưa được đăng ký tại C, không gửi trực tiếp callback bằng ID này.

Chạy từ root với môi trường có Pydantic v2 và pytest:

```powershell
python -m pytest tests/llm -q -p no:cacheprovider
```

Chưa có harness. Kiểm tra trường nhãn không bảo đảm phát hiện ground truth bị giấu trong văn bản; vẫn cần allowlist/protocol chung và review evidence.

Thiết kế tiếp theo: adapter nhận job → core xử lý job → adapter gửi kết quả; core không phụ thuộc queue hoặc database của C.

## Chặng 2: corpus development và retrieval

`corpus/development.md` là tài liệu development do agent soạn theo ràng buộc repo cho task của HungND; chưa được human review, không giả là playbook chung. Mỗi heading cấp 2 là một đoạn có source ID. SHA256 nội dung tạo corpus version; index version mô tả thuật toán.

`retrieval.py` tìm đoạn bằng số token trùng, sắp xếp ổn định theo source ID khi hòa điểm. Điểm không phải confidence/xác suất. Truy vấn từ job hiện chỉ dùng tên feature; đây là baseline đơn giản, chưa hiểu ý nghĩa hoặc mức bất thường của giá trị. Không có token trùng trả danh sách rỗng; caller phải xử lý thiếu nguồn. File thiếu là lỗi cấu hình rõ ràng.

```powershell
python -m llm.retrieval --job tests/llm/fixtures/brief_job.dev.json --k 3
```

Lệnh chạy local, không đọc API key hoặc gọi Gemini. Output có text nguồn, ID, score và version. Test byte-query chỉ là kiểm tra hành vi development, không phải Hit@k benchmark; DEC03/playbook/query chung vẫn còn thiếu. Các passage truy xuất không tự bảo đảm đủ mọi chỉ dẫn an toàn: bước prompt phải có instructions bất biến riêng.

## Chặng 3: generation và core worker

Đánh giá query từ Event-derived BriefJob (phần 3 issue #29): xem
`llm/reports/v0.3.0-D-job-retrieval/report.md`. Tool offline
`python -m llm.compare_job_retrieval --replay <replay.jsonl> --annotations llm/evaluation/event-query-dev.v1.json --output-dir <new-dir>`
so baseline cùng corpus, báo Hit/Recall/MRR và no-answer riêng. Gold là development
general triage, chưa approved; generic triage cũng đạt Hit@3 như runtime nên chưa
chứng minh hiểu ngữ cảnh riêng. Rule chọn k dev đề xuất3; không đổi runtime config.

**Runtime từ 19/11/2026:** worker/demo/prototype dùng profile được pin; xem
`llm/runtime/public-pdfs-reviewed.v1.json`. Profile mặc định yêu cầu build PDF local,
coverage=.75, k=3 và đúng corpus/index/prompt. Kiểm offline bằng
`python -X utf8 -m llm.runtime_config`. Thiếu/sai config sẽ lỗi lúc start, không
fallback Markdown. Chọn demo legacy rõ ràng bằng
`D_RETRIEVAL_CONFIG=llm/runtime/legacy-development.v1.json` trong environment hoặc
`.env` đã chọn; bỏ hai biến cũ `D_CORPUS_PATH`/`D_RETRIEVAL_MIN_COVERAGE`.
CLI worker nhận `--retrieval-config <profile.json>` thay `--corpus`.
Constructor `Retriever(path, min_query_coverage=...)` vẫn dùng được cho tools/DI,
không lấy cấu hình môi trường; `Retriever()` nạp runtime profile đã kiểm.

Dependencies trực tiếp trong `llm/requirements.txt`; môi trường hiện có Pydantic v2 và python-dotenv. Không cài vào Python hệ thống; nếu cần setup mới, dùng venv và requirements của D cùng dependencies backend C.

`BriefWorker.process(job)` validate → retrieval → prompt → generator → validate JSON/citation → BriefResult. Không gọi callback hoặc ghi state C. `Generator` là interface có thể thay bằng fake trong tests; Gemini adapter gọi REST `generateContent` bằng urllib chuẩn Python.

```powershell
python -X utf8 -m llm.worker --job tests/llm/fixtures/brief_job.dev.json --env-file llm/.env --output artifacts/runs/stage3-gemini-brief.json
```

Lệnh trên gọi API thật khi có key. Default 30 giây timeout cho mỗi request, 0 retries và tối đa 2048 output tokens. Cấu hình qua `D_LLM_TIMEOUT_SECONDS`, `D_LLM_MAX_RETRIES`, `D_LLM_MAX_OUTPUT_TOKENS`; retry tối đa 2, chỉ lỗi transport/HTTP tạm thời. Timeout là timeout I/O của urllib, không phải hard deadline toàn job. Timeout không chứng minh provider đã hủy generation; retry có thể phát sinh thêm chi phí.

Không có passage thì trả failure mà không gọi model. Input prompt giới hạn 60.000 bytes; response giới hạn 1 MB. Output bị cắt, blocked hoặc sai schema/citation trả failure rõ. Mỗi checklist phải chứa `[source_id]`; nguồn khai báo phải khớp nguồn dùng và thuộc tập retrieval. Điều này không chứng minh grounding ngữ nghĩa hoặc chặn mọi hallucination/injection: cần pilot/human review.

ID/version do code gắn, model chỉ trả summary/checklist/uncertainty/source_references. Extra fields (ví dụ priority) bị reject. Chưa có validator ngữ nghĩa chứng minh summary không diễn giải sai score hoặc bịa dữ kiện; prompt và review vẫn cần thiết. Không log key hoặc HTTP response body.

`--env-file` chọn file cấu hình; không truyền thì đọc `.env` root. Ví dụ trên dùng `llm/.env` local của HungND; file này được Git bỏ qua. Không đưa giá trị key vào command line.

API reference: https://ai.google.dev/api/generate-content ; structured output: https://ai.google.dev/gemini-api/docs/structured-output . Một run thật đã trả success và giữ đúng ID/citation; JSON/evidence ở artifacts local. Review sơ bộ: dữ kiện fixture khớp, có uncertainty, chưa trình bày ML output và chưa nêu giới hạn corpus development. Đây chưa phải rubric pass hoặc human pilot; không dùng unit tests thay real run.

## Chặng 4: harness C–D và dashboard

`llm/demo.py` tạo app demo riêng từ factory C. Chỉ override dependency ingestion trong instance demo: dispatcher giữ job trong bộ nhớ và trả sentinel Deferred; repository adapter bỏ qua sentinel đó, không ghi brief giả. C vẫn tạo/lưu job, alert ở pending. Không sửa source backend C.

`POST /demo/jobs/{job_id}/process` gọi core D rồi gửi kết quả tới callback C thật qua HTTPX ASGITransport trong cùng tiến trình. Đây là gọi API handler thật, chưa kiểm chứng network delivery giữa hai service. Dashboard đọc cùng database SQLite, không phải DB in-memory riêng của TestClient.

Setup mới dùng venv và `llm/requirements-demo.txt`; dependencies hiện là version ranges, chưa có lockfile tái lập hoàn toàn. Build UI theo package-lock C, không sửa dependencies sản phẩm:

```powershell
# Terminal 1, root repo:
$env:DATABASE_URL='sqlite:///./artifacts/runs/stage4-demo.db'
python -X utf8 -m llm.demo --port 30101 --env-file llm/.env
```

Server chỉ bind 127.0.0.1, một worker. CLI từ chối database nằm ngoài artifacts. Nếu cổng đã dùng, kiểm tra server đang chạy; không tự dừng tiến trình lạ. Dừng server do mình chạy bằng Ctrl+C ở terminal đó.

```powershell
# Build UI nếu chưa có dist (terminal riêng):
Push-Location app/ui
npm.cmd ci --ignore-scripts
npm.cmd run build
Pop-Location

# Tạo một event demo mới, sau đó xử lý job (một lần gọi Gemini nếu config hợp lệ):
$demoEvent = @{ run_id='hungnd-demo'; event_id=('flow-' + [guid]::NewGuid().ToString('N')); features=@{proto='tcp';service='http';dur=0.25;spkts=6;dpkts=4;sbytes=680;dbytes=1420} }
$demoAlert = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:30101/api/v1/events' -ContentType 'application/json' -Body ($demoEvent | ConvertTo-Json -Depth 6)
$demoJobs = Invoke-RestMethod -Uri 'http://127.0.0.1:30101/demo/jobs'
$demoJob = $demoJobs | Where-Object { $_.alert_id -eq $demoAlert.alert_id }
Invoke-RestMethod -Method Post -Uri ('http://127.0.0.1:30101/demo/jobs/' + $demoJob.job_id + '/process')
```

Nếu C có cấu hình ingest key, cần dùng header phù hợp khi gửi event; không in hoặc hard-code key. Mở http://127.0.0.1:30101, tìm event/alert vừa tạo và chọn Xem Brief. Không dùng nút tạo event UI như thể nó tự gọi D: harness vẫn cần bước process riêng.

Harness khóa trạng thái job trong bộ nhớ để chặn xử lý lặp ở cùng process. Khi callback lỗi, trả 502 và không auto retry để tránh gọi/ghi trùng. Đây chưa phải idempotency production; restart mất hàng job trong RAM, không tự phục hồi từ DB. Callback auth/liên kết ID/stale result của C vẫn cần hoàn thiện. Không dùng server demo để public hoặc nhiều worker.

Actual real run: event `stage4-flow-002`, run `stage4-real-demo-v2`, pending → Gemini success → callback 200 → ready; score/priority giữ nguyên, process lần hai trả 409. Evidence local: `artifacts/runs/stage4-integration.json`. Chưa coi đây là acceptance toàn bộ v0.3 hoặc pilot chất lượng.

Kiểm tra UI bằng browser AX đã đọc modal Incident Brief & Playbook Checklist của job `job-13a56f54a2e1`, alert `alt-5f582ef121f7`: summary, checklist, source references, uncertainty và prompt/corpus version hiển thị khớp kết quả API. Tổng 69 tests D+C đạt; frontend build đạt. Metadata validator đạt, metadata suite riêng còn 19 lỗi đường dẫn Windows. Chưa có review hai người hoặc benchmark chung.

## Chặng 5: pilot development và bàn giao

`pilot/cases.dev.json` định nghĩa 12 case trước run: 9 live Gemini, 1 no-source, 2 fault injection. `pilot.py` chạy tuần tự, ghi incremental tất cả case, không ghi đè run cũ, kiểm tra request budget trước API và tạo CSV chấm đôi trống. Pilot yêu cầu retry=0.

```powershell
# Có phí API: tối đa 9 request, dùng folder mới cho mỗi run.
python -X utf8 -m llm.pilot --live --max-requests 9 --env-file llm/.env --output-dir artifacts/pilot/my-new-run
```

Kết quả đã chạy: 12/12 case được ghi; 9/9 live qua schema/citation checks; expected errors 3/3; development retrieval hit@3 9/9 có nguồn gán trước. Không phải rubric pass-rate/benchmark chung. `pilot/RESULTS.dev.md` ghi cả vấn đề về support/units; `pilot/RUBRIC.md` hướng dẫn hai người thật chấm theo báo cáo nguồn. Hiện chưa có điểm người chấm.

Core v2 gắn event ID và ML output/priority từ job vào summary, disclaimer corpus development vào uncertainty. Không đổi contract hoặc priority/state; nội dung model vẫn cần review để phát hiện mâu thuẫn/nguồn không hỗ trợ. Prompt version dev-brief-v2; không gọi kết quả UI v1 cũ là đã chạy trên v2.

Handoff: `handoffs/v0.3.0/v0.3.0-D-rag-worker.md`. Task giữ in_progress. Chưa có hai người chấm, common playbook/query benchmark hoặc acceptance toàn hệ thống.

## Hoàn thiện sau pilot: prompt v3 và checklist có ràng buộc

`quality.py` lấy các bước từ mục `### Bước xác minh development` trong passages. Payload gửi allowed_checklist_items, model chỉ chọn nguyên văn; core reject bước tự thêm hoặc trùng. Corpus ghi rõ điều kiện thiếu dữ kiện/ngữ cảnh/quyền truy cập. Tập bước là development do agent soạn, chưa được human duyệt; exact-match không thay kiểm tra điều kiện/semantic review.

Rule development chặn đơn vị thời gian tự gán khi job có dur, chặn IPv4 mới ngoài evidence và fail khi corpus không có guidance. Rule units bảo thủ và chưa bao phủ mọi cách diễn đạt/đơn vị. Header/disclaimer của v2 vẫn giữ. Prompt hiện dev-brief-v3; contract với C không đổi.

Run mới stage5-dev-v2: 12 case ghi đủ; 8/9 live chấp nhận, 1 live bị chặn vì units; no-source và 2 forced faults đúng lỗi. 79 tests D+C đạt. Xem `pilot/RESULTS.dev.v2.md`; giữ report v1 để đối chiếu, không coi số success cũ là đã qua rules mới.

Bản server mới riêng cổng 30102 dùng DB `artifacts/runs/stage5-final-demo.db`, tránh tự dừng server cũ. Real E2E event final-byte-flow-001 đã pending → ready qua Gemini và callback C, score/priority không đổi, process trùng 409. Khởi chạy bản mới:

```powershell
$env:DATABASE_URL='sqlite:///./artifacts/runs/stage5-final-demo.db'
python -X utf8 -m llm.demo --port 30102 --env-file llm/.env
```

Human pilot và reviewer C vẫn cần thực hiện; không tự đánh dấu task done hoặc phát hành.
# Bản sửa và cách chấm lịch sử

Xem `handoffs/v0.3.0/v0.3.0-D-SUA-LOI-VA-VIEC-CAN-NGUOI.md`: judge v3,
prompt v7, replay offline zero API và hướng dẫn human grading. Live reports cũ
giữ nguyên; chưa có live validation prompt v7. CLI `llm.evaluate`/`llm.judge`
có `--record-responses artifacts/<new-folder>` để chủ động lưu candidate local.
