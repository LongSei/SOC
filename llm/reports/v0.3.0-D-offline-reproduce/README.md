# v0.3.0-D — Reproduce offline cho PR #71

Nguồn: checkout head PR #71 (`gh pr checkout 71`), không cần API key.
Python 3.10+; tạo venv riêng, cài `prototype/requirements.lock.txt`.
Không nạp `.env` hoặc khởi tạo GeminiGenerator trong công cụ replay.

Chạy từ root (Windows thay `python` bằng `.venv/Scripts/python.exe`):

```sh
python -X utf8 -m pytest tests/llm/test_priority_prose.py tests/llm/test_quality.py tests/llm/test_offline_replay.py -q -p no:cacheprovider
python -X utf8 -m llm.offline_replay --packet tests/llm/fixtures/offline-replay/packet.json --output synthetic-replay.json
```

Output phải là file mới. Fixture tổng hợp không chứa candidate thật: priority,
protocol và corpus bị reject; control success; not-run được giữ trong roster.
Fixture chỉ chứng minh các rule hữu hạn, không thay human rubric hoặc benchmark.

## Candidate thật đã lưu

Báo cáo: `../v0.3.0-D-flash-lite-20261130/offline-replay.json`.
Packet đầu vào có SHA256 `26a0f350e05c5228317c1f17891a20351885955f8cb6769b1180f50efb0b5f0f`.
Người đã có packet local chạy:

```sh
python -X utf8 -m llm.offline_replay --packet artifacts/issue33-flash-lite-20261130/combined-human-review/review-material.json --output actual-offline-replay.json
```

So sánh JSON với báo cáo đã commit. Packet/raw candidates không nằm trong Git;
người chỉ clone source reproduce được fixture tổng hợp, chưa reproduce được
replay candidate thật nếu chưa nhận packet qua kênh artifact của nhóm.
Replay xác minh rồi bỏ đúng core summary/disclaimer trước khi đưa candidate vào
worker; không đưa priority do core thêm vào guard kiểm lời model. Source chỉ là
citation chunks đã xuất trong packet, không thay việc chạy lại retrieval toàn corpus.
Công cụ dừng nếu prefix không khớp; không tự sửa candidate.

9 candidate replay: 3 reject (flow-3 protocol; flow-2 và replay-time-not-original
corpus), 6 qua guard. Giữ 2 no-source failure và 1 not_run trong roster 12.
Không chạy lại generation/no-source retrieval, không có điểm semantic/human.
Các báo cáo live và packet chấm không bị sửa. Run vẫn INCOMPLETE.

A review source/gold/denominator và khả năng reproduce; C review failure contract,
consumer giữ alert khi brief failure. R1/R2 chấm độc lập packet gốc, không dùng
kết quả guard làm điểm rubric. Task in_progress, chưa acceptance/release.

## Kiểm tra tại working tree bàn giao

`tests/llm`: 270 passed, 13 skipped. Metadata validator đạt; metadata unit suite
26 tests lỗi 28 errors/subtest errors do đường dẫn Windows trong synthetic loader.
Consumer suite có lỗi CLI encoding cp1252 tại test_cli_exit_codes (subprocess -I).
Không quy lỗi này cho guard, cũng không ghi toàn bộ consumer suite đạt.

Có thể tạo source ZIP từ commit bàn giao, không đóng gói workspace hoặc `.env`:

```sh
git archive --format=zip --output=artifacts/v0.3.0-D-offline-source.zip HEAD
```

ZIP chứa source Git, fixture tổng hợp, lockfile và hướng dẫn; không chứa packet
local/PDF/key. PR head/commit là mốc nguồn để reviewer dựng lại ZIP.
