# Quyết định lựa chọn mô hình – thí nghiệm ghép cặp v0.2.0-B

> **TRẠNG THÁI: TÀI LIỆU LỊCH SỬ — ĐÃ ĐƯỢC DEC04 THAY THẾ CHO QUYẾT ĐỊNH ML HIỆN HÀNH.**
>
> Tài liệu này lưu lại kết quả Validation của thí nghiệm v0.2.0-B nhằm phục vụ truy xuất lịch sử. Các đề xuất lựa chọn Candidate/threshold trong tài liệu này đã bị DEC04 và protocol final-ML hiện hành thay thế; không dùng nội dung cũ để chọn bundle/seed, đặt threshold/ranking policy hoặc phê duyệt production. DEC04 cùng protocol đã đóng băng là nguồn chuẩn hiện hành. Tài liệu lịch sử này không thay thế kết quả đánh giá Test chính thức.

## 1. Phạm vi và trạng thái quyết định

Tài liệu này ghi nhận quyết định kỹ thuật dựa trên kết quả validation của thí nghiệm ghép cặp Baseline–Candidate, sử dụng cùng tập Train, Validation, bộ tiền xử lý chỉ fit trên Train và 43 đặc trưng đầu vào theo protocol A v2.

- Run được tham chiếu: `runs/v0.2.0-B/20261123T051412018264Z`.
- Ba seed: `42`, `43`, `44`.
- Tập Validation: 205.941 bản ghi, gồm 195.977 mẫu âm và 9.964 mẫu dương.
- Tập Test cuối cùng không được đọc trong thí nghiệm này.
- Các số trung bình dưới đây là trung bình kết quả của ba lần chạy trên cùng cohort Validation; không phải ba cohort độc lập và không được cộng gộp thành một tập dữ liệu lớn hơn.

**Quyết định kỹ thuật đề xuất theo ưu tiên phát hiện tấn công: chọn Candidate tại threshold = 0,60.** Đây là lựa chọn dựa trên validation, chưa phải phê duyệt phát hành production. Trạng thái phê duyệt DEC04 của A+B và xác nhận ánh xạ phía consumer của C vẫn phải được hoàn tất trước khi coi đây là quyết định chính thức cho vận hành.

## 2. Quy tắc lựa chọn và các ràng buộc

### 2.1. Thứ tự ưu tiên

1. **Recall – tiêu chí ưu tiên số một và là điều kiện bắt buộc.** Mỗi seed phải đạt Recall không thấp hơn `99,90%` trên Validation. Không chấp nhận chỉ nhìn Recall trung bình nếu có seed riêng lẻ không đạt.
2. **Threshold – chọn ngưỡng cao nhất còn thỏa điều kiện Recall.** Với từng mô hình, xét lưới threshold hiện có từ `0,10` đến `0,90`, bước `0,05`; chọn threshold cao nhất mà cả ba seed đều đạt Recall `>= 99,90%`. Cách chọn này tránh hạ ngưỡng quá thấp gây tăng cảnh báo không cần thiết trong khi vẫn giữ giới hạn bỏ sót đã đặt ra.
3. **So sánh các mô hình đã qua điều kiện Recall: ưu tiên Recall trung bình cao hơn.** Nếu Recall tương đương, ưu tiên FPR và số False Positive thấp hơn; nếu vẫn tương đương, ưu tiên F1 cao hơn. Đây là thứ tự phân xử: `Recall → FPR/False Positive → F1`.
4. **FPR và số False Positive – chỉ báo tải cảnh báo, không có ngưỡng trần đã được phê duyệt.** FPR thấp hơn và ít False Positive hơn là tốt hơn. Tuy nhiên, nhóm chưa đặt một giới hạn FPR hoặc số cảnh báo tối đa, vì vậy không được mô tả FPR hiện tại là đã đạt một giới hạn vận hành chính thức.
5. **Recall@K – chưa tham gia lựa chọn.** Trạng thái trong kết quả là `blocked_no_approved_k`; nhóm chưa phê duyệt K và thứ tự ưu tiên cuối cùng của C. Không tự đặt K hoặc dùng Recall@K để tuyên bố mô hình thắng.

Precision, F2, AP và PR-AUC được giữ làm chỉ số bổ trợ/phân tích. Chúng không thay thế điều kiện Recall bắt buộc nêu trên.

### 2.2. Ngưỡng đạt điều kiện

| Mô hình | Threshold được chọn | Điều kiện Recall |
|---|---:|---|
| Baseline | `0,55` | Cả ba seed đạt Recall `>= 99,90%` |
| Candidate | `0,60` | Cả ba seed đạt Recall `>= 99,90%` |

Threshold ở đây là ngưỡng được chọn từ sweep validation theo quy tắc trên, không phải ngưỡng đã được phê duyệt để triển khai production.

## 3. Kết quả định lượng và quyết định Baseline/Candidate

### 3.1. So sánh tại threshold được chọn

| Chỉ số | Baseline (`0,55`) | Candidate (`0,60`) | Candidate so với Baseline |
|---|---:|---:|---:|
| Recall trung bình | 99,9331% | **99,9431%** | **+0,0100 điểm phần trăm** |
| FPR trung bình | **1,4065%** | 1,4080% | +0,0015 điểm phần trăm |
| F1 trung bình | **87,8162%** | 87,8095% | -0,0067 điểm phần trăm |
| False Positive trung bình/lần chạy | **2.756,33** | 2.759,33 | +3,00 cảnh báo giả/lần chạy |
| False Negative trung bình/lần chạy | 6,67 | **5,67** | -1,00 mẫu bị bỏ sót/lần chạy |

Các số False Positive và False Negative là trung bình trên ba seed, có thể xuất hiện số thập phân vì là giá trị trung bình. Đây không phải số đếm của một lần chạy riêng lẻ.

### 3.2. Lý do chọn Candidate

Candidate được đề xuất vì mục tiêu ưu tiên của bài toán SOC là hạn chế bỏ sót lưu lượng/tấn công độc hại. Ở threshold `0,60`, Candidate có Recall trung bình cao hơn Baseline `0,0100` điểm phần trăm và giảm trung bình khoảng **1 False Negative mỗi lần chạy**.

Đánh đổi phải được nêu rõ: Candidate **không làm giảm cảnh báo giả**. Candidate tăng trung bình khoảng **3 False Positive mỗi lần chạy**, FPR tăng `0,0015` điểm phần trăm và F1 giảm rất nhẹ `0,0067` điểm phần trăm. Vì vậy, lựa chọn Candidate chỉ hợp lý khi nhóm chấp nhận thêm một lượng nhỏ cảnh báo giả để đổi lấy ít mẫu tấn công bị bỏ sót hơn.

Với định hướng phát hiện xâm nhập, bỏ sót tấn công có thể gây hậu quả nghiêm trọng hơn việc analyst phải xem xét thêm một vài cảnh báo sai. Tuy nhiên, đây là giả định về mức độ ưu tiên nghiệp vụ; cần được chủ dự án/nhóm vận hành xác nhận bằng khả năng xử lý cảnh báo thực tế. Nếu mục tiêu vận hành thay đổi sang ưu tiên giảm tải cảnh báo giả, Baseline là lựa chọn hợp lý hơn vì FPR và F1 đều nhỉnh hơn một chút.

**Kết luận lựa chọn trên validation: Candidate, threshold `0,60`, với điều kiện ưu tiên Recall được A+B xác nhận.** Không được diễn giải kết quả này thành việc Candidate giảm False Positive hoặc vượt trội trên mọi chỉ số.

## 4. Kết luận nghiệm thu

### 4.1. Những mục tiêu đã đáp ứng trong phạm vi validation

- Đã có so sánh ghép cặp Baseline–Candidate trên cùng train/validation split, cùng quy trình tiền xử lý fit trên Train và cùng 43 đặc trưng đầu vào.
- Theo quy tắc Recall đề xuất, cả Baseline tại `0,55` và Candidate tại `0,60` đều đáp ứng điều kiện Recall `>= 99,90%` trên cả ba seed.
- Candidate là lựa chọn kỹ thuật được đề xuất khi Recall là ưu tiên cao nhất; số liệu và phần đánh đổi FP/FN được báo cáo rõ ràng.
- Thí nghiệm không đọc tập Test cuối cùng và không ghi đè bundle serving lịch sử.

### 4.2. Những mục tiêu chưa thể xác nhận hoặc chưa đạt nghiệm thu đầy đủ

- **Chưa có nghiệm thu độc lập trên Test hoặc tập dữ liệu ngoài.** Kết quả hiện tại chỉ chứng minh trên Validation; không được tuyên bố hiệu năng tổng quát hoặc production đã được xác nhận.
- **Chưa có giới hạn FPR/số cảnh báo được nghiệp vụ phê duyệt.** Vì vậy chưa thể kết luận tải cảnh báo phù hợp năng lực analyst chỉ từ các con số hiện có.
- **Recall@K chưa được đánh giá.** K và quy tắc xếp hạng ưu tiên của C chưa được phê duyệt.
- **DEC04 chưa được A+B phê duyệt và consumer mapping của C chưa được xác nhận.** Do đó trạng thái winner/selection trong artifact máy sinh ra phải tiếp tục phản ánh `blocked_DEC04`; không tự sửa `winner` thành Candidate trong các JSON lịch sử.
- Ba seed sử dụng cùng cohort Validation, nên không thể xem chúng là ba mẫu kiểm định độc lập.
- Việc lựa chọn threshold dựa trên Validation; cần giữ Test độc lập cho bước đánh giá cuối cùng sau khi quy tắc được khóa.

### 4.3. Trạng thái nghiệm thu

**Đạt có điều kiện mục tiêu Recall trên Validation theo quy tắc đề xuất; chưa đạt nghiệm thu benchmark/release production đầy đủ.** Candidate `0,60` là khuyến nghị kỹ thuật có điều kiện, không phải phê duyệt triển khai. Chỉ chuyển trạng thái sang được phê duyệt sau khi A+B chốt DEC04, C xác nhận consumer mapping, giới hạn tải cảnh báo được thống nhất và có đánh giá độc lập theo quy trình nghiệm thu của dự án.

## 5. Hướng dẫn sử dụng quyết định này trong ML

- Đưa quy tắc và bảng so sánh này vào báo cáo lựa chọn mô hình/README của ML.
- Giữ rõ hai khái niệm: Baseline của thí nghiệm ghép cặp (43 đặc trưng) và bundle serving lịch sử (37 đặc trưng). Bundle serving lịch sử không phải Baseline của thí nghiệm mới.
- Không ghi threshold `0,60` vào policy production hoặc bundle serving khi DEC04 chưa được phê duyệt.
- Không sửa các JSON kết quả lịch sử để biến `winner: null`, `selection_status: blocked_DEC04` hoặc `release_acceptance: false` thành trạng thái đã duyệt.
- Khi chạy lại benchmark, phải lưu run ID, commit, split/protocol, cohort Validation, các artifact và SHA256 để có thể truy xuất đúng bằng chứng của quyết định.
