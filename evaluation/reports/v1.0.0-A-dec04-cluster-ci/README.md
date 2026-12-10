# v1.0.0-A (K5): DEC04 với 5 seed và CI bootstrap theo cụm

Đề xuất cho B (owner `ml/`, policy). A không đổi model production, ngưỡng DEC04 hay policy.

- Protocol khai báo trước: `data/protocols/dec04-cluster-ci.v1.json` (sha256 `3b7e5073...dbeb6dc`, commit `6d4d2ea`, push trước khi chạy).
- Tool: `evaluation/dec04_cluster_ci.py` (helper chung `evaluation/hgb_retrain_common.py`), chạy tại commit `b78e93f` trên máy thuê; test nhẹ `tests/evaluation/test_dec04_cluster_ci.py`.
- Dữ liệu: dataset v2 dựng lại từ raw, 12/12 hash khớp (`rebuild-hash-check.json`). Chỉ train và validation; test không mở. srcip/dstip/stime chỉ dùng để dựng cụm trong evaluator.
- File: `dec04-cluster-ci.json` (toàn bộ số), `summary.md` (bảng sinh tự động, mọi sơ đồ cụm), `run-log.txt`, `rebuild-hash-check.json`. Score từng dòng không commit.
- Tái lập: model train lại seed 42 cho score trùng hệt bundle DEC04 seed 42 (chênh lệch tuyệt đối lớn nhất 0,0); t_R của seed 43 trên V_A = 0,617296224 đúng bằng t_R DEC04 (DEC04 lấy min qua seed 42-44).

## Kết luận theo luật khai báo trước

**`keep_dec04_binary_review`: giữ DEC04 binary-review (chỉ t_R, High tắt).**

| Điều kiện | Giá trị (sơ đồ bảo thủ hơn trong time15/session, CI gộp seed x bootstrap) | Ngưỡng | Đạt |
|---|---:|---:|---|
| Cận dưới CI cụm của recall V_B@t_R | 99,53% (time15; session 99,53%) | >= 99,00% | có |
| t_H vẫn vượt trần: cận trên CI cụm của FPR V_B@t_H | 0,325% (session; time15 0,325%) | > 0,25% | có |

Điểm trung bình 5 seed của FPR V_B@t_H là 0,268%, cũng trên trần 0,25%; không chứng minh được t_H dưới trần nên việc tắt High vẫn có căn cứ.

## Số chính (cấu hình full, chế độ two_stage: chọn lại t_R/t_H trên V_A đã lấy lại, đo trên V_B đã lấy lại)

Điểm = trung bình 5 seed (42-46). Ngoặc vuông: CI 95% gộp (mọi cặp mẫu bootstrap x seed, gồm biến thiên seed), 2.000 mẫu, phân tầng P1/P2.

| Chỉ số V_B | Điểm | CI i.i.d. (theo dòng) | CI cụm time15 | CI cụm session | Design effect time15 / session |
|---|---:|---:|---:|---:|---:|
| Recall@t_R | 99,83% | [99,54; 99,96] | [99,53; 99,94] | [99,53; 99,94] | 0,96 / 0,93 |
| FPR@t_R gộp | 1,349% | [1,242; 1,430] | [1,104; 1,567] | [1,134; 1,540] | 8,3 / 6,1 |
| FPR@t_R P1 | 0,310% | [0,256; 0,361] | [0,103; 0,572] | [0,186; 0,450] | 22,9 / 7,2 |
| FPR@t_R P2 | 2,453% | [2,254; 2,608] | [2,025; 2,812] | [2,036; 2,816] | 6,4 / 6,1 |
| FPR@t_H gộp | 0,268% | [0,221; 0,327] | [0,225; 0,325] | [0,222; 0,325] | 0,87 / 0,99 |
| Recall@t_H | 90,79% | [89,68; 91,86] | [88,94; 92,75] | [88,57; 92,79] | 3,1 / 4,0 |

Design effect = phương sai bootstrap của trung bình seed theo sơ đồ cụm / theo i.i.d.

Đọc kết quả:

- **CI i.i.d. đánh giá thấp phương sai của FPR@t_R khoảng 6-8 lần (CI hẹp hơn 2,2-2,5 lần)**, và ở P1 tới 7-23 lần. FP benign tập trung theo khối thời gian và cặp host, nên Wilson hoặc bootstrap theo dòng ở #126/#138/#156 cho khoảng quá hẹp cho FPR. Khoảng cách P2 - P1 vẫn rõ dưới mọi sơ đồ (P1 tối đa 0,57%, P2 tối thiểu 2,03%).
- **Recall@t_R và FPR@t_H gần như không đổi theo sơ đồ (design effect khoảng 1)** trong chế độ two_stage: hai ngưỡng được chọn lại trên V_A cùng mẫu cụm nên tự bám theo dữ liệu (t_R giữ recall 99,8% trên V_A, t_H giữ FPR 0,25% trên V_A). Khi giữ ngưỡng cố định (chế độ fixed_VB, chỉ V_B biến thiên) design effect của FPR@t_H tăng lên 2,3-2,5 (CI cụm time15 [0,219; 0,324]) còn recall@t_R vẫn khoảng 1. Recall@t_R ít nhạy với cụm vì FN rất ít (khoảng 8-10 trên 5.017 attack V_B mỗi seed).
- Ngưỡng DEC04 đã khóa (t_R 0,617296; t_H 0,949629), cố định, 5 seed: recall V_B@t_R 99,88% [99,77; 99,98] (time15), FPR@t_R 1,378% [1,159; 1,603], FPR@t_H 0,259% [0,212; 0,312]. Biến thể ngưỡng chung như DEC04 viết (min t_R, max t_H qua seed, chọn lại mỗi mẫu) cho cùng kết luận.
- Phân bố t_R theo bootstrap (time15, gộp seed): [0,602; 0,736]; t_R từng seed trên V_A dao động 0,617-0,684.
- Sơ đồ mô tả: hostpair (306 cụm, 80 cụm chứa attack V_B) cho CI rộng nhất cho FPR@t_R ([0,93; 1,81]%, design effect 30) nhưng recall@t_R vẫn [99,55; 99,94]; time60 (27 cụm) cho FPR@t_R P1 [0,00; 0,75]%. Cụm càng thô thì FPR càng bất định; kết luận luật không đổi ở mọi sơ đồ (cận dưới recall >= 99,50%, cận trên FPR@t_H >= 0,321%).

Recall Fuzzers V_B@t_R theo seed: 99,45-99,82% (1.094-1.098/1.100); Analysis 96,4-97,3% (112 dòng).

## Ablation no_ttl (mô tả, không vào luật)

Hiệu ghép cặp no_ttl - full (cùng mẫu bootstrap, cùng seed, two_stage, CI gộp): recall@t_R -0,13 điểm (time15 [-0,48; +0,18]), FPR@t_R +0,04 điểm ([-0,05; +0,12]), FPR@t_R P2 +0,03 điểm ([-0,12; +0,19]), FPR@t_H 0,00 điểm ([-0,04; +0,03]). Mọi CI chứa 0 dưới cả ba sơ đồ: kết luận của #156 (bỏ TTL gần như không đổi FPR) giữ được khi tính cụm và 5 seed.

## Cụm (protocol mục clusters)

| Sơ đồ | Số cụm (P1/P2) | Cụm chứa attack V_B | Cụm lớn nhất / attack V_B |
|---|---:|---:|---:|
| time15 (khối 15 phút) | 100 (51/49) | 58 | 3,5% |
| session (cặp host x 15 phút) | 12.463 (5.644/6.819) | 1.601 | 2,1% |
| time5 (mô tả) | 292 | 164 | 2,5% |
| time60 (mô tả) | 27 | 16 | 9,8% |
| hostpair (mô tả) | 306 | 80 | 4,8% |

Không có dòng validation nào có stime trống (tầng unknown rỗng). Mẫu số V_B: 5.017 attack (P1 714, P2 4.303), 97.800 benign (P1 50.390, P2 47.410); V_A: 4.947 attack, 98.177 benign.

## Giới hạn

- Cụm thời gian/cặp host chỉ xấp xỉ phụ thuộc thật; hai đợt ghi cùng một testbed nên CI không nói gì về mạng khác.
- 5 seed chỉ phản ánh ngẫu nhiên của HGB, không phản ánh chọn siêu tham số. Mọi seed dùng n_iter = 100 (trần max_iter của bundle mẫu).
- Đây là số validation (V_A chọn, V_B xác nhận); final test không dùng.

## Chạy lại

```sh
python -m evaluation.dec04_cluster_ci --dataset-root DS --template-bundle BUNDLE_SEED42_TU_40b792c --output-dir OUT
```

Máy thuê CPU 36 vCPU hiệu dụng / 63 GB; K5 chạy khoảng 10 phút (10 lần fit HGB khoảng 9 giây mỗi lần, phần còn lại là bootstrap).
