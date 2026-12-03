# Thí nghiệm so sánh mô hình ghép cặp và đề xuất chính sách v0.2.0-B

> **TRẠNG THÁI: TÀI LIỆU LỊCH SỬ — ĐÃ ĐƯỢC DEC04 THAY THẾ CHO QUYẾT ĐỊNH ML HIỆN HÀNH.**
>
> Tài liệu này lưu lại kết quả Validation của thí nghiệm v0.2.0-B nhằm phục vụ truy xuất lịch sử. Các đề xuất lựa chọn Candidate/threshold trong tài liệu này đã bị DEC04 và protocol final-ML hiện hành thay thế; không dùng nội dung cũ để chọn bundle/seed, đặt threshold/ranking policy hoặc phê duyệt production. DEC04 cùng protocol đã đóng băng là nguồn chuẩn hiện hành. Tài liệu lịch sử này không thay thế kết quả đánh giá Test chính thức.

## An toàn và trạng thái

- `ml/bundle/` là bundle đang được sử dụng để phục vụ dự đoán. Thí nghiệm v0.2.0-B không ghi đè bundle này.
- Điểm vào cũ `python -m ml.train` đã bị vô hiệu hóa vì lệnh này ghi đè `ml/bundle/` và sử dụng quy tắc chọn ngưỡng F2 trước đây. Với phạm vi công việc này, chỉ sử dụng `python -m ml.train_compare`.
- Dữ liệu train và validation được nạp thông qua `data.load_dataset.load_split`; dữ liệu test cuối cùng không bao giờ được nạp.
- Baseline và Candidate trong thí nghiệm ghép cặp được huấn luyện trên cùng tập train, cùng tập validation, cùng bộ tiền xử lý chỉ được `fit` trên tập train và cùng 43 đặc trưng đầu vào chuẩn A v2. Baseline của thí nghiệm này không phải bundle serving lịch sử.
- Bundle serving lịch sử tại `ml/bundle/manifest.json` là một tạo tác riêng gồm 37 đặc trưng; bundle này loại trừ `sport`, `dsport`, `sjit`, `djit`, `sintpkt` và `dintpkt`. Bundle được giữ nguyên và không được dùng làm Baseline của thí nghiệm ghép cặp. Mọi thay đổi đối với hợp đồng đặc trưng dùng trong production vẫn phải được A+B xem xét theo DEC01.
- Ngưỡng 0.5 chỉ là mốc tham chiếu để chẩn đoán. Script tạo bảng quét nhiều ngưỡng trên tập validation nhưng không chọn mô hình thắng cuộc hoặc ngưỡng dùng trong production khi DEC04 chưa được thông qua.
- `Precision@K` và `Recall@K` hiện chỉ là các chỉ số xếp hạng tạm thời dựa trên điểm số (`score DESC`, `record_id ASC`), không phải thứ tự ưu tiên cuối cùng theo DEC04/C. Không truyền giá trị `--ranking-k` cho đến khi A+B phê duyệt K.
- Tệp JSON policy hiện chỉ là đề xuất, có các ngưỡng để trống (`null`) và không thể được nạp như một policy đã được phê duyệt để sử dụng khi chạy thực tế.

## Môi trường

Sử dụng môi trường ML với các phiên bản thư viện được khóa trong `ml/requirements.txt` và `ml/requirements-test.txt`. Không nạp bundle mô hình hiện có được huấn luyện bằng scikit-learn 1.9.1 trong một môi trường có phiên bản scikit-learn khác rồi kết luận rằng bundle đã được xác minh.

## Lệnh huấn luyện ghép cặp

Chạy từ thư mục gốc của repository:

```powershell
python -m ml.train_compare --seeds 42,43,44
```

Hoặc chỉ định rõ các đường dẫn:

```powershell
python -m ml.train_compare `
  --dataset-root data/processed/unsw-dataset-v2 `
  --output-root runs/v0.2.0-B `
  --seeds 42,43,44
```

Mỗi lần chạy tạo một thư mục mới có dấu thời gian UTC. Script ghi ra các bundle Baseline/Candidate theo từng seed, training receipt và manifest cho từng mô hình, các tệp CSV điểm số trên validation (chỉ gồm ID và điểm số), báo cáo của từng mô hình và `experiment.json`. Các kết quả đã tạo không bị ghi đè.

### Các mô hình được so sánh

- **Baseline:** `HistGradientBoostingClassifier(max_iter=100, learning_rate=0.1, l2_regularization=0.0, class_weight="balanced")`.
- **Candidate:** cùng họ mô hình, mặc định dùng `max_iter=200`, `learning_rate=0.05`, `l2_regularization=1.0`, đồng thời giữ nguyên `class_weight` và seed.

Đây là một phương án Candidate thay đổi siêu tham số trong điều kiện so sánh có kiểm soát, không phải khẳng định rằng Candidate tốt hơn Baseline. Kết quả của tất cả seed đều được giữ lại; script không tự chọn seed có kết quả tốt nhất.

## Quy tắc lựa chọn và kết quả validation hiện có

### Quy tắc lựa chọn

1. **Recall là ưu tiên số một và là điều kiện bắt buộc:** từng seed phải đạt Recall `>= 99,90%` trên Validation; không chỉ xét giá trị trung bình.
2. Với mỗi mô hình, chọn **threshold cao nhất** trong lưới `0,10–0,90`, bước `0,05`, mà cả ba seed đều đạt điều kiện Recall.
3. Khi so sánh các mô hình đã qua điều kiện Recall, ưu tiên Recall trung bình cao hơn; nếu Recall tương đương thì ưu tiên FPR/số False Positive thấp hơn; nếu vẫn tương đương thì ưu tiên F1 cao hơn.
4. FPR là chỉ báo tải cảnh báo, nhưng hiện chưa có ngưỡng trần FPR hoặc số cảnh báo tối đa được nghiệp vụ phê duyệt. F1 là chỉ số hỗ trợ, không thay thế điều kiện Recall.
5. Không dùng `Recall@K` để chọn mô hình ở giai đoạn này: K chưa được phê duyệt và kết quả đang có trạng thái `blocked_no_approved_k`.

### Kết quả từ run validation được tham chiếu

Run: `runs/v0.2.0-B/20261123T051412018264Z`, ba seed `42`, `43`, `44`. Mỗi seed đánh giá trên cùng cohort Validation gồm 205.941 bản ghi (195.977 âm, 9.964 dương). Các số dưới đây là trung bình ba lần chạy trên cùng cohort, không phải ba cohort độc lập.

| Chỉ số | Baseline (`threshold=0,55`) | Candidate (`threshold=0,60`) | Chênh lệch Candidate so với Baseline |
|---|---:|---:|---:|
| Recall trung bình | 99,9331% | **99,9431%** | **+0,0100 điểm phần trăm** |
| FPR trung bình | **1,4065%** | 1,4080% | +0,0015 điểm phần trăm |
| F1 trung bình | **87,8162%** | 87,8095% | -0,0067 điểm phần trăm |
| False Positive trung bình/lần chạy | **2.756,33** | 2.759,33 | +3,00 |
| False Negative trung bình/lần chạy | 6,67 | **5,67** | -1,00 |

**Khuyến nghị kỹ thuật theo ưu tiên Recall: chọn Candidate tại threshold `0,60`.** Candidate giảm trung bình khoảng một mẫu bị bỏ sót mỗi lần chạy, đổi lại tăng khoảng ba cảnh báo giả. Candidate không giảm False Positive; FPR tăng nhẹ và F1 giảm rất nhẹ. Lựa chọn này phù hợp khi nhóm chấp nhận thêm một lượng nhỏ cảnh báo giả để giảm nguy cơ bỏ sót tấn công. Nếu ưu tiên hàng đầu chuyển sang giảm tải cảnh báo, Baseline là phương án hợp lý hơn.

Đây là khuyến nghị dựa trên Validation, **không phải phê duyệt production**. DEC04 vẫn cần A+B thông qua và C cần xác nhận consumer mapping. Chưa có giới hạn FPR được nghiệp vụ phê duyệt, Recall@K chưa được đánh giá, và tập Test cuối cùng chưa được đọc. Vì vậy không sửa các artifact lịch sử thành `winner=Candidate`; trạng thái chính thức trong kết quả máy sinh ra tiếp tục là `blocked_DEC04` cho đến khi có phê duyệt.

Chi tiết đầy đủ về quy tắc, đánh đổi và kết luận nghiệm thu được ghi tại `ml/MODEL-SELECTION-DECISION-v0.2.0-B.md`.

## Chính sách (Policy)

`ml/policy.v0.2.0.proposed.json` ghi nhận hợp đồng policy cần có, nhưng hiện vẫn để ngỏ chiều so sánh điểm số, các ngưỡng, quy tắc biên bao gồm/không bao gồm ngưỡng và thông tin truy xuất nguồn gốc của báo cáo validation.

Hàm `ml.policy.classify_score` chỉ chấp nhận policy có trạng thái `approved`, có ID và mã băm của cả hai báo cáo validation, khai báo tường minh quy tắc biên `>`/`>=` hoặc `<`/`<=`, đồng thời có manifest tương thích. Giá trị không hợp lệ hoặc không có điểm số phải trả về trạng thái lỗi, tuyệt đối không được chuyển thành `Not flagged` (không bị gắn cờ).

Không phê duyệt hoặc sử dụng policy đề xuất trước khi A+B xác nhận DEC01/DEC04 và C rà soát ánh xạ sang hệ thống tiêu thụ kết quả (consumer mapping).

## Kiểm tra

```powershell
python -m pytest tests/ml -q
```

Các bài kiểm thử này kiểm tra logic của các hàm hỗ trợ và quy tắc biên của policy. Chúng không huấn luyện mô hình trên toàn bộ bộ dữ liệu UNSW, không chứng minh hiệu năng benchmark và không đáp ứng điều kiện nghiệm thu milestone. Lệnh benchmark đầy đủ yêu cầu các tệp split thực tế và các đầu vào protocol đã được chấp thuận.
