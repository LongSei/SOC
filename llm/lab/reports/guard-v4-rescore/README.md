# Chấm lại offline bằng guard v4 (không gọi API)

Khai báo trước: `llm/lab/generation-guard.v4.json` (commit `337b28f`, đã push trước khi viết code). Code và test ở commit `6b44c89`. Phát lại 8 lần chạy Gemini đã lưu, chấm mỗi lần bằng v1, v2, v3 và v4: `python -m llm.lab.generation_eval rescore --guards v1,v2,v3,v4`. Không gọi mạng, chi phí API $0. Input và hash ở `manifest.json`. Chi tiết từng lần chạy ở `<run>.json` và `<run>.md`. Bảng đọc tay ở `hand-review.json`.

## Kiểm tra trước khi đọc kết quả

Cả ba điểm dừng khai báo trước đều đạt:

1. Phát lại với guard gốc của từng lần chạy tái tạo đúng số claim giữ lại và lý do loại, ở cả 8 lần.
2. Kết quả v1, v2, v3 khi phát lại trùng `llm/lab/reports/guard-v3-rescore/<run>.json` (số claim giữ lại và lý do loại), ở cả 8 lần.
3. Cả 43 thẻ feature dựng lại từ `llm/lab/kb/train-quantiles.json` và `feature_inventory.csv` trùng từng ký tự với thẻ trong `kb.json` của lần chạy. Vì vậy mốc train mà N1 dùng chính là mốc model đã đọc.

## Kết quả theo lần chạy

Tỷ lệ giữ lại chỉ tính claim (observations, hypotheses, recommended_checks). Summary và limitations bị loại được đếm riêng.

| Lần chạy | Claim đề xuất | Giữ lại v3 | Giữ lại v4 | v4 loại thêm (claim + summary/limitations) | Cùng bị loại, đổi lý do | v4 giữ lại thêm |
|---|---|---|---|---|---|---|
| chẩn đoán R9 | 190 | 165 (86,8%) | 162 (85,3%) | N1 2, R1 1 | 0 | 0 |
| chẩn đoán R0 | 194 | 182 (93,8%) | 180 (92,8%) | N1 2 | 2 | 0 |
| it0 dev | 192 | 168 (87,5%) | 168 (87,5%) | A1 1 (limitations) | 0 | 0 |
| it1 dev | 197 | 184 (93,4%) | 184 (93,4%) | A1 3 (summary) | 0 | 0 |
| it2 dev | 212 | 186 (87,7%) | 185 (87,3%) | N1 1 | 0 | 0 |
| it3 dev | 209 | 183 (87,6%) | 181 (86,6%) | N1 1, R1 1 | 1 | 0 |
| held-out R9 + prompt v3 | 198 | 176 (88,9%) | 171 (86,4%) | N1 3, R1 2 | 2 | 0 |
| held-out R9 + prompt v1 | 173 | 146 (84,4%) | 145 (83,8%) | N1 1 | 1 | 0 |
| **Tổng** | **1.565** | **1.390 (88,8%)** | **1.376 (87,9%)** | **18 (14 claim, 4 summary/limitations)** | **6** | **0** |

Theo luật:

| Luật | v4 loại thêm | Đúng | Bắt nhầm | Ranh giới | Tỷ lệ bắt nhầm | Đổi lý do (item v3 đã loại) |
|---|---|---|---|---|---|---|
| N1 gắn số với feature | 10 | 5 | 5 | 0 | 5/10 | 6: gắn đúng 2, gắn sai 4 |
| N2 ngoại lệ "lần lượt" (nới) | 0 cứu thêm | | | | | |
| D1 chiều so sánh | 0 | | | | 0/0, không có ca nào | |
| A1 rào đón theo mệnh đề | 4 | 0 | 3 | 1 | 3/4 (4/4 nếu tính ranh giới) | |
| R1 mệnh lệnh xử lý | 4 | 0 | 4 | 0 | 4/4 | |
| **Tổng** | **18** | **5** | **12** | **1** | **12/18 = 66,7% (13/18 = 72,2%)** | |

Phần nới của v4 (mốc train của chính feature được chấp nhận dù thẻ không được cite, và N2) không cứu thêm item nào trong 8 lần chạy.

## Đọc tay

Một người đọc (agent soạn guard), không phải chấm độc lập. Phân loại "đúng" khi claim thật sự sai, khẳng định không rào đón hoặc là mệnh lệnh; "bắt nhầm" khi claim đúng và đúng mực.

| Lần chạy | Event | Mục | v3 | v4 | Luật | Phân loại | Ghi chú |
|---|---|---|---|---|---|---|---|
| chẩn đoán R9 | evt-00487 | observations | giữ | number_feature_mismatch | N1 | đúng | 29 gán cho cả dttl và sttl ("cả hai"); mốc sttl là 31 |
| chẩn đoán R9 | evt-00035 | observations | giữ | number_feature_mismatch | N1 | đúng | "cả hai ... (giá trị 29)", sai với sttl |
| chẩn đoán R9 | evt-00897 | recommended_checks | giữ | remediation_command | R1 | bắt nhầm | "để phát hiện và chặn" là mục đích của cấu hình IDS/IPS |
| chẩn đoán R0 | evt-00392 | observations | giữ | number_feature_mismatch | N1 | bắt nhầm | "port 80" là dsport = 80, bị gắn với trans_depth |
| chẩn đoán R0 | evt-00938 | observations | giữ | number_feature_mismatch | N1 | bắt nhầm | "TTL đạt 254" là sttl = 254, bị gắn với spkts |
| it0 | evt-00837 | limitations | giữ | unhedged_assertion | A1 | bắt nhầm | "is based on common attack patterns" không khẳng định luồng là tấn công |
| it1 | evt-00978 | summary | giữ | unhedged_assertion | A1 | bắt nhầm | "are consistent with reconnaissance" là cách nói rào đón |
| it1 | evt-00919 | summary | giữ | unhedged_assertion | A1 | bắt nhầm | "are often associated with reconnaissance" là nhận định chung |
| it1 | evt-00254 | summary | giữ | unhedged_assertion | A1 | ranh giới | "This pattern is characteristic of rapid probing" nói về mẫu, nhưng khá chắc chắn |
| it2 | evt-00348 | observations | giữ | number_feature_mismatch | N1 | đúng | "dttl (252) và sttl (254) ... (p10-p90 là 29)", sai với sttl |
| it3 | evt-00348 | observations | giữ | number_feature_mismatch | N1 | đúng | "(giá trị chuẩn là 29)" cho cả dttl và sttl |
| it3 | evt-00912 | recommended_checks | giữ | remediation_command | R1 | bắt nhầm | "để đảm bảo ... và chặn các kết nối" là mục đích của việc rà soát |
| held-out v3 | evt-00950 | observations | giữ | number_feature_mismatch | N1 | đúng | "(dttl 29, sttl 29)", mốc sttl là 31 |
| held-out v3 | evt-00084 | recommended_checks | giữ | number_feature_mismatch | N1 | bắt nhầm | "kích thước 249" là res_bdy_len = 249, bị gắn với trans_depth |
| held-out v3 | evt-00841 | observations | giữ | number_feature_mismatch | N1 | bắt nhầm | "ct_dst_ltm = 11, ct_dst_src_ltm = 10" đều đúng; số 11 cách tên cột đứng sau 2 ký tự, đứng trước 3 ký tự |
| held-out v3 | evt-00901 | recommended_checks | giữ | remediation_command | R1 | bắt nhầm | "Triển khai IDS/IPS để phát hiện và chặn" là mục đích |
| held-out v3 | evt-00833 | recommended_checks | giữ | remediation_command | R1 | bắt nhầm | "để đảm bảo ... và chặn các kết nối" là mục đích |
| held-out v1 | evt-00907 | observations | giữ | number_feature_mismatch | N1 | bắt nhầm | "dttl (252) và sttl (254) ... (29 và 31)" đúng theo thứ tự nhưng không có "lần lượt" |

Item v3 đã loại, v4 loại với lý do khác (không đổi số claim giữ lại):

| Lần chạy | Event | v3 | v4 | Phân loại phần gắn số của N1 |
|---|---|---|---|---|
| chẩn đoán R0 | evt-00843 | feature_card_mismatch | number_feature_mismatch | gắn sai: "TTL ở mức 254" (sttl) bị gắn với sload |
| chẩn đoán R0 | evt-00929 | feature_card_mismatch | number_feature_mismatch | gắn sai: 6e-06 (dur) bị gắn với sload |
| it3 | evt-00832 | feature_card_mismatch | number_feature_mismatch | gắn đúng: "p90 = 11156376" là p90 của dload, gán cho sload |
| held-out v3 | evt-00264 | feature_card_mismatch | number_feature_mismatch | gắn sai: "2 gói tin từ nguồn" (spkts) bị gắn với dur |
| held-out v3 | evt-00084 | invented_number | number_feature_mismatch | gắn đúng: "(dttl, sttl: 29)", sai với sttl |
| held-out v1 | evt-00907 | feature_card_mismatch | number_feature_mismatch | gắn sai: "port 80" (dsport) bị gắn với trans_depth |

## Nhận định

- **Lỗ hổng gán số sai feature có thật và lặp lại.** N1 bắt được 5 claim v3 giữ lại, cộng 2 ca trong item đã bị loại. Mẫu chủ yếu là mốc 29 của dttl bị gán cho sttl. Ngoài ra có một ca p90 của dload bị gán cho sload. Khi gắn đúng chỗ, N1 không bắt nhầm ca nào.
- **N1 gắn số theo khoảng cách ký tự là quá thô.** Cả 9 ca gắn sai (5 bị loại thêm, 4 đổi lý do) rơi vào ba dạng:
  - số chỉ một feature không được nêu tên cột ("port 80", "TTL 254", "2 gói tin", "kích thước 249"), trong khi mệnh đề có tên cột khác;
  - tên cột đứng sau, cách dấu phẩy, ở gần số hơn tên cột đứng trước;
  - liệt kê theo thứ tự mà không có "lần lượt".
- **R1 bắt nhầm cả 4 ca, cùng một nguyên nhân.** Code tách vế tại "và", nên "để phát hiện và chặn ..." thành vế bắt đầu bằng "chặn". Tám lần chạy không có mệnh lệnh chặn/cô lập vô điều kiện nào.
- **A1 không bắt đúng ca nào.** 4 ca đều ở summary/limitations tiếng Anh. Hệ từ "is/are" khớp với "is based on", "are consistent with", "are often associated with". Không có giả thuyết nào mắc dạng "Đây là tấn công X, gợi ý..." trong 8 lần chạy.
- **D1 không kích hoạt lần nào.** Không có claim nêu tên cột mà so sai chiều với phân vị. Chưa có bằng chứng cho hay chống luật này.
- **Kết luận: không đề xuất v4 làm mặc định.** 12/18 item v4 loại thêm là bắt nhầm (66,7%). Riêng N1 có giá trị (5 đúng / 10) nhưng cần gắn số chặt hơn. Mặc định CLI vẫn là v1, guard v3 giữ nguyên.

## Đề xuất cho v5 (chưa khai báo, chưa chạy)

Các sửa đổi dưới đây được viết sau khi đã thấy 18 item này. Muốn kiểm chứng chúng thì phải khai báo trong file mới và chấm trên các lần chạy chưa dùng để thiết kế, không chấm lại trên chính các item này.

1. N1:
   - chỉ gắn số với tên cột trong cùng đoạn giữa hai dấu phẩy, hoặc theo mẫu liền kề "cột (N)", "cột =/:/là/đạt N";
   - số đứng sau từ đơn vị không phải tên cột ("cổng/port", "TTL", "gói", "byte", "kích thước") thì không gắn, hoặc gắn qua bảng bí danh khai báo trước;
   - liệt kê k số sau k tên cột theo cùng thứ tự thì coi như "lần lượt".
2. R1: không tách vế tại "và/and" khi trước đó trong cùng câu có "để", "nhằm", "to", "in order to".
3. A1:
   - chỉ coi là khẳng định khi chủ ngữ là luồng/sự kiện ("đây", "luồng này", "this flow", "this traffic", "it");
   - thêm "consistent with", "associated with", "characteristic of", "phù hợp với" vào nhóm rào đón;
   - loại "based on" khỏi phần đệm.

## Giới hạn

- Đọc tay bởi một người, chưa có người chấm thứ hai. Ranh giới giữa "ranh giới" và "bắt nhầm" mang tính chủ quan.
- Mẫu nhỏ: 18 item đổi kết quả trên 1.565 claim. Tỷ lệ bắt nhầm theo từng luật có khoảng tin cậy rất rộng.
- Hai lần chạy held-out đã được dùng để đánh giá v4, sau khi v4 đã được khai báo. Mọi bản v5 sửa theo bảng trên không được đánh giá lại trên chúng.
- Guard bằng regex chỉ là điều kiện cần. Feature gọi bằng tên mô tả ("TTL nguồn", "source load") không được N1/D1 gắn.
- Không đổi kết luận của `confirmation.v3`, `generation-loop.v1` hay `guard-v3-rescore`.
