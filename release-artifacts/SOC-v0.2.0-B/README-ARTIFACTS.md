# Tạo tác benchmark SOC v0.2.0-B

- Run ID: `20261123T051412018264Z`.

Gói này chứa:
- Bundle Baseline và Candidate cho các seed `42`, `43`, `44`.
- Manifest, metadata và training receipt của từng mô hình.
- Báo cáo Validation và CSV điểm dự đoán.
- Báo cáo so sánh ghép cặp theo từng seed.
- Metadata thí nghiệm và tài liệu đính chính benchmark.
- Báo cáo tổng hợp Baseline.

Các dự đoán và báo cáo đánh giá trong gói đều tham chiếu tập Validation. Tập Test cuối cùng không được sử dụng. Không có threshold production hoặc mô hình thắng chính thức nào được tuyên bố trong các artifact máy sinh ra.

Các tệp dữ liệu bộ dữ liệu và môi trường Python không được đóng gói trong thư mục này. Tham khảo hướng dẫn của repository để tái tạo dữ liệu và môi trường.

## Phạm vi tệp dự đoán

Gói phát hành không bao gồm sáu tệp CSV điểm dự đoán theo từng seed. Các tệp này được giữ trong bản sao lưu cục bộ ngoài repository.

Gói vẫn giữ nguyên báo cáo tổng hợp, báo cáo so sánh theo seed, manifest, metadata, training receipt, model bundle và các bằng chứng kiểm tra liên quan.

Các kết quả chi tiết được trình bày thông qua báo cáo và comparison JSON. Sáu CSV không thuộc phạm vi phát hành của gói bằng chứng này.
