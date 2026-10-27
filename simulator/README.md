# Replay development và simulator HTTP của A

Mẫu hiện có: **50 flow lấy ngẫu nhiên từ train dataset v2, sample seed 42**. Đây là development integration, không phải benchmark/test cuối. Feature schema kèm theo là fixture của producer A; chưa thay catalog shared hoặc khẳng định C đã validate đủ 43 features.

## File và sự tách biệt

- `data/fixtures/unsw-v2-development/runtime/`: replay.jsonl, event.schema.json và manifest.json. Event chỉ có run_id, event_id, schema_version, replay_timestamp, features (đủ 43 cột). Không ID nguồn/IP/time/label/attack_cat trong features. Missing numeric là JSON null; service '-' giữ nguyên.
- `evaluation/fixtures/unsw-v2-development/`: ground_truth.csv và metadata.csv riêng cho A, nối theo run_id/event_id/record_id. Không đưa thư mục này vào runtime hoặc prompt.
- Thời gian trong replay là clock ảo cố định, cách nhau 1 giây để payload tái lập. Không giả là original traffic time; actual HTTP send/receive time ghi riêng. Metadata giữ thời gian nguồn.

## Chạy trước khi nối server

Từ root repo, kiểm tra file/schema và thứ tự mà không gửi request:

```sh
python -m simulator.http_replay --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --url http://localhost:30100/api/v1/events --output-root runs/dev-dry-001 --dry-run --seed 42 --shuffle
```

## Gửi HTTP tới C

Cần backend C chạy trước. Client không khởi động/đổi DB của C hoặc gọi model trực tiếp.

```sh
python -m simulator.http_replay --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --url http://localhost:30100/api/v1/events --output-root runs/dev-http-001 --run-id dev-http-001 --rate 5 --seed 42 --shuffle --timeout 5 --retries 2 --backoff 0.25
```

- `--rate`: số event logic/giây, không phải tổng HTTP attempts; ghi tốc độ thực tế riêng.
- `--seed/--shuffle`: cùng seed cho cùng thứ tự gửi khi bật shuffle; không đổi source sample hoặc features. Không shuffle thì giữ thứ tự file.
- `--run-id`: namespace của lần chạy. Dùng ID mới cho run mới; dùng lại cùng ID để kiểm idempotency. Đổi sample/seed builder phải dùng run_id mới để tránh conflict. Khi override, evaluator dùng effective_run_id trong run report cùng event_id để nối mapping nguồn.
- Retry tối đa `1 + retries` attempts, cho lỗi kết nối/timeout/response HTTP thiếu byte hoặc chunk lỗi, và 408/429/500/502/503/504. Backoff lũy thừa và Retry-After (số giây hoặc HTTP-date) đều cap 30s. Không retry 401/409/422, redirect hoặc response JSON/kiểu dữ liệu sai. Bytes payload, ID và replay timestamp không đổi trong retry.
- Timeout là socket I/O timeout, không phải deadline tuyệt đối của toàn attempt/run. Không dùng số này như cam kết SLO; retry/backoff được tính vào thời gian thực tế.
- API key lấy từ biến môi trường `SOC_INGEST_API_KEY` hoặc tên khác qua `--api-key-env`. Không truyền giá trị key bằng tham số; không ghi key/headers/raw response body vào log. URL report bỏ query; không chấp nhận user/password trong URL.
- `--output-root` phải chưa tồn tại, không ghi đè run cũ. `attempts.jsonl` có phase started/finished cho từng attempt (không đếm số dòng thành số request); `run_report.json` ghi counts, thứ tự, config và response IDs. Không log features hoặc nhãn. Response quá 64 KiB, non-object/NaN JSON, ID/state sai kiểu bị ghi invalid_response thay vì làm mất report.
- Ctrl+C vẫn lưu report của toàn cohort: event đã xử lý, not_sent và interrupted_unknown nếu ngắt trong lúc request chưa rõ kết quả. CLI exit 130 khi bị ngắt. Retry lại run dùng cùng ID/payload để đối chiếu server; không tự coi interrupted_unknown là thành công. Mất điện/kill -9 không bảo đảm có summary; các attempt đã flush vẫn ở log.
- `http_accepted` là HTTP 2xx đã nhận đủ body; JSON không hợp lệ vẫn là protocol failure, không phải kết quả thành công. `ack_only` (gồm 202/204) chưa chứng minh xử lý hoàn thành. `alert_returned` cần response khớp run/event ID và ID/state đúng kiểu; không thay việc đối chiếu storage/terminal states hoặc evaluator. `run_status=completed` chỉ nghĩa simulator kết thúc lượt gửi. CLI trả exit 1 nếu có HTTP/transport/protocol failure; ACK vẫn được ghi riêng.

## Tạo lại mẫu từ dataset v2

```sh
python -m simulator.build_replay --dataset-root /path/to/dataset-v2 --output-root /path/to/new-replay --count 50 --seed 42 --run-id dev-unsw-v2-50 --start-time 2026-10-26T00:00:00Z
```

Builder được đọc targets train để tạo kho evaluator riêng; simulator chỉ đọc ba file runtime. Builder kiểm checksum 4 CSV train và ID alignment; source metadata/GT nằm riêng, không sao chép vào Event. Chọn đều theo dòng, không chọn dựa trên nhãn. Có thể chọn 1–100 flow; không dùng script này để thay benchmark cuối.

## Kiểm tra

Chạy cả unit tests và HTTP integration bằng một lệnh từ root repo:

```sh
bash simulator/test_http.sh
```

Script cần Python có `jsonschema` và dependencies backend C (`fastapi`, `pydantic`, `uvicorn`). Chọn interpreter bằng `PYTHON=/path/to/venv/bin/python`; script không tự cài packages. Snapshot C mặc định là `origin/main` đã fetch; không tự fetch, checkout hoặc sửa branch. Ví dụ chỉ định nơi lưu và Git ref:

```sh
PYTHON=/path/to/venv/bin/python bash simulator/test_http.sh /tmp/soc-http-check origin/main
```

Script dùng cổng localhost, key và SQLite tạm riêng; dừng server đó sau test. Kiểm gửi 50 flow, gửi lặp cùng payload, không thiếu/thừa/trùng cặp run/event, alert IDs ổn định, mọi giá trị features khớp replay, 50 mock brief khớp IDs, conflict 409 và chặn nhãn 422. Mặc định output ở `runs/http-check-<UTC>-<PID>/`, không ghi đè; `integration_report.json` pin commit C, `first/` và `duplicate/` có log/report gửi. Exit 0 và dòng PASS chỉ xuất hiện khi mọi kiểm tra đạt; lỗi làm script dừng và trả exit khác 0. Không đưa raw runtime logs vào Git.

Đây là kiểm tra backend với mock C hiện hành (mỗi flow tạo alert, brief trả ngay); đổi policy/worker cần cập nhật expectation phù hợp contract. Script không tự kiểm UI, chất lượng ML/LLM hoặc thay review/acceptance. Có thể xem UI demo riêng như lần chạy thủ công; script không gửi vào demo cổng 30100.

Các lệnh riêng nếu cần debug:

```sh
python -m unittest discover -s tests/simulator -p 'test_*.py' -v
PYTHONPATH=. python tests/simulator/c_http_smoke.py --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --output-root runs/c-http-smoke-001 --source-ref origin/main
```

Unit/HTTP tests cần dependency trong requirements-test.txt. Smoke C cần FastAPI/Pydantic/Uvicorn trong môi trường C; lấy snapshot từ Git ref đã fetch, mở cổng localhost/SQLite tạm và dừng process do harness tạo. Không gửi tới server/DB người dùng ở cổng 30100. Run report pin C commit; không coi smoke mock là benchmark hoặc đủ nghiệm thu spec. Các lỗi policy/validation/brief của C được ghi đúng owner, không sửa ngầm.
