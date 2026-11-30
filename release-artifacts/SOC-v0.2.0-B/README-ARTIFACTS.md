# Gói báo cáo tổng hợp benchmark SOC v0.2.0-B

Run ID: `20261123T051412018264Z`

## Phạm vi

Gói này chỉ phát hành báo cáo tổng hợp và tài liệu phục vụ review:

- Báo cáo tổng hợp Baseline.
- Đính chính benchmark.
- Mô tả phạm vi bằng chứng.
- Thông tin revision nguồn.
- Danh sách checksum SHA256.

## Những nội dung không phát hành

- Sáu tệp CSV điểm dự đoán theo seed.
- Model bundle và preprocessor theo seed.
- Metadata và training receipt chi tiết.
- Báo cáo và comparison JSON theo từng seed.
- Experiment JSON chi tiết.
- Dữ liệu UNSW-NB15 gốc hoặc tệp ZIP dữ liệu.

Các tạo tác chi tiết được giữ trong bản sao lưu cục bộ, không đưa vào PR này.

## Kết luận

Kết quả được tổng hợp từ ba seed 42, 43 và 44 trên cùng cohort Validation.

Tập Test cuối cùng chưa được sử dụng. DEC04 và phê duyệt production vẫn đang chờ xử lý.