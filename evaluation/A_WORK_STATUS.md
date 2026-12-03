# Công việc A / LongSei — cập nhật 01/12/2026

Base đã kiểm tra: main `83acdfa` (merge #67). Bảng gốc kiểm tại `d69c033749f0c6a3f98832ff5f966b571ec178ef`.
Các PR tích hợp #62/#10 đã merge; không có release được nghiệm thu.
Đây là chỉ mục tiến độ, không thay task manifest, acceptance hoặc peer review.

| Version / issue | Phần A đã có | Việc A tiếp theo / đầu vào còn chờ |
|---|---|---|
| v0.1 / #16 | Protocol, ZIP hashes, loader, replay, 18 boundary cases; #12 đã merge, #14 đã sửa và đóng | B xác nhận nhận đúng gói và review độc lập; giữ các receipt/approval chưa có là pending |
| v0.2 / #26 | Evaluator ML/ranking đầy đủ mẫu số, paired validation adapter và producer-consumer test; intake CLI mới | Nhận experiment/reports/CSV/validation IDs+GT có hash từ B; audit mọi seed; C export priority đầy đủ; thống nhất DEC01/04 |
| v0.3 / #30 | Reconciliation/latency HTTP, giữ alert khi LLM lỗi, retry/restart; audit worksheet chấm đôi mới | D cấp common source corpus và worker live/budget được duyệt; chạy cùng snapshot cuối của B/C/D; nhận review và phiếu R2 thật |
| v0.4 / #34 | Năm manifests proposed; source hashes, selection, N, denominator units, expected behavior và checker. Công cụ audit trùng/gần trùng dataset v2 (#76, chờ B review) | A cùng các owner xác nhận settings/protocol; chọn final membership mới không dùng lại dev/pilot như blind cohort; peer review trước freeze. Review ngưỡng prereg B-1 (#77) và D-1 (#78) trước khi B/D commit |
| v0.5 / #38 | ML/terminal/form evaluators và công cụ kiểm đầu vào, hướng dẫn tái chạy | Sau v0.4 freeze, chạy năm nhóm evidence thật: ML/ranking, retrieval/brief, user tasks, load, fault; chưa có participant/cohort/targets được khóa thì không chạy final |
| v0.6 / #42 | Fault fixtures và HTTP restart regression development có expected counts; không đưa fault vào detection metrics | Xác nhận scenario/load/hardware/drift reference với B/C/D, telemetry và alarm hooks; viết/chạy scenario catalog chính thức, lập impact record cho evidence reuse sau baseline v0.5 |
| v1.0 / #46 | Data handoff, checksum verifier, evaluator recipe và evidence index development; thêm pinned recipe runner chạy arithmetic/forms không cần dependency ngoài stdlib | Công cụ đang triển khai sớm, chưa có final acceptance. Sau final artifacts, hoàn tất release evidence index và nhờ người khác rerun độc lập; không tự điền tên người rerun hoặc đánh dấu OUTCOME/GUARDRAILS đạt |

## Việc đã giao cho B/D sau memo nghiên cứu 01/12/2026

Memo chọn B-1 (gộp alert theo signature) và D-1 (kiểm chứng claim–evidence) làm hướng chính. A không tự chạy thí nghiệm của B/D. A chỉ cấp công cụ, review ngưỡng (DEC04 A+B, DEC06 D+A) và về sau thêm metric vào evaluator nếu thí nghiệm go.

| Issue / PR | Người làm | Việc | A cần làm tiếp |
|---|---|---|---|
| #76 | A, B review | Công cụ `data/audit_near_duplicates.py` và spec 3 key (`exact43`, `strict`, `strict_noTTL`). 37 test data OK; chưa chạy trên dữ liệu thật | Trả lời review của B. Thêm key `medium` chỉ khi B chốt grouping spec |
| #77 | B (minh-lo) | Chạy audit trên gói v2 của B (report phải có `sanity: passed`); sửa 5 điểm trong prereg B-1; tách #75 khỏi #73 | Review ngưỡng go/no-go trước khi commit prereg. Nếu go: thêm AttackHandled@K và metric theo nhóm vào evaluator |
| #78 | D (HungND-flocus) | Chốt prereg D-1: đơn vị mẫu là case, người xác nhận cờ sai, người viết mutation mù, gom các PR D đang mở | Review ngưỡng. A có thể nhận viết 10 mutation mù (không xem code verifier) |

Lưu ý: dataset v2 đã chia theo nhóm 43 features, nên overlap đúng 43 features giữa các split và nhóm mâu thuẫn nhãn đều bằng 0 (`split_manifest.json`). Audit chỉ có ý nghĩa ở các key thô hơn.

## Cách nhận đầu vào và chạy tiếp

1. Gói B: `python -m evaluation.artifact_intake` trước,
   `python -m evaluation.paired_validation` sau. Lệnh/định dạng ở README cùng thư mục.
   PR #63 mới có baseline report; bảng Markdown không thay raw scores/membership.
2. Gói C/D: `tests/integration/run_v03_closure.py` đang kiểm development offline;
   nominal live và stage instrumentation cần producer thật. Không bật provider bằng
   key tình cờ có trên máy hoặc tái dùng budget live đã hết.
3. Worksheet D: `python -m evaluation.brief_reviews`; giữ full roster và cả
   missing/unresolved. Xác nhận riêng snapshot brief/corpus/rubric khớp worksheet.
   Không suy pass rubric từ điểm số hoặc ghi model judge là người chấm R2.
4. Cohorts: `python -m evaluation.cohort_plans --check-dir
   data/evaluation/v0.4.0-A-proposed`; integrity valid không nghĩa sẵn sàng freeze.

## Kết quả đọc đầu vào hiện có

- Worksheet lịch sử 12 ca: R1 có 12 form đã nộp, 5 form đủ điểm số và 42 cell
  unresolved trên 7 ca; R2 thiếu 72 cell, 0 form. Paired complete = 0/12.
  Đây là kiểm tra cấu trúc/attribution, chưa xác thực danh tính hoặc nguồn brief.
- Intake kiểm tại hai root được chỉ định trong handoff: thiếu experiment và ba
  metadata validation. Khi thiếu experiment chưa thể liệt kê đúng reports/scores.
  Không kết luận artifact không tồn tại trên máy khác hay kênh nhóm.
- Năm manifests development đều integrity valid nhưng blocked vì settings,
  decisions/review và user-task fixtures chưa bàn giao. N giữ riêng theo từng nhóm.

Evidence mới: `evaluation/reports/v0.4.0-A-input-readiness/`.
Không thay nhãn test, không chạy train/full benchmark/final test/provider và không
đổi spec, shared decisions hay release records thành accepted/frozen/released.
