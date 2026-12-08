# Chỉ số xếp hạng bổ sung (#110)

- Split: `validation`; batch 10,000 event theo stime, 21 batch.
- t_R = `0.617296224162088`, t_H = `0.9496288076093665`; độ sâu tính đến 90% attack của batch.

## Tải FP và độ sâu cần xem (tổng / trung vị / p90 / max theo batch)

| Seed | Batch có attack | FP@t_R mỗi batch | FP@t_H mỗi batch | FP xen giữa đến 90% (t_R) | Batch không đạt 90% | FP xen giữa đến attack cuối đã gắn cờ | AP macro (min) |
|---:|---:|---|---|---|---:|---|---|
| 42 | 13 / 21 | 2709 / 161 / 244 / 259 | 494 / 27 / 52 / 53 | 439 / 31 / 54 / 60 | 0 | 2551 / 207 / 238 / 251 | 0.98696 (0.97976) |
| 43 | 13 / 21 | 2700 / 163 / 248 / 262 | 504 / 30 / 51 / 54 | 434 / 28 / 54 / 56 | 0 | 2537 / 208 / 246 / 254 | 0.98691 (0.97918) |
| 44 | 13 / 21 | 2689 / 159 / 242 / 263 | 500 / 31 / 50 / 52 | 447 / 31 / 56 / 57 | 0 | 2594 / 210 / 255 / 263 | 0.98676 (0.98047) |

## Recall theo loại tấn công

| Seed | Loại | Support | Recall@t_R | Recall@t_H | Hiếm |
|---:|---|---:|---:|---:|---|
| 42 | Analysis | 223 | 98.655% | 83.408% | có |
| 42 | Backdoor | 204 | 100.000% | 100.000% | có |
| 42 | DoS | 611 | 100.000% | 99.182% |  |
| 42 | Exploits | 2790 | 100.000% | 98.961% |  |
| 42 | Fuzzers | 2133 | 99.672% | 62.541% | có |
| 42 | Generic | 2514 | 100.000% | 100.000% |  |
| 42 | Reconnaissance | 1343 | 99.851% | 99.777% |  |
| 42 | Shellcode | 122 | 100.000% | 100.000% | có |
| 42 | Worms | 24 | 100.000% | 100.000% | có |
| 43 | Analysis | 223 | 96.861% | 82.960% | có |
| 43 | Backdoor | 204 | 100.000% | 100.000% | có |
| 43 | DoS | 611 | 99.836% | 99.182% |  |
| 43 | Exploits | 2790 | 99.964% | 98.674% |  |
| 43 | Fuzzers | 2133 | 99.766% | 62.307% | có |
| 43 | Generic | 2514 | 100.000% | 99.920% |  |
| 43 | Reconnaissance | 1343 | 99.926% | 99.702% |  |
| 43 | Shellcode | 122 | 100.000% | 100.000% | có |
| 43 | Worms | 24 | 100.000% | 100.000% | có |
| 44 | Analysis | 223 | 98.206% | 82.063% | có |
| 44 | Backdoor | 204 | 100.000% | 99.510% | có |
| 44 | DoS | 611 | 100.000% | 99.509% |  |
| 44 | Exploits | 2790 | 99.964% | 98.674% |  |
| 44 | Fuzzers | 2133 | 99.766% | 61.791% | có |
| 44 | Generic | 2514 | 100.000% | 99.960% |  |
| 44 | Reconnaissance | 1343 | 100.000% | 99.702% |  |
| 44 | Shellcode | 122 | 100.000% | 100.000% | có |
| 44 | Worms | 24 | 100.000% | 100.000% | có |

## Theo batch (seed đầu)

| Batch | n | Attack | AP | FP xen giữa đến 90% (xếp toàn batch) | Alert@t_R | FP@t_R | FP xen giữa đến 90% (t_R) | FP@t_H |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 10000 | 780 | 0.98454 | 31 | 978 | 198 | 31 | 30 |
| 1 | 10000 | 608 | 0.99159 | 20 | 755 | 147 | 20 | 27 |
| 2 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 3 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 4 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 5 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 6 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 7 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 8 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 9 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 10 | 10000 | 613 | 0.98753 | 17 | 773 | 161 | 17 | 26 |
| 11 | 10000 | 796 | 0.98570 | 36 | 1054 | 259 | 36 | 53 |
| 12 | 10000 | 878 | 0.98593 | 54 | 1087 | 212 | 54 | 24 |
| 13 | 10000 | 775 | 0.98062 | 48 | 1018 | 244 | 48 | 50 |
| 14 | 10000 | 1043 | 0.99330 | 7 | 1259 | 217 | 7 | 29 |
| 15 | 10000 | 638 | 0.97976 | 60 | 862 | 225 | 60 | 52 |
| 16 | 10000 | 896 | 0.98876 | 36 | 1120 | 226 | 36 | 52 |
| 17 | 10000 | 858 | 0.99121 | 22 | 1075 | 217 | 22 | 34 |
| 18 | 10000 | 754 | 0.99024 | 27 | 972 | 219 | 27 | 45 |
| 19 | 10000 | 858 | 0.98558 | 51 | 1114 | 256 | 51 | 35 |
| 20 | 5941 | 467 | 0.98572 | 30 | 594 | 128 | 30 | 37 |

Seed 42, baseline so với đối chứng (batch có attack): AP thắng/hòa/thua 4/0/9; FP xen giữa đến 90% thắng/hòa/thua 4/2/7.

Seed 43, baseline so với đối chứng (batch có attack): AP thắng/hòa/thua 6/0/7; FP xen giữa đến 90% thắng/hòa/thua 5/1/7.

Seed 44, baseline so với đối chứng (batch có attack): AP thắng/hòa/thua 4/0/9; FP xen giữa đến 90% thắng/hòa/thua 4/2/7.

- Batch theo (stime, record_id) như P01; stime chỉ dùng để chia batch, không phải feature.
- Thiếu score: không bao giờ là alert, attack thiếu score vẫn trong mẫu số AP và độ sâu.
- AP lấy trung bình macro trên các batch có attack; độ sâu/FP báo phân bố theo batch, không thay Recall@K của P01.
- Độ sâu 90%: số event phải xem theo thứ tự score đến khi đủ ceil(0,9 × attack của batch); phần vượt là số FP xen giữa. Batch không đạt 90% tại t_R được đếm riêng, không bị loại khỏi báo cáo.
- So với đối chứng chỉ dùng chỉ số không cần ngưỡng (xếp toàn batch); batch liền thời gian tương quan nên chỉ mô tả.
- Trên test: phân tích post-hoc của bundle đã đánh giá một lần; không chọn lại ngưỡng, model hay K từ kết quả này.
