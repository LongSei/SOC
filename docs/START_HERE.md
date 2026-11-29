# Bắt đầu làm SOC Copilot

Mục tiêu là prototype end-to-end trên UNSW-NB15, không cần SOC hoặc chuyên gia. ML/ranking dùng nhãn; brief chấm dữ kiện và playbook; user tasks cần người thử. Các version đang là kế hoạch chưa nghiệm thu.

## Thứ tự đọc

1. README ở root: sản phẩm và phạm vi.
2. docs/architecture.md: A–D và state ownership.
3. versions/v0.1.0/spec.yaml: mốc tuần 4.
4. versions/v0.1.0/implementation/tasks.yaml và A.md/B.md/C.md/D.md của mình.
5. docs/evaluation.md và docs/decisions.yaml.

## Việc đầu tiên

Gán tên A–D và reviewer; kiểm tra protocol/playbook đã nhận; chọn stack. Cả nhóm chốt contract types/errors, chuẩn bị valid/invalid fixtures trước khi ghép. Mỗi editor làm phần mình bằng mock để không chờ model/LLM hoàn tất. Nhận task trong implementation/tasks.yaml và dùng docs/WEEK4_BACKLOG.md để chia nhỏ; không cần mở Issues. Một người nhận mỗi task, một reviewer độc lập. Đọc AGENTS.md trước khi giao agent triển khai.

## Môi trường và lệnh chạy

Code prototype, backend/UI và CI Python/UI đã có trên main. Xem
[prototype/README.md](../prototype/README.md),
[deployment/RUNBOOK.md](../deployment/RUNBOOK.md) và
[evaluation/README.md](../evaluation/README.md) để chạy đúng component/mode.
Dependency CI pin tại `prototype/requirements.lock.txt` và
`llm/requirements-corpus.txt`; browser tests opt-in có hướng dẫn riêng trong tests.
Không cần gọi provider để kiểm evaluator/metadata. Build/CI xanh không thay
artifact ML, corpus/playbook chung, live integration và chấm đôi cần cho nghiệm thu.

## Luồng bàn giao

Schema + fixture → adapter/unit test → PR + consumer test → review → integration smoke → evidence. Cuối tuần demo luồng mock; chưa đạt ghi rõ lỗi và người xử lý, không gắn tag release đạt.

## Branch và bàn giao

Dùng branch ngắn theo version/task, push lên branch riêng và bàn giao PR có task ID. Agent không tự push main hoặc merge. Khi chờ review giữ in_progress; done chỉ sau merge và đủ acceptance. Handoff riêng tại handoffs/<version>/<task-id>-<slug>.md; quy trình chi tiết trong AGENTS.md và CONTRIBUTING.md.
