# Chỉ số xếp hạng bổ sung (#110)

- Split: `test` (post-hoc, không dùng để chọn model/ngưỡng); batch 10,000 event theo stime, 21 batch.
- t_R = `0.617296224162088`, t_H = `0.9496288076093665`; độ sâu tính đến 90% attack của batch.

## Tải FP và độ sâu cần xem (tổng / trung vị / p90 / max theo batch)

| Seed | Batch có attack | FP@t_R mỗi batch | FP@t_H mỗi batch | FP xen giữa đến 90% (t_R) | Batch không đạt 90% | FP xen giữa đến attack cuối đã gắn cờ | AP macro (min) |
|---:|---:|---|---|---|---:|---|---|
| 42 | 13 / 21 | 2812 / 182 / 250 / 264 | 514 / 29 / 48 / 61 | 521 / 34 / 70 / 88 | 0 | 2718 / 226 / 251 / 256 | 0.98495 (0.97172) |
| 43 | 13 / 21 | 2811 / 183 / 251 / 265 | 526 / 30 / 50 / 64 | 519 / 38 / 70 / 91 | 0 | 2710 / 221 / 244 / 265 | 0.98485 (0.96983) |
| 44 | 13 / 21 | 2796 / 181 / 248 / 266 | 540 / 32 / 48 / 63 | 532 / 39 / 72 / 97 | 0 | 2704 / 224 / 249 / 264 | 0.98491 (0.97128) |

## Recall theo loại tấn công

| Seed | Loại | Support | Recall@t_R | Recall@t_H | Hiếm |
|---:|---|---:|---:|---:|---|
| 42 | Analysis | 220 | 97.727% | 84.091% | có |
| 42 | Backdoor | 202 | 100.000% | 100.000% | có |
| 42 | DoS | 550 | 100.000% | 99.273% |  |
| 42 | Exploits | 2798 | 99.929% | 98.142% |  |
| 42 | Fuzzers | 2150 | 99.535% | 60.651% | có |
| 42 | Generic | 2562 | 100.000% | 99.883% |  |
| 42 | Reconnaissance | 1321 | 99.924% | 99.849% |  |
| 42 | Shellcode | 153 | 100.000% | 100.000% | có |
| 42 | Worms | 9 | 100.000% | 100.000% | có |
| 43 | Analysis | 220 | 96.818% | 84.545% | có |
| 43 | Backdoor | 202 | 100.000% | 100.000% | có |
| 43 | DoS | 550 | 100.000% | 99.273% |  |
| 43 | Exploits | 2798 | 99.893% | 97.713% |  |
| 43 | Fuzzers | 2150 | 99.581% | 60.512% | có |
| 43 | Generic | 2562 | 100.000% | 99.883% |  |
| 43 | Reconnaissance | 1321 | 99.924% | 99.849% |  |
| 43 | Shellcode | 153 | 100.000% | 100.000% | có |
| 43 | Worms | 9 | 100.000% | 100.000% | có |
| 44 | Analysis | 220 | 98.182% | 84.545% | có |
| 44 | Backdoor | 202 | 100.000% | 100.000% | có |
| 44 | DoS | 550 | 100.000% | 99.455% |  |
| 44 | Exploits | 2798 | 99.964% | 98.249% |  |
| 44 | Fuzzers | 2150 | 99.628% | 60.558% | có |
| 44 | Generic | 2562 | 100.000% | 99.961% |  |
| 44 | Reconnaissance | 1321 | 99.924% | 99.773% |  |
| 44 | Shellcode | 153 | 100.000% | 100.000% | có |
| 44 | Worms | 9 | 100.000% | 100.000% | có |

## Theo batch (seed đầu)

| Batch | n | Attack | AP | FP xen giữa đến 90% (xếp toàn batch) | Alert@t_R | FP@t_R | FP xen giữa đến 90% (t_R) | FP@t_H |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 10000 | 853 | 0.98383 | 49 | 1065 | 214 | 49 | 45 |
| 1 | 10000 | 593 | 0.98904 | 22 | 730 | 137 | 22 | 28 |
| 2 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 3 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 4 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 5 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 6 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 7 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 8 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 9 | 10000 | 0 | n/a | n/a | 0 | 0 | n/a | 0 |
| 10 | 10000 | 676 | 0.98480 | 22 | 858 | 182 | 22 | 35 |
| 11 | 10000 | 768 | 0.98582 | 36 | 1021 | 254 | 36 | 61 |
| 12 | 10000 | 892 | 0.98672 | 45 | 1119 | 228 | 45 | 30 |
| 13 | 10000 | 793 | 0.98110 | 59 | 1041 | 249 | 59 | 48 |
| 14 | 10000 | 988 | 0.99127 | 25 | 1206 | 221 | 25 | 29 |
| 15 | 10000 | 624 | 0.97172 | 70 | 856 | 235 | 70 | 43 |
| 16 | 10000 | 1011 | 0.98982 | 34 | 1257 | 246 | 34 | 48 |
| 17 | 10000 | 720 | 0.98506 | 28 | 970 | 250 | 28 | 34 |
| 18 | 10000 | 785 | 0.99039 | 20 | 1001 | 219 | 20 | 48 |
| 19 | 10000 | 792 | 0.97609 | 88 | 1054 | 264 | 88 | 41 |
| 20 | 5942 | 470 | 0.98866 | 23 | 581 | 113 | 23 | 24 |

Seed 42, baseline so với đối chứng (batch có attack): AP thắng/hòa/thua 4/0/9; FP xen giữa đến 90% thắng/hòa/thua 6/0/7.

Seed 43, baseline so với đối chứng (batch có attack): AP thắng/hòa/thua 5/0/8; FP xen giữa đến 90% thắng/hòa/thua 7/2/4.

Seed 44, baseline so với đối chứng (batch có attack): AP thắng/hòa/thua 4/0/9; FP xen giữa đến 90% thắng/hòa/thua 4/3/6.

- Batch theo (stime, record_id) như P01; stime chỉ dùng để chia batch, không phải feature.
- Thiếu score: không bao giờ là alert, attack thiếu score vẫn trong mẫu số AP và độ sâu.
- AP lấy trung bình macro trên các batch có attack; độ sâu/FP báo phân bố theo batch, không thay Recall@K của P01.
- Độ sâu 90%: số event phải xem theo thứ tự score đến khi đủ ceil(0,9 × attack của batch); phần vượt là số FP xen giữa. Batch không đạt 90% tại t_R được đếm riêng, không bị loại khỏi báo cáo.
- So với đối chứng chỉ dùng chỉ số không cần ngưỡng (xếp toàn batch); batch liền thời gian tương quan nên chỉ mô tả.
- Trên test: phân tích post-hoc của bundle đã đánh giá một lần; không chọn lại ngưỡng, model hay K từ kết quả này.
