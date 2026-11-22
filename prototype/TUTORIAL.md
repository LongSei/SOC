# Tutorial: chạy và demo SOC Copilot prototype

Hướng dẫn cho nhánh chung **`prototype/e2e`**, đã gộp UI tương tác từ [PR #11](https://github.com/LongSei/SOC/pull/11). Chạy trên máy cá nhân, mở trình duyệt để chọn event và Analyze; không cần gửi event bằng terminal.

**Chế độ mặc định trong tutorial:** model ML thật, retrieval thật, sinh brief giả lập (stub). Không cần Gemini key, tài khoản dịch vụ hoặc tải dataset lớn. 50 event development đã có sẵn trong repo.

**Cập nhật retrieval 19/11/2026 trên branch D:** để tái hiện demo legacy trong tutorial,
chọn profile trước start: `export D_RETRIEVAL_CONFIG=llm/runtime/legacy-development.v1.json`
(PowerShell: `$env:D_RETRIEVAL_CONFIG='llm/runtime/legacy-development.v1.json'`).
Không chọn sẽ dùng profile PDF reviewed và cần build local đúng hash; thiếu/sai build
thì lỗi lúc khởi động, không tự rơi về corpus cũ. Bỏ `D_CORPUS_PATH` và
`D_RETRIEVAL_MIN_COVERAGE` cũ khỏi environment/`.env` nếu có. `/health` hiển thị
profile/mode/corpus/index/prompt/coverage/k thực tế; legacy vẫn là development.

**[Xem clip Gemini thật từng bước (1 phút 57 giây)](demo/README.md)** — thao tác UI thực tế, có chú thích tiếng Việt; gồm luồng cảnh báo, Not flagged và dữ liệu sai. Bản mới đang ở `fix/gemini-key-config` ([PR #20](https://github.com/LongSei/SOC/pull/20)); muốn chạy đúng bản quay trước khi merge, clone nhánh này thay cho `prototype/e2e` ở bước 2.

![UI prototype: chọn event, Analyze, xem kết luận và Output từng bước](screenshots/interactive-demo.png)

*Ảnh chạy thực tế với `evt-0013`: bên trái chọn event và bắt đầu Analyze; bên phải xem kết luận, tám bước xử lý và Output của model. Brief trong ảnh dùng chế độ giả lập.*

## 1. Chuẩn bị

- Git.
- Python **3.13.x**; phiên bản chạy kiểm tra UI này là **3.13.9**.
- Node.js **22.12 trở lên**, hoặc Node 20 từ 20.19 theo yêu cầu Vite của lockfile C; kèm npm.
- Internet cho lần tải source và cài thư viện đầu tiên.

Các lệnh bên dưới dùng shell macOS/Linux. Trên Windows, dùng WSL với Python/Node cài bên trong WSL; đường dẫn `.venv/bin/python` không phải lệnh PowerShell.

Kiểm tra trước:

```sh
git --version
python3.13 --version
node --version
npm --version
```

Nếu Python 3.13 trên máy có tên `python3`, xác nhận `python3 --version` là 3.13.x rồi thay `python3.13` bằng `python3` ở bước tạo môi trường.

## 2. Lấy đúng source

Để có một bản riêng, không ảnh hưởng thư mục đang làm việc của C:

```sh
git clone --branch prototype/e2e https://github.com/LongSei/SOC.git SOC-prototype
cd SOC-prototype
```

Nếu đã có repo và đang ở đúng nhánh này, chỉ cần cập nhật khi không có thay đổi cục bộ cần giữ:

```sh
git status
git pull --ff-only
```

Các lệnh tiếp theo đều chạy tại thư mục gốc `SOC-prototype`, nơi chứa `app/`, `prototype/` và `ml/`.

## 3. Cài môi trường Python

Chỉ cần làm lần đầu, hoặc khi dependency lock thay đổi:

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r prototype/requirements.lock.txt
.venv/bin/python -m pip check
```

Các lệnh dùng trực tiếp Python trong `.venv`, không cần activate môi trường. Chạy stub không cần tạo `.env`.

## 4. Build UI tương tác

```sh
npm ci --prefix app/ui --no-audit --no-fund
app/ui/node_modules/.bin/tsc -p prototype/ui/tsconfig.json
node app/ui/node_modules/vite/bin/vite.js build --config prototype/ui/vite.config.mjs
```

Kết quả build nằm ở `prototype/ui/dist/`. Đây là file sinh tự động, không được đưa vào Git, nên máy mới clone repo phải build trước khi chạy server.

UI dùng dependency lock, CSS/theme và các component có sẵn của C. Lệnh build trên tạo UI prototype riêng; không cần chạy `npm run dev` và không thay dashboard chính của C.

## 5. Khởi động server

```sh
.venv/bin/python -m prototype.server --port 30110 --llm-mode stub --database artifacts/prototype/demo.sqlite
```

Giữ terminal này mở. Khi thấy `Uvicorn running on http://127.0.0.1:30110`, mở:

**[http://127.0.0.1:30110/prototype](http://127.0.0.1:30110/prototype)**

Trang phải có **“1. Chuẩn bị event”**, **“Bắt đầu Analyze”** và **“2. Phân tích & kết quả”**. Không cần chạy thêm script replay để sử dụng UI.

Server chỉ lắng nghe loopback trên máy đang chạy, chưa phải website public để gửi link cho khách hàng ở máy khác.

## 6. Demo một event có cảnh báo

1. Giữ tab **Event mẫu** và chọn **`evt-0013`**.
2. Nhấn **Bắt đầu Analyze**.
3. Chờ kết luận **Cần xem xét**, ML score **0.9306**, priority **Medium** với bundle hiện tại.
4. Chọn ô **ML phân tích**, mở **Input** để xem dữ liệu vào và **Output** để xem prediction, score, model version và IDs.
5. Chọn **Đánh giá cảnh báo → Output** để xem quyết định policy.
6. Chọn **Tìm tài liệu → Output** để xem passages đã retrieve.
7. Nhấn **Xem brief giả lập** để mở summary, checklist và nguồn bằng component Incident Brief của C.
8. Nhấn **Chi tiết alert** để xem flow, hoặc **Tải trace JSON** để lưu bằng chứng lần chạy.

Pipeline tự chạy toàn bộ. Các bước có thể hoàn tất rất nhanh; UI đọc trạng thái thực tế, không cố tình kéo dài hiệu ứng. **Bước trước / Bước sau** chỉ duyệt kết quả, không dừng hoặc chạy lại backend.

Mỗi lần Analyze tạo **run_id mới**, giữ `event_id` và features; bạn có thể chạy lại cùng mẫu mà không nhận nhầm kết quả của lần trước. Run ID của kết quả nằm dưới phần chi tiết bước. Lịch sử bên dưới mở lại tối đa 100 event gần nhất.

## 7. Demo các nhánh khác

### Không bị gắn cờ

Chọn **`evt-0001`**, nhấn Analyze. Kết luận là **Không bị gắn cờ**; dữ liệu vẫn có trong lịch sử nhưng không tạo alert hoặc brief. Các bước retrieval/brief/callback được đánh dấu **Bỏ qua**. Kết quả này không xác nhận event an toàn.

### Chỉnh sửa đầu vào hoặc mở JSON

Nhấn **Xem & chỉnh sửa JSON** từ một mẫu để giữ đủ 43 features, rồi sửa giá trị cần thử. Hoặc chọn tab **Nhập JSON**, dán một Event object hay dùng **Mở file JSON** (tối đa 1 MB).

Giữ `schema_version`, `event_id`, `features` và các trường bắt buộc của mẫu. `run_id` được UI thay mới khi Analyze. Không thêm `label`, `attack_cat`, `target` hoặc `ground_truth` vào features. Không dùng một dòng ground truth hoặc chỉ riêng object features làm toàn bộ Event.

### Dữ liệu không hợp lệ

Để minh họa việc chặn đầu vào thiếu features, dán JSON sau vào tab **Nhập JSON**:

```json
{
  "event_id": "demo-invalid",
  "schema_version": "1.0.0",
  "features": {}
}
```

Nhấn Analyze. Kết luận **Dữ liệu bị từ chối**, bước **Kiểm tra dữ liệu** thất bại và Output hiển thị lỗi schema. Model chưa phân tích. Ca lỗi vẫn xuất hiện trong lịch sử.

### Brief lỗi nhưng alert vẫn còn

Dừng server bằng **Ctrl+C**, rồi chạy:

```sh
.venv/bin/python -m prototype.server --port 30110 --llm-mode stub --database artifacts/prototype/demo.sqlite --fail-brief-for evt-0042
```

Tải lại trang, chọn **`evt-0042`** và Analyze. Alert vẫn tồn tại, brief thất bại với `ERR_LLM_TIMEOUT_INJECTED`; trace ghi `fault-injection`. Đây là lỗi được chủ động tạo cho demo, không phải timeout thật từ Gemini. Bỏ flag và khởi động lại để trở về chế độ bình thường; các kết quả cũ giữ nguyên.

## 8. Dừng, mở lại và cập nhật

- **Dừng:** Ctrl+C ở terminal đang chạy server.
- **Mở lại:** chạy lại lệnh bước 5 với cùng đường dẫn database. Lịch sử hoàn tất được giữ trong SQLite.
- **Demo với lịch sử mới:** dừng server, dùng tên database khác, ví dụ `artifacts/prototype/demo-session-02.sqlite`. Không cần xóa database cũ.
- **Sau cập nhật source:** dừng server, pull đúng nhánh, cài lại dependencies nếu lock thay đổi, build lại theo bước 4 rồi chạy server.

Các job đang dở khi restart có thể được ghi `interrupted`/failed, không tự gọi lại generator. Chọn Analyze để tạo lần chạy mới; đây chưa phải cơ chế phục hồi production.

## 9. Xử lý lỗi thường gặp

| Hiện tượng | Cách kiểm tra / xử lý |
|---|---|
| `python3.13: command not found` | Cài Python 3.13 hoặc dùng tên lệnh Python 3.13 có trên máy. |
| Lỗi cài numpy/pandas hoặc load model | Kiểm tra đúng Python 3.13 và đúng lockfile; tránh dùng `.venv` cũ của phiên bản Python khác. |
| Vite báo Node không được hỗ trợ | Đổi sang Node đáp ứng yêu cầu ở bước 1, sau đó chạy lại `npm ci` và build. |
| Không mở được localhost | Kiểm tra terminal còn chạy server và có dòng `Uvicorn running`; URL phải dùng đúng cổng. |
| Cổng 30110 đã được dùng | Kiểm tra có server prototype cũ đang chạy không; dừng đúng terminal đó. Hoặc đổi `--port 30111` và mở URL cổng 30111. |
| Vẫn thấy viewer cũ với nút “Nạp Event” | Kiểm tra đang ở nhánh `prototype/e2e`; build bước 4, restart server, tải lại trình duyệt. |
| UI trắng / assets 404 | Build lại và restart server, nhất là nếu server khởi động trước lần build đầu. Kiểm tra `prototype/ui/dist/index.html` tồn tại. |
| Server yêu cầu khóa ingestion | Nhập khóa cấu hình của server vào ô khóa xuất hiện trên UI. Trang chỉ giữ khóa trong bộ nhớ; không đưa khóa vào JSON event. |
| Không đọc được tiến trình | Nhấn **Kết nối lại**. Lần chạy có thể vẫn đang xử lý; đừng coi lỗi kết nối là kết quả ML. |
| Không có nút xem brief | Event có thể không bị gắn cờ, bị từ chối, Unscored hoặc chưa xử lý xong. Xem các bước và trạng thái thực tế. |

Có thể mở **[health](http://127.0.0.1:30110/health)** để kiểm tra. Với lệnh bước 5, kết quả mong đợi có `status: "ok"`, `ml: "real"`, `retrieval: "real"`, `llm: "stub"`.

## 10. Tùy chọn nâng cao

### Replay đủ 50 event bằng terminal

Không bắt buộc cho demo UI. Khi cần báo cáo đối soát cohort, mở terminal thứ hai tại root repo trong lúc server đang chạy:

```sh
.venv/bin/python -m prototype.run_demo --url http://127.0.0.1:30110 --run-id dev-unsw-v2-50 --output artifacts/prototype/replay-001
```

Dùng output directory mới cho mỗi lần chạy; thư mục đã tồn tại sẽ bị từ chối. Chế độ này dành cho cấu hình local không bật ingestion key: wrapper `prototype.run_demo` chưa nhận khóa ingestion. Server bật auth vẫn có thể Analyze bằng UI với khóa hợp lệ.

Đối soát 50 event chỉ áp dụng cho cohort replay này. Không dùng kết quả đối soát fixture 50 event để kết luận một run đơn từ UI đang thiếu 49 event.

### Bật Gemini thật

Chỉ làm khi đã có key và muốn gọi dịch vụ thật. Bản trong PR #20 hỗ trợ `GEMINI_API_KEY` hoặc alias `GEMINI_KEY` từ môi trường của terminal khởi động server; biến phải được export hoặc truyền cho đúng tiến trình. Không in key hoặc đưa key vào Git. Có thể dùng `.env` root repo (xem `prototype/.env.example`), không ghi đè file hiện có. Chọn `GEMINI_MODEL` phù hợp, rồi dừng server và chạy:

```sh
.venv/bin/python -m prototype.server --port 30110 --llm-mode gemini --database artifacts/prototype/demo-gemini.sqlite
```

Mở `/health`, kiểm tra `llm: "gemini"` và `llm_configured: true` trước khi Analyze. Nếu key chỉ có trong biến `GEMINI_KEY` chưa export, dùng `GEMINI_KEY="${GEMINI_KEY:?GEMINI_KEY đang rỗng}"` trước lệnh Python trên trong cùng terminal, không in giá trị key.

Gọi Gemini có thể phát sinh chi phí. Chọn ít case có kiểm soát; thiếu key không tự chuyển về stub. [Clip và bằng chứng ngày 05/11](demo/README.md) ghi một lượt thành công, cùng lượt 503 trước đó; chưa thay thế nghiệm thu chất lượng hoặc release.

## 11. Phạm vi demo hiện tại

UI tương tác nằm trong `prototype/`, dùng lại component của C nhưng không sửa app chính. Workflow viewer cũ còn ở **[prototype/trace](http://127.0.0.1:30110/prototype/trace)**. Không có thao tác analyst mới hoặc pause/resume backend.

Policy development chỉ phân Not flagged / Review Required (Medium) / Unscored; High Priority chưa bật. Queue vẫn một process, hai thread; chưa triển khai public hoặc nhiều khách hàng. Demo chạy được không đồng nghĩa benchmark, human pilot hay release v0.3 đã đạt.

Kiểm tra tham chiếu cho bản UI này: **117 component tests**, **26 metadata tests**, validator, TypeScript và production build đều đạt; đã thử trình duyệt các nhánh flagged, Not flagged và rejected.
