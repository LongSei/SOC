# Event/API cho task v0.1.0-A

Editor A; producer A; consumers/reviewers B (features) và C (ingestion). Bản triển khai đề xuất theo yêu cầu A, chưa review B/C. Profile `event.dev.v1` là fixture tổng hợp cho mock/adapter; chưa phải feature set UNSW đã audit để train/benchmark. Không có backend đang chạy.

## Request và cấu trúc Event

`POST http://localhost:8000/api/v1/events`

Simulator cấu hình `SOC_API_BASE_URL`, mặc định `http://localhost:8000`; giữ path `/api/v1/events`. Máy khác thay base URL theo backend C. Cổng không ấn định framework; demo qua mạng dùng HTTPS.

- `Content-Type: application/json`, một object Event/request, UTF-8; tối đa 65.536 bytes; chưa nhận content encoding nén.
- `Authorization: Bearer <SOC_INGEST_TOKEN>`; C kiểm tra token/quyền `events:write`. Token từ môi trường, không lưu trong repo/fixtures/log.
- C tạo `request_id` cho mỗi HTTP attempt; không dùng làm khóa chống trùng. Không thêm idempotency header khác.
- Parser từ chối JSON key trùng, NaN/Infinity; không ép kiểu string/bool thành số hoặc fill null/missing. Bật schema format validation và kiểm tra calendar thực, không chỉ regex.
- [JSON Schema](event.dev.schema.json), [mẫu hợp lệ](fixtures/event.valid.json), [mẫu có nhãn bị cấm](fixtures/event.invalid-label.json), [OpenAPI](ingestion.openapi.yaml).

| Field bắt buộc | Quy tắc |
|---|---|
| `run_id` | UUID chữ thường, tạo một lần cho đợt replay; retry/restart giữ nguyên |
| `event_id` | `evt_` + SHA256 hex chữ thường của chuỗi UTF-8 `source_file_sha256:row_index_0_based`; ID trong fixture chỉ minh họa |
| `schema_version` | Hằng `event.dev.v1` |
| `replay_timestamp` | UTC `YYYY-MM-DDTHH:mm:ss.sssZ`, thời điểm lập Event lần đầu; không phải thời gian traffic gốc; retry không đổi, không leap seconds |
| `features` | Object đóng với 8 features dưới đây; các field đều bắt buộc |

| Features phát triển | Kiểu và đơn vị |
|---|---|
| `dur` | number hữu hạn, 0..1e308; giây |
| `proto`, `service`, `state` | string 1–32 ký tự `[A-Za-z0-9_./-]`; giữ token nguồn, `-` hợp lệ |
| `spkts`, `dpkts` | integer 0..9007199254740991; packets |
| `sbytes`, `dbytes` | integer 0..9007199254740991; bytes |

Units và giới hạn trên là quy ước fixture phát triển; A+B phải đối chiếu dictionary/CSV trước mapping thật. Đây không phải khẳng định đã audit domain UNSW. Nếu nguồn thiếu/khác units, báo lỗi thay vì tự fill/chuyển đổi ngầm. Thêm profile thật phải có schema version khác và B/C review.

Field lạ ở cả envelope/features bị từ chối, gồm `label`, `attack_cat`, `id`, `split`, ground truth. Không bịa IP/port/original time. Chỉ chiếu `features` sang B; ID/timestamp/envelope không thành model input. Schema pass không chứng minh đúng chuyên môn hoặc model hỗ trợ category mới.

## Nhận event, duplicate và conflict

1. C kiểm tra auth/quyền, media type/encoding/size, parse JSON, version và schema trước inference.
2. Khóa duy nhất `(run_id,event_id)`. So sánh toàn bộ Event đã parse, gồm schema/timestamp; bỏ qua key order/whitespace. Number bằng giá trị (`1` và `1.0`) được xem như nhau; string phân biệt hoa/thường. Không dùng raw-byte hash hoặc hash số chưa canonicalize để thay equality này.
3. Event mới hợp lệ: lưu bền event và inference job trong cùng transaction/outbox trước **202 accepted**. Không đợi ML/LLM; ACK chưa xác nhận có prediction/alert. Không bảo đảm persist/queue thì trả lỗi, không ACK sớm.
4. Cùng khóa/cùng payload: **200 duplicate**, không thêm event/job/alert. Concurrent requests phải dùng unique constraint/transaction, không check-then-insert đơn thuần.
5. Cùng khóa/khác payload: **409 EVENT_CONFLICT**, không overwrite/tạo job mới. Chạy đợt replay mới nếu chủ ý đổi event; không tự đổi ID để che conflict.
6. Cùng event_id khác run_id là sự kiện của đợt replay khác. Retry job xử lý ML do C quản lý riêng; duplicate request không tự tạo job retry.
7. ML lỗi lưu `Unscored`, không trả Normal giả. Alert lưu trước brief; LLM lỗi không xóa alert. Không có prediction/score trong ACK ingest.

Response 202; 200 dùng cùng cấu trúc với `status: duplicate`:

```json
{
  "request_id": "b2511ff7-2ec9-4a04-b45e-d23c71da2544",
  "run_id": "7b094c4f-0bc4-422c-9395-e303c26f9630",
  "event_id": "evt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "status": "accepted"
}
```

## Lỗi và retry

Lỗi dùng envelope sau. `run_id`/`event_id` null khi chưa validate hoặc chưa xác thực. Không echo raw payload, token, stack trace. `details` chỉ JSON Pointer + mã; field lạ dùng path object cha đã biết (`""` hoặc `/features`), không echo key tùy ý. Tối đa 20 details, path 256 ký tự. Message cố định theo mã lỗi, tối đa 256 ký tự; auth/hệ thống trả details rỗng.

```json
{
  "request_id": "b2511ff7-2ec9-4a04-b45e-d23c71da2544",
  "run_id": "7b094c4f-0bc4-422c-9395-e303c26f9630",
  "event_id": "evt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "status": "rejected",
  "error": {
    "code": "INVALID_EVENT",
    "message": "Event không đúng schema.",
    "retryable": false,
    "details": [{"path": "/features/dur", "code": "OUT_OF_RANGE"}]
  }
}
```

| HTTP | `error.code` | Retry tự động |
|---|---|---|
| 400 | `INVALID_JSON` | Không; gồm key trùng/NaN/Infinity |
| 401 | `UNAUTHORIZED` | Không; thiếu/sai/hết hạn token; header `WWW-Authenticate: Bearer` |
| 403 | `FORBIDDEN` | Không; thiếu quyền |
| 409 | `EVENT_CONFLICT` | Không |
| 413 | `PAYLOAD_TOO_LARGE` | Không |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Không; type/encoding chưa hỗ trợ |
| 422 | `UNSUPPORTED_SCHEMA_VERSION` | Không; version là string chưa hỗ trợ |
| 422 | `INVALID_EVENT` | Không; missing/null/type/range/field lạ, version thiếu/sai kiểu |
| 429 | `RATE_LIMITED` | Có; header `Retry-After` bắt buộc |
| 500 | `INTERNAL_ERROR` | Có |
| 503 | `INGESTION_UNAVAILABLE` | Có; storage/outbox chưa sẵn sàng |

`details[].code`: `REQUIRED`, `INVALID_TYPE`, `INVALID_FORMAT`, `OUT_OF_RANGE`, `UNKNOWN_FIELD`. `error.retryable` phải khớp bảng. C sanitize log và không đưa payload không tin cậy vào thông báo.

Mặc định phát triển cho simulator: connect timeout 3s, read timeout 10s; tối đa 3 retry sau lần đầu, backoff 1/2/4s + jitter 0..250ms. Với `Retry-After` hợp lệ (delta seconds hoặc HTTP-date), chờ ít nhất thời gian server yêu cầu. Retry network timeout/reset hoặc HTTP 429/500/502/503/504; 502/504 từ proxy có thể là HTML, không bắt buộc envelope. Không retry tự động lỗi khác.

Retry giữ nguyên payload, run_id/event_id và timestamp. Hết retry ghi failure vào report, giữ payload để chạy lại; restart đọc Event đã persist trong replay file. Nếu mất ACK sau persist, lần retry nhận duplicate. Đây chưa phải budget/timeout benchmark đã khóa.

## Kiểm tra còn phải chạy khi C có backend và A có simulator

- Hợp lệ → 202, gửi lại → 200, cùng khóa đổi payload → 409, cùng event_id khác run_id → event mới.
- Concurrent duplicate không tạo hai jobs; ML failure không bị duplicate request tạo thêm job.
- Invalid → 422, không gọi ML; storage lỗi → 503; ACK mất sau persist → retry nhận duplicate.
- Auth 401/403, size 413, media/encoding 415, parser lỗi 400; không lộ dữ liệu.
- ML failure → Unscored, LLM timeout vẫn giữ alert; trace ID và đối chiếu counts.

Các ca runtime trên chưa chạy. Tests hiện tại chỉ kiểm tra schema/fixtures/response contract; không thay consumer/integration evidence.
