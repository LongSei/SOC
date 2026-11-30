# v0.3.0-D — Reproduce từ source sạch

Source checkout được kiểm: `8d9681fb8028f201bf90ad54981c1c4f7b0cbe81`.
Clone local riêng với --no-hardlinks; không mang `.env`, `llm/.env` hoặc
`artifacts/corpus` từ workspace sang. Git sạch trước và sau kiểm tra.

Kết quả: LLM 276 passed, 13 skipped; CLI synthetic replay và metadata validator
exit0. Metadata unit vẫn exit1: 26 tests, 28 errors/subtest errors Windows path.
Runner báo riêng exit từng lệnh; exit tổng kiểm ba lệnh đầu và Git cleanliness,
không có nghĩa metadata unit đạt. Chưa coi source-only pass là full acceptance.

Venv hiện có được dùng lại. Có 5 pin lệch lockfile:
anyio 4.16.0 (pin4.15.1), opentelemetry-api 1.45.2 (pin1.45.1),
pydantic 2.14.2 (pin2.14.1), pydantic_core 2.50.2 (pin2.50.1),
pytest 9.2.0 (pin9.1.1). receipt.json ghi toàn bộ pin expected/actual.
Cache offline không có wheel, chưa cài venv mới đúng lockfile; không đổi lock
để hợp thức hóa môi trường hiện tại. Cần kiểm fresh install khi có dependency
mirror/cache hoặc mạng phù hợp, không cần Gemini API key/budget cho việc đó.

Runner: `tests/llm/run_clean_source_check.py` (thêm sau commit source được kiểm).
Dùng Python của venv riêng có dependencies; không chạy pip hoặc gọi provider.
Chạy từ workspace ngoài clone, output mới:

```sh
git clone --no-hardlinks --single-branch --branch v0.3/d-flash-lite-validation . artifacts/source-review-clone
python -X utf8 tests/llm/run_clean_source_check.py --checkout artifacts/source-review-clone --output artifacts/source-review-results
```

Lệnh trên clone branch head hiện tại. Muốn đối chiếu run này, checkout commit
8d9681f bên trong clone trước khi chạy runner. Runner xác minh Git root/sạch và
không có các `.env`/corpus paths nêu trên; không xóa dữ liệu hoặc sửa branch gốc.
Environment bỏ API key/config của SOC/Gemini; pytest dùng plugin chặn kết nối
socket không phải loopback. Loopback phục vụ Windows asyncio/TestClient.
Lượt harness đầu chặn mọi socket làm 19 tests lỗi; sửa harness rồi chạy lại,
không sửa sản phẩm để che lỗi. Logs gốc giữ local, hashes trong receipt.

Không có raw PDF/build/packet trong clone nên kết quả chỉ chứng minh tests và
fixture tổng hợp chạy từ source trên venv hiện có. Reproduce actual retrieval
vẫn cần đúng ba PDF/hash; human review vẫn cần packet đã pin. Không đổi dữ liệu
live, packet R1/R2, rubric, runtime profile, chunking hoặc search.

A/C review PR #71 và R1/R2 chấm độc lập vẫn còn chờ. Live INCOMPLETE,
task in_progress, provider calls0, chưa acceptance/release.
