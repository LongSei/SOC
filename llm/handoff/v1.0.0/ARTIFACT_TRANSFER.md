# Nhận nguồn và packet để review độc lập

Không có chứng cứ A/C đã nhận artifact chỉ vì file tồn tại trên máy D.
Không tự gửi file hoặc request review thay người dùng. Dùng kênh artifact nhóm
cho phép; raw PDF/build không được publish trong Git khi rights chưa xác nhận.

## Source package

1. Người cung cấp kiểm `llm/corpus/source-rights.v1.json` và quyền phân phối
   từng nguồn. CISA TLP:WHITE không thay copyright clearance; không tự upload.
2. Người nhận lấy exact PDF snapshots hợp lệ theo `llm/corpus/sources.reviewed.v1.json`.
   URL hiện tại/file khác hash không thay snapshot đã pin; tải khác hash cần version/review mới.
3. Kiểm raw SHA256 với `python -X utf8 -m llm.audit_sources --verify-files --output artifacts/reviewer-new/source-inventory.json`.
4. Cài dependency vào venv riêng từ `prototype/requirements.lock.txt` và
   `llm/requirements-corpus.txt`; hướng dẫn fresh install tại
   `llm/reports/v0.3.0-D-lock-reproduce-20261130/README.md`. Không cần Gemini key.
5. Rebuild vào output mới bằng `python -X utf8 -m llm.corpus_build --manifest llm/corpus/sources.reviewed.v1.json --output-dir artifacts/reviewer-new/build --max-words 400 --overlap-words 60`.
6. Đối chiếu corpus/index/profile pins trước khi đưa vào đường dẫn runtime.
   Không ghi đè build cũ hoặc đổi profile cho khớp artifact khác.
7. Chạy compare/audit theo `llm/reports/v0.3.0-D-retrieval-closure-20261130/README.md`.
   Bộ dev đã quan sát, baseline generic cũng hit10/10; chưa chứng minh event-specific relevance.

Nếu chưa có quyền/exact snapshots: clone source vẫn kiểm synthetic fixtures/replay,
nhưng actual corpus reproduction giữ missing, không báo đã tái lập.

## Packet R1/R2

Material `artifacts/issue33-flash-lite-20261130/combined-human-review/` gồm manifest,
review-material.json và human-reviews.csv. Hash pin trong verification của review-packet.
Chỉ chia sẻ material/input/output/sources đã kiểm secrets theo quyền nhóm; không kèm
.env, key, DB, raw prompt/log/user PII hoặc venv. Mỗi người có form riêng không đọc điểm nhau.
Giữ form trống gốc nguyên hash; phiếu đã chấm lưu tên mới, không ghi đè packet.

Người nhận tự ghi receipt: role/tên, ngày nhận, code full SHA, file hashes,
quyền truy cập, commands/actual results, findings và verdict. Để trống tên/ngày/
approval khi chưa có người nhận/review. Adjudication ghi receipt riêng sau cả hai phiếu.

## Receipt template (chưa có người điền)

```json
{
  "task_id": "v1.0.0-D",
  "recipient_role": null,
  "recipient_name": null,
  "received_at": null,
  "source_commit": null,
  "artifact_hashes": {},
  "commands_and_results": [],
  "findings": [],
  "verdict": null
}
```

## Chuẩn bị phiếu riêng từ packet đã nhận

Dùng `python -X utf8 -m llm.review_workspace audit` trong venv D trước giao R1/R2.
Sau đó tạo output mới bằng lệnh trên một dòng:

```powershell
python -X utf8 -m llm.review_workspace prepare --output-dir artifacts/reviewer-new-workspace
```

Không sao chép raw input/output/PDF/key vào workspace; reviewer vẫn cần quyền đọc
packet gốc. Tên/ngày/điểm/independence để trống/null, người nhận tự điền.
Xem `llm/evaluation/REVIEW_WORKFLOW.md`. Đây là chuẩn bị chấm, không là evidence
đã chuyển giao, đã có người chấm hoặc đã human review.
