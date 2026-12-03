# B – P0 bundle bàn giao cho C (bản tích hợp thử)

## Mục đích

Hai ZIP dưới đây được chuẩn bị để C kiểm tra tích hợp/serving và để A rà soát.
Đây **không phải phê duyệt production** và không thay thế bundle hiện tại trong
`ml/bundle/`.

- Candidate seed 42: `v0.2.0-candidate-seed-42`
- Baseline seed 43: `v0.2.0-baseline-seed-43` (đối chứng)

Cần giải quyết DEC04 và có xác nhận của A trước khi thay bundle production.

## So sánh Validation ở ngưỡng tham chiếu 0,5

| Cấu hình | Precision | Recall | F1 | AP | PR-AUC | FPR |
|---|---:|---:|---:|---:|---:|---:|
| Candidate seed 42 | 0.779770 | 0.999599 | 0.876105 | 0.987471 | 0.987470 | 1.4354% |
| Baseline seed 43 | 0.781704 | 0.999097 | 0.877131 | 0.987234 | 0.987238 | 1.4185% |

Candidate seed 42 có AP/PR-AUC cao nhất trong sáu cấu hình, nhưng Precision,
F1 và FPR kém baseline seed 43. Đây là đề xuất để tích hợp thử, không phải kết
luận candidate thắng tổng thể.

## Lớp hiếm trên Validation

Kết quả tại ngưỡng 0,5 giống nhau ở cả sáu cấu hình:

- Shellcode: 122/122, Recall 100%, Wilson 95% [96.95%, 100%].
- Worms: 24/24, Recall 100%, Wilson 95% [86.20%, 100%].

## Test score exports cho A

Commit: `a8311ca85b43c6cc9e36bd1bd970383da58c2428`

Đã xác minh cả sáu file đều có 205,942 dòng và checksum đúng:

| File | SHA-256 |
|---|---|
| baseline seed 42 | `169a04a53ee89d688af62d4bd47d3aad1d3385331ca6e1eba8ad1dd7928138db` |
| baseline seed 43 | `84b627a204880e12d57182f5e231b590fe0738eb426b1f40d5757516b78db473` |
| baseline seed 44 | `a51a2bd93af8a04a09e57239b271a9a1aea484afad1d47b820f988fe33bb3578` |
| candidate seed 42 | `2b049da068b03651878cdb65aa1075077a734ea70d5c0fac24973a8a1c8ce863` |
| candidate seed 43 | `9e5860799b8b449c1ce568bbe1b7e8f9f80f24417ea9f9f31c15e8897d91e452` |
| candidate seed 44 | `25417fb22cd7be0ed75e9cf2b3311bb11caf7266c5492fabc04a3fc7115aba62` |

A thực hiện evaluator độc lập trên Test labels để lập Precision, Recall, F1, AP,
PR-AUC, FPR, confusion matrix, Wilson CI và so sánh baseline. B không đọc Test
labels và không tính metric Test trong quá trình chuẩn bị gói này.

## Provenance và giới hạn

- Training receipt lịch sử ghi commit `33a166ca6231a9dca85b2e79c0f32d0291c7cd51` và `working_tree_status=dirty`.
- Các hash mã nguồn được đối chiếu ở cấp file tới những commit khác nhau; không
  có một commit chung được xác lập. Chi tiết ở `source-provenance.json`.
- Split manifest lịch sử có hash `92249537...`, không khớp canonical LF hoặc
  CRLF. Đây là caveat metadata; không sửa receipt lịch sử để che sai khác.
- ZIP khôi phục đúng CRLF bytes cho `metadata.json` và `training_receipt.json`
  theo checksum trong bundle manifest. ZIP đã được mở lại và kiểm tra từng hash.

## Cách dùng

C tải ZIP tương ứng, giải nén vào một thư mục thử nghiệm riêng, rồi chạy adapter
và batch/serving parity test. Không giải nén đè vào `ml/bundle/`. Báo lại B/A
kết quả load bundle, schema 43 features, score precision và parity.

Không dùng kết quả Test để chọn seed hoặc thay đổi policy sau khi đã chạy evaluator.
