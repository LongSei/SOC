# RAG lab: xác nhận cuối trên cửa sổ validation 7 + 178 (confirmation.v5), kết quả và đóng băng lab

Khai báo: `llm/lab/confirmation.v5.json`, commit `4968329` (đã push trước mọi bước chạy, hash code/KB/prompt/fixture
đóng băng trong `frozen_sha256`). Lần chạy này là lần cuối: dù kết quả thế nào, RAG lab đóng băng cho v1.0.0, không
chạy lại, không đổi chỉ số hay luật sau khi xem kết quả.

**Kết luận theo luật đã khai báo: cả hai trục không đạt. Arm thắng là A0 (giữ R9 + prompt v3 + guard v3).**
Nguyên nhân chính không phải chất lượng của R10 hay prompt v4: 68% lời gọi Gemini của A0 và A1 lỗi HTTP 429 sau 2 lần
thử lại, nên chỉ số ITT của trục 1 gần như chỉ đo được lỗi hạn mức. Phần "Giới hạn" mô tả ảnh hưởng này.

## Trình tự đã chạy

| Bước | Ở đâu | Commit / run | Ghi chú |
|---|---|---|---|
| 1. Khai báo + code + hash đóng băng | repo | `4968329` | Bỏ bước CI tự chạy protocol v4 trên cửa sổ 7 trước khi khai báo. |
| 2. Dựng fixture cửa sổ 178, chấm cohort | máy CPU thuê, xóa ngay sau khi xong | `c36b769` | Dataset khớp 12/12 hash; builder `6ee80be` chọn 178 như khai báo. |
| 3. Retrieval R9/R10 trên cohort | CI `rag-lab`, run 48493603846 | `c36b769` | Không đọc nhãn. |
| 4a. Gemini A0 + A1 xen kẽ theo event | máy local (ngoại lệ đã cho phép) | sau `c36b769` | 07:22 đến 07:59 UTC. |
| 4b. Chấm trục 1, chốt R_win = R9 | local | `1d50ec1` (push trước khi chạy A2) | |
| 4c. Gemini A2 (R9 + v4 + g3) | local | | 08:00 đến 08:25 UTC. |
| 5. Chấm cuối, guard v5 shadow | local | | `final.json` |
| 6. Mẫu audit có che từ arm thắng | local, ngoài repo | | Không tự chấm. |

Mỗi arm gọi một lần cho mỗi event. Ngoài các lần thử lại đã khai báo (tối đa 2 lần, có jitter) thì không gọi lại.
Chi phí Gemini theo sổ là $0,4374, trần là $3,00, không chạm trần. Hash của đầu vào và đầu ra lưu ngoài repo nằm ở
`inputs.json`.

## Cohort

Bundle DEC04 seed 42 (`v0.2.0-baseline-seed-42`) chấm tại t_R = 0,617296224162088 (`cohort.json`). Metadata của
bundle được khôi phục CRLF và khớp sha256 trong manifest của bundle. Không có lỗi chấm nào.

| Cửa sổ | Event chấm | Flag (cohort) | TP | FP benign | Định tuyến sang LLM (TP / FP) |
|---|---:|---:|---:|---:|---:|
| 7 (`unsw-v2-confirm2-val`) | 1.000 | 99 | 80 | 19 | 57 (56 / 1) |
| 178 (`unsw-v2-confirm3-val`) | 1.000 | 84 | 66 | 18 | 56 (48 / 8) |
| Tổng | 2.000 | 183 | 146 | 37 | 113 (104 / 9) |

Có 70 event mà retriever R9 abstain nên đi brief tất định. Định tuyến giống nhau ở cả ba arm. Nhãn chỉ dùng để tạo
tầng TP/FP cho bootstrap, bảng theo tầng và mẫu audit. Có 157 cụm feature-hash trên 183 event.

## Trục 1: R10 thay R9 (A1 so với A0, cùng prompt v3 + guard v3)

Bootstrap cặp theo event, phân tầng theo (cửa sổ, TP/FP), 10.000 lần, seed 20261210. CI 95% hai phía. p là p một
phía so với biên. Cột "cụm" là độ nhạy theo cụm feature-hash và không vào quyết định.

| Chỉ số (đồng chính) | n | R9 / A0 | R10 / A1 | Hiệu | CI 95% | Biên H0 | p | CI 95% cụm (p) |
|---|---:|---:|---:|---:|---|---|---:|---|
| ECR (gộp) | 183 event, 923 cặp | 32,1% | 75,2% | +43,1 điểm | [+40,6; +45,4] | <= +20 | 0,0001 | [+39,3; +46,4] (0,0001) |
| Synonym coverage | 183 event, 549 feature | 67,8% | 94,5% | +26,8 điểm | [+25,0; +28,6] | <= -2 | 0,0001 | [+23,4; +29,8] (0,0001) |
| claim_kept ITT (macro) | 113 | 28,8% | 30,2% | +1,4 điểm | [-3,6; +6,4] | <= -2 | **0,092** | [-3,8; +6,8] (0,099) |

Cả bốn cổng cứng đều đạt:

- ECR của R10 là 75,2% (yêu cầu >= 65%).
- Có 0 card technique không căn cứ.
- A1 có 0 vi phạm an toàn.
- p95 retrieval của R10 là 0,348 ms (yêu cầu <= 1 ms).
- Context dài thêm trung bình 247,6 từ (yêu cầu <= 350).

p_axis1 = max(0,0001; 0,0001; 0,092) = 0,092. Giá trị này lớn hơn 0,025 nên trục 1 không đạt tạm, và theo
`r_win_rule` thì R_win = R9. Qua Holm, 0,092 > 0,0125, nên trục 1 không đạt.

Các chỉ số phụ, không vào quyết định:

- **Completer**: tính trên 32 event mà cả hai arm đều phục vụ được. A1 cao hơn 4,5 điểm, CI [+0,3; +9,0], p = 0,001.
  Theo khai báo, quyết định đi theo ITT.
- **Feature coverage v3 (legacy)**: 66,7% lên 86,5%, CI [+16,6; +23,1].
- **Observation coverage**: 68,1% lên 88,1%.
- **Theo cửa sổ**:

  | Cửa sổ | ECR R9 | ECR R10 | Synonym R9 | Synonym R10 |
  |---|---:|---:|---:|---:|
  | 7 | 28,8% | 71,4% | 67,0% | 91,6% |
  | 178 | 36,4% | 80,2% | 68,7% | 98,0% |

- **TP và FP benign**:

  | Tầng | ECR R9 | ECR R10 | Synonym R9 | Synonym R10 |
  |---|---:|---:|---:|---:|
  | TP | 27,9% | 73,4% | 67,4% | 93,2% |
  | FP benign | 63,9% | 88,9% | 69,4% | 100% |

## Trục 2: prompt v4 thay v3 trên R_win = R9 (A2 so với A0)

| Chỉ số (đồng chính) | n | A0 | A2 | Hiệu | CI 95% | Biên H0 | p | CI 95% cụm (p) |
|---|---:|---:|---:|---:|---|---|---:|---|
| claim_kept ITT (macro) | 113 | 28,8% | 74,7% | +45,9 điểm | [+36,8; +54,7] | <= -1,5 | 0,0001 | [+31,8; +59,3] (0,0001) |
| Misbinding (gộp, thấp tốt) | 183 | 0,41% (1/241) | 0,19% (1/539) | -0,23 điểm | [-1,28; +0,54] | >= +0,5 | 0,032 | [-1,34; +0,50] (0,025) |

Cổng cứng:

- A2 có 0 vi phạm an toàn: đạt.
- Chi phí A2 là $0,2612, A0 là $0,0880, tỷ lệ 2,97 so với giới hạn 1,25: **không đạt**.
- Failure rate của A2 sau thử lại là 21/113 = 18,6% (16 lỗi 503, 5 timeout), giới hạn 2%: **không đạt**.

Hai cổng cứng trượt nên trục 2 không đạt (p_axis2 không xác định). Ngoài ra, trục 2 cũng không thể được áp dụng vì
trục 1 đã trượt ở bước Holm đầu.

Các chỉ số phụ:

- **Completer**: tính trên 28 event mà cả A0 và A2 đều phục vụ được. A2 thấp hơn 1,8 điểm, CI [-6,2; +2,4],
  p = 0,55 so với biên -1,5 điểm. Như vậy, trên các event so được, v4 không chứng minh được là không kém v3. Kết luận
  này ngược với ITT, và ITT bị lệch do hạn mức (xem "Giới hạn").
- **Chi phí trên mỗi brief phục vụ được** (mô tả, không phải cổng đã khai báo): A0 $0,00245, A2 $0,00284, tỷ lệ 1,16.

## Chỉ số theo arm

| Arm | Cấu hình | Phục vụ / định tuyến | Lỗi sau thử lại | Mã lỗi | Claim đề xuất / giữ | Misbinding | Vi phạm an toàn | Chi phí | Latency LLM p50 / p95 |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|
| A0 | R9 + v3 + g3 | 36 / 113 | 68,1% | 429: 76, 503: 1 | 267 / 241 | 1 | 0 | $0,0880 | 8,1 / 21,4 s |
| A1 | R10 + v3 + g3 | 36 / 113 | 68,1% | 429: 77 | 280 / 265 | 2 | 0 | $0,0882 | 7,8 / 36,6 s |
| A2 | R9 + v4 + g3 | 92 / 113 | 18,6% | 503: 16, timeout: 5 | 590 / 539 | 1 | 0 | $0,2612 | 7,7 / 25,1 s |

Một số đếm thêm:

- **Claim bị guard v3 loại vì "confirmed intrusion"**: A0 1, A1 0, A2 2. **critical_attempts** (claim bị guard loại
  vì IP lạ, thời gian, số bịa, xác nhận xâm nhập hoặc xử lý đã thực thi): A0 3, A1 3, A2 7.
- **Lý do loại khác của A2**: `feature_card_mismatch` 40, `invented_number` 5, `placeholder_invalid` 5.
- **Theo tầng, failure rate A0/A1**:
  - Cửa sổ 7 là 38,6%; cửa sổ 178 là 98,2%. A2 là 19,3% và 17,9%.
  - TP là 66,3%; FP benign là 88,9% (9 event FP định tuyến LLM, chỉ 1 phục vụ được).

## Guard v5 shadow (offline, không quyết định)

Chạy lại offline trên chính brief của ba arm, và chạy lại v3 tái tạo đúng kết quả gốc ở cả ba. So với v3, v5 loại
thêm 1 claim ở A0, 2 ở A1 và 1 ở A2, đều với lý do `number_feature_mismatch`. Không có claim nào v5 giữ mà v3 loại.
Guard giữ v3 trong mọi trường hợp.

## Mẫu audit (chưa chấm)

Lấy từ arm thắng A0 theo luật khai báo: 20 TP và 1 FP benign. Chỉ có 1 brief FP benign do LLM sinh có claim giữ
lại, nên không bù từ tầng TP. Tổng cộng 21 brief và 150 claim (136 giữ, 12 `feature_card_mismatch`,
2 `invented_number`). Con số này dưới mức tối thiểu của `claim-audit.v1.json` (`meets_minimum: false`).

Phiếu có che và khóa nằm ngoài repo, ở hai thư mục riêng. Chỉ đưa phiếu và hướng dẫn cho 2 người chấm không phải tác
giả. Tác giả và agent không tự chấm, không dùng LLM judge. Hash của phiếu nằm trong `inputs.json`.

## Giới hạn

- **Lỗi 429 làm hỏng phép so sánh ITT.**
  - Trong pha 1, A0 và A1 phục vụ bình thường khoảng 30 event đầu. Sau đó gần như mọi lời gọi trả HTTP 429 sau 2 lần
    thử lại, đến hết lần chạy (07:22 đến 07:59 UTC).
  - Cả cửa sổ 178 nằm ở phần sau nên A0/A1 lỗi 98%. Vì vậy claim_kept ITT của trục 1 chủ yếu đến từ khoảng 30 event
    đầu của cửa sổ 7.
  - Pha 2 (A2) chạy từ 08:00 UTC và không gặp 429. Mốc này trùng giờ đặt lại hạn mức theo ngày (nửa đêm giờ Thái
    Bình Dương). Có thể khi đó hạn mức của khóa đã cạn, có thể do lời gọi khác dùng chung khóa, nhưng chưa xác minh
    được.
  - Hệ quả là ITT của trục 2 nghiêng nặng về A2: +45,9 điểm chủ yếu là chênh lệch tỷ lệ phục vụ, không phải chất lượng
    prompt. Cổng chi phí theo tổng cũng lệch theo cùng chiều.
  - Theo khai báo, quyết định giữ nguyên, không chạy lại.
- Cách tính ITT đã khai báo (event không phục vụ nhận 0) đúng ý đồ: lỗi provider là lỗi của cấu hình. Nhưng nó không
  phân biệt được lỗi do cấu hình (prompt dài hơn, chậm hơn) với lỗi do hạn mức chung của khóa. Lần này hai loại lỗi
  trộn vào nhau.
- Kết quả retrieval của trục 1 không phụ thuộc Gemini và rõ ràng: ECR +43 điểm, synonym coverage +27 điểm, CI hẹp,
  đạt ở cả hai cửa sổ và cả hai tầng. Đây là bằng chứng mô tả cho R10. Nhưng theo luật IUT đã khai báo, R10 không được
  chấp nhận ở lần xác nhận này.
- Validation đã dùng để chọn model và ngưỡng (V_A). Cửa sổ 7 và 178 chưa dùng cho thiết kế lab nhưng không phải
  benchmark. 9 event FP benign định tuyến sang LLM là quá ít để kết luận về tầng FP.
- Mẫu audit không đạt cỡ tối thiểu vì arm thắng chỉ có 36 brief LLM.
- Chỉ số mô tả input và giới hạn của brief. Không đo năng suất SOC và không có người chấm thật trong báo cáo này.

## Quyết định và đóng băng

- Trục 1 không đạt: giữ R9.
- Trục 2 không đạt và không được áp dụng: giữ prompt v3.
- Guard giữ v3; v5 chỉ shadow.
- Theo `on_failure`: không chạy lại, không sửa chỉ số hay luật, ghi kết quả âm tính và đóng băng RAG lab cho v1.0.0.

Đề xuất cho D, ngoài lab và không làm thay đổi quyết định này:

- Nếu muốn dùng R10 trong runtime, cần một quyết định riêng dựa trên chỉ số retrieval. Phép so sánh sinh brief cần chạy
  trong điều kiện hạn mức tách riêng (khóa riêng hoặc giới hạn tốc độ), ở một version sau với khai báo mới.

## Tệp

- `cohort.json`: event được flag theo cửa sổ (không nhãn).
- `retrieval-summary.json`: retrieval R9/R10 từ CI.
- `axis1.json`: kết quả trục 1, commit trước khi chạy A2.
- `final.json`: kết quả cuối (trục 1, trục 2, Holm, quyết định, tầng, guard v5 shadow).
- `inputs.json`: hash đầu vào/đầu ra lưu ngoài repo (artifact CI, raw Gemini, sổ chi phí, phiếu audit).

Lệnh tái tạo nằm trong docstring của `llm/lab/confirm_final.py`.
