# Image backend C (FastAPI app.backend.main:app) kèm dashboard app/ui đã build (target `runtime`,
# stage cuối, mặc định của `docker build`) và image monitor drift của A (target `monitor`).
# Build từ root repo: docker build -f deployment/Dockerfile -t soc-copilot-backend:local .
#   monitor:          docker build -f deployment/Dockerfile --target monitor -t soc-copilot-monitor:local .
# Không chứa secret, .env hay key LLM; credential truyền qua biến môi trường lúc chạy.
# Base image pin theo tag chính xác + digest (multi-arch index trên Docker Hub).

# ---- Stage 1: build dashboard React (app/ui -> dist) ----
FROM node:22.12.0-bookworm-slim@sha256:35531c52ce27b6575d69755c73e65d4468dba93a25644eed56dc12879cae9213 AS ui
WORKDIR /ui
COPY app/ui/package.json app/ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY app/ui/ ./
RUN npm run build

# ---- Stage 2: nền Python chung cho backend và monitor (dependency + user + bundle ML) ----
FROM python:3.11.15-slim-bookworm@sha256:d29f48a31a8b408ed19272ca1e7b10ebae13b240a27e862d3d4217c528e2e0c3 AS pybase

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Chỉ cài từ hai lock file đã pin (cùng bộ với CI); không thêm dependency nào khác.
COPY prototype/requirements.lock.txt /tmp/locks/requirements.lock.txt
COPY llm/requirements-corpus.txt /tmp/locks/requirements-corpus.txt
RUN python -m pip install --no-cache-dir -r /tmp/locks/requirements.lock.txt -r /tmp/locks/requirements-corpus.txt \
    && rm -rf /tmp/locks

# User không phải root. Các thư mục sau là điểm mount volume, owner = user này để volume mới tạo
# nhận quyền ghi: /data (SQLite), /app/artifacts (telemetry brief, SOC_LLM_TELEMETRY_PATH),
# /monitor-status (monitor ghi, backend mount chỉ đọc).
RUN groupadd --system --gid 10001 soc \
    && useradd --system --uid 10001 --gid soc --home-dir /app --no-create-home --shell /usr/sbin/nologin soc \
    && mkdir -p /data /app/artifacts /monitor-status \
    && chown soc:soc /data /app/artifacts /monitor-status

# Bundle model B (manifest/metadata/preprocessor/model) và code adapter, dùng chung cho backend và monitor.
COPY ml/*.py ml/
# ml/bundle (v0.2.0_f2_optimized) là stage shadow trong ml/registry/models.v1.json, giữ để rollback.
COPY ml/bundle/ ml/bundle/
# Bundle production theo ml/registry/models.v1.json (#127, #132): baseline DEC04 seed 42 (~0,5 MB, đã
# commit; adapter B kiểm sha256 từng artifact theo manifest.json của bundle lúc nạp). .dockerignore
# loại ml/reports nhưng có ngoại lệ đúng thư mục này. Đổi model production thì sửa cả dòng này, ENV
# bên dưới và deployment/docker-compose.yml (tests/app/test_container_files.py kiểm khớp registry).
COPY ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42/ ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42/
# Profile JSON Schema Event của A (mặc định của SOC_EVENT_SCHEMA_PATH; simulator.events của monitor cũng đọc).
COPY data/fixtures/unsw-v2-development/runtime/event.schema.json data/fixtures/unsw-v2-development/runtime/event.schema.json

# ---- Stage 3: monitor drift của A (service `monitor`, profile compose `monitoring`) ----
# Chạy `python -m evaluation.monitor_follow` (PR #183 của A); đọc event qua API backend bằng token reader,
# ghi monitor-status.v1 vào /monitor-status. Không có app/backend, llm/ hay dashboard; không có nhãn:
# .dockerignore loại evaluation/fixtures (ground truth) và evaluation/reports, chỉ mở ngoại lệ cho file
# ngưỡng đã khóa mà monitor cần.
FROM pybase AS monitor
COPY evaluation/ evaluation/
COPY simulator/*.py simulator/
COPY data/protocols/ data/protocols/
COPY data/reports/unsw-nb15-dataset-v2/split_manifest.json data/reports/unsw-nb15-dataset-v2/split_manifest.json
COPY ml/registry/ ml/registry/
USER soc:soc
# Không có HTTP server nên không có HEALTHCHECK; compose truyền tham số qua `command`.
CMD ["python", "-m", "evaluation.monitor_follow", "--help"]

# ---- Stage 4: runtime backend (stage cuối, mặc định của `docker build`) ----
FROM pybase AS runtime
# Mã runtime (đồ thị import của app.backend.main với SOC_BRIEF_WORKER=stub/gemini và
# SOC_ML_ADAPTER=bundle: app.backend -> llm/*.py, ml/*.py). contracts/, shared/, simulator/
# không được import lúc chạy nên không copy.
COPY app/__init__.py app/__init__.py
COPY app/backend/ app/backend/
# Registry model B (chỉ đọc): có SOC_ML_THRESHOLD_OVERRIDE thì backend kiểm bundle đang nạp khớp mục
# registry của ngưỡng đó (app/backend/services/ml_serving_guard.py); thiếu registry thì /ready 503.
COPY ml/registry/models.v1.json ml/registry/models.v1.json
# Worker/retrieval D: code, profile retrieval pin sẵn và corpus (development.md cho profile
# legacy-development; source-rights cho trình xem tham chiếu).
COPY llm/*.py llm/
COPY llm/runtime/ llm/runtime/
COPY llm/corpus/ llm/corpus/
# Dashboard đã build: backend phục vụ / và /assets từ app/ui/dist.
COPY --from=ui /ui/dist/ app/ui/dist/

# Cấu hình mặc định an toàn cho CI/demo (worker stub, không gọi LLM). Model mặc định là model
# production theo registry (DEC04 seed 42 tại t_R, chỉ binary-review, t_H không bật). Credential
# (SOC_AUTH_TOKENS) không có giá trị mặc định: thiếu thì API trả 401 và /ready 503.
# Cổng trong container cố định 30100 (CMD + HEALTHCHECK); đổi cổng ngoài bằng -p/ports.
ENV DATABASE_URL=sqlite:////data/soc_app.db \
    SOC_AUTH_MODE=keys \
    SOC_ML_ADAPTER=bundle \
    SOC_ML_BUNDLE_DIR=ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42 \
    SOC_ML_THRESHOLD_OVERRIDE=0.617296224162088 \
    SOC_POLICY_MODE=binary-review \
    SOC_BRIEF_WORKER=stub \
    SOC_BRIEF_ASYNC=true \
    D_RETRIEVAL_CONFIG=llm/runtime/legacy-development.v1.json

USER soc:soc
VOLUME ["/data"]
EXPOSE 30100

# /ready trả 200 chỉ khi DB ghi được, schema A nạp được, có credential, bundle ML nạp được với
# ngưỡng khớp registry và worker nền chạy. Dùng Python có sẵn (image slim không có curl).
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=4 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:30100/ready', timeout=4).status == 200 else 1)"]

# Một process uvicorn: hàng đợi brief chạy thread trong process và dùng chung SQLite.
CMD ["python", "-m", "uvicorn", "app.backend.main:app", "--host", "0.0.0.0", "--port", "30100"]
