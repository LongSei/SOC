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
