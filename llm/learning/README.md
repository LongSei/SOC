# Giáo trình chuyên sâu Role D — SOC Copilot

Ngày biên soạn: 01/12/2026. Dành cho HungND-flocus/Role D; phối hợp A evaluator và C application. Tham chiếu code nền `b309f6d3143bb9667bd1d34b94c8c235593c45cf`, candidate PR #74. Đây là giáo trình học, không thay spec, frozen protocol, report hoặc acceptance.

## 1. Bạn sẽ làm được gì?

Sau khóa học, bạn cần tự giải thích và thực hiện được một vòng: hiểu yêu cầu → xác định dữ kiện được phép dùng → tìm nguồn → tạo output → kiểm lỗi → đo chất lượng → tái hiện → bàn giao. Khi chưa đủ bằng chứng, chỉ ra chính xác phần chưa biết, cách kiểm và owner cần phối hợp.

“Thành thạo” không phải thuộc mọi API. Đó là biết tìm đúng code, dự đoán hành vi, thiết kế phép thử có đối chứng và giới hạn kết luận theo evidence.

## 2. Kết quả rà soát tài liệu trước khi bổ sung

Repo có README, corpus runbook, implementation plans, tests và handoffs; chưa có giáo trình riêng theo prerequisite. Các tài liệu cũ phục vụ lịch sử triển khai nên có nhiều model, nhánh, số liệu và cấu hình ở các thời điểm khác nhau.

| Khoảng trống học tập | Bổ sung trong giáo trình |
|---|---|
| Thiếu nền tảng network-flow và kiến thức về bằng chứng | Chương 1: ontology, units, leakage, suy luận |
| Thiếu đường đọc Python/contracts xuyên A/B/C/D | Chương 1 và lab trace |
| Có code BM25 nhưng thiếu cách tính, giải thích lỗi | Chương 2: công thức, ví dụ và trade-offs |
| Có prompt/guards nhưng chưa giải thích LLM và giới hạn | Chương 3: probability, context, trust boundaries |
| Có runbook nhưng thiếu mô hình failure/concurrency | Chương 4: deadline, retry, queue và idempotency |
| Có metrics nhưng dễ nhầm đo cái gì/chứng minh cái gì | Chương 5: rubric, denominators, experiment design |
| Thiếu bài tập tăng dần và tiêu chí qua bài | Chương 6: lab offline và evidence template |
| Thiếu luyện bảo vệ, incident reasoning và capstone | Chương 7: câu hỏi, mẫu trả lời, bài tốt nghiệp |

Giáo trình này bổ sung lớp học dựa trên code hiện hành; giữ nguyên tài liệu lịch sử. Chủ đề nâng cao được đánh dấu là thí nghiệm học tập, không tự trở thành yêu cầu sản phẩm.

## 3. Flow học bắt buộc

```mermaid
flowchart TD
  A[Chẩn đoán nền tảng] --> B[1. Dữ liệu - Python - contracts]
  B --> G1{Gate 1: trace đúng một case}
  G1 -->|Chưa đạt| B
  G1 -->|Đạt| C[2. Corpus và retrieval]
  C --> D[3. Generation và validation]
  D --> G2{Gate 2: phân loại và tái hiện lỗi}
  G2 -->|Chưa đạt| C
  G2 -->|Đạt| E[4. Reliability và C integration]
  E --> F[5. Evaluation và thiết kế thí nghiệm]
  F --> G3{Gate 3: bảo vệ report có mẫu số}
  G3 -->|Chưa đạt| F
  G3 -->|Đạt| H[6. Lab tổng hợp]
  H --> I[7. Capstone và vấn đáp]
  I --> J[Peer review - bổ sung phần yếu]
```

Flow debug trong mọi chương: **triệu chứng → hypothesis → evidence cần thu → phép thử phân biệt → kết quả → giới hạn → bước sửa**. Không bắt đầu bằng thay model hoặc thêm framework.

## 4. Chương và đầu ra

| Chương | Nội dung | Đầu ra phải tự làm |
|---|---|---|
| [1. Nền tảng và contracts](01-foundations-contracts.md) | Network, Python, HTTP, data semantics và ownership | Sơ đồ trace; bảng fact/unknown; invalid-input probes |
| [2. Corpus và retrieval](02-corpus-retrieval.md) | Extraction, chunking, BM25, dense/hybrid và abstention | Tính tay ranking; error analysis; proposal có đối chứng |
| [3. LLM và validation](03-generation-validation.md) | Token/probability/context, prompt, schema, grounding, injection | Payload map; bộ output đúng/sai; phân tích guard limits |
| [4. Vận hành và tích hợp](04-reliability-integration.md) | Deadline, retry, queue, callback, telemetry, UI và budgets | Timeline lỗi; state matrix; fault-drill report |
| [5. Evaluation sâu](05-evaluation-research.md) | L01–L06, rubric, causal claims, uncertainty và user study | Phiếu giả lập, metrics report, experiment proposal |
| [6. Lab offline](06-offline-labs.md) | Các bài thực hành theo gate | Workbook/evidence cá nhân, không gọi provider |
| [7. Bảo vệ và capstone](07-defense-capstone.md) | Câu hỏi, đáp án khung, incident và project tổng hợp | Demo giải thích, report và peer review |

Nguồn ngoài và thuật ngữ nằm trong chương liên quan/chương 7. Nguồn ngoài bổ trợ nguyên lý; spec repo quyết định acceptance dự án. Không áp mặc định tài liệu thư viện mới vào môi trường đã khóa.

## 5. Lịch học gợi ý theo năng lực

Đây là ước lượng lập kế hoạch học, không phải lịch dự án hoặc cam kết thành thạo.

| Chặng | Buổi học sâu gợi ý | Điều kiện chuyển chặng |
|---|---:|---|
| Nền tảng | 6–10 | Giải thích đúng dữ liệu, trace và ownership không cần đọc sẵn |
| Retrieval | 6–10 | Tính BM25 ví dụ; chẩn đoán miss/spurious hit; phân biệt no-answer |
| Generation | 6–10 | Theo dấu payload→output→guard; hiểu false positive/negative |
| Reliability | 5–8 | Giải thích duplicate/late/timeout và boundary thời gian |
| Evaluation | 8–12 | Tự chấm, tổng hợp và bảo vệ denominator/protocol |
| Capstone | 6–10 | Tái hiện offline và bàn giao người khác chạy được |

Một buổi 60–120 phút: 10 phút nhớ lại không nhìn tài liệu; 25 phút học/đọc code; 35–60 phút thực hành; 10–20 phút viết điều đã biết/chưa biết. Nếu Python yếu, bổ sung thời gian trước khi học phần concurrency.

## 6. Cách ghi workbook

Giữ ghi chép và output mới dưới `artifacts/learning-role-d/<run-id>/`, không commit runtime logs, packet, PDF hoặc dữ liệu cá nhân. Mỗi bài ghi:

```text
Bài / ngày / source commit:
Câu hỏi và dự đoán trước khi chạy:
Input/config/fixture và hash:
Lệnh thực tế / môi trường / exit:
Observed vs expected:
Giải thích dựa trên code:
Bằng chứng nào chưa có:
Bài học và câu hỏi còn mở:
```

Các ví dụ tính tay là synthetic, không là benchmark. Hoàn thành bài học không tự nhận là người chấm R1/R2, không tạo human approval và không đổi task sang done.

## 7. Đánh giá bản thân

Mỗi chủ đề tự chấm 0–4: 0 chưa biết; 1 nhắc lại định nghĩa; 2 giải thích ví dụ; 3 tái hiện/chẩn đoán được; 4 thiết kế đối chứng, nêu giới hạn và hướng dẫn người khác.

Gate học yêu cầu các năng lực cốt lõi đạt ít nhất mức 3; reviewer kiểm bài tập và hỏi biến thể chưa gặp. Đây là tiêu chí học đề xuất, không phải target sản phẩm.

Ưu tiên correctness/leakage/state/denominator trước tối ưu tốc độ hoặc công nghệ nâng cao. Không cần học hết fine-tuning/vector database/agent orchestration để làm tốt candidate hiện tại.

## 8. Trạng thái dự án cần nhớ

Đọc [CURRENT_STATUS](../handoff/v1.0.0/CURRENT_STATUS.md) trước làm bài dùng artifact thật. Candidate đang INCOMPLETE/in_progress, provider budget 0; packet Flash Lite vẫn chờ chấm đôi. Không dùng lệnh live trong tài liệu lịch sử để học thử. Lab synthetic không cần API key.

Các chương là tài liệu học; source modules và tests tồn tại không đồng nghĩa mọi lab/mọi thí nghiệm nâng cao đã được thực hiện. Kết quả kiểm tra tài liệu được bàn giao riêng qua PR.
