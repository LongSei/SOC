# RUNBOOK backend C (SOC Copilot)

Phạm vi: backend FastAPI `app.backend` + dashboard `app/ui` + SQLite. Prototype, không HA.
Các giá trị timeout/retry/giới hạn bên dưới là **development**; DEC05 (tải, timeout, budget) chưa
chốt. Không dán token/secret vào lệnh, log hay issue: token chỉ nằm trong `deployment/server.env`
(Git ignore, chmod 600).

## 1. Dựng từ checkout sạch

```sh
python3.11 -m venv .venv
.venv/bin/pip install -r prototype/requirements.lock.txt
npm ci --prefix app/ui && npm run build --prefix app/ui      # thiếu bước này: / chỉ là trang hướng dẫn
cp deployment/server.env.example deployment/server.env       # điền SOC_AUTH_TOKENS (role:user:token)
chmod 600 deployment/server.env
deployment/run_server.sh start
deployment/run_server.sh status                               # in /health và /ready
```

Kiểm tra sau khi chạy:

| Endpoint | Quyền | Ý nghĩa |
|---|---|---|
| `GET /health` | công khai | liveness: chỉ `status`, `service`, `version` |
| `GET /ready` | công khai | 200/503 + boolean: DB ghi được, schema A nạp được, có credential, ML adapter nạp được, worker nền chạy |
| `GET /api/v1/status` | reader | cấu hình đang chạy: ML/policy version, auth mode (số credential, không token), worker, giới hạn |
| `GET /api/v1/metrics` | reader | số bền từ DB + bộ đếm trong process (reset khi restart) |
| `GET /metrics` | reader | cùng số liệu ở định dạng Prometheus text 0.0.4, tiền tố `soc_`; scrape bằng Bearer token reader |
| `GET /api/v1/runs/{run_id}/events?limit=&cursor=` | reader | event của run theo thứ tự nhận (limit 1-500, mặc định 100; `next_cursor` null khi hết): trạng thái, prediction, alert/brief và feature đã lưu, không có nhãn; run lạ trả danh sách rỗng |

```sh
curl -s http://127.0.0.1:30100/ready
curl -s -H "Authorization: Bearer $READER_TOKEN" http://127.0.0.1:30100/api/v1/metrics
curl -s -H "Authorization: Bearer $READER_TOKEN" http://127.0.0.1:30100/metrics
```

Prometheus: đặt `authorization: {type: Bearer, credentials_file: <file chứa token reader>}` trong
`scrape_configs`, không ghi token trực tiếp vào file cấu hình được commit. Cấu hình có sẵn cho
compose: mục 8.

`$READER_TOKEN` đặt trong shell của người vận hành, không ghi vào file lệnh hay log.

## 2. Sự cố: dấu hiệu, xác minh, phục hồi

| Sự cố | Dấu hiệu | Xác minh | Phục hồi | Bằng chứng đã phục hồi |
|---|---|---|---|---|
| Thiếu/sai credential | Mọi API 401; `/ready` 503 `credentials_configured=false` | `/ready`; log khởi động "Chưa cấu hình credential" | Điền `SOC_AUTH_TOKENS` trong `server.env`, `run_server.sh restart` | `/ready` 200; đăng nhập dashboard |
| Profile schema A không đọc được | Ingest 503 `EVENT_SCHEMA_UNAVAILABLE`; `/ready` `event_schema_loaded=false` | `/api/v1/status` → `event_validation` | Khôi phục file `SOC_EVENT_SCHEMA_PATH` (mặc định `data/fixtures/unsw-v2-development/runtime/event.schema.json`), restart | `/ready` 200; gửi lại event bị 503 (idempotent theo `run_id,event_id`) |
| Bundle ML hỏng/thiếu | Alert mới đều `Unscored`; `/ready` `ml_adapter_loaded=false` | metrics `predictions_by_status.error`, `ml_errors_by_code` | Khôi phục `ml/bundle/` đúng bản đã kiểm, restart | Event mới có score; alert `Unscored` cũ giữ nguyên (không bao giờ thành Normal) |
| LLM/Gemini lỗi, hết quota, timeout | Brief `failed`/`pending` lâu; alert vẫn hiện | metrics `brief_queue.terminal_errors`, `oldest_active_age_s`, `jobs_retried` | Sửa key/quota; brief đã `failed` không tự chạy lại (giới hạn attempts) | Alert mới có brief `ready`; alert không mất (đếm `alerts_total`) |
| Backlog brief | `brief_queue.depth` tăng, `oldest_active_age_s` lớn | metrics | Ingest không bị chặn: vượt `SOC_BRIEF_QUEUE_MAX` thì alert vẫn ghi, brief `failed` `ERR_QUEUE_FULL`; tăng `SOC_BRIEF_WORKERS` nếu quota cho phép | `terminal_errors.ERR_QUEUE_FULL` ngừng tăng; depth giảm |
| Quá tải ingest | 413 `BODY_TOO_LARGE`/`BATCH_TOO_LARGE`, 429 `RATE_LIMITED` | metrics `process.counters` (`ingest_http_413/429`, `http_413_body_too_large`) | Giảm kích thước batch phía sender; chỉnh `SOC_MAX_*`/`SOC_INGEST_RATE_PER_S` theo DEC05 | Sender gửi lại event bị từ chối (chưa có state nào được ghi) |
| Process chết (kill -9, OOM, reboot) | Server không phản hồi | `run_server.sh status` | `run_server.sh start`: job đang lease được xếp lại (attempts giữ, tối đa `SOC_BRIEF_MAX_ATTEMPTS`) | `deployment/db.sh metrics`: T01 100%, không alert trùng; xem `app/backend/reports/v0.4.0-C-hardening-ops/e2e_restart.out.txt` |
| DB hỏng/mất | Lỗi 500 `INTERNAL_ERROR`; `/ready` `database_writable=false` | `deployment/db.sh verify` (integrity_check) | Mục 3: restore bản backup gần nhất | `verify` ok, counts khớp backup |
| Lỗi không lường trước | 500 `INTERNAL_ERROR` (không stack trace cho client) | log server: `Unhandled <Type> on <method> <path>` | Theo loại lỗi trong log | metrics `http_500` ngừng tăng |

## 3. Sao lưu và khôi phục

```sh
deployment/db.sh backup                 # artifacts/backups/soc_app-<UTC>.sqlite, online (sqlite backup API)
deployment/db.sh verify artifacts/backups/soc_app-<UTC>.sqlite
deployment/run_server.sh stop
deployment/db.sh restore artifacts/backups/soc_app-<UTC>.sqlite --force
deployment/run_server.sh start
deployment/db.sh metrics                # T01/H01/failsafe trên DB đã khôi phục
```

- `backup` không ghi đè file đã có; khi server đang ghi, `source_match` có thể false (nguồn đổi sau
  bản chụp), bản backup vẫn nhất quán.
- `restore` kiểm `integrity_check` bản backup trước, ghi qua file tạm, giữ DB cũ ở
  `<db>.before-restore` (kèm `-wal`/`-shm`), không xóa dữ liệu hiện hành. So khớp counts + hash
  nội dung từng bảng (event, prediction, alert, job, result, action, audit).
- Diễn tập trên bản sao trước: `deployment/db.sh restore BACKUP /đường/dẫn/bản-sao.sqlite`.

## 4. Số liệu nghiệm thu từ DB

`deployment/db.sh metrics [DB]` (exit 0 khi tất cả 100%):

- **T01** = alert có trace đủ / mọi alert. Trace đủ: Event + Prediction cùng `(run_id, event_id)`,
  `policy_version`, audit `EVENT_INGESTED` có run/event/model/policy version; brief
  pending/ready/failed có job, ready có BriefResult.
- **H01** = quyết định `close`/`false_positive`/`escalate` có audit `ANALYST_ACTION` khớp
  action_id, user_id, action_type, from/to status / mọi quyết định đó. Action khác kiểm riêng.
- **Failsafe**: prediction lỗi không bao giờ thành alert khác `Unscored`.
- **D01** không tính được từ DB: cần suite ca dữ liệu sai của A (PR #12,
  `python tests/simulator/check_app_boundaries.py --source-ref <commit> --output <file>`).

DB ghi trước #32 thiếu trường audit (`from_status`/`to_status`, version trong audit ingest) nên bị
tính là thiếu trace: đó là dữ liệu cũ, không phải lỗi mới. DB của `prototype/server.py` (runtime
khác, không qua `IngestService`) không ghi `EVENT_INGESTED`, nên T01 trên DB đó là 0%.

## 5. Rollback ứng dụng

1. `deployment/run_server.sh stop`; `deployment/db.sh backup`.
2. `git checkout <commit đã kiểm>`; cài lại lock và build UI như mục 1.
3. Schema DB chỉ thêm cột/index (migration một transaction); bản cũ hơn #32 không biết cột hàng đợi
   nhưng vẫn đọc được alert. Bản cũ hơn #14 không có UNIQUE `(run_id, event_id)`.
4. `run_server.sh start`, `/ready`, `deployment/db.sh metrics`.

## 6. Checklist truy cập demo

- [ ] `SOC_AUTH_MODE=keys`; không dùng `dev-open` ngoài máy cá nhân.
- [ ] Mỗi người một token theo role (reader/analyst/ingest/worker), >= 16 ký tự; thu hồi = xóa khỏi
      `SOC_AUTH_TOKENS` rồi restart. Cookie phiên (tối đa 12 h) được kiểm lại theo danh sách token
      mỗi request, nên token bị xóa cũng làm cookie của nó hết hiệu lực ngay.
- [ ] `SOC_CORS_ORIGINS` rỗng trừ khi UI chạy origin khác.
- [ ] Công khai chỉ `/health`, `/ready`, `/` và `/api/v1/session` (đăng nhập). Mọi API khác cần token.
      `/docs`, `/redoc`, `/openapi.json` tắt khi `SOC_EXPOSE_API_DOCS=auto` (mặc định) và
      `SOC_AUTH_MODE=keys`; không đặt `SOC_EXPOSE_API_DOCS=true` cho demo chung.
- [ ] `deployment/server.env` chmod 600, không commit; log không chứa token (kiểm `grep` theo token
      trước khi chia sẻ log).

## 7. Chạy bằng Docker

Image gồm backend FastAPI + dashboard `app/ui` đã build (stage Node 22.12.0) trên
`python:3.11.15-slim-bookworm`, chỉ cài từ `prototype/requirements.lock.txt` và
`llm/requirements-corpus.txt`, chạy bằng user `soc` (uid 10001, không phải root).

```sh
# Build trực tiếp (từ root repo)
docker build -f deployment/Dockerfile -t soc-copilot-backend:local .

# Hoặc dùng compose: token lấy từ deployment/server.env (mục 1), không ghi vào compose.
# Tạo trước thư mục file trạng thái monitor bằng user chạy producer (mục 8 "Sức khỏe model"):
mkdir -p deployment/monitor-status
docker compose -f deployment/docker-compose.yml --env-file deployment/server.env up -d --build
docker compose -f deployment/docker-compose.yml ps        # cột STATUS: healthy khi /ready 200
curl -s http://127.0.0.1:30100/ready
```

- **Env**: compose cố định `SOC_ML_ADAPTER=bundle`, `SOC_POLICY_MODE=binary-review`,
  `SOC_BRIEF_ASYNC=true`. Các biến sau lấy từ env file/shell, thiếu thì dùng mặc định an toàn:
  `SOC_AUTH_TOKENS`, `SOC_CORS_ORIGINS` (rỗng), `SOC_ML_BUNDLE_DIR`, `SOC_ML_THRESHOLD_OVERRIDE`
  (model production), `SOC_BRIEF_WORKER` (`stub`), `LLM_PROVIDER` (`gemini`), `GEMINI_API_KEY`,
  `OPENROUTER_API_KEY` (rỗng), `GEMINI_MODEL`, `OPENROUTER_MODEL` (rỗng = model mặc định của D),
  `SOC_LLM_MAX_CALLS` (rỗng = không giới hạn), `SOC_LLM_TELEMETRY_PATH`
  (`artifacts/llm/brief-telemetry.jsonl` trên volume `soc-artifacts`; đặt rỗng để tắt),
  `D_RETRIEVAL_CONFIG` (`llm/runtime/legacy-development.v1.json`), `SOC_MONITOR_STALE_AFTER_S` (900),
  `SOC_DEGRADED_RUNBOOK_URL`, `SOC_MONITOR_STATUS_DIR` và `SOC_PUBLISH_PORT` (30100). `--env-file`
  chỉ dùng để thế `${...}` trong compose, không tự đưa mọi biến của env file vào container. Thiếu
  token thì API 401 và `/ready` 503 (fail closed). Bảng đầy đủ: README mục "Chạy nhanh bằng Docker".
- **LLM thật trong compose**: mặc định `SOC_BRIEF_WORKER=stub`, không gọi LLM. Bật LLM thật bằng cách
  đặt trong env file (Git ignore, chmod 600), không sửa compose:

  | Provider | Biến cần đặt |
  |---|---|
  | Gemini | `SOC_BRIEF_WORKER=gemini`, `GEMINI_API_KEY=...` (tùy chọn `GEMINI_MODEL`) |
  | OpenRouter | `SOC_BRIEF_WORKER=gemini`, `LLM_PROVIDER=openrouter`, `OPENROUTER_API_KEY=...`, `OPENROUTER_MODEL=...` (đặt tường minh) |
  | Gemini, lỗi 429/5xx/timeout thì OpenRouter một lần | `SOC_BRIEF_WORKER=gemini`, `LLM_PROVIDER=gemini_then_openrouter`, CẢ HAI key, `OPENROUTER_MODEL=...` (đặt tường minh) |

  Rồi `docker compose ... up -d` lại (không cần build lại). Kiểm: `/ready` 200 và
  `GET /api/v1/status` → `brief_worker.llm_real=true`, `provider`. Quay về stub: bỏ
  `SOC_BRIEF_WORKER` (hoặc đặt `stub`) rồi `up -d`. Lưu ý:

  - **Thiếu key là fail closed (chủ ý)**: `/ready` có kiểm `brief_llm_configured`. Chọn worker
    `gemini` (provider `gemini`, `openrouter` hoặc `gemini_then_openrouter`) mà thiếu key của provider
    cần dùng thì `/ready` trả 503 với `brief_llm_configured=false`, brief failure `ERR_LLM_CONFIG`.
    `HEALTHCHECK` của image (compose dùng nó) và bước chờ trong CI đều dựa vào `/ready`, nên container
    sẽ `unhealthy`. Đây là chủ ý, không phải lỗi cần lách: alert vẫn ghi và xem được, không tự chuyển
    sang stub; sửa bằng cách thêm key hoặc quay về stub.
  - **`SOC_LLM_MAX_CALLS`** là trần chung của cả process backend (mọi worker, tính cả brief stub, reset
    khi restart), không phải trần mỗi job. Khi Gemini lỗi (429/5xx/timeout) và chuỗi dự phòng bật, mỗi
    job tốn 2 lần gọi (Gemini rồi OpenRouter), nên trần hết nhanh gấp đôi trong lúc Gemini sự cố.
  - **`gemini_then_openrouter`** cần đủ cả `GEMINI_API_KEY` và `OPENROUTER_API_KEY`; thiếu một key là
    `brief_llm_configured=false` như trên. Chi phí của OpenRouter ghi `unknown` (`llm/telemetry.py` không
    có đơn giá cho model `openrouter:*`), nên không dùng `BudgetPolicy.max_cost_usd` của D với provider
    này: thiếu đơn giá thì trần đó từ chối mọi lần gọi. Backend/compose chỉ có trần số lần gọi
    (`SOC_LLM_MAX_CALLS`).
  - **`OPENROUTER_MODEL`**: đặt tường minh mỗi khi dùng OpenRouter. Lần chạy thật đã kiểm dùng
    `google/gemini-3.5-flash-lite`; mặc định trong code (`google/<GEMINI_MODEL hoặc model mặc định của
    D>`) chưa được kiểm trên OpenRouter. Compose không bật chuỗi dự phòng mặc định (`LLM_PROVIDER`
    mặc định `gemini`) và không nên đổi mặc định đó.
  - **`model_version` của BriefResult**: brief thành công ghi model đã sinh output (ví dụ
    `openrouter:google/gemini-3.5-flash-lite` khi OpenRouter cứu job). Brief failure ghi model của
    provider cuối cùng có attempt thật; mã lỗi gốc của Gemini trước khi chuyển sang OpenRouter chỉ nằm
    trong telemetry (`SOC_LLM_TELEMETRY_PATH`), không nằm trong BriefResult.
- **Model**: mặc định (Dockerfile `ENV` và compose) là model stage `production` trong
  `ml/registry/models.v1.json`: `v0.2.0-baseline-seed-42` (DEC04 seed 42) tại t_R
  `0.617296224162088`, chỉ `binary-review`, t_H không bật. Bundle này (~0,5 MB, đã commit) được COPY
  vào image cùng `ml/bundle` (stage shadow, để rollback); adapter B kiểm sha256 artifact theo
  `manifest.json` của bundle lúc nạp, lỗi thì `/ready` 503. Kiểm: `/api/v1/status` (`model_version`,
  `policy_mode`) và `/metrics` `soc_model_info` (bảng model trên Grafana), hoặc
  `SMOKE_READER_TOKEN=... python3 deployment/container_smoke.py model` (đọc kỳ vọng từ registry).
- **Ghép bundle với ngưỡng**: có `SOC_ML_THRESHOLD_OVERRIDE` thì backend chỉ phục vụ khi bundle đang
  nạp khớp mục `ml/registry/models.v1.json` mà ngưỡng đó thuộc về (cùng `model_version`, cùng sha256
  `manifest.json` nếu registry ghi `manifest_sha256`; image có sẵn registry). Không có override thì
  dùng ngưỡng trong metadata bundle; bundle không có ngưỡng (như DEC04) mà override rỗng cũng bị chặn.
  Bị chặn: `/ready` 503 với `reasons.ml_adapter_loaded` là `THRESHOLD_OVERRIDE_REGISTRY_MISMATCH`,
  `THRESHOLD_NOT_CONFIGURED` hoặc `THRESHOLD_OVERRIDE_REGISTRY_UNAVAILABLE`, log có cảnh báo, event gửi
  vào thành `Unscored` (không chấm bằng ngưỡng của model khác). Chi tiết (model_version, ngưỡng, mục
  registry khớp ngưỡng) ở `/api/v1/status` trường `ml_serving` (token reader).
- **Rollback** về `v0.2.0_f2_optimized` (stage shadow): sửa CẢ hai biến trong env file, không xóa
  dòng, vì compose dùng bundle DEC04 khi biến vắng mặt:

  ```sh
  SOC_ML_BUNDLE_DIR=ml/bundle
  SOC_ML_THRESHOLD_OVERRIDE=        # trống = ngưỡng 0,85 trong metadata bundle (ghi 0.85 cũng được)
  ```

  rồi `docker compose ... up -d` (hoặc restart `run_server.sh`). Kiểm:
  `SMOKE_READER_TOKEN=... python3 deployment/container_smoke.py model --stage shadow`
  (`/ready` 200, `model_version` `v0.2.0_f2_optimized`, ngưỡng 0,85). Chỉ đổi bundle mà giữ ngưỡng
  DEC04 thì bị chặn như trên. Registry đổi stage qua PR riêng (B).
  Đích rollback là entry có `rollback_target: true` trong registry (protocol
  `data/protocols/model-promotion.v2.json`), không phải "model shadow duy nhất": registry có thể có thêm
  candidate shadow chạy song song (vd V3, #209). Smoke `--stage shadow` chọn entry đánh dấu; registry
  không đánh dấu entry nào thì cần đúng 1 model shadow như trước.
- **Volume**: SQLite ở `/data/soc_app.db` trên named volume `soc-data`, giữ qua restart/rebuild.
  Bind mount thư mục host thì thư mục đó phải ghi được bởi uid 10001.
- **Backup/restore trong container**: DB chạy WAL (`app/backend/core/database.py`), giao dịch đã
  commit có thể còn trong `soc_app.db-wal` chưa checkpoint. KHÔNG copy riêng file `soc_app.db`
  (mất các giao dịch đó); luôn lấy cả thư mục `/data` (db, `-wal`, `-shm`) rồi để SQLite đọc qua
  backup API (`deployment/db.sh backup` gọi `sqlite3.Connection.backup`, gộp phần trong `-wal`):

  ```sh
  F="-f deployment/docker-compose.yml --env-file deployment/server.env"
  CID=$(docker compose $F ps -aq backend)
  # Backup offline (khuyến nghị): dừng, copy NGUYÊN thư mục /data, backup bằng backup API
  docker compose $F stop backend
  docker cp "$CID":/data artifacts/soc-data-copy          # gồm soc_app.db, -wal, -shm nếu có
  deployment/db.sh backup artifacts/soc-data-copy/soc_app.db
  docker compose $F start backend
  # Backup online (không dừng): backup API chạy trong container, ra một file tự đủ
  docker compose $F exec backend python -c "import sqlite3; s = sqlite3.connect('file:/data/soc_app.db?mode=ro', uri=True); d = sqlite3.connect('/data/online-backup.sqlite'); s.backup(d); d.close(); s.close()"
  docker cp "$CID":/data/online-backup.sqlite artifacts/backups/soc_app-online-<UTC>.sqlite
  docker compose $F exec backend rm /data/online-backup.sqlite
  deployment/db.sh verify artifacts/backups/soc_app-online-<UTC>.sqlite
  ```

  Restore: `stop`, copy nguyên `/data` ra như trên, `deployment/db.sh restore BACKUP
  artifacts/soc-data-copy/soc_app.db --force` (DB cũ và `-wal`/`-shm` cũ chuyển sang
  `*.before-restore`), rồi chép lại vào volume và xóa `-wal`/`-shm` cũ trong volume (WAL cũ nằm
  cạnh DB mới sẽ bị áp lên DB mới):
  `docker compose $F run --rm --no-deps -v "$PWD/artifacts/soc-data-copy:/restore:ro" backend sh -c 'rm -f /data/soc_app.db-wal /data/soc_app.db-shm && cp /restore/soc_app.db /data/soc_app.db'`,
  sau đó `docker compose $F start backend` và `deployment/db.sh metrics artifacts/soc-data-copy/soc_app.db`.
- **Health**: `HEALTHCHECK` gọi `/ready` mỗi 15 s; `docker inspect -f '{{.State.Health.Status}}'`.
  Cổng trong container cố định 30100; compose chỉ publish trên `127.0.0.1`.
- **Smoke test**: `SMOKE_INGEST_TOKEN=... SMOKE_READER_TOKEN=... python3 deployment/container_smoke.py seed`
  (token lấy từ shell, cần role ingest và reader). CI chạy cùng script trong
  `.github/workflows/container.yml` với token dev-only, thêm bước restart kiểm dữ liệu còn trên volume.
- **Giới hạn**: mặc định worker brief là `stub` (retrieval thật + generator xác định), không gọi LLM;
  image không chứa `.env`, `server.env` hay key LLM (`.dockerignore` loại bỏ). LLM thật chỉ bật qua
  env lúc chạy (mục trên), người bật chịu chi phí/quota. Một process uvicorn
  (hàng đợi brief là thread trong process, SQLite không chia sẻ được giữa nhiều replica). Image
  không được push lên registry; build/run Docker chỉ được kiểm trong CI.

## 8. Giám sát bằng Prometheus và Grafana

Profile compose `monitoring` thêm `prometheus` (prom/prometheus v3.16.0) và `grafana`
(grafana/grafana 12.4.17), cả hai pin theo tag + digest, và `monitor` (image build từ target
`monitor` của `deployment/Dockerfile`, xem "Sức khỏe model" bên dưới). Không bật profile thì
`docker compose up` chỉ chạy backend như mục 7. Cấu hình nằm trong `deployment/monitoring/`:
`prometheus.yml` (scrape `backend:30100/metrics` mỗi 15 s), `alerts.yml` (luật cảnh báo),
`grafana/provisioning/` (datasource `soc-prometheus`), `grafana/dashboards/soc-overview.json` (tổng
quan) và `grafana/dashboards/soc-operations.json` (vận hành).

Chuẩn bị (một lần, trên máy chạy compose):

```sh
mkdir -p deployment/monitoring/secrets && chmod 700 deployment/monitoring/secrets   # Git ignore
# Token role reader đã có trong SOC_AUTH_TOKENS; nhập không hiện ra màn hình, không ghi vào history.
bash -c 'read -rsp "Token reader: " t; echo; printf "%s" "$t" > deployment/monitoring/secrets/reader_token'
# Prometheus chạy uid 65534 nên file cần quyền đọc 644 (thư mục cha 700 chặn user khác trên host).
chmod 644 deployment/monitoring/secrets/reader_token
# Env giám sát riêng deployment/monitoring/secrets/monitoring.env (Git ignore, chmod 600), không
# đặt vào server.env để backend không nhận mật khẩu Grafana:
#   GRAFANA_ADMIN_PASSWORD=<mật khẩu mạnh, khác "admin">
#   SOC_PROMETHEUS_READER_TOKEN_FILE=<đường dẫn tuyệt đối tới file token, nếu không dùng mặc định>
#   SOC_MONITOR_RUN_ID=<run_id mà simulator gửi vào backend, service monitor theo dõi run này>
# Chỉ cần khi SOC_MONITOR_STATUS_DIR trỏ thư mục host (mặc định là named volume, không cần tạo):
mkdir -p deployment/monitor-status   # thư mục file trạng thái monitor, owner = user chạy producer
docker compose -f deployment/docker-compose.yml --env-file deployment/server.env \
  --env-file deployment/monitoring/secrets/monitoring.env --profile monitoring up -d --build
```

- **Token file**: mặc định `deployment/monitoring/secrets/reader_token`, đổi bằng
  `SOC_PROMETHEUS_READER_TOKEN_FILE` (đường dẫn tương đối tính từ `deployment/`). Mount read-only
  vào `/etc/prometheus/reader_token`, `prometheus.yml` chỉ tham chiếu `credentials_file`. Thiếu file
  thì container Prometheus không tạo được (fail closed). Thu hồi token reader trong
  `SOC_AUTH_TOKENS` thì scrape trả 401 và `up` = 0.
- **Mật khẩu Grafana**: `GRAFANA_ADMIN_PASSWORD` không có giá trị mặc định; rỗng hoặc `admin` thì
  Grafana dừng ngay (exit 64). Chỉ áp dụng lần đầu tạo volume `grafana-data`; đổi sau đó bằng
  giao diện Grafana hoặc `docker compose ... --profile monitoring down -v` (xóa cả dữ liệu
  Prometheus). User mặc định `admin` (đổi bằng `GRAFANA_ADMIN_USER`). Anonymous và đăng ký tắt.
- **URL** (chỉ loopback): Prometheus `http://127.0.0.1:9090` (`/alerts`, `/targets`), Grafana
  `http://127.0.0.1:3000`, dashboard "SOC Copilot - Tổng quan" (uid `soc-overview`, thư mục
  SOC Copilot) và "SOC Copilot - Vận hành" (uid `soc-operations`: tải alert theo priority kèm mẫu
  số, tỉ lệ fallback brief kèm số đếm và lý do, chờ brief, action false_positive/escalate; cách đọc
  ở panel đầu). Đổi cổng bằng `SOC_PROMETHEUS_PORT`, `SOC_GRAFANA_PORT`. Prometheus không có đăng
  nhập: giữ bind `127.0.0.1`, truy cập từ xa qua SSH tunnel.
- **Dữ liệu**: named volume `prometheus-data` (giữ 15 ngày) và `grafana-data`. Dashboard và
  datasource provision read-only từ Git; sửa file JSON rồi restart Grafana, không lưu từ giao diện.

Luật cảnh báo (xem trên `/alerts` của Prometheus; không có Alertmanager nên không gửi thông báo):

| Luật | Điều kiện | Ý nghĩa và việc cần làm |
|---|---|---|
| `SocBackendDown` (critical) | `up{job="soc-backend"} == 0` trong 2 phút | Không scrape được `/metrics`: backend dừng/chưa ready hoặc token reader sai (401). Xem `/ready`, log, `/targets` |
| `SocPredictionErrorsIncreasing` | `increase(soc_predictions_total{status="error"}[15m]) > 0` trong 5 phút | Có alert `Unscored` mới do lỗi ML. Mục 2 "Bundle ML hỏng/thiếu"; xem `soc_prediction_errors_total` theo `error_code` |
| `SocBriefFailuresIncreasing` | `sum(delta(soc_brief_jobs{status=~"failed\|expired"}[15m])) >= 3` trong 5 phút | Brief lỗi tăng (LLM/quota/timeout, `ERR_QUEUE_FULL`). Alert vẫn hiện. Mục 2 "LLM/Gemini lỗi" |
| `SocBriefFallbackRateHigh` | Trong 30 phút: brief failed / (ready + failed) > 20% và mẫu số >= 10, kéo dài 10 phút. failed = `increase(soc_brief_results_total{status="failure"})` + `delta(soc_brief_jobs{status=~"failed\|expired"})`; ready = `increase(soc_brief_results_total{status="success"})` | Nhiều alert thiếu brief. Gồm cả BriefResult failure (lỗi LLM/quota/timeout, job `done`) mà `SocBriefFailuresIncreasing` không thấy. Xem panel "Lý do fallback" (theo `error_code`/`last_error`) trên dashboard vận hành, mục 2 "LLM/Gemini lỗi" |
| `SocBriefQueueBacklog` | `soc_brief_queue_depth > 500` trong 5 phút | Tồn đọng, tiến tới `SOC_BRIEF_QUEUE_MAX`. Mục 2 "Backlog brief" |
| `SocBriefQueueStale` | `soc_brief_queue_oldest_active_age_seconds > 900` trong 5 phút | Job chờ quá 15 phút: worker kẹt hoặc LLM chậm |
| `SocTTLDriftDegraded` (critical) | `soc_monitor_degraded == 1 and on() soc_monitor_model_matches_serving == 1` trong 1 phút | Lần chạy monitor gần nhất, trên đúng model đang phục vụ, có kênh `ttl_drift` báo ở cửa sổ cuối: detector suy giảm, rủi ro bỏ sót tăng. Làm theo runbook chế độ suy giảm (mục "Sức khỏe model" bên dưới). Tự resolve khi file trạng thái mất/hỏng: xem `SocMonitorUnavailable` trước khi coi là hết suy giảm |
| `SocMonitorModelMismatch` | `soc_monitor_model_matches_serving == 0` trong 5 phút | File trạng thái thuộc model khác model đang chạy (hoặc không ghi `model_version`): không dùng `soc_monitor_degraded` để kết luận. So `soc_monitor_run_info` với `soc_model_info`, chạy lại monitor trên model hiện hành |
| `SocMonitorUnavailable` | `soc_monitor_status_available == 0` trong 5 phút | Không có trạng thái monitor hợp lệ (chưa cấu hình, thiếu, hỏng, sai schema); không suy ra detector ổn. Stack mới chưa chạy monitor thì báo thường trực cho tới lần chạy đầu (cố ý) |
| `SocMonitorStale` | `time() - soc_monitor_last_run_timestamp_seconds > 900` trong 15 phút | Không có kết quả monitor mới quá 15 phút (3 chu kỳ `SOC_MONITOR_EVERY_S` mặc định 300 s của service `monitor`). Chỉ báo khi đã có file hợp lệ (file thiếu/hỏng do `SocMonitorUnavailable` báo). Hàng "Sức khỏe model" đang cũ. Trước đây 93600 s (26 giờ) cho lịch theo lô hằng ngày; chạy theo lô ngoài compose thì đặt lại 93600 trong `alerts.yml` và `SOC_MONITOR_STALE_AFTER_S` |

### Sức khỏe model (monitor drift theo lô)

Monitor drift của A chạy ngoài process backend: liên tục trong compose (service `monitor`) hoặc theo
lô trên máy có checkout repo. Mỗi lần chạy ghi một file trạng thái
`monitor-status.v1` (schema `evaluation/schemas/monitor-status.v1.schema.json`, producer
`evaluation/monitor_status.py`, PR #162). Backend chỉ đọc file này rồi xuất các gauge `soc_monitor_*`
trên `/metrics`. Hàng "Sức khỏe model" của dashboard vận hành vẽ từ các gauge đó. Không có shadow model
trên dashboard.

- **Cấu hình**: compose đặt `SOC_MONITOR_STATUS_PATH=/monitor-status/monitor-status.json` và mount chỉ đọc
  `${SOC_MONITOR_STATUS_DIR:-monitor-status}` vào `/monitor-status` của backend. Mặc định là named volume
  `monitor-status` (service `monitor` mount cùng volume, ghi được). Đặt `SOC_MONITOR_STATUS_DIR=./monitor-status`
  (giá trị bắt đầu bằng `./` hoặc `/`, tính từ `deployment/`, Git ignore) để dùng thư mục host khi chạy
  theo lô. Mount cả thư mục, không mount riêng file: monitor ghi nguyên tử (file tạm + rename), bind một
  file sẽ giữ inode cũ. File phải đọc được bởi uid 10001; producer ghi quyền 0644.
  Dùng thư mục host thì tạo thư mục trước `compose up` bằng chính user chạy producer:
  `mkdir -p deployment/monitor-status`. Nếu thiếu, Docker tạo thư mục với owner root: backend vẫn chạy
  (`available` = 0) nhưng producer chạy user thường không ghi được; sửa bằng `sudo chown "$USER"
  deployment/monitor-status` hoặc xóa rồi tạo lại khi stack đã dừng.
- **Chạy liên tục trong compose** (service `monitor`, chỉ khi bật profile `monitoring`):

  ```sh
  python -m evaluation.monitor_follow --base-url http://backend:30100 --run-id "$SOC_MONITOR_RUN_ID" \
    --token-file /run/secrets/soc_reader_token --every "${SOC_MONITOR_EVERY_S:-300}" \
    --output /monitor-status/monitor-status.json
  ```

  Image monitor (target `monitor`) chỉ có `evaluation/`, `simulator/*.py`, `ml/` (code, bundle, registry),
  `data/protocols/`, `split_manifest.json` của dataset v2 và 3 file ngưỡng đã khóa được
  `.dockerignore` mở ngoại lệ; không có `evaluation/fixtures` (ground truth). Token role reader đọc từ
  docker secret `soc_reader_token` (file `SOC_MONITOR_READER_TOKEN_FILE`, mặc định dùng chung file của
  Prometheus; chmod 644 để uid 10001 đọc được). `SOC_MONITOR_RUN_ID` phải trùng `--run-id` của simulator.
  `evaluation/monitor_follow.py` đến từ PR #183 của A (chi tiết ở mục 9). `SOC_MONITOR_RUN_ID` trống thì
  monitor chờ, không ghi file; cho tới lần ghi đầu tiên `SocMonitorUnavailable` báo (cố ý).
- **Chạy theo lô** (ngoài compose, trên máy có checkout repo và môi trường Python theo lockfile; đặt
  `SOC_MONITOR_STATUS_DIR=./monitor-status`, không bật service `monitor`, đặt lại ngưỡng 26 giờ như bảng luật; vẫn muốn Prometheus/Grafana thì
  `docker compose ... --profile monitoring up -d backend prometheus grafana` để không chạy `monitor`):

  ```sh
  # 1. Chạy monitor (hiện là cohort CI control/shift/ttl_shift trên server riêng của monitor)
  python -m evaluation.monitor_live --output-dir runs/monitor-$(date -u +%Y%m%d) --commit "$(git rev-parse HEAD)"
  # 2. Ghi file trạng thái vào thư mục đã mount (ghi nguyên tử, kiểm schema trước khi ghi)
  python -m evaluation.monitor_status --report runs/monitor-$(date -u +%Y%m%d)/monitor-v2-report.json \
    --run control --output deployment/monitor-status/monitor-status.json
  ```

  Ví dụ cron: `15 2 * * * cd <repo> && <hai lệnh trên>`. Hoặc tải artifact `monitor-status-<run_id>`
  của workflow `online-monitor` rồi chạy bước 2 với report trong artifact `monitor-v2-<run_id>`. Không
  copy đè trực tiếp bằng `cp` vào file đang được đọc; dùng bước 2 (hoặc copy sang file tạm cùng thư mục rồi
  `mv`). Backend đọc lại khi file đổi (cache theo inode/mtime), không cần restart.
- **Metric**:

  | Metric | Ý nghĩa |
  |---|---|
  | `soc_monitor_status_available` | 1 = file hợp lệ; 0 = chưa cấu hình, thiếu, hỏng hoặc sai schema |
  | `soc_monitor_last_run_timestamp_seconds` | lúc lần chạy gần nhất kết thúc (Unix, UTC) |
  | `soc_monitor_windows_total` | số cửa sổ 250 event đã chấm trong lần chạy đó |
  | `soc_monitor_channel_alarm{channel}` | alarm cửa sổ cuối của `drift`, `capture_trace`, `ttl_drift` |
  | `soc_monitor_channel_statistic{channel,stat}` | thống kê không cần nhãn của cửa sổ cuối (PSI, tỷ lệ 0-1) |
  | `soc_monitor_channel_threshold{channel,stat}` | ngưỡng đã khóa theo protocol, để vẽ đường ngưỡng |
  | `soc_monitor_degraded` | 1 = kênh `ttl_drift` báo: detector suy giảm (chỉ của model đang chạy khi match = 1) |
  | `soc_monitor_model_matches_serving` | 1 = file thuộc đúng model đang phục vụ; 0 = khác model hoặc file không ghi `model_version` |
  | `soc_monitor_run_info{run_id,commit,protocol,model_version,model_source}` | nguồn của file (giá trị 1) |

  Khớp model: so `model.model_version` của file với `model_version` của backend (`soc_model_info`), và
  khi file có `model.bundle_manifest_sha256` thì so với sha256 của `manifest.json` trong
  `SOC_ML_BUNDLE_DIR`. Producer theo traffic thật (`monitor_follow`, PR #183) để sha null và ghi
  `model_version` là model của reference hiện tại (mục 9), nên chỉ so version. Lệch model thì `soc_monitor_degraded`
  vẫn xuất đúng như file nhưng `SocTTLDriftDegraded` không báo, `SocMonitorModelMismatch` báo.

  Khi `available` = 0, các metric còn lại không có sample (không bịa số). Kênh thiếu file ngưỡng thì
  không có series của kênh đó. File hỏng không làm hỏng `/metrics` hay ingest; log backend ghi
  "Bỏ qua file trạng thái monitor không hợp lệ".
- **Banner UI**: `GET /api/v1/status` trả `detector_health` (`available`, `degraded`, `model_match`,
  `stale`, tuổi lần chạy). Khi file hợp lệ có `degraded: true` VÀ `model_match: true`, dashboard hiện banner
  cố định "Detector suy giảm: rủi ro bỏ sót tăng" kèm thời điểm và tuổi lần chạy monitor, link runbook
  (`SOC_DEGRADED_RUNBOOK_URL`, mặc định mục này trên GitHub). File cũ hơn `SOC_MONITOR_STALE_AFTER_S` giây
  (compose: 900; chạy backend ngoài compose: mặc định 93600 = 26 giờ) vẫn giữ banner và ghi "số liệu đã
  cũ". Các trường hợp còn lại hiện một dòng trung tính (không màu đỏ): file thuộc model khác
  (`model_match: false`) -> "Trạng thái monitor thuộc model khác model đang chạy; không dùng để kết luận";
  không có file hợp lệ (`available: false`) hoặc file cũ không degraded -> "Không có trạng thái monitor hợp
  lệ; không suy ra detector ổn". Banner chỉ hiển thị, không đổi priority/score/alert.
- **Khi `SocTTLDriftDegraded` báo**: làm theo runbook chế độ suy giảm của A,
  `evaluation/reports/v1.0.0-A-monitor-ttl-drift/RUNBOOK-degraded-mode.md` (PR #160). Tóm tắt: alert đã có
  giữ nguyên; "Not flagged" không có nghĩa là an toàn; không đổi ngưỡng, model hay tắt kênh để hết báo; C
  mở incident và kiểm hạ tầng (sensor, định tuyến, NAT/proxy, parser); thoát khi ít nhất 4 cửa sổ liên tiếp
  không báo và C xác nhận.
- **Giới hạn**: số liệu là của lần chạy monitor gần nhất. `monitor_live` chạy cohort CI trên server riêng
  của nó; chỉ `monitor_follow` (service `monitor`, mục 9) đọc event của backend compose.
  Ngưỡng 900 s của `SocMonitorStale` giả định `SOC_MONITOR_EVERY_S=300`; đổi chu kỳ thì đổi ngưỡng = 3 x chu
  kỳ (cả `alerts.yml`, panel tuổi trên dashboard vận hành và `SOC_MONITOR_STALE_AFTER_S`).
  Stack mới (hoặc deployment không chạy monitor) chưa có file: `SocMonitorUnavailable` báo thường trực
  cho tới lần chạy monitor đầu tiên. Giữ cố ý cho đơn giản: im lặng khi không có trạng thái dễ bị đọc
  thành "detector ổn"; `SocMonitorStale` chỉ có sample khi đã có file nên không báo trùng.

Giới hạn:

- Ngưỡng là giá trị development thận trọng, chưa chốt theo DEC05; chưa có kênh thông báo.
- Số liệu durable đọc từ SQLite mỗi lần scrape (15 s); `soc_ingest_results_total` và
  `soc_process_counter_total` reset khi backend restart (`increase()` xử lý reset). Series
  `soc_prediction_errors_total{error_code}` và `soc_brief_jobs_terminal_by_error{last_error}` chỉ
  xuất hiện khi đã có lỗi, nên luật dùng series luôn có (`soc_predictions_total{status="error"}`,
  `soc_brief_jobs`, `soc_brief_results_total` luôn có sample 0 cho các mã đã biết).
- Đây là số liệu vận hành, không phải metric đánh giá model; không có latency p95.
- Worker trả BriefResult status failure thì job ghi `done` (không vào `soc_brief_jobs{status="failed"}`
  hay `soc_brief_jobs_terminal_by_error`); `error_code` của các lỗi này lấy từ counter
  `soc_brief_results_total{status="failure",error_code}` (mã lạ gộp `other`). Độ trễ brief
  end-to-end, nguồn brief (LLM/stub) và FPR theo đợt ghi chưa có metric (dashboard vận hành ghi rõ).
  Drift chỉ có theo lô qua file trạng thái (mục "Sức khỏe model").
- Smoke test `monitoring-smoke` trong `.github/workflows/container.yml` chạy compose với token/mật
  khẩu dev-only rồi kiểm `up`, `soc_events_total`, luật đã nạp, Grafana health/datasource/dashboard
  bằng `deployment/monitoring_smoke.py`. Stack chỉ được kiểm chạy thật trong CI.

## 9. Monitor theo lô trên traffic thật của backend (A)

`evaluation/monitor_follow.py` đọc event của run đang chạy qua `GET /api/v1/runs/{run_id}/events` của chính
backend này. Khác `evaluation/monitor_live.py`, nó không tự dựng server hay gửi cohort CI. Mỗi lượt nó đọc event
mới theo con trỏ, chấm ba kênh không cần nhãn với ngưỡng đã khóa (drift và capture_trace của
`online-monitor.v3`, `ttl_drift` của `ttl-drift.v1`, không chỉnh), rồi ghi file `monitor-status.v1` theo cách
ghi nguyên tử (file tạm cùng thư mục rồi rename). Luật giống `LiveMonitor`: reference là 500 event `not_flagged`
đầu run, sau đó mỗi cửa sổ 250 event liên tiếp (mọi trạng thái).

```sh
python -m evaluation.monitor_follow --base-url URL --run-id ID [--run-id-file PATH] --token-file PATH \
  --every SECONDS --output PATH [--once] [--window 250]
```

- **Token**: dùng một token role `reader` riêng cho monitor (thêm `reader:monitor:<token>` vào
  `SOC_AUTH_TOKENS`). Lưu token trong file chmod 600, một dòng. Monitor gửi `Authorization: Bearer`, đọc lại file
  mỗi lượt (đổi token không cần restart) và không in token ra log. Token sai trả 401, token thiếu quyền reader trả
  403: process dừng với mã 2 và thông báo rõ.
- **Service compose (chạy lặp)**: `deployment/docker-compose.yml` có service `monitor` (profile `monitoring`,
  mục 8) chạy lệnh này với `--run-id "$SOC_MONITOR_RUN_ID"`, `--every 300`, docker secret `soc_reader_token` và
  volume `${SOC_MONITOR_STATUS_DIR:-monitor-status}` ghi được (backend mount thư mục này chỉ đọc). Triển khai
  khác: một service dùng image có checkout repo và môi trường Python theo lockfile, cùng mạng với backend,
  mount ghi được thư mục trạng thái. Ví dụ lệnh với `--run-id-file`:

  ```sh
  python -m evaluation.monitor_follow --base-url http://backend:30100 --run-id-file /monitor-run/run-id \
    --token-file /run/secrets/soc_reader_token --every 60 --output /monitor-status/monitor-status.json
  ```

  `--run-id-file` được đọc lại mỗi lượt và thắng `--run-id`. Khi run id đổi, monitor bắt đầu lại cho run mới.
  Chưa có run id thì monitor chờ, không ghi file. Lỗi mạng hoặc HTTP 5xx: giữ file trạng thái cũ, thử lại ở lượt
  sau.
- **Cron (một lượt)**: thêm `--once`, ví dụ `*/5 * * * * cd <repo> && python -m evaluation.monitor_follow
  --base-url http://127.0.0.1:30100 --run-id <run> --token-file <file> --every 300
  --output deployment/monitor-status/monitor-status.json --once`. Mã thoát: 0 bình thường, 1 lỗi tạm thời,
  2 lỗi cấu hình.
- **Trạng thái giữa các lượt**: con trỏ, hàng reference, cửa sổ đang gom và các cửa sổ đã chấm nằm trong file
  `.<tên output>.follow-state.json` cạnh file trạng thái (chmod 600, đổi bằng `--state`). Nhờ file này, `--once`
  đọc tiếp chứ không đọc lại, và event không bao giờ được tính hai lần. File state của run khác, protocol khác
  hoặc file ngưỡng khác thì bị bỏ và monitor đọc lại từ đầu run. Xóa file state cũng chỉ làm monitor đọc lại từ
  đầu run. File state bản cũ (`monitor-follow-state.v1`, trước khi theo dõi model) cũng bị bỏ theo cách này.
- **Chưa đủ dữ liệu**: chưa có event hoặc chưa đủ 500 event `not_flagged` thì file vẫn hợp lệ, với
  `reference_ready: false`, các kênh `available: false` kèm lý do (ví dụ `reference chưa đủ: 120/500 ...`) và
  `degraded: null`. Không có số giả.
- **Model của reference**: mỗi reference và mỗi cửa sổ chỉ thuộc một model. `model.model_version` trong file
  trạng thái là model của reference hiện tại (lấy từ `model_version` của prediction thành công), không phải model
  của prediction mới nhất. Prediction lỗi không dùng để xác định model (backend có thể ghi `unavailable`).
  - Đổi model giữa run (cùng run id): khi gặp prediction thành công của model khác, monitor bỏ reference và cửa sổ
    cũ, dựng reference mới từ 500 event `not_flagged` đầu tiên của model mới. Lý do reset ghi ra stderr (dòng
    `model_reset` có `from_model`, `to_model`, `at_event`), vào `model_resets` của file state và vào `reason` của
    các kênh khi reference mới chưa đủ (ví dụ `reference chưa đủ: 120/500 ...; reset model_changed: ...`).
    `events_seen` khi đó đếm từ lúc reset.
  - Event của model cũ còn lẫn sau khi đổi (ví dụ prediction chạy song song quanh lúc đổi): bỏ qua, có đếm trong
    `stale_model_skipped` của file state và dòng log mỗi lượt. Nếu model cũ quay lại liên tiếp 50 event thành
    công mà không xen event nào của model hiện tại (rollback), monitor reset về model đó (`model_rollback`) và
    đưa lại các event vừa giữ tạm vào reference mới.
  - Trước prediction thành công đầu tiên của run (ví dụ toàn event `unscored`), `model.model_version` là `null`
    và mọi kênh ghi `available: false` với lý do bắt đầu bằng `model_unknown`, `degraded: null`. Trong giai đoạn
    này dashboard coi file là của model khác model đang phục vụ, nên `SocMonitorModelMismatch` có thể bắn. Đây là
    đúng ngữ nghĩa (chưa biết model), không phải lỗi: chờ prediction thành công đầu tiên rồi kiểm lại.
- **Ngưỡng DEC04 (chưa dùng)**: PR #180 có file ngưỡng DEC04 mới
  (`evaluation/reports/v1.0.0-A-monitor-dec04-recal/thresholds.drift.dec04.v1.json` và
  `thresholds.ttl.dec04.v1.json`). So với ngưỡng đang khóa, chỉ `psi_dttl` của `ttl_drift` đổi từ 1,75 sang 2,45.
  `monitor_follow` vẫn dùng `thresholds.v3.json` và `thresholds.ttl.v1.json`. Chuyển sang ngưỡng DEC04 là bước
  sau, cần B review, và đổi file ngưỡng sẽ làm file state tự reset.
- **Giới hạn**:
  - Monitor theo dõi một run một lúc.
  - Run mới cần 500 event `not_flagged` trước khi có cửa sổ đầu tiên. Lệch TTL có từ trước khi reference đóng
    chỉ bắt được qua các đặc trưng theo support train.
  - `model.bundle_manifest_sha256` để null vì monitor không đọc bundle. `model_version` là model của reference
    hiện tại (xem mục model ở trên).
  - Event còn `processing` chặn lượt đọc để giữ thứ tự. Nếu event đó kẹt quá 300 giây, monitor đưa nó vào như
    event không phải `not_flagged`.
  - `--window` chỉ nhận 250, vì ngưỡng đã khóa cho reference 500 và cửa sổ 250.
