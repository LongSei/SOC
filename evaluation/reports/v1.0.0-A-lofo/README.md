# v1.0.0-A: audit điểm mù leave-one-family-out (LOFO) và novelty IsolationForest

Đề xuất cho B (owner `ml/`). A không đổi model, preprocessing, ngưỡng hay policy đang dùng.

- Protocol khai báo trước: `data/protocols/lofo-novelty.v1.json` (sha256 `9ef237de...0a70103`, commit `eeb6b4e`, push trước khi chạy).
- Tool: `evaluation/lofo_audit.py`, chạy tại commit `6dfe15c` trên máy thuê; test nhẹ `tests/evaluation/test_lofo_audit.py` (dữ liệu giả).
- Dữ liệu: dataset v2 dựng lại từ raw, 12/12 hash khớp `split_manifest.json` (`rebuild-hash-check.json`). Chỉ train và validation; test không mở.
- File: `lofo.json` (toàn bộ số, sinh tự động), `summary.md` (bảng sinh tự động), `run-log.txt`, `rebuild-hash-check.json`. Điểm từng dòng và model không commit.

## Kết luận theo luật khai báo trước

**Âm tính ở cả hai biến thể: không đề xuất novelty IsolationForest.**

| Biến thể | Macro recall tầng (a), HGB@t_R | HGB@t_M (hạ ngưỡng khớp FPR) | HGB OR IsolationForest | D = OR IF - t_M | Tăng FPR V_B (OR IF) | Tăng FPR V_B P2 (OR IF) | Quyết định |
|---|---:|---:|---:|---:|---:|---:|---|
| full (43 feature) | 84,8% [84,5; 85,1] | 87,2% [86,7; 87,6] | 85,4% [85,1; 85,8] | -1,7 điểm [-2,1; -1,4] | +0,081 điểm | +0,102 điểm | negative |
| no_ttl (40 feature) | 74,8% [74,0; 75,6] | 80,4% [79,6; 81,2] | 75,0% [74,2; 75,8] | -5,4 điểm [-6,1; -4,7] | +0,107 điểm | +0,205 điểm | negative |

Ngoặc vuông: CI 95% bootstrap cụm (2.000 lần, cụm = vector 43 feature trùng hệt, ghép cặp giữa hai detector). Họ gộp macro (đủ 30 vector duy nhất ở tầng (a) trên V_B): Generic, Exploits, Fuzzers, DoS, Reconnaissance, Shellcode. Analysis (28), Backdoor (16), Worms (9) không đủ và chỉ báo mô tả. Mức tăng FPR là trung bình qua 9 fold so với HGB@t_R cùng fold.

Hai điều kiện FPR đạt (tổng V_B <= 0,15 điểm, P2 <= 0,25 điểm) nhưng điều kiện chính trượt: với cùng ngân sách 0,10 điểm FPR trên V_A, hạ ngưỡng HGB bắt được nhiều flow của họ chưa biết hơn thêm IsolationForest. kNN (chỉ để so, không đề xuất serving) cũng không hơn: 84,9% (full) và 75,3% (no_ttl).

## Bảng điểm mù theo họ và tầng (biến thể full, V_B)

Recall theo dòng, số phát hiện / số dòng, Wilson 95% cho cột HGB@t_R. "Tham chiếu" là model train đủ 9 họ (không bỏ họ nào), ngưỡng t_R của chính nó. Các cột còn lại là model của fold bỏ đúng họ đó khỏi train.

| Họ bị bỏ | Tham chiếu (gộp) | HGB@t_R gộp | HGB@t_R tầng (a) | HGB@t_R tầng (b) | HGB@t_M (a) | HGB OR IF (a) | IF riêng (a) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Generic | 1271/1271 (100%) | 1271/1271 (100%) [99,7; 100] | 1173/1173 (100%) | 98/98 (100%) | 100% | 100% | 20,0% |
| Exploits | 1393/1393 (100%) | 1379/1393 (99,0%) [98,3; 99,4] | 1259/1273 (98,9%) | 120/120 (100%) | 99,1% | 98,9% | 5,1% |
| **Fuzzers** | 1096/1100 (99,6%) | **210/1100 (19,1%) [16,9; 21,5]** | **99/987 (10,0%)** [8,3; 12,1] | 111/113 (98,2%) | 23,9% | 13,8% | 5,0% |
| DoS | 295/295 (100%) | 295/295 (100%) [98,7; 100] | 200/200 (100%) | 95/95 (100%) | 100% | 100% | 10,0% |
| Reconnaissance | 661/662 (99,8%) | 661/662 (99,8%) [99,1; 100] | 572/573 (99,8%) | 89/89 (100%) | 100% | 99,8% | 0,7% |
| Analysis (mô tả) | 109/112 (97,3%) | 92/112 (82,1%) [74,0; 88,1] | **8/28 (28,6%)** [15,3; 47,1] | 84/84 (100%) | 57,1% | 32,1% | 3,6% |
| Backdoor (mô tả) | 109/109 (100%) | 109/109 (100%) [96,6; 100] | 16/16 (100%) | 93/93 (100%) | 100% | 100% | 0% |
| Shellcode | 65/65 (100%) | 65/65 (100%) [94,4; 100] | 65/65 (100%) | 0/0 | 100% | 100% | 0% |
| Worms (mô tả) | 10/10 (100%) | 10/10 (100%) [72,2; 100] | 9/9 (100%) | 1/1 (100%) | 100% | 100% | 0% |

Biến thể no_ttl (bỏ sttl, dttl, ct_state_ttl), chỉ các họ khác full:

| Họ bị bỏ | Tham chiếu no_ttl | HGB@t_R gộp | HGB@t_R tầng (a) | HGB@t_M (a) | HGB OR IF (a) |
|---|---:|---:|---:|---:|---:|
| **Generic** | 1271/1271 (100%) | **614/1271 (48,3%) [45,6; 51,1]** | **516/1173 (44,0%)** | 60,0% | 45,3% |
| Exploits | 1390/1393 (99,8%) | 1345/1393 (96,6%) | 1225/1273 (96,2%) | 96,3% | 96,2% |
| Fuzzers | 1094/1100 (99,5%) | 226/1100 (20,5%) | 114/987 (11,6%) | 27,0% | 11,6% |
| DoS | 295/295 (100%) | 289/295 (98,0%) | 194/200 (97,0%) | 99,0% | 97,0% |

Số đầy đủ (mọi họ, mọi detector, FPR theo fold, P1/P2, recall attack đã biết) ở `summary.md` và `lofo.json`.

## Diễn giải

1. **Điểm mù thật chỉ có ở Fuzzers (và Analysis, mẫu nhỏ).** Khi Fuzzers không có trong train, HGB tại t_R bắt 19,1% flow Fuzzers trên V_B; tầng vector chỉ thuộc Fuzzers còn 10,0%. Khi Fuzzers có trong train, recall là 99,6%. Analysis tầng (a) 8/28; Analysis tầng (b) 84/84 vì vector trùng hệt các họ khác. Các họ còn lại vẫn được bắt gần đủ dù chưa thấy khi train, nghĩa là model học một vùng "attack" chung chứ không học riêng từng họ.
2. **Tầng (b) gần như luôn được bắt (98-100%).** Các flow có vector trùng hệt với họ khác được phát hiện vì các họ đó vẫn ở trong train. Bảng điểm mù vì vậy phải đọc ở tầng (a).
3. **Generic khi chưa thấy dựa vào nhóm TTL.** Ở full, bỏ Generic khỏi train vẫn bắt 100%; ở no_ttl chỉ còn 48,3%. Đây là bằng chứng bổ sung cho M3 (ablation TTL, nhánh `v1.0/a-ml-ablation`): TTL là thứ giúp model tổng quát sang Generic chưa thấy, nên bỏ nhóm TTL làm điểm mù rộng hơn. Không suy ra TTL là shortcut có hại từ số này.
4. **IsolationForest trên Normal ít giúp.** Ở ngân sách 0,10 điểm FPR, IsolationForest riêng chỉ bắt 0-20% flow tầng (a), và phần bắt thêm cho Fuzzers (+3,8 điểm) nhỏ hơn phần hạ ngưỡng HGB cùng ngân sách (+13,9 điểm). Phần lớn flow Fuzzers chưa biết nằm trong vùng giống Normal theo cả hai cách nhìn.
5. **Quan sát phụ (mô tả, không thuộc luật): Fuzzers trong train kéo FPR lên.** Fold bỏ Fuzzers có FPR V_B tại t_R 0,199% (P2 0,340%) so với khoảng 1,3% (P2 khoảng 2,4%) ở các fold khác và model tham chiếu (1,32%, P2 2,41%, khớp mức 2,51% của #126). Tức là phần lớn FP, nhất là ở P2, nằm ở vùng Normal giống Fuzzers. B có thể xem cùng phân tích FP (M2, nhánh `v1.0/a-ml-slices`).

## Định nghĩa tầng: chỗ khác với brief (đã khai báo trong protocol trước khi chạy)

Brief định nghĩa tầng (b) là vector trùng hệt flow của họ khác còn trong train. Dataset v2 chia split theo nhóm 43 feature (`data/reports/unsw-nb15-dataset-v2/verification.json`: 0 nhóm feature chung giữa train và validation), nên tầng này rỗng theo cấu trúc; tool đã đếm và xác nhận 0 dòng trùng train ở mọi họ. Protocol thay bằng: tầng (b) = vector trùng hệt một dòng attack của họ khác trong train hoặc validation (thực tế nằm trong validation), tầng (a) = còn lại. Mô tả phụ "gần trùng train" (bỏ sport, stcpb, dtcpb) cũng gần rỗng: 1 dòng Generic và 1 dòng Reconnaissance. Nghĩa là ở dataset v2, flow validation của họ bị bỏ gần như không bao giờ trùng train, kể cả khi bỏ cổng nguồn và số thứ tự TCP.

## Kiểm tra và giới hạn

- t_R mỗi fold chọn trên V_A với Normal và attack đã biết (luật DEC04, recall 0,998, hàm `max_recall_threshold` của B). Kiểm xác nhận DEC04 (recall attack đã biết trên V_B >= 0,995): đạt ở cả 9 fold của full; ở no_ttl, fold Exploits chỉ đạt 99,45% (không qua).
- Ngân sách FPR trên V_A: B_A = 98 FP (floor 0,001 x 98.177 Normal V_A). HGB@t_M thêm đúng 98 FP trên V_A ở mọi fold; HGB OR IF thêm 74-98 (full) và 97 (no_ttl) do hòa điểm ở biên.
- Ở no_ttl, phần FP mà IsolationForest thêm trên V_B giống hệt nhau ở mọi fold (105 dòng Normal): các điểm Normal bất thường nhất theo IsolationForest không bị HGB nào flag nên ngưỡng u không đổi giữa các fold. Không phải lỗi, nhưng cho thấy IsolationForest và HGB nhìn các vùng khác nhau.
- Một seed (42); CI chỉ phản ánh biến thiên mẫu V_B, không phản ánh biến thiên khi train. Mỗi họ có một fold nên macro trộn 9 model.
- Model 100 vòng ở mọi fold (n_iter = max_iter = 100), như bundle mẫu; không tune.
- Không mở test; không dùng t_H; không đổi siêu tham số sau khi xem kết quả.

## Số đếm

Train 1.647.531 dòng (Normal 1.567.817). V_A 103.124 dòng (Normal 98.177), V_B 102.817 dòng (Normal 97.800; P1 50.390, P2 47.410). Không có dòng đợt unknown. Attack trên V_B: Generic 1.271, Exploits 1.393, Fuzzers 1.100, DoS 295, Reconnaissance 662, Analysis 112, Backdoor 109, Shellcode 65, Worms 10. Số dòng/vector theo tầng ở `summary.md`.

## Chạy lại

```sh
python -m data.prepare_grouped --input-root RAW --output-root DS
python -m evaluation.lofo_audit --dataset-root DS \
  --template-bundle BUNDLE_SEED42_TU_COMMIT_40b792c --output-dir OUT
```

Máy thuê Vast CPU (20 vCPU hiệu dụng, 63 GB), khoảng 30 phút cho phần chạy chính; thuê khoảng 39 phút, ước tính khoảng 0,06 USD (trần 0,80 USD). Instance đã hủy.

## Việc cho B

- Xem bảng điểm mù: Fuzzers là họ duy nhất model không tổng quát được khi chưa thấy; quyết định có cần nguồn tín hiệu khác cho Fuzzers hay không (không phải IsolationForest trên Normal theo kết quả này).
- Đọc cùng M3: bỏ nhóm TTL làm điểm mù Generic xuất hiện (100% xuống 48%).
- Xem quan sát phụ về Fuzzers và FP ở P2 cùng M2.
