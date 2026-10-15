# Kết quả rà soát bộ hồ sơ

Trạng thái: sẵn sàng để nhóm review và dùng làm bộ hồ sơ khởi tạo repo. Chưa đủ điều kiện freeze, chưa triển khai hoặc nghiệm thu sản phẩm.

## Các điểm đã sửa

| Vấn đề | Điều chỉnh |
|---|---|
| README chỉ nói versioning | Thêm README project, START_HERE, architecture, evaluation, decision log và backlog tuần 4 |
| Implementation chủ yếu là văn bản | Mỗi version có tasks.yaml chứa owner/reviewer, deliverables, owned paths, mock, dependencies và acceptance IDs |
| Nghiệm thu gộp theo người | Thêm integration gate riêng; từ v0.5.0 có 5 nhóm metrics riêng |
| Target chưa chốt quá muộn | Yêu cầu chốt trước freeze v0.4.0, trước benchmark tuần 8 |
| Shared files thay đổi có thể đổi ý nghĩa spec cũ | Snapshot trước freeze và pin policy/ownership/catalog/docs/tasks/implementation |
| Có thể dùng N/A cho trường release cốt lõi | Commit, review, environment và core digests luôn bắt buộc; N/A artifact theo stage |
| Evidence chỉ là chuỗi | Kiểm tra file, SHA256, commit liên quan; reviewer khác author |
| Dễ tưởng CI xanh là sản phẩm đạt | Nêu rõ checker metadata khác schema/product tests, benchmark và human review |

## Kiểm tra đã thực hiện

Toàn bộ YAML của package được parse; cross-references, version chain, ownership, bốn implementation và task links được kiểm tra. Có 20 kiểm thử metadata, gồm hồ sơ đề xuất hợp lệ, release metadata giả lập hợp lệ, cùng các ca lỗi thiếu thành viên/criteria, overlap, path ngoài package, thiếu metric gate, protocol chưa chốt, N/A sai, evidence sai hash/commit, reviewer trùng, frozen references đổi và task chưa gán tên. Các ca test đều đạt kỳ vọng. Release giả lập chỉ nằm trong thư mục tạm của tests; không phải release sản phẩm.

Kiểm tra metadata không xác minh commit tồn tại trên Git remote, không chứng minh report đúng nội dung, không chạy application code và không chấm chất lượng ML/LLM. Tests dùng loader JSON cho fixtures giả lập (JSON là cú pháp YAML hợp lệ); YAML package được kiểm tra riêng. CLI PyYAML cần dependency tooling khi đưa vào CI.

## Còn cần nhóm xác nhận

Tên thật A–D và thời gian làm; stack; dataset/split/features protocol chung; playbook/query chung; targets/load/budget; rubric/cỡ mẫu/user tasks; executable contract schemas/fixtures và mocks. Các mục vẫn để mở, không tự xem là đã duyệt.

Chưa upload lên GitHub, chưa tạo Issues và chưa cài workflow/branch protection. Các Issue/PR templates là hồ sơ sẵn để dùng.
