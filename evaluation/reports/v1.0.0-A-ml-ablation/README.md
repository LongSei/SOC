# v1.0.0-A: ablation TTL, cổng và mã hóa cột FTP/HTTP (đề xuất cho B)

- Protocol: `data/protocols/ml-ablation-shortcut.v1.json`, khai báo và push trước khi chạy (commit `b1df4a1`, sha256 protocol `0bf0dabf...` ghi trong `ml-ablation.json`).
- Công cụ: `evaluation/ml_ablation.py`; test `tests/evaluation/test_ml_ablation.py` (8 test, dữ liệu giả), chạy lại trên máy thuê cùng 10 test của temporal shift trước khi chạy thật (18 passed).
- Chạy: máy thuê Vast, 2026-12-10, khoảng 19 phút cho 6 cấu hình x 3 seed (pooled + temporal). Dataset v2 dựng lại từ raw Kaggle, 12/12 artifact khớp hash (`rebuild-hash-check.json`). Thời gian và chi phí ở `run-log.txt`.
- Không mở test split. Không đổi siêu tham số. Không commit model hay điểm từng dòng.
- Recipe: siêu tham số của bundle baseline seed-42 (ghim ở commit `40b792c`, #116), chỉ đổi `random_state` theo seed 42/43/44; `ml.preprocess.Preprocessor` của B fit train-only; t_R/t_H chọn trên V_A bằng chính hai hàm của B trong `ml/experiments/threshold_sweep_b2.py`.
- `summary.md` có đủ bảng (P1/P2, temporal, recall theo loại tấn công, số dòng, ô trống). Số dưới đây là trung bình qua 3 seed.

## Kiểm tái lập: recipe khớp

- Cấu hình `full` seed 42 cho score **trùng từng dòng** với bundle baseline seed-42 trên V_B (chênh lớn nhất 0, AP 0,9861 ở cả hai).
- Phần temporal của `full` seed 42 trùng hoàn toàn với số của #126 (ngưỡng, recall và FPR đợt khác chênh 0).
- Ghi chú trong JSON nói "không kỳ vọng trùng từng score" được viết trước khi chạy. Thực tế trùng hoàn toàn, nên mọi chênh lệch giữa các cấu hình là do bỏ hoặc mã hóa cột, không do lệch recipe.

## Kết quả chính

V_B có 102.817 dòng, 5.017 attack (P1: 51.104 dòng, 714 attack; P2: 51.713 dòng, 4.303 attack). t_R chọn trên V_A theo luật DEC04 (recall >= 0,998 mỗi seed, lấy min); t_H theo FP <= 0,25% trên V_A (lấy max).

| Cấu hình | Feature | t_R | AP V_B | Recall@t_R | FPR@t_R | Recall@t_H | FPR@t_H | FPR@t_R P1 / P2 | Verdict V_B |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| full | 43 | 0,617 | 0,9862 | 99,87% | 1,377% | 90,62% | 0,266% | 0,317% / 2,503% | đối chứng |
| no_ttl | 40 | 0,721 | 0,9840 | 99,68% | 1,388% | 89,45% | 0,255% | 0,356% / 2,485% | unclear |
| no_ports | 41 | 0,687 | 0,9834 | 99,83% | 1,344% | 88,13% | 0,258% | 0,307% / 2,447% | **worse** |
| no_ttl_ports | 38 | 0,672 | 0,9811 | 99,70% | 1,413% | 86,63% | 0,253% | 0,368% / 2,524% | **worse** |
| ftp_http_flag | 46 | 0,617 | 0,9863 | 99,86% | 1,383% | 90,72% | 0,256% | 0,317% / 2,516% | no_material_change |
| ftp_http_drop | 40 | 0,660 | 0,9863 | 99,78% | 1,357% | 90,55% | 0,259% | 0,310% / 2,470% | no_material_change |

Temporal theo protocol #126 (train một đợt, ngưỡng recall 0,995 trên V_A cùng đợt), hướng chính P1 -> P2:

| Cấu hình | Ngưỡng chọn trên P1 | Recall P2 | FPR P2 | AP P2 | Ngưỡng oracle P2 | So với full |
|---|---:|---:|---:|---:|---:|---|
| full | 0,853 | 97,99% | 2,252% | 0,9703 | 0,408 | đối chứng |
| no_ttl | 0,384 | 99,39% | 2,697% | 0,9609 | 0,308 | mixed |
| no_ports | 0,770 | 98,50% | 2,402% | 0,9472 | 0,502 | mixed |
| no_ttl_ports | 0,547 | 99,34% | 2,675% | 0,9388 | 0,512 | mixed |
| ftp_http_flag | 0,853 | 97,99% | 2,252% | 0,9703 | 0,408 | no_material_change |
| ftp_http_drop | 0,853 | 97,99% | 2,252% | 0,9703 | 0,408 | no_material_change |

- Verdict #126 (robust/degrades) là `degrades` ở mọi cấu hình và mọi seed.
- Hướng P2 -> P1: `transfer_worse` với no_ttl và no_ttl_ports (AP P1 giảm 0,033 và 0,024); các cấu hình khác không đổi đáng kể.
- Mọi cấu hình qua bước xác nhận t_R của DEC04 (recall V_B >= 99,5% ở cả 3 seed).
- Noise guard (2 x khoảng seed của full): AP 0,0003; FPR@t_R 0,016 điểm %; Recall@t_H 0,64 điểm %.

## Kết luận theo luật khai báo trước

1. **Nhóm TTL và cổng mang thông tin thật; model phụ thuộc vào chúng ở mức vừa.**
   - Bỏ cả 5 cột: AP giảm 0,0051 và recall tại t_H (tầng High) giảm 4,0 điểm % (90,6% còn 86,6%). Verdict `worse`.
   - Bỏ riêng cổng: recall@t_H giảm 2,5 điểm %. Verdict `worse`.
   - Bỏ riêng TTL: AP giảm 0,0022, recall@t_H giảm 1,2 điểm %. Cả hai vượt noise guard nhưng dưới mốc `worse`, nên verdict `unclear`.
   - Ở ngưỡng t_R, recall và FPR gần như không đổi (FPR 1,34-1,41%). Mất mát nằm ở phần đầu bảng xếp hạng, tức tầng High.
2. **Chưa có bằng chứng đây là shortcut có hại, theo luật đã khai báo.**
   - Luật chỉ gọi "phụ thuộc shortcut" khi bỏ cột làm V_B kém đi nhưng chuyển giao tốt hơn hoặc khoảng cách đợt giảm.
   - Cả ba cấu hình M3 đều `gap_unchanged`: FPR P2 vẫn khoảng 2,5% so với P1 khoảng 0,3%.
   - Temporal P1 -> P2 là `mixed`, không phải `transfer_better`. Recall P2 tăng chỉ vì ngưỡng chọn trên P1 thấp hơn (0,38-0,77 so với 0,85); FPR P2 tăng và AP P2 giảm (0,970 còn 0,939-0,961).
   - Vì vậy kết luận: các cột này mang thông tin thật trên dữ liệu này. Bỏ chúng làm cả xếp hạng trong đợt lẫn chuyển giao giữa đợt kém đi.
3. **TTL gần như đủ một mình, nhưng model không cần riêng nó.**
   - Luật `sttl ∈ {62,63,254,255}` trên V_B: recall 99,84%, FPR 1,94% (P1 0,48%, P2 3,49%). Model full tại t_R: recall 99,87%, FPR 1,38%.
   - Bỏ TTL chỉ làm AP giảm 0,002, tức thông tin TTL phần lớn trùng với các feature khác.
   - Recall Generic trên V_B vẫn 99,97-100% khi bỏ TTL. Không thấy hiện tượng recall Generic sụt mạnh như nghiên cứu được trích; thiết lập ở đó khác (để cả họ tấn công ra ngoài train).
4. **Ba cột FTP/HTTP: mã hóa lại hay bỏ đều không đổi gì đáng kể.**
   - Pooled: AP +0,0001 ở cả hai cấu hình; FPR@t_R +0,006 / -0,019 điểm %; recall@t_H +0,10 / -0,07 điểm %.
   - Temporal P1 -> P2 trùng full đến từng số ở cả 3 seed. Suy ra model train trên P1 không tách nhánh theo 3 cột này (score trùng khi bỏ hẳn 3 cột).
   - Cờ `_blank` (gần như trùng với đợt P2) cũng không làm model tốt hơn trên V_B.
   - Vậy PSI 10-13 của 3 cột là rủi ro chất lượng dữ liệu cho monitor, không phải nguyên nhân FPR cao ở P2.
5. **FPR P2 khoảng 2,5% còn nguyên ở mọi cấu hình.** Nguyên nhân không nằm ở TTL, cổng hay 3 cột FTP/HTTP. Bước tiếp hợp lý là đề xuất M2: ghép FP với feature, đếm trên V_A, xác nhận trên V_B.

## Giới hạn

- P1 và P2 cùng một testbed (UNSW-NB15). Nếu TTL là dấu vết của testbed (máy tấn công và máy thường có TTL khác nhau), dấu vết đó vẫn đúng ở cả hai đợt. Temporal P1 -> P2 vì thế không phát hiện được loại shortcut này. Ablation chỉ cho biết model mất bao nhiêu khi không có các cột này, không chứng minh model tổng quát được sang mạng khác.
- Chỉ 3 seed và chỉ đổi `random_state`. Noise guard dựa trên khoảng min-max của 3 seed, không phải khoảng tin cậy. `n_iter_` bằng 100 (chạm `max_iter`) ở mọi model pooled; không tune nên giữ nguyên.
- t_H chọn sát trần trên V_A, nên FPR@t_H trên V_B của full là 0,266%, vượt 0,25% (đã biết từ trước, đề xuất M5).
- Mốc của luật (`worse` khi AP giảm 0,005, recall@t_H giảm 2 điểm % hoặc FPR@t_R tăng 0,25 điểm %) là lựa chọn của A khi khai báo, chưa được B duyệt.
- Analysis có 112 mẫu, Worms 10, Shellcode 65 trên V_B. Chênh recall giữa các cấu hình ở các họ này không có ý nghĩa thống kê.
- `dataset_manifest_sha256` trong JSON là hash của `split_manifest.json` do lần dựng lại sinh ra (có trường thời điểm). Dữ liệu được đối chiếu bằng hash 12 artifact.

## Đề xuất cho B (không đổi model, feature list, ngưỡng hay policy trong PR này)

- **Giữ TTL và cổng** trong feature list hiện tại. Bỏ đi làm tầng High kém hơn (recall@t_H giảm 2,5-4,0 điểm %) mà không cải thiện chuyển giao giữa hai đợt.
  - Nếu muốn giảm rủi ro dấu vết testbed, cần dữ liệu từ mạng khác (vd CICIDS2017, tùy chọn trong spec) để đo. Dữ liệu UNSW-NB15 không trả lời được câu này.
- **Ba cột FTP/HTTP:** bỏ hẳn hoặc ghi rõ luật "trống = 0" đều trung tính về chỉ số.
  - Bỏ hẳn gọn hơn: model không còn phụ thuộc vào cách ghi đổi giữa hai đợt, monitor bớt alarm giả.
  - Quyết định thuộc B; nếu đổi thì train lại và chọn lại t_R/t_H theo DEC04.
- Báo FPR theo đợt P1/P2 cạnh số gộp (M1). Tìm nguyên nhân FP ở P2 bằng phân tích FP theo feature (M2), không bằng bỏ cột.
