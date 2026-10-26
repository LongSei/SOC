# Report Final và nguồn yêu cầu

Report Final đầy đủ ([PDF](SOC_Copilot_Final_Report.pdf) · [Word](SOC_Copilot_Final_Report.docx)) là bản report 58 trang, gồm đặc tả, 8 sơ đồ, metrics/rubric và kế hoạch tuần 4–10. Report và Team Spec được cập nhật đồng thời để giữ cùng nội dung. Bản Revised bổ sung phân biệt REQ–ASM–SPEC/CQ, chuỗi mục tiêu và bằng chứng, phương án triển khai, data contract, chất lượng dữ liệu và quy trình monitoring/phục hồi. Bốn workflow A–D có màu và điểm bàn giao rõ ràng; nguồn SVG/PNG nằm trong [thư mục sơ đồ](../diagrams/README.md).

“Final” là tên bản tài liệu để tham chiếu, không xác nhận sản phẩm đã triển khai hoặc vượt qua nghiệm thu. Kế hoạch và các quyết định chưa chốt trong tài liệu vẫn giữ nguyên trạng thái.

PDF được xuất từ cùng nội dung Word và có 58 trang A4. Dùng PDF để đọc trực tiếp, Word để chỉnh sửa. Khi thay đổi report, xuất lại PDF trong cùng PR để hai định dạng nhất quán.

## Cấu trúc đọc report

1. **Problem Formulation and Scope** — bài toán, người dùng, phạm vi và thuật ngữ.
2. **Requirements and Success Criteria** — mục tiêu, REQ/ASM/SPEC/FR/CQ, ràng buộc và đánh đổi.
3. **Architecture and Proposed Pipeline** — runtime, kiến trúc/deployment, boundary và workflow A → B → C → D.
4. **Data and Interface Contracts** — UNSW/replay, contracts/payload, semantics/time/repair và kiểm thử dữ liệu.
5. **Evaluation and Metrics** — năm nhóm metrics, baseline/protocol, rubric và thử người dùng.
6. **Reliability and Operations** — rủi ro, guardrails, monitoring và phản ứng/phục hồi.
7. **Implementation and Delivery Plan** — phân công, tuần 4–10, CI/CD, bàn giao và nghiệm thu.
8. **Open Decisions** — một bảng DEC01–08 và tham số cần khóa.

Số mục và số hình được đánh lại theo thứ tự đọc; mã REQ/ASM/SPEC/FR/CQ và metric giữ nguyên. Bản full phục vụ triển khai; không thay thế template năm mục của bản nộp W1.

## Các tài liệu liên quan

- [Bản Team Spec nguồn](SOC_Copilot_Team_Spec.docx) được giữ để đối chiếu. Hai file hiện có nội dung và checksum giống nhau; khi sửa report qua PR phải cập nhật đồng thời hoặc ghi rõ version thay thế, không để hai bản hiện hành mâu thuẫn.
- [Định nghĩa dự án đã chốt](approved-project-definition.txt) là nội dung người dùng cung cấp là bản đã thống nhất với trợ giảng và giảng viên. Các đề xuất triển khai không tự trở thành yêu cầu được giảng viên duyệt.

Nếu có bất đồng, đối chiếu nguồn đã chốt và cập nhật decision/spec qua review. Các task/spec YAML vẫn là nơi theo dõi triển khai theo version. Bản Revised là tài liệu thiết kế để review; các điều khoản mới chưa tự được chuyển thành executable schema, tests hoặc acceptance đã duyệt. Catalog contract và các quyết định còn mở giữ nguyên trạng thái; cần cập nhật hồ sơ version và mapping khi nhóm chốt triển khai.
