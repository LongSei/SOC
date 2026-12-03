# Final ML test — chính sách hai tầng

- t_R = `0.617296224162088`, t_H = `0.9496288076093665`; protocol `46ff775afb1e`.
- Tất cả seed đạt target: **False**.

| Seed | N | Missing | Recall@t_R (Wilson 95%) | FPR@t_R | Recall@t_H (Wilson 95%) | FPR@t_H (Wilson 95%) | Alerts High / Review |
|---:|---:|---:|---|---:|---|---|---:|
| 42 | 205942 | 0 | 99.819% [99.715%, 99.886%] | 1.435% | 90.547% [89.957%, 91.106%] | 0.262% [0.241%, 0.286%] | 9537 / 3222 |
| 43 | 205942 | 0 | 99.799% [99.690%, 99.870%] | 1.434% | 90.406% [89.813%, 90.969%] | 0.268% [0.246%, 0.292%] | 9535 / 3221 |
| 44 | 205942 | 0 | 99.860% [99.764%, 99.916%] | 1.427% | 90.587% [89.998%, 91.145%] | 0.276% [0.253%, 0.300%] | 9567 / 3180 |

## Lát hiếm

| Seed | Category | Support | Recall@t_R | Recall@t_H |
|---:|---|---:|---:|---:|
| 42 | Analysis | 220 | 97.727% | 84.091% |
| 42 | Backdoor | 202 | 100.000% | 100.000% |
| 42 | Fuzzers | 2150 | 99.535% | 60.651% |
| 42 | Shellcode | 153 | 100.000% | 100.000% |
| 42 | Worms | 9 | 100.000% | 100.000% |
| 43 | Analysis | 220 | 96.818% | 84.545% |
| 43 | Backdoor | 202 | 100.000% | 100.000% |
| 43 | Fuzzers | 2150 | 99.581% | 60.512% |
| 43 | Shellcode | 153 | 100.000% | 100.000% |
| 43 | Worms | 9 | 100.000% | 100.000% |
| 44 | Analysis | 220 | 98.182% | 84.545% |
| 44 | Backdoor | 202 | 100.000% | 100.000% |
| 44 | Fuzzers | 2150 | 99.628% | 60.558% |
| 44 | Shellcode | 153 | 100.000% | 100.000% |
| 44 | Worms | 9 | 100.000% | 100.000% |

## Verdict theo seed

- Seed 42: t_R_recall=True, t_H_recall=True, t_H_fpr=False, no_missing_scores=True
- Seed 43: t_R_recall=True, t_H_recall=True, t_H_fpr=False, no_missing_scores=True
- Seed 44: t_R_recall=True, t_H_recall=True, t_H_fpr=False, no_missing_scores=True

## Recall@K và Precision@K (P01, batch 10000 event theo stime)

Batch: 21; trạng thái so sánh: `reported_with_comparator`.

| Seed | Hệ | K | Attack trong top K / tổng attack | Recall@K (Wilson 95%) | Precision@K | Batch dưới K alert |
|---:|---|---:|---|---|---:|---:|
| 42 | baseline, gate t_R | 50 | 650 / 9965 | 6.523% [6.055%, 7.025%] | 61.905% | 8 |
| 42 | baseline, xếp toàn batch | 50 | 650 / 9965 | 6.523% [6.055%, 7.025%] | 61.905% | 0 |
| 42 | đối chứng, xếp toàn batch | 50 | 649 / 9965 | 6.513% [6.045%, 7.014%] | 61.810% | 0 |
| 42 | baseline, gate t_R (độ nhạy) | 25 | 325 / 9965 | 3.261% [2.930%, 3.629%] | 61.905% | 8 |
| 42 | baseline, gate t_R (độ nhạy) | 100 | 1299 / 9965 | 13.036% [12.389%, 13.711%] | 61.857% | 8 |
| 42 | baseline, gate t_R (độ nhạy) | 200 | 2599 / 9965 | 26.081% [25.229%, 26.952%] | 61.881% | 8 |
| 42 | thứ tự ngẫu nhiên (kỳ vọng) | 50 | 51.4 | 0.516% | 4.898% | |

Seed 42, baseline so với đối chứng theo batch có attack: thắng 1, hòa 12, thua 0; chênh tổng attack trong top K: 1.

| 43 | baseline, gate t_R | 50 | 649 / 9965 | 6.513% [6.045%, 7.014%] | 61.810% | 8 |
| 43 | baseline, xếp toàn batch | 50 | 649 / 9965 | 6.513% [6.045%, 7.014%] | 61.810% | 0 |
| 43 | đối chứng, xếp toàn batch | 50 | 649 / 9965 | 6.513% [6.045%, 7.014%] | 61.810% | 0 |
| 43 | baseline, gate t_R (độ nhạy) | 25 | 325 / 9965 | 3.261% [2.930%, 3.629%] | 61.905% | 8 |
| 43 | baseline, gate t_R (độ nhạy) | 100 | 1299 / 9965 | 13.036% [12.389%, 13.711%] | 61.857% | 8 |
| 43 | baseline, gate t_R (độ nhạy) | 200 | 2599 / 9965 | 26.081% [25.229%, 26.952%] | 61.881% | 8 |
| 43 | thứ tự ngẫu nhiên (kỳ vọng) | 50 | 51.4 | 0.516% | 4.898% | |

Seed 43, baseline so với đối chứng theo batch có attack: thắng 0, hòa 13, thua 0; chênh tổng attack trong top K: 0.

| 44 | baseline, gate t_R | 50 | 650 / 9965 | 6.523% [6.055%, 7.025%] | 61.905% | 8 |
| 44 | baseline, xếp toàn batch | 50 | 650 / 9965 | 6.523% [6.055%, 7.025%] | 61.905% | 0 |
| 44 | đối chứng, xếp toàn batch | 50 | 650 / 9965 | 6.523% [6.055%, 7.025%] | 61.905% | 0 |
| 44 | baseline, gate t_R (độ nhạy) | 25 | 325 / 9965 | 3.261% [2.930%, 3.629%] | 61.905% | 8 |
| 44 | baseline, gate t_R (độ nhạy) | 100 | 1299 / 9965 | 13.036% [12.389%, 13.711%] | 61.857% | 8 |
| 44 | baseline, gate t_R (độ nhạy) | 200 | 2599 / 9965 | 26.081% [25.229%, 26.952%] | 61.881% | 8 |
| 44 | thứ tự ngẫu nhiên (kỳ vọng) | 50 | 51.4 | 0.516% | 4.898% | |

Seed 44, baseline so với đối chứng theo batch có attack: thắng 0, hòa 13, thua 0; chênh tổng attack trong top K: 0.


- Final test được đánh giá một lần với ngưỡng đã freeze; không chọn lại ngưỡng sau khi xem kết quả.
- Missing score vẫn nằm trong N: attack thiếu score tính là bị bỏ sót, benign thiếu score không tạo alert.
- Recall@K gộp trên mọi batch (tổng attack trong top K / tổng attack); không lấy trung bình tỷ lệ từng batch.
- So với mô hình đối chứng chỉ để mô tả: batch liền thời gian tương quan nên không kết luận ý nghĩa thống kê.
- Chỉ số trên UNSW là offline; release thật vẫn cần shadow mode, rollback và giám sát drift.
