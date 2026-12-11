# Dịch theo thời gian: train một đợt ghi, chạy trên đợt còn lại

Protocol `data/protocols/temporal-shift.v1.json` (sha256 `6032311f4dcaabd863d471196d3d9be370726481cc8569deff539998aa547cfb`), commit `2262fb8d02066110b615191674e721accd45b434`. Không mở test. Ngưỡng mỗi arm chọn trên V_A cùng đợt (recall >= 0,995).

**Kết luận theo luật khai báo trước: degrades**
- train_P1: FPR cross-period 0.02301 > 0.0025
- train_P2: FPR cross-period 0.00331 > 0.0025

| Arm | Tập | Dòng | Attack | Ngưỡng | Recall [Wilson 95%] | FPR [Wilson 95%] | Precision | AP |
|---|---|---:|---:|---:|---|---|---:|---:|
| train_P1 | V_B P1 (cùng đợt) | 51104 | 714 | 0.8282 | 99.58% [98.77, 99.86] | 0.236% [0.197, 0.282] | 85.66% | 0.9864 |
| train_P1 | P2 toàn bộ (đợt khác) | 103584 | 8576 | 0.8282 | 98.31% [98.01, 98.56] | 2.301% [2.207, 2.398] | 79.41% | 0.9719 |
| train_P1 | V_B P2 (đợt khác) | 51713 | 4303 | 0.8282 | 98.26% [97.82, 98.61] | 2.335% [2.203, 2.475] | 79.25% | 0.9703 |
| train_P2 | V_B P2 (cùng đợt) | 51713 | 4303 | 0.6440 | 99.35% [99.06, 99.55] | 2.248% [2.119, 2.386] | 80.04% | 0.9866 |
| train_P2 | P1 toàn bộ (đợt khác) | 102357 | 1388 | 0.6440 | 99.71% [99.26, 99.89] | 0.331% [0.297, 0.368] | 80.56% | 0.9756 |
| train_P2 | V_B P1 (đợt khác) | 51104 | 714 | 0.6440 | 99.72% [98.98, 99.92] | 0.308% [0.263, 0.360] | 82.12% | 0.9748 |
| pooled (bundle hiện tại, t_R) | V_B_P1 | 51104 | 714 | 0.6173 | 100.00% [99.46, 100.00] | 0.321% [0.276, 0.375] | 81.51% | 0.9853 |
| pooled (bundle hiện tại, t_R) | V_B_P2 | 51713 | 4303 | 0.6173 | 99.81% [99.63, 99.91] | 2.506% [2.369, 2.650] | 78.33% | 0.9864 |

## Recall theo loại tấn công trên đợt khác

**train_P1** (chấm trên P2, ngưỡng 0.8282)

| attack_cat | Support | Phát hiện | Recall [Wilson 95%] |
|---|---:|---:|---|
| Analysis | 197 | 196 | 99.49% [97.18, 99.91] |
| Backdoor | 181 | 172 | 95.03% [90.82, 97.36] |
| DoS | 527 | 512 | 97.15% [95.36, 98.27] |
| Exploits | 2401 | 2381 | 99.17% [98.72, 99.46] |
| Fuzzers | 1750 | 1663 | 95.03% [93.91, 95.95] |
| Generic | 2219 | 2213 | 99.73% [99.41, 99.88] |
| Reconnaissance | 1174 | 1167 | 99.40% [98.77, 99.71] |
| Shellcode | 106 | 106 | 100.00% [96.50, 100.00] |
| Worms | 21 | 21 | 100.00% [84.54, 100.00] |

**train_P2** (chấm trên P1, ngưỡng 0.6440)

| attack_cat | Support | Phát hiện | Recall [Wilson 95%] |
|---|---:|---:|---|
| Analysis | 26 | 26 | 100.00% [87.13, 100.00] |
| Backdoor | 23 | 23 | 100.00% [85.69, 100.00] |
| DoS | 84 | 84 | 100.00% [95.63, 100.00] |
| Exploits | 389 | 389 | 100.00% [99.02, 100.00] |
| Fuzzers | 383 | 379 | 98.96% [97.35, 99.59] |
| Generic | 295 | 295 | 100.00% [98.71, 100.00] |
| Reconnaissance | 169 | 169 | 100.00% [97.78, 100.00] |
| Shellcode | 16 | 16 | 100.00% [80.64, 100.00] |
| Worms | 3 | 3 | 100.00% [43.85, 100.00] |

## 10 feature lệch nhất giữa train P1 và train P2 (PSI)

| Feature | PSI |
|---|---:|
| is_ftp_login | 12.758 |
| ct_ftp_cmd | 12.758 |
| ct_flw_http_mthd | 10.285 |
| ackdat | 0.334 |
| sintpkt | 0.318 |
| dintpkt | 0.251 |
| ct_dst_src_ltm | 0.225 |
| ct_srv_dst | 0.124 |
| ct_srv_src | 0.105 |
| dpkts | 0.102 |

## Số dòng

| Split | Đợt | Nửa | Dòng | Attack |
|---|---|---|---:|---:|
| train | P1 | - | 818442 | 11444 |
| train | P2 | - | 829089 | 68270 |
| validation | P1 | V_A | 51253 | 674 |
| validation | P1 | V_B | 51104 | 714 |
| validation | P2 | V_A | 51871 | 4273 |
| validation | P2 | V_B | 51713 | 4303 |

Dòng không xác định được đợt (đã loại): {'train': 0, 'validation': 0}.
