# SOC Copilot

Prototype hỗ trợ phát hiện và ưu tiên network-flow events, tạo Incident Brief/Investigation Checklist theo playbook và cho người thử xem xét bằng chứng. Dữ liệu chính là UNSW-NB15; không capture traffic thật hoặc tự remediation.

**Trạng thái:** hồ sơ triển khai đề xuất, chưa có application code trong gói này. Nhóm đang ở tuần 4; tập trung v0.1.0. Các mốc v0.2.0–v1.0.0 là kế hoạch, chưa release. Repo đã có bộ hồ sơ khởi tạo; công việc theo dõi bằng task manifest và PR, không bắt buộc Issues.

## Bắt đầu

- Report Final đầy đủ: [PDF](docs/reference/SOC_Copilot_Final_Report.pdf) · [Word](docs/reference/SOC_Copilot_Final_Report.docx)

- [Hướng dẫn bắt đầu](docs/START_HERE.md)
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

Chưa chốt: tên A–D, stack, protocol/features/playbook chung, targets/cỡ mẫu/tải và nguồn lực thực tế. Chốt các mục này theo decision log; không tự coi cấu hình tạm là chuẩn chung.

- [Kết quả rà soát và phần còn mở](docs/REVIEW.md)
