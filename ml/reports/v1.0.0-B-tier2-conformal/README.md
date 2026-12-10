# v1.0.0-B: Tier-2 trả tập attack category có bảo đảm coverage (split conformal), đề xuất

Trạng thái: **đề xuất, chờ B review**. A làm thay B theo yêu cầu của người dùng. Không đổi Tier-1, `t_R`, cấu hình hay feature của Tier-2. `AttackCategoryAdapter.predict()` vẫn giữ nguyên hành vi mặc định; tập category chỉ có qua `predict_set()` (opt-in) và `query_eligible` luôn là false.

## Vì sao làm

- Ở PR #122, recall top-1 của Tier-2 thấp ở DoS (khoảng 40%) và Analysis (khoảng 54%).
- Ở fixture demo, 84% attack được flag có vector 43 feature trùng hệt một flow thuộc category khác. Vì vậy độ chính xác top-1 bị chặn trên ở mức thấp.
- Một tập category có bảo đảm coverage thể hiện đúng sự mơ hồ đó. Analyst thấy "DoS hoặc Exploits" thay vì một nhãn top-1 sai.

## Protocol (khai báo trước khi chạy)

- File: `ml/experiments/v1.0.0-B-tier2-conformal.prereg.json`, sha256 `dff0cd8becff38672027c9dc64f9eecc6e5ce5ac9021771eb1ae9e408d9507a7`. Commit `385b82d` được push trước khi chạy.
- Code chạy ở commit `61700a7`.
- Tách Validation bằng luật đã đóng băng: `sha256(record_id) % 2`, chẵn là V_A, lẻ là V_B.
  - **Calibration**: V_A, attack thật đã được Tier-1 flag (n = 4.943).
  - **Đánh giá chính**: V_B, attack thật đã được Tier-1 flag (n = 5.009).
  - Không mở final test: các file `test_*` bị xóa ngay sau khi kiểm hash.
- Phương pháp, áp trên `predict_proba` thô của Tier-2:
  - LAC: `s = 1 - p_y`.
  - APS không ngẫu nhiên: `s = tổng p_k với p_k > p_y, cộng p_y`.
- Tham số và config:
  - `q_hat` là score nhỏ thứ `ceil((n+1)(1-alpha))` trong tập calibration.
  - alpha bằng 0,1 và 0,2.
  - Config chính khai báo trước là LAC alpha=0,1.
- Từ chối trả lời khi tập rỗng hoặc có hơn 3 category. Coverage vẫn tính trên tập đầy đủ.
- Luật chấp nhận (tính trên quần thể đánh giá chính, cho từng config):
  - A1: cận trên Wilson 95% của coverage >= 1 - alpha.
  - A2: cận trên CI 95% của kích thước tập trung bình <= K/2 = 4,5.

## Dữ liệu và môi trường

- Dataset v2 dựng lại từ raw UNSW-NB15 bằng `data.prepare_grouped` trên máy thuê Vast. Cả 12/12 artifact khớp hash trong `data/reports/unsw-nb15-dataset-v2/split_manifest.json` (`rebuild-hash-check.json`).
- Receipt của Tier-1 ghim hash byte của 6 CSV ở dạng CRLF, vì B chạy trên Windows. Chuyển LF sang CRLF thì cả 6 file khớp từng byte với receipt (`crlf-receipt-check.json`). Nhờ đó bước kiểm provenance của `ml.train_attack_category` chạy nguyên vẹn, không phải nới.
- Tier-2 được train lại bằng `python -m ml.train_attack_category` với tham số mặc định (seed 42, max_iter 100). Kết quả top-1 khớp #122: V_B accuracy 80,1%, DoS 40,7%, Analysis 53,2% (`tier2-validation-report.json`).
- Chi phí: Vast CPU 20 vCPU / 63 GB, 0,0814 USD/giờ, khoảng 13 phút. Ước tính khoảng **0,02 USD** (trần 0,80 USD). Instance đã hủy. Chi tiết ở `run-log.txt`.

## Kết quả trên quần thể chính (V_B, attack thật được Tier-1 flag, n = 5.009)

| Config | q_hat | Coverage (Wilson 95%) | Tập TB (CI 95%) | Tập 1 phần tử | Rỗng | Từ chối | Coverage khi trả lời | Đúng khi tập 1 phần tử | Top-1 cùng quần thể | Đạt A1/A2 |
|---|---|---|---|---|---|---|---|---|---|---|
| **LAC alpha=0,1** | 0,8654 | 89,5% (88,7-90,4%) | 1,47 (1,45-1,49) | 63,6% | 0,0% | 0,2% | 89,5% | 98,1% | 80,1% | **đạt / đạt** |
| LAC alpha=0,2 | 0,5910 | 79,7% (78,6-80,8%) | 0,94 (0,93-0,94) | 88,7% | 8,9% | 8,9% | 87,5% | 87,2% | 80,1% | đạt / đạt |
| APS alpha=0,1 | 0,9990 | 91,1% (90,2-91,8%) | 5,04 (4,96-5,12) | 5,6% | 8,9% | 67,6% | 100,0% | 100,0% | 80,1% | đạt / **không đạt** |
| APS alpha=0,2 | 0,9974 | 81,0% (79,9-82,1%) | 3,88 (3,80-3,96) | 13,7% | 18,9% | 70,3% | 99,9% | 99,9% | 80,1% | đạt / đạt |

Phân bố kích thước tập của LAC alpha=0,1 (n = 5.009):

| Kích thước | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| Số mẫu | 3.187 | 1.296 | 518 | 7 | 1 |

Category thật nằm trong tập ở 4.485/5.009 mẫu. Quần thể phụ (mọi attack ở V_B, n = 5.017) cho kết quả gần như trùng, vì Tier-1 chỉ bỏ sót 8 attack. Trên chính tập calibration V_A, coverage của LAC alpha=0,1 là 90,0%.

### Theo category (quần thể chính; coverage / kích thước tập trung bình)

Đánh dấu "(thiếu)" khi cận trên Wilson 95% < 1 - alpha. Bảo đảm của conformal chỉ là biên (marginal), không theo từng category.

| Category | n | Top-1 recall | LAC 0,1 | LAC 0,2 | APS 0,1 | APS 0,2 |
|---|---|---|---|---|---|---|
| Analysis | 109 | 53,2% | 94,5% / 2,22 | 34,9% (thiếu) / 0,50 | 100% / 7,61 | 100% / 6,50 |
| Backdoor | 109 | 69,7% | 100% / 2,44 | 35,8% (thiếu) / 0,51 | 100% / 7,74 | 100% / 6,65 |
| DoS | 295 | 40,7% | 85,1% (thiếu) / 2,06 | 46,1% (thiếu) / 0,89 | 100% / 7,95 | 100% / 7,02 |
| Exploits | 1.393 | 74,3% | 89,5% / 1,73 | 75,9% (thiếu) / 1,00 | 100% / 7,45 | 99,8% / 6,25 |
| Fuzzers | 1.096 | 89,4% | 89,7% / 1,18 | 89,3% / 0,93 | 100% / 4,30 | 99,8% / 2,98 |
| Generic | 1.271 | 87,5% | 90,4% / 1,24 | 87,6% / 0,95 | 64,8% (thiếu) / 2,49 | 38,2% (thiếu) / 1,63 |
| Reconnaissance | 661 | 84,6% | 86,1% (thiếu) / 1,33 | 84,7% / 0,92 | 100% / 3,92 | 75,9% (thiếu) / 2,47 |
| Shellcode | 65 | 93,8% | 98,5% / 1,17 | 93,8% / 1,00 | 100% / 4,89 | 98,5% / 3,40 |
| Worms | 10 | 100% | 100% / 1,00 | 100% / 1,00 | 100% / 5,50 | 100% / 3,40 |

Worms chỉ có 10 mẫu và Shellcode 65 mẫu, nên khoảng Wilson của hai category này rất rộng (xem `conformal-report.json`).

### Benign bị Tier-1 flag nhầm (V_B, n = 1.350; chỉ mô tả)

Nhóm này không có category thật nên coverage không xác định.

| Config | Tập TB | Tập 1 phần tử | Từ chối |
|---|---|---|---|
| LAC 0,1 | 1,05 | 96,1% | 0,1% |
| LAC 0,2 | 1,00 | 99,4% | 0,2% |
| APS 0,1 | 3,97 | 0,0% | 39,0% |
| APS 0,2 | 2,61 | 22,2% | 20,7% |

## Kết luận

1. **LAC alpha=0,1 (config chính khai báo trước) đạt luật chấp nhận.**
   - Coverage 89,5% (cận trên Wilson 90,4% >= 90%). Tập trung bình 1,47 category, so với 9 category.
   - 63,6% số tập chỉ có 1 phần tử, và các tập này đúng 98,1%. Chỉ 0,2% bị từ chối.
   - So với top-1 (80,1%), analyst nhận tập 1-3 category chứa đúng category thật ở 89,5% số trường hợp.
   - DoS tăng từ 40,7% (top-1) lên 85,1%; Analysis tăng từ 53,2% lên 94,5%. Đổi lại, kích thước tập ở hai category này khoảng 2,1-2,2.
   - `conformal.json` ghi `selected = "LAC@alpha=0.1"`, trạng thái `proposed_pending_B_review`.
2. **Lưu ý về A1:** ước lượng điểm 89,5% thấp hơn mục tiêu 90% một chút. Luật chỉ đòi coverage không thấp hơn mục tiêu một cách có ý nghĩa thống kê. Đây là coverage biên trên một seed.
3. **Coverage theo category không đều.** DoS (85,1%) và Reconnaissance (86,1%) bị thiếu ở alpha=0,1. Nếu cần bảo đảm theo từng category thì phải dùng conformal theo lớp (Mondrian). Cách này phải khai báo bằng protocol mới; Worms (14 mẫu calibration) sẽ là giới hạn.
4. **LAC alpha=0,2 đạt luật nhưng ít hữu ích.**
   - 8,9% số tập rỗng.
   - Coverage của Analysis, Backdoor và DoS chỉ 35-46%, thấp hơn cả top-1.
   - Tập trung bình nhỏ hơn 1 nghĩa là không thêm thông tin so với top-1.
5. **APS không ngẫu nhiên, theo đúng định nghĩa đã khai báo, không phù hợp với model này.**
   - `predict_proba` của HGB rất nhọn nên `q_hat` khoảng 0,999. Tập vì vậy gồm gần như mọi category (alpha=0,1 trung bình 5,04, không đạt A2), trừ trường hợp model rất tự tin.
   - Khi `p_top > q_hat`, ngay cả category top-1 cũng có score lớn hơn `q_hat`, nên tập bị **rỗng**. Đây là lý do coverage của Generic chỉ 64,8% / 38,2%.
   - Các bản APS thường gặp luôn giữ category top-1 trong tập, hoặc dùng bản ngẫu nhiên. Muốn đổi sang các bản đó phải khai báo protocol mới. Báo cáo này không sửa định nghĩa sau khi đã thấy kết quả.
6. **Tập category không phát hiện được benign bị flag nhầm.** Với LAC alpha=0,1, 96% benign FP nhận tập 1 phần tử. Kích thước tập không thể dùng làm tín hiệu "có thể là benign". Benign FP vẫn phải được nhận diện ở Tier-1 hoặc bởi analyst.

## Giới hạn

- Bảo đảm conformal giả định V_A và V_B hoán đổi được: hai nửa cùng giai đoạn validation, chia theo hash của record_id. Khi phân phối dịch theo thời gian (xem PR #126, kết luận `degrades`), coverage có thể giảm. Cần kiểm lại coverage khi giám sát online.
- Chỉ có một seed. Tier-2 train lại cho ra `model.joblib` sha256 `b362250a...`, khác byte với bản B chạy trên Windows. Top-1 khớp #122 nhưng `q_hat` gắn với đúng model này: `conformal.json` từ chối model khác.
- V_A cũng là cohort chọn lựa của #122. Ở đây V_A chỉ dùng để tính `q_hat`; alpha, phương pháp và ngưỡng từ chối đều được khai báo trước.
- Model (1,35 MB) không commit, theo quy ước bundle Tier-2 nằm trong `runs/`. Repo chỉ giữ `bundle/conformal.json` và `bundle/manifest.json` (có sha256 của model, metadata, receipt và conformal.json). Bundle đầy đủ được giữ ngoài repo và có thể dựng lại bằng các lệnh bên dưới.

## Tái lập

```sh
python -m ml.train_attack_category --dataset-root <dataset-v2> --output-root runs/ml-attack-category
python -m ml.fit_category_conformal --dataset-root <dataset-v2> \
  --tier2-bundle runs/ml-attack-category/<timestamp>/bundle --output-root runs/ml-attack-category-conformal
```

`<dataset-v2>` phải qua cùng bước kiểm provenance như trình train Tier-2: CSV dạng CRLF khớp receipt của Tier-1, và CSV đã chuẩn hóa LF khớp manifest chuẩn.

## File

- `conformal-report.json`: toàn bộ số liệu (4 config × 3 quần thể + benign), acceptance, kiểm nhất quán runtime (200/200 mẫu: `predict_set()` khớp tập tính theo lô).
- `bundle/conformal.json`, `bundle/manifest.json`: artifact đề xuất và manifest có checksum.
- `tier2-validation-report.json`: báo cáo top-1 của Tier-2 train lại trong cùng lần chạy.
- `rebuild-hash-check.json`, `crlf-receipt-check.json`, `run-log.txt`: bằng chứng dữ liệu và thời gian chạy.

## Giới hạn hiển thị và quyết định vòng review (v1.0.0)

- Tập category là giả thuyết phụ, rất mơ hồ (dev split: 174/206 attack được flag, 84%, có vector feature trùng hệt flow category khác), không phải kết luận chính.
- Coverage chỉ là biên: DoS 85,1% và Reconnaissance 86,1% dưới mục tiêu 90%. Khoảng 96% benign bị Tier-1 flag nhầm vẫn nhận tập một category, nên tập không chứng minh flow là tấn công.
- Không hiển thị `attack_category_score` hay `target_coverage` dưới dạng phần trăm hay "độ tin cậy".
- **Quyết định vòng review:** conformal chỉ để offline/report, không đưa lên UI ở v1.0.0. Chi tiết: `ml/README-attack-category-tier2.md`, mục "Giới hạn hiển thị và quyết định vòng review".

## Việc tiếp theo

- B review code, protocol và quyết định có giữ `selected = LAC@alpha=0.1` hay không.
- C quyết định có thêm trường optional (`category_set`, `set_size`, `conformal_config`) vào `PredictionResult` hay không.
- D quyết định có dùng tập category (khi `status = predicted_set`) trong query RAG hay không. Hiện `query_eligible` vẫn là false.
- Nếu cần bảo đảm coverage theo từng category, hoặc muốn thử bản APS có giữ top-1, phải khai báo protocol mới trước khi chạy.
