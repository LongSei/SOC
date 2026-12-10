# v1.0.0-B: nhiễu TTL lúc suy luận, bundle DEC04 seed 42 so với no_ttl (2026-12-10)

Đề xuất cho B (owner `ml/`). A thực hiện thay theo quyết định vòng review 4 (K3). Không đổi model, feature list, ngưỡng
hay policy; không train lại model production.

- Protocol khai báo trước: `data/protocols/ttl-perturbation.v1.json` (sha256 `7024b5d7...cf0a0`), commit `0eb8a87`,
  push trước khi chạy.
- Công cụ: `ml/experiments/ttl_perturbation.py`; test nhẹ `tests/ml/test_ttl_perturbation.py` (8 test, dữ liệu giả;
  chạy lại trên máy thuê trước khi chạy thật: 8 passed).
- Dữ liệu: dataset v2 dựng lại từ raw trên máy thuê, 12/12 artifact khớp hash `split_manifest.json`
  (`rebuild-hash-check.json`; bước này đọc byte file test chỉ để so checksum). Công cụ chỉ đọc train và validation,
  chấm mọi nhiễu trên V_B (102.817 dòng: 5.017 attack, 97.800 benign; P1 51.104 / P2 51.713). Không mở test.
- Model:
  - DEC04: bundle `v0.2.0-baseline-seed-42` (43 feature), t_R = 0.617296224162088. `metadata.json` và
    `training_receipt.json` khôi phục CRLF trên bản sao vì hash sau khôi phục khớp manifest; hai artifact còn lại khớp
    nguyên trạng.
  - no_ttl: 40 feature (bỏ `sttl`, `dttl`, `ct_state_ttl`), recipe như #156, train seed 42/43/44 chỉ để áp luật t_R
    DEC04. t_R = 0.7210418988995893, trùng #156. Mọi nhiễu chấm trên seed 42.
- File: `ttl-perturbation.json` (toàn bộ số), `summary.md` (bảng sinh tự động, gồm mọi nhánh phụ và recall theo họ),
  `run-log.txt`, `rebuild-hash-check.json`. Không commit model hay score từng dòng.

## Kết luận theo luật khai báo trước: **mở lại quyết định giữ TTL trước v1.0.0** (chỉ là đề xuất)

Luật: tồn tại k ∈ {±1, ±2, ±5} mà recall@t_R của DEC04 trên V_B giảm > 10 điểm và no_ttl giảm < 2 điểm (nhánh chính
`hop_shift_both`). Luật thỏa ở k = -1, -2, -5 (3/6 shift, không thỏa ở +1, +2, +5).

Đọc kèm hai điểm:

1. no_ttl không dùng cột TTL nào, nên vế "no_ttl giảm < 2 điểm" đúng theo cấu trúc (chênh score lớn nhất 0 ở mọi
   nhiễu). Thông tin thật của luật nằm ở vế DEC04.
2. Luật chỉ kích hoạt đề xuất xem lại. Quyết định giữ hay bỏ TTL thuộc B; ablation #156 cho thấy no_ttl kém hơn chút ở
   AP và recall@t_H, và LOFO #155 cho thấy no_ttl yếu hơn với Generic chưa thấy (48,3% so với 100%).

## Bảng chính: recall@t_R và FPR trên V_B

Mẫu số: 5.017 attack, 97.800 benign (P1: 714 attack / 50.390 benign; P2: 4.303 / 47.410). Wilson 95% trong ngoặc.
Nhánh `hop_shift_both`: `sttl` và `dttl` cùng dịch k, kẹp 0-255, `ct_state_ttl` giữ nguyên.

| Nhiễu | DEC04 recall [Wilson] | DEC04 FPR | DEC04 recall P1 / P2 | DEC04 FPR P1 / P2 | no_ttl recall [Wilson] | no_ttl FPR |
|---|---|---|---|---|---|---|
| Không nhiễu | 99,84% (5.009) [99,69; 99,92] | 1,380% (1.350) | 100,00% / 99,81% | 0,321% / 2,506% | 99,74% (5.004) [99,56; 99,85] | 1,395% (1.364) |
| Thay TTL = 31/29/0 | **0,22%** (11) [0,12; 0,39] | 0,000% (0) | 0,00% / 0,26% | 0,000% / 0,000% | 99,74% | 1,395% |
| Dịch -10 | 79,41% (3.984) [78,27; 80,51] | 1,206% (1.179) | 81,09% / 79,13% | 0,268% / 2,202% | 99,74% | 1,395% |
| Dịch -5 | 79,41% (3.984) [78,27; 80,51] | 1,206% | 81,09% / 79,13% | 0,268% / 2,202% | 99,74% | 1,395% |
| Dịch -2 | 79,41% (3.984) [78,27; 80,51] | 1,206% | 81,09% / 79,13% | 0,268% / 2,202% | 99,74% | 1,395% |
| Dịch -1 | **79,41%** (3.984) [78,27; 80,51] | 1,206% | 81,09% / 79,13% | 0,268% / 2,202% | 99,74% | 1,395% |
| Dịch +1 | 99,66% (5.000) [99,46; 99,79] | 1,275% (1.247) | 100,00% / 99,60% | 0,284% / 2,329% | 99,74% | 1,395% |
| Dịch +2 | 99,48% (4.991) [99,24; 99,65] | 1,520% (1.487) | 100,00% / 99,40% | 0,312% / 2,805% | 99,74% | 1,395% |
| Dịch +5 | 99,48% (4.991) [99,24; 99,65] | 1,252% (1.224) | 100,00% / 99,40% | 0,288% / 2,276% | 99,74% | 1,395% |
| Dịch +10 | 99,48% (4.991) [99,24; 99,65] | 1,252% (1.224) | 100,00% / 99,40% | 0,288% / 2,276% | 99,74% | 1,395% |

no_ttl có cùng recall/FPR (kể cả P1/P2: recall 99,58% / 99,77%, FPR 0,351% / 2,504%) ở mọi dòng.

Recall DEC04 theo họ khi dịch -1 (giống hệt -2, -5, -10): Exploits 40,1% (559/1.393) [37,6; 42,7], DoS 69,2%
(204/295), Analysis 75,9% (85/112), Worms 9/10, Generic 94,6% (1.203/1.271), Backdoor 98,2%, Reconnaissance 99,5%,
Fuzzers 99,4%, Shellcode 100%. Khi thay TTL = 31/29/0, mọi họ còn 0-1,8%. Bảng đủ ở `summary.md`.

## Nhánh phụ (mô tả, không đổi kết luận)

- Bộ TTL phổ biến nhất của benign train là 31/29/0 (1.507.608 dòng), trùng bộ cố định, nên nhánh
  `benign_swap_train_mode` không chấm lại (đúng protocol).
- Chỉ dịch `sttl`: -1..-10 giống nhánh chính (79,41%); +1..+10 gần như không đổi recall, FPR lên tới 1,664% ở +2.
- Chỉ dịch `dttl`: -1..-10 không đổi gì; +1..+10 recall 99,44-99,66%.
- `ct_state_ttl` gần như là hàm xác định của (state, sttl, dttl) trên train: 94/97 khóa thuần, 99,89% dòng train thuộc
  khóa thuần. Khi tính lại `ct_state_ttl` theo bảng train sau khi dịch (`hop_shift_both_lookup`), dịch -2 cho recall
  50,27% (2.522/5.017), FPR 0,943%; các shift khác giống nhánh chính. Số dòng được tính lại: 301-2.888 ở shift âm,
  96.854 ở +1, 0 ở +2..+10 (khóa mới không có trong train).

## Diễn giải

1. **Mong manh theo một hướng.** Giảm TTL dù chỉ 1 (tương ứng thêm một hop giữa nguồn và sensor) làm DEC04 mất 20,4
   điểm recall; giảm 1, 2, 5 hay 10 cho cùng một kết quả. Tăng TTL hầu như không ảnh hưởng. Mẫu này phù hợp với việc
   các cây chia đúng sát dưới các giá trị TTL kiểu attack của testbed (62, 254), nhưng card không kiểm trực tiếp cấu
   trúc cây.
2. **Thay TTL bằng giá trị Normal xóa gần hết phát hiện** (11/5.017 còn lại). Score attack giảm trung bình 0,98. Đây là
   cùng hiện tượng đã thấy trên fixture user study (#150) với bundle 37 feature.
3. **Không mâu thuẫn với ablation #156.** #156 cho thấy model train lại không có TTL vẫn gần như tốt bằng: thông tin
   TTL dư thừa khi train lại. Ở đây model đã train với TTL dựa vào TTL lúc suy luận, nên nếu TTL ngoài thực tế khác
   testbed thì DEC04 suy giảm còn no_ttl thì không.
4. **FPR giảm khi dịch âm** (1,380% xuống 1,206%, P2 2,506% xuống 2,202%): một phần FP mất đi cùng với TP, khớp phát
   hiện #138 rằng FP tập trung ở benign mang TTL kiểu attack.
5. Phạm vi: một testbed. Nhiễu ở đây áp đồng loạt lên mọi dòng V_B, là mô hình đơn giản của đổi số hop/NAT/giả mạo,
   không phải mô phỏng một mạng cụ thể.

## Đề xuất cho B

- Trước v1.0.0, B xem lại quyết định giữ TTL theo luật trên. Các lựa chọn có trong dữ liệu hiện có: giữ DEC04 và ghi
  rõ giới hạn (model card); chuyển sang biến thể không TTL (chi phí: AP -0,002, recall@t_H -1,2 điểm theo #156, Generic
  chưa thấy yếu hơn theo #155); hoặc thêm trigger drift phân phối TTL trong monitor. A không tự đổi model.
- Bất kể lựa chọn nào, monitor nên báo khi phân phối `sttl`/`dttl` lệch khỏi train.

## Chạy lại

```sh
python -m data.prepare_grouped --input-root RAW --output-root DS
python ml/experiments/ttl_perturbation.py --dataset-root DS \
  --bundle ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42 --output-dir OUT --restore-crlf
```

Chi phí: Vast CPU khoảng 10 phút x 0,0814 USD/giờ, ước tính 0,01-0,02 USD kể cả băng thông (trần 0,40 USD). Instance
đã hủy ngay sau khi kéo kết quả về.
