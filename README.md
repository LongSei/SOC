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
# Cách A: chạy qua CLI (5 event mẫu, một lượt). --output-root phải là thư mục chưa tồn tại.
.venv/bin/python -m simulator.http_replay \
  --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl \
  --url http://127.0.0.1:30123/api/v1/events \
  --output-root runs/quickstart-001 --run-id quickstart-001 \
  --max-events 5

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
