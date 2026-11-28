# Prototype end-to-end local

**Bắt đầu tại [Tutorial chạy prototype và demo trên UI](TUTORIAL.md)** — từ clone/cài đặt đến Analyze, xem output, thử ca lỗi và xử lý sự cố.

**[Clip demo từng bước trên UI](demo/README.md)** — MP4 Gemini thật dài 1 phút 57 giây, có chú thích tiếng Việt và bảng mốc nội dung. Bản mới bàn giao ở `fix/gemini-key-config` / [PR #20](https://github.com/LongSei/SOC/pull/20).

## Demo tương tác trên nền UI C

Branch chung `prototype/e2e` (đã gộp PR #11) mở workspace Analyze tại `/prototype` (và `/`).
Chọn event development hoặc nhập/mở file JSON → **Bắt đầu Analyze** → chọn bước và tab **Input / Output**.
Mỗi lần Analyze tạo run ID mới, giữ event ID/features; đây là lượt xử lý thật qua API hiện có, không phải phát lại animation.
Pipeline tự chạy toàn bộ; **Bước trước / Bước sau** chỉ duyệt kết quả, không dừng backend giữa các bước.
Lịch sử giữ cả Not flagged, lỗi validation và Unscored; có thể xem alert, brief và tải trace JSON.
Polling chỉ phản ánh trạng thái server; bước nhanh có thể hoàn tất trước lần đọc đầu tiên.

UI import trực tiếp `Layout`, `IncidentBrief`, `FlowDetailsModal`, `PriorityBadge`, CSS và theme của C trong `app/ui/`. PR #20 bỏ footer kỹ thuật ở `IncidentBrief` theo yêu cầu demo; các trường bằng chứng vẫn có trong trace/API.
Không có analyst mutation/action mới. Các key chỉ dùng trong bộ nhớ trang nếu ingestion yêu cầu auth.
Generator stub vẫn được đánh dấu rõ; không dùng demo để tuyên bố Gemini/benchmark/release đã đạt.

Build một lần từ root repo (Node đáp ứng `engines` của Vite trong lockfile C):

```sh
npm ci --prefix app/ui --no-audit --no-fund
app/ui/node_modules/.bin/tsc -p prototype/ui/tsconfig.json
node app/ui/node_modules/vite/bin/vite.js build --config prototype/ui/vite.config.mjs
```

Sau đó chạy Python server như bên dưới; mở `http://127.0.0.1:30110/prototype` và nhấn Analyze, không cần chạy replay qua terminal.
Build output `prototype/ui/dist/` được ignore, cần build lại khi sửa UI; restart server sau lần build đầu để mount assets.
Viewer workflow cũ giữ tại `/prototype/trace`. Nếu chưa build React, `/prototype` dùng viewer cũ làm fallback.
API đọc mới: `/prototype/samples` chỉ trả 50 Event development không nhãn; `/prototype/history` trả tối đa 100 trace summary gần nhất.
Contract chung, model và policy của harness giữ nguyên. Entrypoint mặc định C (`app.backend`) đã được bổ sung các bất biến ingest/policy/callback ở commit `5915636` (xem `handoffs/v0.1.0/v0.1.0-C-workflow-hardening-prototype.md`); harness `prototype/` không đổi.

---

Nhánh `prototype/e2e`, từ main đã merge PR #7 (`33a166c`), bàn giao qua draft PR để team chạy thử/review. UI chính chưa sửa. Đây là harness tích hợp, không phải release v0.3 accepted.

![Viewer prototype: danh sách Event, workflow và input/output thực tế](screenshots/ml-output.jpg)

## Đường chạy

A `simulator.http_replay` gửi Event không nhãn qua HTTP → C validate bằng schema A → B bundle thật → C policy development + repository thật → background job → D retrieval/worker/quality guard → callback HTTP loopback có worker key → C lưu BriefResult. Trang `/prototype` là viewer riêng để đọc input/output, không ghép vào React UI hiện tại.

Generator mặc định **stub xác định, ghi nhãn `prototype-deterministic-stub-v1`** theo yêu cầu để key sau. Retrieval lấy passages thật từ corpus development; chưa được coi là playbook chung đã duyệt. Không gọi Gemini, không bịa kết quả real LLM. Có thể chuyển `PROTOTYPE_LLM_MODE=gemini` sau khi điền `GEMINI_API_KEY` trong `.env` root repo. Mẫu cấu hình: `prototype/.env.example`. Không gửi key trong chat hoặc commit.

## Chạy

Từ root repo, dùng Python 3.13.2 và venv riêng:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r prototype/requirements.lock.txt
cp prototype/.env.example .env  # chỉ khi chưa có .env; không ghi đè key/config đang có
.venv/bin/python -m prototype.server --port 30110 --database artifacts/prototype/state.sqlite
```

Mở `http://127.0.0.1:30110/prototype`. Terminal khác:

```sh
.venv/bin/python -m prototype.run_demo --url http://127.0.0.1:30110 --run-id dev-unsw-v2-50 --output artifacts/prototype/run-001
```

Chọn output directory mới mỗi lượt. Chạy lại cùng run giữ Event IDs/payload và không nhân đôi alert/job; muốn một cohort mới dùng `--run-id` khác. Không sửa test cuối, không cần tải dữ liệu lớn.

Để minh hoạ một brief failure có chủ đích: khởi động server với `--fail-brief-for evt-0042`. Node hiện `fault-injection`, mã `ERR_LLM_TIMEOUT_INJECTED`. Không gán nó thành timeout thực của nhà cung cấp. Mode `--llm-mode disabled` giữ alert và ghi `ERR_LLM_DISABLED`. Mode `gemini` mà thiếu key ghi `ERR_LLM_CONFIG`, không tự dùng stub.

## Kích hoạt A → dashboard C

Chạy kèm `--c-url` để trang `/prototype` có khu **"3. Kích hoạt A → Dashboard C"**. Nút này gọi `POST /prototype/a-replay`: server chạy nguyên `simulator.http_replay.simulate` của A, replay 50 Event development không nhãn tới `<c-url>/api/v1/events` với `run_id` mới (`a-replay-<UTC>-<hex>`). Report A lưu tại `<thư mục database>/a-replays/<run_id>/`. `GET /prototype/a-replay` trả report tóm tắt và số alert/brief của run đó, đọc qua API công khai của C.

```sh
# Backend C chạy luồng thật (xem deployment/server.env.example), ví dụ cổng 30100
.venv/bin/python -m prototype.server --port 30110 --database artifacts/prototype/state.sqlite \
  --c-url http://127.0.0.1:30100 [--host 0.0.0.0]
```

- URL C cố định phía server, không nhận từ trình duyệt. Mỗi lần chỉ một replay, nghỉ tối thiểu 10 giây. Ingest key (nếu bật) lấy từ `SOC_INGEST_API_KEY` của server, không lộ ra API/UI.
- Nút **Analyze** vẫn là trace từng bước trên runtime prototype, không gửi sang C. Tránh xử lý một event hai lần, vì với Gemini đó là hai lần gọi trả phí. Muốn alert lên dashboard C thì dùng replay A.
- `--host` mặc định `127.0.0.1`. Dùng `0.0.0.0` là public và không có auth, chỉ dùng cho demo development.

## Dashboard C tại `/` (cùng database)

Khi đã build dashboard C (`npm ci --prefix app/ui && npm run build --prefix app/ui`), server prototype phục vụ nó tại `/` (assets `/assets`). Nếu chưa build, `/` vẫn là trang prototype. Dashboard dùng chung repository với runtime:
- alert từ Analyze hoặc replay A hiện ngay trên `/`;
- action analyst (`POST /api/v1/alerts/{id}/actions`) ghi vào cùng SQLite.

Demo một cổng, A kích hoạt từ `/prototype`, kết quả xem ở `/`:

```sh
.venv/bin/python -m prototype.server --port 30110 --database artifacts/prototype/state.sqlite \
  --host 0.0.0.0 --c-url http://127.0.0.1:30110
```

Nút "Gửi Test Event" của dashboard gửi features tự đặt nên bị schema A từ chối (422, ghi là rejected). Event thật đi qua `/prototype`.

## API và evidence

- `POST /api/v1/events`: Event đơn hoặc batch (batch trả 207 và kết quả từng item); fingerprint toàn Event, không chỉ features. Các request cùng payload trả receipt cũ, khác payload 409. Invalid 422 trước inference.
- `GET /prototype/runs`, `/prototype/runs/{run}/events`: gồm cả Not flagged/invalid/unscored, không chỉ alert.
- `GET /prototype/runs/{run}/events/{event}`: input/output/status/mode/timing của mọi boundary.
- `GET /prototype/runs/{run}/reconciliation`: đối soát đúng 50 ID fixture A, terminal/missing/extra, không dùng nhãn detection. Cohort accounted không đồng nghĩa brief luôn thành công.
- `GET /prototype/export`: trace và versions để xuất evidence.
- `GET /api/v1/alerts/{alert_id}` và `/brief`: API đọc C dùng đúng SQLite development.
- `POST /api/v1/briefs/results`: callback kiểm key nội bộ + job/run/event/alert/version/state; result lặp giống nhau idempotent, khác result 409. Key không được trả trong trace/API/viewer.

`run_demo` lưu report A simulator, 50 trace JSON riêng, full export, summary, source/artifact hashes, retry và timestamp conflict. Viewer đọc API thật, chọn Event trong list, kéo/pan/zoom node và xem input/output. Màu/mode phân biệt failure, skipped, stub và real.

## Policy và giới hạn

Giữ threshold binary đã có trong bundle B. `binary=0` → Not flagged và bỏ qua brief. `binary=1` → Review Required/Medium và tạo job. ML lỗi → Unscored alert, không Normal. **High Priority chưa bật**, vì chưa có policy/ngưỡng validation được duyệt; không tự bịa ngưỡng mới để demo đẹp. Policy `prototype-binary-review-v1` được ghi trong trace; không phải benchmark acceptance.

SQLite dùng repository C, trace/job tables phụ do harness C ghi. D chỉ trả result. Queue hai thread, một process; pending/processing sau restart bị ghi interrupted/failed, không tự gọi LLM lại. Chưa phải queue bền vững/distributed. Nếu callback lỗi, đánh failed có mã delivery và giữ alert; không retry mù. Phần Event/Prediction/outcome nhiều bước chưa là một transaction nguyên tử toàn pipeline; còn cần recovery/idempotency production sau prototype.

Server bind **127.0.0.1**, không triển khai public. Ingest key theo cấu hình C khi bật; callback luôn có key nội bộ. Không có key trong URL, JSON trace hoặc logs. Runtime data/SQLite nằm ngoài Git. Không auto remediation, không gán score là xác suất calibrated, không dùng labels trong runtime/LLM.

## Kiểm tra

```sh
.venv/bin/python -m pytest tests/prototype tests/ml tests/app tests/llm -q
.venv/bin/python scripts/test_validate_specs.py
.venv/bin/python scripts/validate_specs.py
```

Tests generator deterministic, không gọi API trả phí. Source/versions/report phải được lưu đúng actual run. Release/task status không tự đổi done/accepted.
