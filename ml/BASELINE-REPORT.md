# Báo cáo mô hình Baseline và so sánh ghép cặp – SOC v0.2.0-B

> **TRẠNG THÁI: TÀI LIỆU LỊCH SỬ — ĐÃ ĐƯỢC DEC04 THAY THẾ CHO QUYẾT ĐỊNH ML HIỆN HÀNH.**
>
> Tài liệu này lưu lại kết quả Validation của thí nghiệm v0.2.0-B nhằm phục vụ truy xuất lịch sử. Các đề xuất lựa chọn Candidate/threshold trong tài liệu này đã bị DEC04 và protocol final-ML hiện hành thay thế; không dùng nội dung cũ để chọn bundle/seed, đặt threshold/ranking policy hoặc phê duyệt production. DEC04 cùng protocol đã đóng băng là nguồn chuẩn hiện hành. Tài liệu lịch sử này không thay thế kết quả đánh giá Test chính thức.

## 1. Tổng quan

Báo cáo này ghi nhận kết quả Baseline của hệ thống SOC v0.2.0 và phần so sánh ghép cặp Baseline–Candidate trên Validation. Mục tiêu là xây dựng mốc tham chiếu có thể tái lập cho phát hiện xâm nhập mạng bằng bộ dữ liệu UNSW-NB15 v2.

Thí nghiệm sử dụng ba seed `42`, `43` và `44`. Các lần chạy dùng chung cohort Validation; do đó, đây là ba lần huấn luyện/đánh giá với seed khác nhau trên cùng tập Validation, không phải ba cohort độc lập.

## 2. Dữ liệu

Bộ dữ liệu: UNSW-NB15 v2.0.0.

| Tập | Số bản ghi |
|---|---:|
| Train | 1.647.531 |
| Validation | 205.941 |
| Test | 205.942 |
| Tổng | 2.059.414 |

Phân bố lớp trên Validation:

- Mẫu bình thường: 195.977.
- Mẫu tấn công: 9.964.
- Tỷ lệ mẫu tấn công: 4,8383%.

Thí nghiệm ghép cặp dùng 43 đặc trưng đầu vào chuẩn theo protocol A v2. Các trường `srcip`, `dstip`, `stime`, `ltime`, `label` và `attack_cat` không được đưa vào đầu vào mô hình. Tiền xử lý chỉ được `fit` trên Train và được tái sử dụng khi biến đổi Validation.

Theo hồ sơ kiểm tra dữ liệu được cung cấp, grouped stratified split dùng seed 42 và không có chồng lấn feature-group giữa Train, Validation và Test. Tập Test cuối cùng không được nạp hoặc sử dụng trong huấn luyện, chọn mô hình hay chọn threshold của thí nghiệm này.

## 3. Mô hình và tiền xử lý

Thuật toán: `HistGradientBoostingClassifier`.

Cấu hình Baseline:

| Tham số | Giá trị |
|---|---:|
| Loss | `log_loss` |
| Learning rate | 0,1 |
| Số vòng lặp tối đa | 100 |
| Số lá tối đa | 31 |
| Số mẫu tối thiểu mỗi lá | 20 |
| Số bins tối đa | 255 |
| Class weight | `balanced` |
| Early stopping | `auto` |
| Seed | 42, 43, 44 |

Phiên bản tiền xử lý: `preproc-v0.2.0-paired-train-only`. Cả Baseline và Candidate trong thí nghiệm ghép cặp đều dùng cùng 43 đặc trưng; không áp dụng phép chiếu 43 xuống 37 cho thí nghiệm này.

Cấu hình Candidate thay đổi siêu tham số có kiểm soát: `max_iter=200`, `learning_rate=0.05`, `l2_regularization=1.0`, giữ nguyên họ thuật toán, class weight và seed tương ứng.

Cần phân biệt thí nghiệm ghép cặp 43 đặc trưng với bundle serving lịch sử trong `ml/bundle/manifest.json`, vốn có 37 đặc trưng. Bundle lịch sử là tạo tác riêng, không được dùng làm Baseline của thí nghiệm mới và không bị ghi đè.

## 4. Phương pháp đánh giá

Baseline được đánh giá trên cùng 205.941 bản ghi Validation cho cả ba seed. Threshold `0,50` được dùng làm mốc chẩn đoán để báo cáo chỉ số Baseline; script cũng tạo sweep threshold từ `0,10` đến `0,90`, bước `0,05`.

Quy tắc khuyến nghị lựa chọn trên Validation đặt Recall `>= 99,90%` cho từng seed làm điều kiện bắt buộc. Với từng mô hình, chọn threshold cao nhất trong sweep mà cả ba seed đều đạt điều kiện. Sau đó so sánh theo thứ tự Recall trung bình, FPR/False Positive và F1. `Recall@K` chưa tham gia vì K chưa được phê duyệt.

## 5. Kết quả Baseline tại threshold tham chiếu 0,50

Các giá trị dưới đây là trung bình và độ lệch chuẩn mẫu trên ba seed:

| Chỉ số | Trung bình | Độ lệch chuẩn |
|---|---:|---:|
| Precision | 78,1486% | 0,0189 điểm phần trăm |
| Recall | 99,9498% | 0,0348 điểm phần trăm |
| FPR | 1,4209% | 0,0021 điểm phần trăm |
| F1 | 87,7149% | 0,0015 điểm phần trăm |
| F2 | 94,6679% | 0,0194 điểm phần trăm |
| Average Precision | 98,7231% | 0,0014 điểm phần trăm |
| PR-AUC | 98,7194% | 0,0064 điểm phần trăm |

Ma trận nhầm lẫn từng seed tại threshold `0,50`:

| Seed | TP | FP | TN | FN |
|---|---:|---:|---:|---:|
| 42 | 9.961 | 2.787 | 193.190 | 3 |
| 43 | 9.955 | 2.780 | 193.197 | 9 |
| 44 | 9.961 | 2.787 | 193.190 | 3 |

Lưu ý: đây là kết quả Baseline tại ngưỡng tham chiếu `0,50`, không phải kết quả so sánh cuối cùng tại threshold được khuyến nghị ở Mục 7.

## 6. Phân tích theo nhóm tấn công của Baseline

Recall trung bình theo nhóm tấn công trong báo cáo Baseline hiện có:

| Nhóm tấn công | Số mẫu Validation | Recall trung bình |
|---|---:|---:|
| Analysis | 223 | 99,2526% |
| Backdoor | 204 | 100% |
| DoS | 611 | 100% |
| Exploits | 2.790 | 100% |
| Fuzzers | 2.133 | 99,8750% |
| Generic | 2.514 | 100% |
| Reconnaissance | 1.343 | 99,9504% |
| Shellcode | 122 | 100% |
| Worms | 24 | 100% |

Số mẫu Shellcode và Worms nhỏ; Recall quan sát được ở các nhóm này cần được diễn giải thận trọng, không nên xem là bằng chứng đủ mạnh về khả năng tổng quát hóa.

## 7. So sánh ghép cặp tại threshold được lựa chọn

Run tham chiếu: `runs/v0.2.0-B/20261123T051412018264Z`; seed `42`, `43`, `44`; cùng cohort Validation gồm 205.941 bản ghi (195.977 âm, 9.964 dương).

| Chỉ số | Baseline (`0,55`) | Candidate (`0,60`) | Chênh lệch Candidate so với Baseline |
|---|---:|---:|---:|
| Recall trung bình | 99,9331% | **99,9431%** | **+0,0100 điểm phần trăm** |
| FPR trung bình | **1,4065%** | 1,4080% | +0,0015 điểm phần trăm |
| F1 trung bình | **87,8162%** | 87,8095% | -0,0067 điểm phần trăm |
| False Positive trung bình/lần chạy | **2.756,33** | 2.759,33 | +3,00 |
| False Negative trung bình/lần chạy | 6,67 | **5,67** | -1,00 |

**Khuyến nghị kỹ thuật trên Validation: Candidate tại threshold `0,60` khi Recall là ưu tiên cao nhất.** Candidate giảm trung bình khoảng một False Negative mỗi lần chạy nhưng tăng khoảng ba False Positive mỗi lần chạy. Do đó Candidate không giảm cảnh báo giả; FPR tăng nhẹ và F1 giảm rất nhẹ. Nếu ưu tiên vận hành chuyển sang giảm tải cảnh báo, Baseline là lựa chọn hợp lý hơn theo hai chỉ số FPR và F1.

Đây là khuyến nghị dựa trên Validation, chưa phải mô hình thắng chính thức hoặc phê duyệt production. DEC04 vẫn chờ A+B thông qua; C cần xác nhận consumer mapping; nhóm chưa phê duyệt giới hạn FPR/số cảnh báo; `Recall@K` chưa được đánh giá.

## 8. Môi trường và khả năng tái lập

Môi trường ghi nhận trong báo cáo lần chạy:

- Python 3.13.14
- scikit-learn 1.9.1
- NumPy 2.2.6
- pandas 2.3.0
- SciPy 1.15.3
- joblib 1.5.3

Thời gian huấn luyện Baseline được ghi nhận:

| Seed | Thời gian (giây) |
|---|---:|
| 42 | 38,93 |
| 43 | 41,72 |
| 44 | 36,40 |

Mỗi lần chạy Baseline có model, preprocessor, metadata, manifest và training receipt riêng. Hash của artifact và dữ liệu được ghi trong các tạo tác provenance tương ứng. Khi tái lập, cần lưu run ID, commit, protocol/split, cohort Validation và SHA256 của các artifact.

## 9. Giới hạn và kết luận nghiệm thu

### Đã đáp ứng trong phạm vi Validation

- Có so sánh ghép cặp trên cùng Train/Validation split, tiền xử lý fit trên Train và cùng 43 đặc trưng đầu vào.
- Baseline tại `0,55` và Candidate tại `0,60` đều đạt Recall `>= 99,90%` ở cả ba seed theo kết quả Validation được tham chiếu.
- Đã nêu rõ lợi ích Recall và đánh đổi False Positive/False Negative.
- Tập Test không được đọc; bundle serving lịch sử không bị ghi đè.

### Chưa được nghiệm thu đầy đủ

1. Chưa có đánh giá độc lập trên Test hoặc tập dữ liệu ngoài.
2. Chưa có giới hạn FPR/số cảnh báo được nghiệp vụ phê duyệt.
3. `Recall@K` chưa được đánh giá vì K và quy tắc xếp hạng của C chưa được phê duyệt.
4. DEC04 chưa được A+B thông qua và consumer mapping của C chưa được xác nhận.
5. Ba seed dùng chung cohort Validation, không phải ba cohort độc lập.
6. Chưa có cơ sở tuyên bố production đã được nghiệm thu.

**Trạng thái:** Đạt có điều kiện mục tiêu Recall trên Validation theo quy tắc đề xuất; chưa đạt nghiệm thu benchmark/release production đầy đủ. Trong artifact máy sinh ra, giữ nguyên `winner=null`, `selection_status=blocked_DEC04` và `release_acceptance=false` cho đến khi có phê duyệt chính thức.
