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
- API key lấy từ biến môi trường `SOC_INGEST_API_KEY` hoặc tên khác qua `--api-key-env`, hoặc từ `--token-file` (file một dòng, ưu tiên hơn biến môi trường; gửi qua header `X-API-Key`). Không truyền giá trị key bằng tham số; không ghi key/headers/raw response body vào log. URL report bỏ query; không chấp nhận user/password trong URL.
- `--output-root` phải chưa tồn tại, không ghi đè run cũ. `attempts.jsonl` có phase started/finished cho từng attempt (không đếm số dòng thành số request); `run_report.json` ghi counts, thứ tự, config và response IDs. Không log features hoặc nhãn. Response quá 64 KiB, non-object/NaN JSON, ID/state sai kiểu bị ghi invalid_response thay vì làm mất report.
- Ctrl+C vẫn lưu report của toàn cohort: event đã xử lý, not_sent và interrupted_unknown nếu ngắt trong lúc request chưa rõ kết quả. CLI exit 130 khi bị ngắt. Retry lại run dùng cùng ID/payload để đối chiếu server; không tự coi interrupted_unknown là thành công. Mất điện/kill -9 không bảo đảm có summary; các attempt đã flush vẫn ở log.
- `http_accepted` là HTTP 2xx đã nhận đủ body; JSON không hợp lệ vẫn là protocol failure, không phải kết quả thành công. `ack_only` (gồm 202/204) chưa chứng minh xử lý hoàn thành. `alert_returned` cần response khớp run/event ID và ID/state đúng kiểu; không thay việc đối chiếu storage/terminal states hoặc evaluator. `run_status=completed` chỉ nghĩa simulator kết thúc lượt gửi. CLI trả exit 1 nếu có HTTP/transport/protocol failure; ACK vẫn được ghi riêng.

## Chế độ liên tục (demo và monitor)

Không có cờ nào dưới đây thì CLI giữ hành vi cũ: gửi đúng một lượt `--replay`. Chế độ liên tục bật khi có một trong `--loop`, `--max-events`, `--ttl-shift`, `--source`, `--preset`.

| Tham số | Ý nghĩa |
|---|---|
| `--rate EVENTS_PER_S` | Nhịp event logic/giây (mặc định 5), như chế độ một lượt. |
| `--loop` | Lặp lại nguồn đến khi đủ `--max-events` hoặc bị dừng (Ctrl+C, SIGTERM). |
| `--max-events N` | Dừng sau N event logic. Không `--loop` thì tối đa một lượt nguồn. |
| `--run-id ID` | run_id cho mọi event. Dùng cùng giá trị với monitor (`SOC_MONITOR_RUN_ID`) để monitor đọc đúng run. |
| `--source PREFIX=PATH[:START:END]` | Lát fixture `[START, END)`, lặp được để ghép nhiều nguồn; event_id thêm `PREFIX-`. Nhiều nguồn cần `--run-id`. |
| `--preset demo-p2` | Nguồn demo mặc định, xem dưới. |
| `--ttl-shift HOP --ttl-shift-start K --ttl-shift-end L` | Cộng HOP vào `sttl`/`dttl` (kẹp 0-255) cho event logic có chỉ số trong `[K, L)`; thiếu L thì đến hết run. |
| `--base-url URL` | Gốc backend, tự thêm `/api/v1/events` (thay cho `--url`). |
| `--token-file PATH` | Token ingest một dòng. |
| `--progress-every N` | Sau mỗi N event ghi một dòng tóm tắt (số đếm, event_id cuối, không token, không feature) ra stderr và cập nhật `run_report.json`. Mặc định 100; 0 là tắt. |

Luật xác định (ghi cả trong `run_report.json`):

- **event_id:** lượt 0 giữ event_id gốc (thêm `PREFIX-` nếu nguồn có prefix). Lượt k >= 1 của `--loop` là `r<k>-` + event_id lượt 0, ví dụ `dv-evt-00001`, `r1-dv-evt-00001`, `r2-dv-evt-00001`. Vì vậy backend không coi lượt sau là trùng. Event_id gốc bắt đầu bằng `r<số>-` bị từ chối để tránh va chạm. Chạy lại với cùng `--run-id` và cùng tham số sinh lại đúng bytes, nên backend trả kết quả cũ (idempotent), không 409.
- **replay_timestamp:** lượt 0 giữ nguyên. Lượt k cộng `k * chu kỳ`, với chu kỳ là (max - min replay_timestamp của lượt 0) + 1 giây. Đây vẫn là đồng hồ ảo, không phải thời gian traffic gốc.
- **Feature và nhãn:** feature giữ nguyên, trừ đoạn `--ttl-shift`. Simulator chỉ đọc ba file runtime; mọi event được kiểm lại bằng `validate_event` trước khi gửi (đúng 5 khóa, không label/attack_cat/ID nguồn/IP/time). Không đọc `evaluator/`.
- **Dịch TTL:** là biến đổi phía simulator, chỉ dùng cho demo và kiểm monitor. Đây không phải traffic gốc và không dùng để đo detection. Payload trong đoạn dịch khác bản gốc, nên run có dịch TTL phải dùng run_id riêng; dùng lại run_id của run không dịch sẽ bị 409.
- **Report:** `run_report.json` có `mode: continuous` và chỉ giữ số đếm (`logical_events_attempted`, `http_accepted`, `alert_returned`, `ack_only`, `failed`, `unknown`, `not_sent`, `cycles_started`, `ttl_segment_events`, `first_event_id`, `last_event_id`), không có danh sách từng event, để chạy dài không phình bộ nhớ. Từng attempt vẫn ở `attempts.jsonl`. `not_sent` là null khi `--loop` không có `--max-events`. Không hỗ trợ `--shuffle` trong chế độ này.

Nguồn demo `--preset demo-p2`: `unsw-v2-demo-val` (1.000 event, `dv-`) rồi event 1000-1999 của `unsw-v2-monitor/shift` (`ms-`), tổng 2.000 event mỗi lượt. Cả hai đều là đợt ghi P2 (17-18/02/2015), không trộn P1. Ghép demo-val với cả fixture shift sẽ đưa đợt P1 vào giữa run và làm `capture_trace` báo dịch đợt ghi thật (#177). Phụ thuộc: demo-val có từ PR #115, `unsw-v2-monitor` có từ PR #129. Thiếu fixture thì preset dừng và báo PR còn thiếu. Khi chỉ có #115, dùng `--source dv=data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl` (cũng chỉ P2).

```sh
# Kiểm trước, không gửi: 3 lượt của demo-val, dịch TTL -1 cho event 1500-2499
python -m simulator.http_replay --source dv=data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl \
  --base-url http://localhost:30100 --output-root runs/demo-dry-001 --run-id demo-dry-001 \
  --loop --max-events 3000 --ttl-shift -1 --ttl-shift-start 1500 --ttl-shift-end 2500 --dry-run

# Gửi liên tục vào backend compose, cùng run_id với monitor
export SOC_MONITOR_RUN_ID=demo-live-001
python -m simulator.http_replay --preset demo-p2 --loop --rate 2 \
  --base-url http://localhost:30100 --run-id "$SOC_MONITOR_RUN_ID" \
  --token-file "$SOC_INGEST_TOKEN_FILE" --output-root "runs/$SOC_MONITOR_RUN_ID"
```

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
