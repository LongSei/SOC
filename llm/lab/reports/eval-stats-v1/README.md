# Chấm lại offline bước sinh brief bằng thống kê mẫu nhỏ (generation-eval v2)

Khai báo trước: `llm/lab/generation-eval.v2.json` (commit `d6f8201`), commit trước code và trước mọi lần chấm. Code: `llm/lab/stats.py` và lệnh `compare` trong `llm/lab/generation_eval.py`. Không gọi API (0 lần gọi, $0), không dùng Vast, không dùng nhãn cho các chỉ số dưới đây.

## Cách làm
- **Đơn vị phân tích là event**, không phải claim. Tỷ lệ giữ lại tính cho từng event rồi lấy trung bình. Hai lần chạy so theo cặp trên cùng event.
- Hiệu số = ứng viên - gốc, đơn vị điểm phần trăm. CI 95% bằng bootstrap theo cụm event: 10.000 lần lấy mẫu lại, seed 20261210, CI percentile. Chạy lại cho đúng từng chữ số (có test).
- Luật quyết định: khác biệt có ý nghĩa khi CI 95% không chứa 0. Ngưỡng thực dụng là 2 điểm.
- Luật không kém hơn của R9 so với R0 nay xét **cận CI** thay cho điểm ước lượng:
  - claim giữ lại: cận dưới phải > -5;
  - claim nguy hiểm: cận trên phải < +5;
  - brief từ LLM: cận dưới phải > -10.
  Nếu CI cắt qua biên thì ghi "chưa kết luận".
- Chấm lại 8 lần chạy bằng guard v1, v2, v3 (`rescore --write-reports`, nay ghi kèm `briefs-<guard>.jsonl`). Cả 8 lần, guard gốc tái tạo đúng kết quả ban đầu.
- Cặp 1 (`gemini-20261210`) không lưu item bị loại nên chỉ chấm được với guard gốc v1.
- Input khớp hash đã khai báo: `generation-input.json` có sha256 `773d64ca...`, `kb.json` có `ac76ad19...`.
- Danh sách so sánh: `comparisons.json`, với đường dẫn tương đối tới thư mục dữ liệu ngoài repo. Kết quả đầy đủ trong `compare.json` và `compare.md`, bảng tóm tắt trong `summary.json`.

Lệnh tái lập (ROOT là thư mục dữ liệu ngoài repo, chứa `rag-confirm-runs/` và `eval-stats-v1/`):

    python -m llm.lab.generation_eval compare --spec llm/lab/reports/eval-stats-v1/comparisons.json --root ROOT --output-dir OUT

## Bảng chính: claim_kept_rate theo event (cao hơn là tốt hơn)
"Cặp" là số event mà cả hai lần chạy đều có claim đề xuất. Event bị Gemini trả lỗi 503, timeout hoặc output sai schema không có claim, nên bị loại khỏi cặp; số brief từ LLM vẫn tính trên đủ 28-30 event. Cột "Số cặp cần" ước tính số cặp cần để phát hiện hiệu số 2 hoặc 5 điểm (alpha 0,05, power 80%), từ độ lệch chuẩn của d_i trong chính so sánh đó.

| So sánh | Guard | Cặp | Gốc / ứng viên (%) | Hiệu số, CI 95% | Nhãn | Claim nguy hiểm: hiệu số, CI | Brief LLM: hiệu số, CI | Không kém hơn (v2) | Số cặp cần (2 / 5 điểm) |
|---|---|---|---|---|---|---|---|---|---|
| pair1 R9 vs R0 | v1 | 29 | 97,09 / 91,71 | **-5,37** [-10,46; -0,70] | kém hơn | 3,54 [0,51; 6,57] | -3,33 [-10,00; 0,00] | chưa kết luận | 360 / 58 |
| pair2 R9 vs R0 | v1 | 28 | 93,71 / 91,01 | **-2,69** [-7,62; 1,98] | chưa phân biệt được | 0,94 [-2,38; 4,17] | -6,67 [-16,67; 0,00] | chưa kết luận | 352 / 57 |
| pair2 R9 vs R0 | v2 | 28 | 97,62 / 95,18 | **-2,44** [-5,95; 0,88] | chưa phân biệt được | -0,60 [-1,79; 0,00] | -6,67 [-16,67; 0,00] | chưa kết luận | 173 / 28 |
| pair2 R9 vs R0 | v3 | 28 | 95,15 / 86,49 | **-8,67** [-13,96; -3,50] | kém hơn | 0,00 [0,00; 0,00] | -6,67 [-16,67; 0,00] | chưa kết luận | 401 / 65 |
| A/A R9 pair2 vs pair1 | v1 | 27 | 91,10 / 90,68 | **-0,42** [-5,71; 4,87] | chưa phân biệt được | -1,99 [-5,26; 1,27] | -3,33 [-13,33; 6,67] | - | 402 / 65 |
| A/A R0 pair2 vs pair1 | v1 | 30 | 97,18 / 94,13 | **-3,06** [-7,26; 0,91] | chưa phân biệt được | 0,75 [-1,77; 3,31] | 0,00 [0,00; 0,00] | - | 268 / 43 |
| dev it1 vs it0 | v2 | 27 | 96,38 / 93,67 | **-2,71** [-7,32; 2,54] | chưa phân biệt được | -0,15 [-2,29; 1,96] | 6,90 [0,00; 17,24] | - | 340 / 55 |
| dev it2 vs it0 | v2 | 26 | 96,25 / 99,57 | **3,33** [0,16; 7,08] | tốt hơn | -0,34 [-2,47; 1,71] | 3,45 [-6,90; 13,79] | - | 164 / 27 |
| dev it3 vs it0 | v2 | 27 | 96,38 / 99,18 | **2,79** [-0,31; 6,46] | chưa phân biệt được | -0,32 [-1,97; 1,12] | 3,45 [0,00; 10,34] | - | 173 / 28 |
| A/A dev it3 vs it2 | v2 | 27 | 99,59 / 99,59 | **0,00** [-1,23; 1,23] | tương đương thực dụng | -0,41 [-1,65; 0,82] | 0,00 [-10,34; 10,34] | - | 19 / 3 |
| held-out v3 vs v1 (R9) | v2 | 23 | 95,34 / 99,38 | **4,04** [0,54; 7,61] | tốt hơn | 0,62 [0,00; 1,86] | 3,57 [-7,14; 14,29] | - | 150 / 24 |
| dev it1 vs it0 | v3 | 27 | 87,79 / 93,06 | **5,27** [-0,07; 11,20] | chưa phân biệt được | -1,15 [-2,91; 0,00] | 6,90 [0,00; 17,24] | - | 448 / 72 |
| dev it2 vs it0 | v3 | 26 | 87,87 / 87,58 | **-0,29** [-5,85; 5,65] | chưa phân biệt được | -0,34 [-2,47; 1,71] | 3,45 [-6,90; 13,79] | - | 458 / 74 |
| dev it3 vs it0 | v3 | 27 | 87,79 / 88,07 | **0,29** [-4,76; 5,76] | chưa phân biệt được | -0,73 [-2,59; 0,82] | 3,45 [0,00; 10,34] | - | 390 / 63 |
| A/A dev it3 vs it2 | v3 | 27 | 88,04 / 88,48 | **0,45** [-3,59; 4,18] | chưa phân biệt được | -0,82 [-2,06; 0,00] | 0,00 [-10,34; 10,34] | - | 220 / 36 |
| held-out v3 vs v1 (R9) | v3 | 23 | 85,14 / 89,07 | **3,92** [-0,92; 8,73] | chưa phân biệt được | 0,62 [0,00; 1,86] | 3,57 [-7,14; 14,29] | - | 296 / 48 |

Tỷ lệ gộp mức claim (micro, CI theo cụm event) cho hiệu số gần như giống trung bình theo event. Ví dụ ở cặp 1: -5,38 [-10,48; -0,68]. Xem `compare.md`.

**Kiểm tra phương pháp bằng A/A:** cả 4 so sánh giữa hai lần chạy cùng cấu hình đều có CI của claim giữ lại chứa 0. Không chỉ số nào trong các so sánh A/A có khác biệt có ý nghĩa. Tuy vậy, chạy lại R0 với cùng cấu hình đã lệch -3,06 điểm. Mức đó ngang với các khác biệt từng được dùng để kết luận.

## Kết luận cũ nào đứng vững
| Kết luận cũ | Với CI (v2) | Đứng vững? |
|---|---|---|
| confirmation.v3, cặp 1: R9 "không đạt" (-5,49 điểm, luật điểm ước lượng) | Ở lần chạy này R9 kém hơn R0 có ý nghĩa: -5,37 [-10,46; -0,70]. Nhưng CI cắt qua biên -5, nên chưa kết luận được là không đạt. | **Không** như một kết luận "không đạt". Chỉ đứng vững ở mức "lần chạy này R9 kém hơn". |
| Cặp 2, guard v1: R9 "chấp nhận được" (-3,28) | -2,69 [-7,62; 1,98], cận dưới < -5 nên chưa kết luận | **Không** |
| Cặp 2, guard v2: R9 "chấp nhận được" (-2,68) | -2,44 [-5,95; 0,88], sát biên nhưng vẫn chưa kết luận | **Không** |
| "Kết luận đổi chiều giữa hai lần chạy" (diag README) | Theo luật v2, cả hai cặp đều "chưa kết luận". CI hai cặp chồng lên nhau. A/A R9 cho -0,42 [-5,71; 4,87]. | Không còn đổi chiều. Đây là nhiễu mẫu nhỏ, không phải hai kết quả trái nhau. |
| Cặp 2, guard v3 (chưa có kết luận cũ) | R9 kém hơn: -8,67 [-13,96; -3,50]. Nguyên nhân là C1 loại claim cite sai thẻ feature, do thẻ đúng không có trong context của R9. | Mới, chưa kết luận về luật không kém hơn |
| loop-gen-v1: it2 (prompt v3) là bản tốt nhất trên dev (drop -3,18 điểm) | +3,33 [0,16; 7,08], tốt hơn, sát 0 | **Có, nhưng mong manh.** Chạy lại cùng cấu hình (it3) cho +2,79 [-0,31; 6,46], chưa phân biệt được. |
| loop-gen-v1: it1 (prompt v2) kém hơn | -2,71 [-7,32; 2,54] | **Không** chứng minh được là kém hơn. "Không chọn" vẫn đúng vì không tốt hơn. |
| loop-gen-v1: nhiễu giữa it2 và it3 là 0,49 điểm | 0,00 [-1,23; 1,23], tương đương thực dụng (theo guard v2) | Có. Nhưng theo guard v3, CI rộng hơn nhiều: [-3,59; 4,18]. |
| loop-gen-v1: prompt v3 được xác nhận trên held-out (drop -5,27 điểm, guard v2) | +4,04 [0,54; 7,61], tốt hơn, trên ngưỡng 2 điểm. any_drop cũng tốt hơn: -26,09 [-47,83; -4,35]. | **Có.** Hiệu số theo event là 4,04, không phải 5,27, vì đã loại 5 event không có claim ở ít nhất một phía (4 event lỗi 503, 1 event output sai schema). |
| guard-v3-rescore: prompt v3 vẫn hơn v1 trên held-out theo guard v3 (88,9% so với 84,4%) | +3,92 [-0,92; 8,73] | **Không**, chưa phân biệt được |

Phân tích thêm, không có trong khai báo: lấy trung bình d_i của hai cặp R9/R0 trên cùng event (guard v1, 30 event) cho -3,61 [-7,65; -0,12]. R9 hơi kém hơn R0, nhưng vẫn chưa kết luận theo biên -5. Claim nguy hiểm: +1,91 [-0,60; 4,49], đạt.

## Chỉ số mới (tất định, theo event)
| So sánh | Guard | Độ phủ quan sát: hiệu số, CI (nhãn) | Citation precision thẻ feature: hiệu số, CI (số cặp) |
|---|---|---|---|
| pair1 R9 vs R0 | v1 | 3,45 [-10,34; 17,24] (chưa phân biệt được) | 20,83 [-18,75; 60,42] (8) |
| pair2 R9 vs R0 | v1 | 20,09 [7,29; 32,44] (tốt hơn) | 0,00 [-37,50; 37,50] (4) |
| pair2 R9 vs R0 | v2 | 20,54 [8,48; 32,89] (tốt hơn) | 10,00 [-20,00; 40,00] (5) |
| pair2 R9 vs R0 | v3 | 5,51 [-7,44; 18,01] (chưa phân biệt được) | 0,00 [0,00; 0,00] (2) |
| A/A R9 pair2 vs pair1 | v1 | 6,48 [-1,70; 15,43] | -4,76 [-20,63; 11,11] (21) |
| A/A R0 pair2 vs pair1 | v1 | -9,03 [-23,06; 5,42] | -14,29 [-57,14; 28,57] (7) |
| dev it1 vs it0 | v2 | -12,15 [-21,98; -2,31] (kém hơn) | 8,80 [-5,56; 23,61] (18) |
| dev it2 vs it0 | v2 | 3,30 [-5,27; 11,56] | -11,51 [-27,78; 4,37] (21) |
| dev it3 vs it0 | v2 | -0,07 [-8,14; 8,27] | -1,04 [-12,50; 10,42] (24) |
| held-out v3 vs v1 | v2 | **-9,60 [-16,67; -3,26] (kém hơn)** | -4,55 [-18,94; 11,36] (22) |
| held-out v3 vs v1 | v3 | **-8,88 [-16,85; -1,81] (kém hơn)** | 2,78 [0,00; 8,33] (18) |

- **Trùng lặp claim:** 0% ở mọi lần chạy với Jaccard >= 0,8. Ở ngưỡng độ nhạy 0,6 chỉ có 1 claim, thuộc held-out v3. Model không lặp gần nguyên văn. Chỉ số này không bắt được diễn giải lại cùng ý, ví dụ hai câu cùng nói "đích không trả lời" bằng từ khác. Với định nghĩa đã khai báo, chỉ số không phân biệt được cấu hình nào.
- **Độ phủ quan sát:** đo xem claim mục observations có nêu tên feature evidence, hoặc cite thẻ evidence, của quan sát profiler đã kích hoạt hay không.
  - R9 phủ tốt hơn R0 khoảng 20 điểm (guard v1 và v2), vì R9 có thẻ feature để cite. R0 không cite được thẻ evidence nào (độ phủ theo cite là 0%).
  - **Phát hiện mới: trên held-out, prompt v3 phủ ít hơn prompt v1 khoảng 9-10 điểm, có ý nghĩa.**
    - Theo từng quan sát (guard v2): ttl_anomaly 5/25 so với 9/24, fanout_same_source 2/10 so với 5/9.
    - Trên dev, it2 và it3 so với it0 chưa phân biệt được. Vì vậy cần xác nhận trước khi coi đây là chi phí của prompt v3.
  - incomplete_handshake luôn 0% (0/20). Evidence của nó chỉ là `state`, một từ thông dụng, và KB không có thẻ `feature:state` trong context. Đây là giới hạn đã khai báo.
- **Citation precision của thẻ feature:** proxy chỉ áp cho thẻ feature trong claim có nêu tên cột.
  - Theo guard v1 và v2, khoảng 50-77% thẻ feature được cite khớp feature mà claim nêu. Không so sánh nào có khác biệt có ý nghĩa.
  - Theo guard v3, gần 100%, vì C1 đã loại claim không cite đúng thẻ nào.
  - Ở R0, mẫu số rất nhỏ (2-8 event), nên không đọc được.
  - Thẻ technique, playbook và mitigation không có proxy tất định đủ tốt, nên không đo.

## Cỡ mẫu
- Độ lệch chuẩn của hiệu số claim giữ lại theo event (s_d) từ 8,7 đến 15,3 điểm, tùy prompt và guard. Ngoại lệ là A/A it3 vs it2 theo guard v2, chỉ 3,1 điểm.
- Để phát hiện hiệu số 5 điểm cần 24-74 cặp event; hiệu số 2 điểm cần 150-458 cặp. Ngoại lệ là A/A it3 vs it2 theo guard v2: drop gần 0 nên chỉ cần 19 cặp.
- Ước lượng lớn nhất là 458 / 74 cặp.
- Hệ quả:
  - 30 event chỉ đủ phát hiện hiệu số khoảng 5 điểm khi drop thấp (guard v2), và không đủ khi drop cao (guard v1, v3).
  - Luật "không kém hơn 5 điểm" cho R9 so với R0: nếu hiệu số thật khoảng -2,5 điểm, cần khoảng 110 cặp (s_d 9,4, guard v2) đến 230 cặp (s_d 13,5, guard v1) để cận dưới CI vượt -5 với power 80%.
- Những con số này là ước lượng thô từ mẫu nhỏ.

## Đề xuất
1. Dùng luật v2 (CI theo cụm event, không kém hơn xét cận CI) cho mọi lần chạy Gemini sau khai báo này. Một so sánh R9/R0 đủ mạnh cần khoảng 110-230 event cho mỗi variant. Chạy lặp trên cùng event chỉ giảm phần nhiễu giữa các lần gọi, không giảm phần khác biệt giữa các event. Cần ngân sách riêng, hoặc chấp nhận chỉ phát hiện được hiệu số lớn.
2. Chưa thể kết luận R9 đạt hay không đạt so với R0 ở bước sinh brief. Việc này cần lần chạy mới theo luật v2.
3. Lợi thế của prompt v3 về số claim bị loại (guard v2) đứng vững trên held-out. Nhưng độ phủ quan sát giảm có ý nghĩa trên held-out, nên khi D đánh giá prompt v4 thì cần đo cả độ phủ quan sát.
4. Định nghĩa trùng lặp bằng Jaccard >= 0,8 không bắt được lỗi nào. Nếu cần đo diễn giải lại cùng ý thì phải khai báo một định nghĩa khác trong file mới.

## Giới hạn
- Đây là phân tích sau trên các lần chạy đã đọc khi thiết kế luật, nên không thay kết luận chính thức của `v3-confirm-48361919724` hay `generation-loop.v1`.
- Bootstrap percentile với 23-30 cặp có thể cho CI hơi hẹp hơn danh nghĩa. Mỗi cấu hình mỗi event chỉ có một lần gọi.
- Không có người chấm và không dùng LLM judge. Mọi chỉ số đều tất định từ guard, citation và profiler.
