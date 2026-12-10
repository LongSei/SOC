# v1.0.0-A: phân tích ML theo đợt ghi, FP, ngưỡng t_H và hiệu chuẩn (không train lại)

- Protocol: `data/protocols/ml-slices.v1.json`, khai báo, commit và push trước khi chạy (commit `9c68cdc`).
- Công cụ: `evaluation/ml_slices.py`, test `tests/evaluation/test_ml_slices.py` (13 test với dữ liệu giả, chạy lại trên máy thuê trước khi chạy thật).
- Nguồn đề xuất: mục 3 (M1, M2, M5, M6) của báo cáo `llm/lab/reports/research-20261210/README.md` (branch `v1.0/d-rag-lab`).
- Chạy: máy thuê Vast (CPU), 2026-12-10, khoảng 8 phút. Chi phí ước tính 0,01-0,02 USD, trần được duyệt là 1,00 USD. Instance đã hủy ngay sau khi kéo kết quả về.
- Dataset v2 dựng lại từ raw, 12/12 artifact khớp hash (`rebuild-hash-check.json`). Bước kiểm hash có đọc byte của file test để so checksum. Sau đó các file `test_*` bị xóa trước khi chạy test và phân tích.
- Phân tích chỉ đọc validation (205.941 dòng: V_A 103.124, V_B 102.817). Không đọc train, không mở test, không train lại hay fit lại preprocessor.
- Không commit score từng dòng hay model.
- Bundle:
  - Bundle chính là baseline DEC04 seed 42 (`ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42`), với t_R = 0,617296 và t_H = 0,949629.
  - Seed 43/44 dùng cho M5 (ngưỡng chung như DEC04).
  - `ml/bundle` (37 feature, ngưỡng 0,85) là bundle app đang nạp mặc định. Chỉ báo mô tả.
- Kiểm score: score tính lại của ba seed khớp file score validation của B ở 205.941/205.941 dòng, chênh tối đa 3,3e-16. Ngưỡng t_H tính lại theo luật điểm là 0,949719, so với 0,949629 của DEC04.
- `metadata.json` và `training_receipt.json` của bundle B đã bị chuẩn hóa LF trong Git nên lệch hash trong manifest của bundle. Công cụ chỉ khôi phục CRLF khi bản CRLF khớp đúng hash đã ghi. `model.joblib` và `preprocessor.joblib` khớp nguyên trạng.

Chi tiết đầy đủ nằm ở `summary.md` (bảng) và `ml-slices.json` (mọi lát, mẫu số và khoảng tin cậy).

## Kết quả theo luật khai báo trước

| Phân tích | Luật | Kết luận |
|---|---|---|
| M1 | Khoảng Newcombe 95% của (P2 - P1) trên V_B không chứa 0 | FPR khác nhau ở cả t_R và t_H; recall không khác có ý nghĩa |
| M2 | share FP mang TTL kiểu attack >= 0,80 và lift >= 10 trên cả V_A và V_B | **supported** |
| M5 | FPR V_B <= 0,25% ở cả ba seed tại t_H_safe | **pass** (t_H_safe = 0,9522998) |
| M6 hiệu chuẩn | ECE V_B <= 0,5 x raw và Brier không tăng | isotonic và Platt đều **có ích** |
| M6 EM chuyển ngưỡng | sai số chính của EM <= 0,5 x sai số raw | **không có ích** ở cả 4 ô |

### M1: FPR theo đợt ghi (bundle chính seed 42, V_B)

| Ngưỡng | Lát | Recall [Wilson 95%] | FPR [Wilson 95%] |
|---|---|---|---|
| t_R | gộp | 99,84% [99,69; 99,92] | 1,380% [1,309; 1,455] |
| t_R | P1 (22/01) | 100,00% [99,46; 100,00] (714 attack) | 0,321% [0,276; 0,375] |
| t_R | P2 (17-18/02) | 99,81% [99,63; 99,91] (4.303 attack) | 2,506% [2,369; 2,650] |
| t_H | gộp | 90,81% [89,98; 91,58] | 0,258% [0,228; 0,291] |
| t_H | P1 | 91,74% [89,49; 93,54] | 0,054% [0,037; 0,078] |
| t_H | P2 | 90,66% [89,75; 91,49] | 0,475% [0,417; 0,541] |

- **FPR P2 trừ P1, khoảng Newcombe 95%:**
  - tại t_R: +2,18 điểm % [2,04; 2,34];
  - tại t_H: +0,42 điểm % [0,36; 0,49].
- **Recall:** chênh lệch giữa hai đợt không có ý nghĩa (t_R: -0,19 điểm %; t_H: -1,08 điểm %). Riêng Fuzzers tại t_H chênh rõ: 71,7% ở P1 so với 59,7% ở P2.
- **Theo file raw:**
  - File 1 hoàn toàn thuộc P1.
  - File 3 và 4 hoàn toàn thuộc P2.
  - File 2 chứa cả hai đợt; phần P1 của file 2 toàn là benign (38.331 dòng, 0 attack).
  - FPR tại t_R trên V_B: file 1 là 0,52%, file 2 là 1,01%, file 3 là 2,41%, file 4 là 2,51%.
  - Lát theo file raw cho cùng một thông tin với lát theo đợt.
- **Seed 43/44** cho kết quả gần như trùng với seed 42.
- **App bundle (ngưỡng 0,85)** có cùng hình dạng: FPR V_B 0,26% ở P1 và 1,78% ở P2; recall gộp 98,47%.

### M2: FP là gì (seed 42)

- **Tại t_R:**
  - V_B có 1.350 FP trên 97.800 benign; 1.188 FP thuộc P2. 100% FP có `sttl` thuộc {62, 254} hoặc `dttl` = 252.
  - V_A cho kết quả gần như vậy: 1.358/1.359 FP (99,93%).
- **Benign mang TTL kiểu attack:** chỉ có 1.847 dòng (1,9% benign V_B), nhưng 73,1% trong số đó bị gắn cờ. Trong 95.953 benign còn lại, FPR là 0,000% (0 FP).
  - Model gần như gắn cờ mọi flow có TTL kiểu attack.
  - FPR của model gần như bằng tỷ lệ benign mang TTL này.
- **Tại t_H:** 252 FP trên V_B, 100% mang TTL kiểu attack. FPR trong nhóm này giảm còn 13,6%.
- **Giá trị nổi bật trong FP:**
  - `sttl` = 254 chiếm 88,5% FP, `sttl` = 62 chiếm 11,5%;
  - `ct_state_ttl` = 1 hoặc 2;
  - `state` INT chiếm 23% FP (FPR trong nhóm 20,9%, lift 15).
  - `service` và `proto` không phân biệt FP; lift khoảng 1.
- **Feature tách FP khỏi TN rõ nhất (AUC FP so với TN):**
  - `sttl` 0,998; `ct_state_ttl` 0,995;
  - `dload` 0,024, nghĩa là FP có dload thấp hơn hẳn;
  - `dmeansz` 0,087;
  - tcprtt/synack/ackdat 0,80.
- **App bundle:** 975 FP trên V_B, 100% mang TTL kiểu attack.
- **Giới hạn diễn giải:**
  - Phân tích không xác định được các flow benign mang TTL 254/62 là nhiễu nhãn, flow từ cùng máy với attacker, hay benign thật.
  - Không dùng srcip/dstip.
  - Kết quả chỉ cho thấy model dựa vào TTL đến mức nào.

### M5: t_H có biên an toàn

- **Cách chọn:**
  - k_max = 214 FP trên 98.177 benign V_A, là mức lớn nhất có cận trên Wilson 95% <= 0,25%.
  - Luật điểm (FPR <= 0,25%) cho 245 FP.
  - Ngưỡng an toàn của từng seed: 0,951635 / 0,952300 / 0,951664. Ngưỡng chung là **t_H_safe = 0,9522998**.

| Ngưỡng | Seed | FPR V_A | FPR V_B [Wilson 95%] | Recall V_B | Alert V_B | FPR V_B P1 / P2 |
|---|---|---:|---|---:|---:|---|
| t_H_safe | 42 | 0,212% | 0,229% [0,201; 0,261] | 89,97% | 4.738 | 0,048% / 0,422% |
| t_H_safe | 43 | 0,218% | 0,236% [0,208; 0,269] | 90,01% | 4.747 | 0,050% / 0,435% |
| t_H_safe | 44 | 0,208% | 0,237% [0,209; 0,270] | 89,77% | 4.736 | 0,060% / 0,426% |
| t_H DEC04 | 42 | 0,246% | 0,258% [0,228; 0,291] | 90,81% | 4.808 | 0,054% / 0,475% |
| t_H DEC04 | 43 | 0,250% | 0,265% [0,235; 0,299] | 90,55% | 4.802 | 0,064% / 0,479% |
| t_H DEC04 | 44 | 0,236% | 0,274% [0,243; 0,309] | 90,49% | 4.808 | 0,071% / 0,489% |

- **Kết luận theo luật: pass.**
  - FPR V_B nằm trong khoảng 0,229-0,237% ở cả ba seed, dưới trần 0,25%.
  - Đổi lại, recall giảm khoảng 0,5-0,8 điểm %.
  - Seed 42 tại t_H_safe: Fuzzers còn 642/1.100, so với 680/1.100 tại t_H DEC04. Analysis, Backdoor, Shellcode và Worms không đổi.
- **Luật phụ, chặt hơn:** cận trên Wilson của FPR V_B <= 0,25% **không đạt** (0,261-0,270%). V_B chỉ có khoảng 98 nghìn benign nên khoảng tin cậy vẫn rộng khoảng ±0,03 điểm %.
- **P2 vẫn vượt trần** ngay cả tại t_H_safe: FPR V_B P2 khoảng 0,42-0,44%.
  - Chẩn đoán: nếu chọn ngưỡng an toàn riêng trên V_A P2 thì ngưỡng là 0,9695. Khi đó FPR V_B P2 là 0,207% nhưng recall P2 chỉ còn 86,9%.
  - Phần chẩn đoán này chỉ để mô tả, không phải đề xuất.
- **Số test cũ (chỉ trích lại):** report final `evaluation/reports/v0.5.0-A-final-ml` đã báo FPR tại t_H DEC04 trên test là 0,262-0,276%.
  - PR này không mở test và không tính t_H_safe trên test.
  - Không có số test nào được dùng để chọn ngưỡng.

### M6: hiệu chuẩn và điều chỉnh prior (seed 42, V_B)

| Cách | Brier gộp | ECE bin đều gộp | ECE P1 | ECE P2 |
|---|---:|---:|---:|---:|
| raw | 0,01031 | 0,01115 | 0,00267 | 0,01952 |
| isotonic (fit V_A) | 0,00469 | 0,00081 | 0,00055 | 0,00184 |
| Platt (fit V_A) | 0,00467 | 0,00058 | 0,00060 | 0,00122 |

- **Hiệu chuẩn:**
  - Score raw thổi cao: trung bình 5,99% so với tỷ lệ attack 4,88%.
  - Cả hai calibrator giảm ECE khoảng 14-19 lần và giảm Brier hơn một nửa, kể cả khi tách theo đợt.
  - App bundle cho kết quả tương tự: ECE 0,0114 giảm xuống 0,0009.
- **EM theo đợt:**
  - EM ước lượng prior gần đúng: P1 là 1,16%, so với giá trị thật 1,40%; P2 là 8,80%, so với 8,32%.
  - Nhưng posterior sau khi chỉnh lại **tệ hơn**: ECE P1 tăng từ 0,0006 lên 0,0023, ECE P2 tăng từ 0,0012 lên 0,0050.
  - Lý do: calibrator gộp đã khớp prior từng đợt (score trung bình P1 1,35%, P2 8,31%). Model đã "biết" đợt qua feature, nên chỉnh prior lần nữa là đếm trùng.
- **Chuyển ngưỡng giữa hai đợt** (chọn trên V_A đợt nguồn, chấm trên V_B đợt đích):

| Hướng | Mục tiêu | Raw: recall / FPR | EM: recall / FPR | Sai số raw | Sai số EM |
|---|---|---|---|---:|---:|
| P1 -> P2 | recall 0,995 | 99,28% / 2,19% | 99,91% / 2,57% | -0,0022 | +0,0041 |
| P1 -> P2 | FPR 0,25% | 98,51% / 1,875% | 99,88% / 2,53% | +0,0163 | +0,0228 |
| P2 -> P1 | recall 0,995 | 100,00% / 0,27% | 90,90% / 0,05% | +0,0050 | -0,0860 |
| P2 -> P1 | FPR 0,25% | 85,99% / 0,028% | 71,57% / 0,004% | -0,0022 | -0,0025 |

- **Ngưỡng theo recall chuyển được:** recall vẫn ở khoảng ±0,5 điểm % quanh 0,995.
- **Ngưỡng theo FPR không chuyển được:**
  - Ngưỡng chọn trên P1 cho FPR 1,88% trên P2, gấp 7,5 lần trần.
  - Ngưỡng oracle cho P2 là 0,963, so với 0,821 chọn trên P1.
- **EM làm sai số lớn hơn ở cả 4 ô.** Lệch FPR đến từ phân phối benign khác giữa hai đợt (benign mang TTL kiểu attack nhiều hơn ở P2), không phải từ prior. Điều chỉnh prior không sửa được loại dịch này.

## Giới hạn

- Validation là tập dùng để chọn t_R/t_H. Số trên V_A tại t_R/t_H có lạc quan; headline vì vậy báo trên V_B.
- t_H_safe chọn trên V_A và chỉ được xác nhận trên V_B. Chưa có tập độc lập thứ ba ngoài test; test không được mở.
- Chỉ có hai đợt ghi, nên chênh lệch đợt và chênh lệch file raw trùng nhau phần lớn.
- Lát hiếm nhỏ:
  - V_B P1 có 14 Analysis, 15 Backdoor, 9 Shellcode và 0 Worms.
  - Recall 100% của các lát này có khoảng Wilson rộng.
- Giả thuyết TTL được kiểm theo định nghĩa đã khai báo. Phân tích không chứng minh quan hệ nhân quả và không kiểm nhãn gốc.
- Luật M6 "có ích" chỉ xét ECE và Brier; chưa đánh giá tác động lên giao diện hay policy.

## Đề xuất cho B (không đổi model, ngưỡng hay policy trong PR này)

1. **Báo số theo đợt cạnh số gộp:** FPR tại t_R là 0,32% ở P1 và 2,51% ở P2. Số gộp 1,38% che chênh lệch này.
2. **Cân nhắc t_H_safe = 0,9523 thay cho t_H = 0,9496** nếu muốn giữ trần 0,25% với biên thống kê trên V_A. Cái giá là khoảng 0,8 điểm % recall ở tầng High, chủ yếu ở Fuzzers. Cần A+B thống nhất qua DEC04 mới, kèm review của C về tải alert.
3. **Đo mức phụ thuộc TTL bằng ablation (M3):** mọi FP đều mang TTL kiểu attack. M3 là thí nghiệm có train lại, ngoài phạm vi PR này.
4. **Nếu UI cần hiển thị "xác suất":** dùng Platt fit trên V_A (2 tham số; a = 1,271, b = -3,591 cho seed 42) và ghi rõ score đã hiệu chuẩn theo validation gộp.
5. **Không dùng EM điều chỉnh prior** để chuyển ngưỡng giữa các đợt hay luồng mới. Muốn giữ FPR cho một luồng mới thì cần ngưỡng chọn trên benign của chính luồng đó, hoặc monitor FPR (#121).
