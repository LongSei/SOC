# v1.0.0-A: dịch theo thời gian giữa hai đợt ghi UNSW-NB15

- Protocol: `data/protocols/temporal-shift.v1.json`, khai báo và commit trước khi chạy (commit `2262fb8`).
- Công cụ: `evaluation/temporal_shift.py`, test `tests/evaluation/test_temporal_shift.py` (10 test, chạy lại trên máy thuê trước khi chạy thật).
- Chạy: máy thuê Vast (CPU), 2026-12-09. Dataset v2 dựng lại từ raw Kaggle, 12/12 artifact khớp hash trong `data/reports/unsw-nb15-dataset-v2/split_manifest.json` (`rebuild-hash-check.json`). Thời gian và chi phí ở `run-log.txt`.
- Không mở test split. Không commit model hay điểm từng dòng.
- `dataset_manifest_sha256` trong `temporal-shift.json` là hash của `split_manifest.json` do lần dựng lại sinh ra. File này có trường thời điểm nên khác hash của bản đã commit; dữ liệu được đối chiếu bằng hash 12 artifact.

## Kết quả theo luật khai báo trước

**Verdict: `degrades`.** Ở cả hai hướng, FPR trên đợt còn lại vượt 0,0025:

| Hướng | Recall đợt khác | FPR đợt khác | Ngưỡng (chọn trên V_A cùng đợt) | Ngưỡng cần để đạt recall 0,995 trên đợt khác |
|---|---:|---:|---:|---:|
| Train P1 (22/01) → chạy trên P2 (17-18/02) | 98,31% [98,01; 98,56] | 2,301% | 0,828 | 0,426 |
| Train P2 → chạy trên P1 | 99,71% [99,26; 99,89] | 0,331% | 0,644 | 0,666 |

Chi tiết từng tập, AP, recall theo loại tấn công và PSI nằm ở `summary.md` và `temporal-shift.json`.

## Đọc kết quả

1. **Hướng P1 → P2 có dịch thật ở recall.**
   - Recall giảm từ 99,58% (V_B cùng đợt) xuống 98,31% trên P2; AP giảm từ 0,986 xuống 0,972.
   - Backdoor và Fuzzers giảm còn 95,0%; DoS còn 97,2%.
   - Ngưỡng chọn trên P1 (0,828) quá cao cho P2: muốn giữ recall 0,995 trên P2 phải hạ xuống 0,426.
   - Kết luận: ngưỡng chọn trên một đợt không mang sang được đợt khác.
2. **FPR vượt 0,0025 phần lớn do bản thân đợt P2 khó hơn, không chỉ do dịch.**
   - Ngay cả model train trên chính P2 cũng có FPR 2,25% trên V_B P2.
   - Bundle hiện tại (train trên cả hai đợt, t_R) có FPR 2,51% trên V_B P2, so với 0,32% trên V_B P1.
   - Train P1 rồi chạy trên P2 ra FPR 2,30%, gần như bằng mức của model train trên P2.
   - Vì vậy phần "degrades" do FPR ở hướng P1 → P2 chủ yếu phản ánh độ khó của P2.
3. **Hướng P2 → P1 gần như giữ được.** Recall 99,71%, FPR 0,33%, so với FPR 0,24% khi train và chạy trong cùng P1.
4. **Ba cột FTP/HTTP là khác biệt lớn nhất giữa hai đợt** (PSI 10-13): `is_ftp_login`, `ct_ftp_cmd`, `ct_flw_http_mthd`.
   - Khớp với kiểm mã hóa ô trống (#115): P2 để trống, P1 ghi 0.
   - Model có thể học dấu vết của cách ghi dữ liệu thay vì hành vi.
   - Đây là rủi ro khi triển khai trên luồng có cách ghi khác.
5. **Hai đợt mất cân bằng mạnh**: P1 có 1,4% attack trong train, P2 có 8,2%. Một phần chênh lệch ngưỡng đến từ khác biệt tỷ lệ này.

## Giới hạn

- Luật quyết định so FPR với 0,0025, nhưng trong DEC04 mức 0,0025 là giới hạn FPR tại t_H (tầng High), không phải tại ngưỡng recall 0,995. Luật đã khai báo như vậy nên verdict giữ nguyên. Nếu so theo đúng ý DEC04 thì phải chọn thêm t_H cho từng arm; protocol này không làm việc đó.
- Ngưỡng chọn theo recall >= 0,995 trên V_A. DEC04 thực tế chọn t_R theo recall 0,998 trên V_A cho từng seed rồi xác nhận 0,995 trên V_B. Hai cách gần nhau nhưng không trùng.
- Chỉ có hai đợt ghi và một seed (42). Không có khoảng tin cậy cho chênh lệch giữa các arm, chỉ có Wilson cho từng tỷ lệ.
- Worms và Shellcode ở P1 có rất ít mẫu (3 và 16); recall 100% của chúng không có nghĩa thống kê.

## Đề xuất cho B (không đổi model hay ngưỡng trong PR này)

- Tách đợt khi đánh giá: báo recall/FPR riêng cho P1 và P2 cạnh số gộp, vì số gộp che FPR 2,5% của P2.
- Thử bỏ, hoặc mã hóa lại đồng nhất, ba cột FTP/HTTP, rồi đo lại hướng P1 → P2.
- Monitor online (#121) nên có cảnh báo riêng cho tỷ lệ ô trống của ba cột này. Monitor v1 đã đo tỷ lệ này; ngưỡng cảnh báo cần chốt.
