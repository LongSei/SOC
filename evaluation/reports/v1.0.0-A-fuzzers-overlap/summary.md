# K1: vùng chồng lấn Fuzzers-benign (chỉ train + V_A)

**Kết luận theo luật:** `propose_K2_after_v1.0.0`. FP V_A (seed 42) = 1312 / 98177 benign; ngoài va chạm trùng hệt với Fuzzers: 1.336% FPR (ngưỡng 0,500 điểm); truy được về va chạm chéo nhãn có thể kiểm: 37 (2.8%, ngưỡng 30%).

## (a) Va chạm benign-họ trong train

| Khóa | Họ | Benign train trùng khóa họ | Dòng họ trùng khóa benign | Số khóa chung |
|---|---|---|---|---|
| exact43 | Fuzzers | 0 (0.000%) | 0/17512 (0.00%) | 0 |
| exact43 | any_attack | 0 (0.000%) | 0/79714 (0.00%) | 0 |
| exact43 | Exploits | 0 (0.000%) | 0/22011 (0.00%) | 0 |
| exact43 | Generic | 0 (0.000%) | 0/20302 (0.00%) | 0 |
| exact43 | Reconnaissance | 0 (0.000%) | 0/10693 (0.00%) | 0 |
| exact43 | DoS | 0 (0.000%) | 0/4504 (0.00%) | 0 |
| strict | Fuzzers | 705 (0.045%) | 642/17512 (3.67%) | 340 |
| strict | any_attack | 705 (0.045%) | 642/79714 (0.81%) | 340 |
| strict | Exploits | 0 (0.000%) | 0/22011 (0.00%) | 0 |
| strict | Generic | 0 (0.000%) | 0/20302 (0.00%) | 0 |
| strict | Reconnaissance | 0 (0.000%) | 0/10693 (0.00%) | 0 |
| strict | DoS | 0 (0.000%) | 0/4504 (0.00%) | 0 |
| strict_noTTL | Fuzzers | 705 (0.045%) | 642/17512 (3.67%) | 340 |
| strict_noTTL | any_attack | 713 (0.045%) | 647/79714 (0.81%) | 345 |
| strict_noTTL | Exploits | 2 (0.000%) | 1/22011 (0.00%) | 1 |
| strict_noTTL | Generic | 5 (0.000%) | 3/20302 (0.01%) | 3 |
| strict_noTTL | Reconnaissance | 0 (0.000%) | 0/10693 (0.00%) | 0 |
| strict_noTTL | DoS | 1 (0.000%) | 1/4504 (0.02%) | 1 |

## (b) FP V_A tại t_R theo khóa (seed chính)

| Cờ | FP | Tỷ lệ FP | Điểm FPR | Benign không FP (đối chứng) |
|---|---|---|---|---|
| exact43:train_Fuzzers | 0 | 0.0% | 0.000% | 0.000% |
| exact43:train_attack | 0 | 0.0% | 0.000% | 0.000% |
| exact43:train_or_V_A_Fuzzers | 0 | 0.0% | 0.000% | 0.000% |
| strict:train_Fuzzers | 37 | 2.8% | 0.038% | 0.000% |
| strict:train_attack | 37 | 2.8% | 0.038% | 0.000% |
| strict:train_or_V_A_Fuzzers | 39 | 3.0% | 0.040% | 0.000% |
| strict_noTTL:train_Fuzzers | 37 | 2.8% | 0.038% | 0.000% |
| strict_noTTL:train_attack | 37 | 2.8% | 0.038% | 0.000% |
| strict_noTTL:train_or_V_A_Fuzzers | 39 | 3.0% | 0.040% | 0.000% |

FP theo tầng TTL: sttl_62 131, sttl_254 1180, dttl_252 0, other 1
FP theo đợt: P1 176/50579, P2 1136/47598, unknown 0/0

## Khoảng cách (mô tả)

| Tập | n | Gần Fuzzers train hơn benign train | d_F <= 0,25 |
|---|---|---|---|
| V_A_fp_seed42 | 1312 | 28.5% | 3.7% |
| V_A_benign_non_fp_sample | 5000 | 0.0% | 0.0% |
| V_A_Fuzzers | 1033 | 62.4% | 9.1% |

## (c) Phân rã mức giảm FPR V_A khi bỏ Fuzzers khỏi train

| Seed | t_full | t_noF | FPR A (full, t_full) | FPR B (noF, t_full) | FPR C (noF, t_noF) | Dịch biên (Shapley) | Chọn lại ngưỡng (Shapley) |
|---|---|---|---|---|---|---|---|
| 42 | 0.683783 | 0.658194 | 1.336% | 0.173% | 0.182% | 1.130 điểm | 0.024 điểm |
| 43 | 0.617296 | 0.650303 | 1.378% | 0.201% | 0.195% | 1.149 điểm | 0.035 điểm |
| 44 | 0.650784 | 0.602670 | 1.348% | 0.189% | 0.203% | 1.047 điểm | 0.098 điểm |
| 45 | 0.671943 | 0.681055 | 1.328% | 0.195% | 0.188% | 1.137 điểm | 0.003 điểm |
| 46 | 0.668032 | 0.527282 | 1.341% | 0.165% | 0.201% | 1.116 điểm | 0.025 điểm |

## (d) Recall từng họ trên V_A (seed chính)

| Họ | full@t_full | noF@t_noF | noF@t_full |
|---|---|---|---|
| Generic | 1243/1243 (100.0%) | 1243/1243 (100.0%) | 1243/1243 (100.0%) |
| Exploits | 1397/1397 (100.0%) | 1394/1397 (99.8%) | 1394/1397 (99.8%) |
| Fuzzers | 1028/1033 (99.5%) | 207/1033 (20.0%) | 205/1033 (19.8%) |
| DoS | 316/316 (100.0%) | 315/316 (99.7%) | 315/316 (99.7%) |
| Reconnaissance | 680/681 (99.9%) | 680/681 (99.9%) | 680/681 (99.9%) |
| Analysis | 108/111 (97.3%) | 109/111 (98.2%) | 107/111 (96.4%) |
| Backdoor | 95/95 (100.0%) | 95/95 (100.0%) | 95/95 (100.0%) |
| Shellcode | 57/57 (100.0%) | 57/57 (100.0%) | 57/57 (100.0%) |
| Worms | 14/14 (100.0%) | 14/14 (100.0%) | 14/14 (100.0%) |
