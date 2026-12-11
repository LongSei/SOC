# SOC Copilot

Prototype hỗ trợ phát hiện và ưu tiên network-flow events, tạo Incident Brief/Investigation Checklist theo playbook và cho người thử xem xét bằng chứng. Dữ liệu chính là UNSW-NB15; không capture traffic thật hoặc tự remediation.

**Trạng thái:** prototype development đã tích hợp simulator, ML bundle thật, backend/dashboard và adapter brief/RAG trên main qua PR #62/#10. Regression có kiểm thử HTTP, auth, queue và restart; stub hoặc Gemini thiếu key không thay nghiệm thu live LLM. Các mốc v0.1.0–v1.0.0 chưa được ghi nhận release; xem `versions/<version>/release.yaml` và handoff thay vì suy trạng thái từ code đã merge.

## Bắt đầu

- Report Final đầy đủ: [PDF](docs/reference/SOC_Copilot_Final_Report.pdf) · [Word](docs/reference/SOC_Copilot_Final_Report.docx)

- [Hướng dẫn bắt đầu](docs/START_HERE.md)
- [Chạy prototype](prototype/README.md) · [Runbook deployment](deployment/RUNBOOK.md)
- [Evaluator và cách nhận artifact ML/phiếu chấm](evaluation/README.md)
- [Bằng chứng tích hợp development](handoffs/v0.3.0/v0.3.0-A-integrated-development-closure.md)
- [Kiến trúc và chia component](docs/architecture.md)
- [Spec tuần 4](versions/v0.1.0/spec.yaml)
- [Phân công tuần 4](versions/v0.1.0/implementation/tasks.yaml)
- [Backlog tuần 4](docs/WEEK4_BACKLOG.md)
- [Đánh giá](docs/evaluation.md) và [quyết định còn mở](docs/decisions.yaml)
- [Quy tắc cộng tác](CONTRIBUTING.md) và [hướng dẫn agent dùng chung](AGENTS.md)
- [Cách quản lý version và kiểm tra metadata](docs/versioning.md)

## Các mốc dự kiến

| Version | Tuần | Bàn giao |
|---|---|---|
| v0.1.0 | 4 | Contracts và luồng mock |
| v0.2.0 | 5 | ML thật và alert |
| v0.3.0 | 6 | RAG/LLM end-to-end thật |
| v0.4.0 | 7 | Chức năng bắt buộc đầy đủ và khóa đánh giá |
| v0.5.0 | 8 | Benchmark và deployment demo |
| v0.6.0 | 9 | Monitoring và diễn tập phục hồi |
| v1.0.0 | 10 | Demo và engineering review |

Mỗi version có spec.yaml, docs.md, release.yaml, tasks.yaml và implementation A–D. A làm data/simulator/evaluator; B ML; C app; D LLM/RAG và UI brief. Không cần SOC/expert; user tasks vẫn cần người thử. CICIDS2017 là mở rộng sau phần bắt buộc.

Protocol/features/playbook chung, targets/cỡ mẫu/tải và các xác nhận còn mở được theo dõi trong decision log. Runtime dùng các cấu hình development có version; không tự coi chúng là quyết định chung hoặc cấu hình frozen.

- [Kết quả rà soát và phần còn mở](docs/REVIEW.md)

## Chạy nhanh bằng Docker

Cần Docker Engine có Compose v2 và Python 3.10+ trên máy (chỉ để tạo token và chạy simulator). Image backend chỉ cài từ lock file, chạy user không phải root, mặc định worker brief `stub` (không gọi LLM). Chi tiết vận hành: [RUNBOOK mục 7 và 8](deployment/RUNBOOK.md).

```sh
# 1. Lấy mã
git clone https://github.com/LongSei/SOC.git && cd SOC

# 2. Tạo .env ở root (Git ignore) với token theo role; không commit, không dán vào issue/log
umask 077
INGEST=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
READER=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
ANALYST=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
printf 'SOC_AUTH_TOKENS=ingest:sim:%s,reader:ops:%s,analyst:demo:%s\n' "$INGEST" "$READER" "$ANALYST" > .env

# 3. Chạy backend + dashboard (cổng 30100, chỉ loopback)
docker compose -f deployment/docker-compose.yml --env-file .env up -d --build
docker compose -f deployment/docker-compose.yml ps     # backend "healthy" khi /ready 200
curl -s http://127.0.0.1:30100/ready
```

Mở dashboard `http://127.0.0.1:30100/` và đăng nhập bằng token analyst (giá trị `$ANALYST`, cũng nằm trong `.env`).

**Bật giám sát** (profile `monitoring`: Prometheus, Grafana và service `monitor`):

```sh
# Token reader cho Prometheus và monitor (docker secret soc_reader_token), uid trong container cần đọc được
mkdir -p deployment/monitoring/secrets && chmod 700 deployment/monitoring/secrets
printf '%s' "$READER" > deployment/monitoring/secrets/reader_token && chmod 644 deployment/monitoring/secrets/reader_token
# Env giám sát riêng (Git ignore): mật khẩu Grafana và run mà monitor theo dõi
printf 'GRAFANA_ADMIN_PASSWORD=%s\nSOC_MONITOR_RUN_ID=demo-docker-001\n' \
  "$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')" > deployment/monitoring/secrets/monitoring.env
docker compose -f deployment/docker-compose.yml --env-file .env \
  --env-file deployment/monitoring/secrets/monitoring.env --profile monitoring up -d --build
```

Grafana `http://127.0.0.1:3000` (user `admin`, mật khẩu trong `monitoring.env`), dashboard "SOC Copilot - Vận hành"; Prometheus `http://127.0.0.1:9090/alerts`. Service `monitor` chạy `python -m evaluation.monitor_follow` (PR #183 của A, RUNBOOK mục 9; mã thoát 2 = lỗi cấu hình như token sai, xem `docker compose logs monitor`). Chưa có lần ghi file trạng thái nào (ví dụ `SOC_MONITOR_RUN_ID` trống, monitor chờ) thì luật `SocMonitorUnavailable` báo (cố ý); quá 15 phút không có lần ghi mới thì `SocMonitorStale` báo.

**Gửi event bằng simulator** (replay 1.000 event không nhãn của validation vào backend; `--run-id` trùng `SOC_MONITOR_RUN_ID` để monitor theo dõi đúng run):

```sh
SOC_INGEST_API_KEY="$INGEST" python3 -m simulator.http_replay \
  --replay data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl \
  --url http://127.0.0.1:30100/api/v1/events \
  --output-root artifacts/sim-runs/demo-docker-001 \
  --run-id demo-docker-001 --rate 20
```

`--output-root` là bắt buộc (ghi `run_report.json`, thư mục `artifacts/` Git ignore). Lệnh đúng với CLI hiện tại của `simulator/http_replay.py`; PR simulator chạy liên tục của A (`v1.0/a-simulator-continuous`) có thể đổi tham số, khi đó xem `simulator/README.md`.

**Chọn LLM thật** (tốn phí/quota của người bật): thêm vào `.env` rồi chạy lại lệnh `up -d` ở bước 3, không cần build lại.

| Provider | Dòng thêm vào `.env` |
|---|---|
| Gemini | `SOC_BRIEF_WORKER=gemini`, `GEMINI_API_KEY=<key>` |
| OpenRouter | `SOC_BRIEF_WORKER=gemini`, `LLM_PROVIDER=openrouter`, `OPENROUTER_API_KEY=<key>`, `OPENROUTER_MODEL=<model>` |
| Gemini, lỗi 429/5xx/timeout thì OpenRouter một lần | `SOC_BRIEF_WORKER=gemini`, `LLM_PROVIDER=gemini_then_openrouter`, cả hai key, `OPENROUTER_MODEL=<model>` |

Thiếu key của provider đã chọn thì `/ready` trả 503 với `brief_llm_configured=false`, brief lỗi `ERR_LLM_CONFIG`, alert vẫn ghi và xem được (không tự quay về stub). Healthcheck của compose và bước chờ trong CI dựa vào `/ready`, nên container thành `unhealthy`: đây là chủ ý fail closed. Kiểm provider đang chạy ở `GET /api/v1/status` (`brief_worker.llm_real`, `provider`). Nên đặt `SOC_LLM_MAX_CALLS` (trần chung của cả process; khi Gemini lỗi và chuỗi dự phòng bật, mỗi job tốn 2 lần gọi). `gemini_then_openrouter` cần đủ cả hai key; chi phí OpenRouter ghi `unknown` nên không dùng giới hạn `max_cost_usd` với provider này. Đặt `OPENROUTER_MODEL` tường minh khi dùng OpenRouter (lần chạy thật đã kiểm: `google/gemini-3.5-flash-lite`; mặc định trong code chưa được kiểm trên OpenRouter). Chuỗi dự phòng không bật mặc định. `model_version` của brief: thành công là model đã sinh output; lỗi là provider cuối cùng có attempt (mã lỗi gốc của Gemini chỉ có trong telemetry). Chi tiết: RUNBOOK mục 7.

**Biến môi trường của compose** (đặt trong `.env`/env file hoặc shell; key và token không có giá trị mặc định):

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `SOC_AUTH_TOKENS` | trống (API 401, `/ready` 503) | `role:user:token` phân tách dấu phẩy; role `reader`, `analyst`, `ingest`, `worker`; token >= 16 ký tự |
| `SOC_PUBLISH_PORT` | `30100` | cổng backend trên `127.0.0.1` |
| `SOC_CORS_ORIGINS` | trống | origin khác được gọi API từ trình duyệt |
| `SOC_EXPOSE_API_DOCS` | `auto` | `/docs`, `/openapi.json`: `auto` chỉ bật khi `SOC_AUTH_MODE=dev-open` (compose dùng `keys` nên tắt); `true`/`false` (#171) |
| `SOC_ML_BUNDLE_DIR`, `SOC_ML_THRESHOLD_OVERRIDE` | model production trong `ml/registry/models.v1.json` | đổi bundle/ngưỡng, dùng khi rollback model |
| `SOC_BRIEF_WORKER` | `stub` | `stub` (không gọi LLM) hoặc `gemini` (LLM thật theo `LLM_PROVIDER`); `gemini` mà thiếu key của provider cần dùng thì `/ready` 503 (`brief_llm_configured=false`), container `unhealthy`: chủ ý fail closed |
| `LLM_PROVIDER` | `gemini` | `gemini`, `openrouter`, `gemini_then_openrouter` (Gemini lỗi thì OpenRouter một lần, cần đủ cả hai key; không bật mặc định) |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | trống | key provider, secret |
| `GEMINI_MODEL` | trống = model mặc định của D | model Gemini |
| `OPENROUTER_MODEL` | trống = `google/<GEMINI_MODEL hoặc model mặc định của D>` | đặt tường minh khi dùng OpenRouter: lần chạy thật đã kiểm `google/gemini-3.5-flash-lite`, mặc định trong code chưa được kiểm trên OpenRouter. Chi phí OpenRouter là `unknown`, không dùng `max_cost_usd` |
| `SOC_LLM_MAX_CALLS` | trống = không giới hạn | trần chung số lần gọi generator của cả process (mọi worker, tính cả stub, reset khi restart); Gemini lỗi và chuỗi dự phòng bật thì mỗi job tốn 2 lần gọi |
| `SOC_LLM_TELEMETRY_PATH` | `artifacts/llm/brief-telemetry.jsonl` | telemetry brief đã sanitize trên volume `soc-artifacts`, phải nằm dưới `artifacts/`; đặt rỗng để tắt |
| `D_RETRIEVAL_CONFIG` | `llm/runtime/legacy-development.v1.json` | profile retrieval của D |
| `SOC_DEGRADED_RUNBOOK_URL` | mục "Sức khỏe model" của RUNBOOK trên GitHub | link trên banner "Detector suy giảm" |
| `SOC_MONITOR_RUN_ID` | trống (monitor không chạy được) | run mà service `monitor` theo dõi, trùng `--run-id` của simulator |
| `SOC_MONITOR_EVERY_S` | `300` | chu kỳ ghi file trạng thái của monitor (giây) |
| `SOC_MONITOR_STALE_AFTER_S` | `900` | quá số giây này thì banner ghi "số liệu đã cũ"; khớp `SocMonitorStale` (3 x chu kỳ) |
| `SOC_MONITOR_STATUS_DIR` | volume `monitor-status` | `./thư-mục` (tính từ `deployment/`) để dùng thư mục host khi chạy monitor theo lô |
| `SOC_COMMIT` | trống (`unknown`) | commit ghi vào file trạng thái của monitor (image không có `.git`) |
| `SOC_MONITOR_READER_TOKEN_FILE` | file token của Prometheus | file token reader cho docker secret `soc_reader_token` |
| `SOC_PROMETHEUS_READER_TOKEN_FILE` | `./monitoring/secrets/reader_token` | file token reader cho Prometheus (tính từ `deployment/`) |
| `GRAFANA_ADMIN_PASSWORD` | trống (Grafana dừng) | bắt buộc khi bật profile `monitoring`, không chấp nhận `admin` |
| `SOC_PROMETHEUS_PORT`, `SOC_GRAFANA_PORT` | `9090`, `3000` | cổng trên `127.0.0.1` |

**Rollback model**: đặt `SOC_ML_BUNDLE_DIR=ml/bundle` và `SOC_ML_THRESHOLD_OVERRIDE=` (rỗng) trong `.env` rồi `up -d` lại; xem [RUNBOOK mục 7](deployment/RUNBOOK.md#7-chạy-bằng-docker). Dừng: `docker compose -f deployment/docker-compose.yml --profile monitoring down` (thêm `-v` sẽ xóa cả DB SQLite và dữ liệu giám sát).

## Cài đặt

Yêu cầu hệ thống: Python 3.11+, Node.js 22+ (để build giao diện) và Git.

```sh
# 1. Tạo môi trường ảo và cài dependencies đã pin
python3 -m venv .venv
.venv/bin/python -m pip install -r prototype/requirements.lock.txt -r tooling-requirements.txt

# 2. Build giao diện Dashboard (React + Vite)
npm ci --prefix app/ui
npm run build --prefix app/ui
```

*(Tùy chọn: nếu chạy trang `/prototype`, build thêm bằng `app/ui/node_modules/.bin/tsc -p prototype/ui/tsconfig.json && node app/ui/node_modules/vite/bin/vite.js build --config prototype/ui/vite.config.mjs`.)*

## Chạy thử (Demo)

1. Tạo file `.env` cục bộ (hoặc copy từ [deployment/server.env.example](deployment/server.env.example)), không commit secret lên Git:

```env
SOC_ML_ADAPTER=bundle
SOC_POLICY_MODE=binary-review
SOC_BRIEF_WORKER=gemini        # hoặc "stub" nếu chạy offline không cần API key
SOC_BRIEF_ASYNC=true
SOC_AUTH_MODE=dev-open         # chỉ dùng cho demo/phát triển cục bộ
GEMINI_API_KEY=<key_cua_ban>
GEMINI_MODEL=gemini-3.5-flash-lite
D_RETRIEVAL_CONFIG=llm/runtime/legacy-development.v1.json
```

2. Khởi chạy Backend + ML + LLM + Dashboard (cổng `30100` hoặc `30123`):

```sh
.venv/bin/python -m uvicorn app.backend.main:app --host 0.0.0.0 --port 30123
```

Kiểm tra nhanh trạng thái tại `http://127.0.0.1:30123/ready` và mở Dashboard tại `http://127.0.0.1:30123/`.

3. Gửi dữ liệu giả lập từ Simulator A vào Backend:

```sh
# Cách A: chạy qua CLI (replay development, 5 event/giây; --output-root bắt buộc, ghi run_report.json).
# Với SOC_AUTH_MODE=keys, đặt token role ingest vào SOC_INGEST_API_KEY trước lệnh.
.venv/bin/python -m simulator.http_replay \
  --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl \
  --url http://127.0.0.1:30123/api/v1/events \
  --output-root artifacts/sim-runs/local-dev \
  --rate 5

# Chạy liên tục vào backend compose (cổng mặc định 30100), cùng run_id với monitor (SOC_MONITOR_RUN_ID).
# Token ingest đọc từ file một dòng ngoài Git; simulator không in token. Ctrl+C/SIGTERM dừng và vẫn ghi report.
# Preset demo-p2 cần fixture của PR #115 và #129; xem simulator/README.md.
export SOC_MONITOR_RUN_ID=demo-live-001
.venv/bin/python -m simulator.http_replay \
  --preset demo-p2 --loop --rate 2 \
  --base-url http://localhost:30100 \
  --run-id "$SOC_MONITOR_RUN_ID" \
  --token-file "$SOC_INGEST_TOKEN_FILE" \
  --output-root "runs/$SOC_MONITOR_RUN_ID"

# Cách B: bật UI /prototype trên cổng 30124 để bấm "Kích hoạt A"
.venv/bin/python -m prototype.server --host 0.0.0.0 --port 30124 --c-url http://127.0.0.1:30123 --llm-mode gemini
```

## Tái lập kết quả và kiểm tra

```sh
# 1. Kiểm tra toàn vẹn checksum và metadata/ownership
sha256sum -c PACKAGE_MANIFEST.sha256 --quiet
.venv/bin/python scripts/test_validate_specs.py
.venv/bin/python scripts/validate_specs.py

# 2. Chạy bộ test tự động (offline, không gọi Gemini API thật)
SOC_ML_ADAPTER=mock SOC_POLICY_MODE=mock-score-bands SOC_BRIEF_WORKER=mock \
  .venv/bin/python -m pytest tests/app tests/prototype tests/data tests/simulator tests/ml -q

# 3. Kiểm tra cấu hình retrieval và tái lập đánh giá (xem chi tiết tại evaluation/README.md)
.venv/bin/python -m llm.runtime_config
.venv/bin/python -m evaluation.rerun --help
.venv/bin/python -m evaluation.final_ml --help
.venv/bin/python -m evaluation.drift --help
```
