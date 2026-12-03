# Gói review Role D — candidate offline 01/12/2026

**INCOMPLETE / in_progress, chưa release.** Bắt đầu tại [CURRENT_STATUS.md](CURRENT_STATUS.md)
và [ARTIFACT_TRANSFER.md](ARTIFACT_TRANSFER.md). Reviewer C, A cho source/gold/metrics.

## Candidate

Giữ guards Flash Lite #67–#71, tích hợp monitoring #58, inventory #59 và counts/auth
smoke #66. Rubric/protocol #55 được sửa thành đề xuất v2 chờ xác nhận A/C.
Spec/policy/decisions không bị tự khóa. Chunking/search không tuning mới.

Inventory `artifact-manifest.json` format2 hash text sau chuẩn CRLF→LF;
không normalize PDF/corpus/packet hashes. Kiểm bằng lệnh từ root:

```powershell
python -X utf8 -m llm.handoff_bundle verify --manifest llm/handoff/v1.0.0/artifact-manifest.json
python -X utf8 -m pytest tests/llm tests/app -q -p no:cacheprovider -p tests.llm.offline_network_guard
```

Inventory integrity không chứng minh semantic quality, license hoặc human review.
Gallery và verification trước 01/12 là evidence lịch sử đúng source/run của nó.
Correction v6/v7 và no-source/critical errors ở `llm/reports/v0.5.0-D-evaluation/README.md`.
Model live đã chạy gemini-3.5-flash-lite, ngân sách **0**, không gọi thêm provider.

## Cài và tái lập

Dùng venv riêng Python 3.10+ (đã kiểm Windows/Python 3.12), version pins ở
`prototype/requirements.lock.txt` và `llm/requirements-corpus.txt`. Evidence cài mới
42/42 pins/source sạch thuộc source `1bf473a`; không tự gán tests đó cho candidate mới.
Lệnh chi tiết: `llm/reports/v0.3.0-D-lock-reproduce-20261130/README.md`.

Raw source/build/packet không phân phối trong Git; hướng dẫn quyền, snapshot/hash,
rebuild và receipt tại ARTIFACT_TRANSFER.md. Clone không có artifact vẫn kiểm synthetic
fixtures/replay; actual retrieval/brief reproduction cần exact artifact đã pin.
Metadata unit Windows path và full-app CLI encoding là giới hạn riêng A/C,
không sửa ngoài D để làm suite xanh.

## Hợp tác C và nghiệm thu

C là writer duy nhất: ingestion→ML/policy→alert/job→D BriefResult→callback→UI.
Backend C hiện đã có auth/queue trên main; dùng `deployment/RUNBOOK.md` và
`app/backend/services/brief_worker.py` của cùng checkout. D không thay backend.
C cần nối budget/sink thật và đo queue/callback/end-to-end dưới tải đã thống nhất.
Harness `llm.demo`/HTTP stub/fault tests không thay live integration, lease/restart,
clean deployment hoặc final quality gates.

Rubric axes không phải metrics L01–L06. U03 là số câu có căn cứ đúng trên tổng câu
được giao cần bằng chứng; satisfaction questionnaire chỉ là phần phụ. D+C/A cần chốt
protocol/targets, R1/R2 cần chấm packet Flash Lite độc lập rồi đối soát; user study
cần người thật. Thiếu nguồn/người/ngân sách/approval giữ missing/blocked, không tạo điểm giả.

Handoff mới: `handoffs/v1.0.0/v1.0.0-D-offline-reconciliation-20261201.md`.
Chưa chứng minh hiệu quả SOC, zero-day hoặc remediation; không coi score là thiệt hại.
