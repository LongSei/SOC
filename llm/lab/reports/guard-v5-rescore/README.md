# Guard v5 (v3 + N1 với parser số-feature dùng chung): bộ hồi quy và chấm lại offline

Khai báo trước: `llm/lab/generation-guard.v5.json` (commit `12f866d`, đã push trước khi viết code). Code và test ở commit `a32052d`. Không gọi mạng, chi phí API $0. Input và hash ở `manifest.json`.

Guard v5 = guard v3 cộng đúng một luật N1: số được parser gắn với một feature phải là giá trị event hoặc mốc train của chính feature đó. N1 chỉ chạy sau khi item đã qua toàn bộ guard v3 (kể cả C1), nên v5 không bao giờ giữ lại item v3 đã loại và không đổi lý do loại của v3. Không có D1, A1, R1 của guard v4.

**Phạm vi kết luận.** Theo khai báo, quyết định có áp dụng v5 chỉ dựa trên cửa sổ 7 (`data/fixtures/unsw-v2-confirm2-val`, PR #142), trong một task xác nhận riêng. Phần chấm lại dưới đây chỉ để gỡ lỗi: các item dùng để thiết kế parser nằm trong chính các lần chạy này.

## Parser dùng chung

`llm.lab.generation.bind_numbers` gắn mỗi số với một tập feature theo các luật B1-B5 của khai báo:

- **B1, liệt kê.** Một dãy k số liền nhau ("29 và 31", "178 và 2") được ghép cặp theo thứ tự với k feature được nhắc trước dãy. Có "lần lượt/tương ứng/respectively" thì cũng ghép được với k feature đứng sau dãy. Không ghép được thì số khớp một feature bất kỳ trong mệnh đề là đạt.
- **B2, tên cột ngay sau số.** Ví dụ "62 (sttl)".
- **B3, đơn vị sau số.** "2 gói tin", "9e-06 giây", "249 bytes": chỉ gắn khi feature đứng trước trong cùng đoạn thuộc nhóm của đơn vị, nếu không thì bỏ qua.
- **B4, mốc gần nhất phía trước.** Mốc là tên cột hoặc bí danh. Bí danh ("port", "TTL", "kích thước") chỉ gắn khi feature trong cùng đoạn thuộc nhóm của nó, nếu không thì bỏ qua số đó.
- **B5.** Không có mốc nào trước số thì không gắn.

Cùng parser được dùng cho N1 của guard v5 và cho chỉ số `number_attribution_v2`. `number_attribution` cũ giữ nguyên hành vi.

## Merge nhánh prompt v4

Nhánh tách từ `v1.0/d-lab-guard-v4` (PR #136) rồi merge `v1.0/d-lab-prompt-v4` (PR #140), commit `aa49bbc`. Cách giải xung đột:

- `generation_eval.py`: giữ cả hai khối hàm và cả hai nhóm tham số CLI.
- `PACKAGE_MANIFEST.sha256`: lấy hợp các entry rồi tính lại hash.
- Một xung đột ngữ nghĩa git không báo: hai hàm `train_reference` khác chữ ký. Hàm sau đè hàm trước làm guard v4 hỏng (32 test v4 trượt). Đổi tên thành `guard_train_reference` và `event_train_reference`; `train_reference` còn lại làm cổng chung cho cả hai cách gọi, để test của hai nhánh giữ nguyên.

## (a) Bộ hồi quy: đạt

`tests/llm/lab/test_generation_guard_v5.py`, 41 test. Bộ hồi quy theo khai báo có 30 ca cố định, 20 câu hoán đổi và 20 câu đúng tương ứng:

| Nhóm | Số ca | Yêu cầu | Kết quả |
|---|---|---|---|
| Bắt nhầm N1 của guard v4 | 5 | không loại | 5/5 không loại |
| Gắn sai của N1 v4 trong item v3 đã loại | 4 | không đánh dấu | 4/4 |
| Bắt nhầm A1 (3 + 1 ranh giới) và R1 (4) của guard v4 | 8 | v5 không loại | 8/8 |
| Bắt nhầm của chỉ số prompt v4 (loop-gen-v2) | 4 | N1 không loại, chỉ số v2 không đếm | 4/4 (chỉ số cũ vẫn đếm 4/4, hành vi giữ nguyên) |
| Bắt nhầm của chỉ số prompt v3 (v3-b evt-00254) | 1 | chỉ số v2 không đếm | 1/1 |
| Ca đúng của N1 v4 | 5 | vẫn loại | 5/5 |
| Ca gắn đúng khác (it3 evt-00832, final-R9-v3 evt-00084, v3-a evt-00930) | 3 | vẫn đánh dấu | 3/3 |
| Câu hoán đổi số có gieo (seed 20261210, 8 mẫu câu) | 20 | bắt 100% | 20/20; câu đúng tương ứng giữ 20/20 |

Ngoài ra có các test sau:

- luật B1-B5 của parser;
- v5 giữ mọi lý do loại của v3 trên FakeProvider mode mixed;
- N1 áp cho summary/limitations, và C1 vẫn thắng N1;
- phát lại đúng một lần chạy prompt v4;
- lệnh `loop2-attribution`.

`tests/llm` toàn bộ: 1281 passed, 30 skipped.

## (b) Chấm lại offline 12 lần chạy (gỡ lỗi, không phải xác nhận)

Lệnh: `python -m llm.lab.generation_eval rescore --guards v1,v2,v3,v4,v5` cho 8 lần chạy cũ, `--guards v3,v4,v5` cho 4 lần chạy loop-gen-v2.

Lần chạy prompt v4 được phát lại qua đúng đường prompt v4. Số đã điền được mã hóa lại thành placeholder trỏ tới đúng chuỗi đã điền. Điều này làm được vì prompt v4 cấm chữ số viết tay, nên mọi số còn lại đều do code điền.

Kiểm tra trước khi đọc kết quả, đều đạt:

1. Phát lại với guard gốc tái tạo đúng số claim giữ lại và lý do loại ở cả 12 lần chạy, gồm 2 lần chạy prompt v4.
2. Với 8 lần chạy cũ, kết quả v1-v4 khi phát lại trùng `llm/lab/reports/guard-v4-rescore/<run>.json`.
3. Có 43 thẻ feature dựng lại, trùng từng ký tự với thẻ trong `kb.json`.

| Lần chạy | Prompt | Claim đề xuất | Giữ lại v3 | Giữ lại v4 (tham khảo) | Giữ lại v5 | v5 loại thêm |
|---|---|---|---|---|---|---|
| chẩn đoán R9 | v1 | 190 | 165 | 162 | 163 | N1 2 |
| chẩn đoán R0 | v1 | 194 | 182 | 180 | 182 | 0 |
| it0 dev | v3 | 192 | 168 | 168 | 168 | 0 |
| it1 dev | v3 | 197 | 184 | 184 | 183 | N1 1 |
| it2 dev | v3 | 212 | 186 | 185 | 185 | N1 1 |
| it3 dev | v3 | 209 | 183 | 181 | 182 | N1 1 |
| held-out R9 + prompt v3 | v3 | 198 | 176 | 171 | 175 | N1 1 |
| held-out R9 + prompt v1 | v1 | 173 | 146 | 145 | 146 | 0 |
| loop2 v3-a | v3 | 228 | 198 | 197 | 197 | N1 1 |
| loop2 v4-a | v4 | 201 | 180 | 171 | 180 | 0 |
| loop2 v3-b | v3 | 215 | 191 | 189 | 191 | 0 |
| loop2 v4-b | v4 | 205 | 185 | 175 | 185 | 0 |
| **Tổng** | | **2.414** | **2.144 (88,8%)** | **2.108** | **2.137 (88,5%)** | **7 claim, 0 summary/limitations** |

Đọc tay 7 item v5 loại thêm (`hand-review.json`). Người đọc là tác giả guard v5; đây là một người đọc, không phải chấm độc lập.

| Lần chạy | Event | Phân loại | Ghi chú |
|---|---|---|---|
| chẩn đoán R9 | evt-00487 | đúng | "cả hai ... (thường là 29)", mốc sttl là 31 |
| chẩn đoán R9 | evt-00035 | đúng | "cả hai ... (giá trị 29)" |
| it1 | evt-00248 | **bắt nhầm** | "p90=29 cho dttl và p90=31 cho sttl" đúng; số đứng trước tên cột qua chữ "cho", B2 không nhận nên B4 gắn 29 với sttl |
| it2 | evt-00348 | đúng | "(p10-p90 là 29)" cho cả dttl và sttl |
| it3 | evt-00348 | đúng | "(giá trị chuẩn là 29)" |
| held-out v3 | evt-00950 | đúng | "(dttl 29, sttl 29)" |
| loop2 v3-a | evt-00784 | đúng | "dttl (252) và sttl (62) ... (p10-p90 là 29)"; chỉ số cũ bỏ sót ca này |

So với mục tiêu khai báo:

| Mục tiêu | Kết quả | Đạt |
|---|---|---|
| Độ chính xác N1 trên item loại thêm >= 90% | 6/7 = 85,7% (Wilson 95%: 48,7-97,4%) | **không đạt** |
| Giữ 5/5 ca đúng của guard v4 | 5/5 | đạt |
| Claim loại thêm so với v3 <= 0,5% số claim đề xuất | 7/2.414 = 0,29% | đạt |

Nhận định:

- Parser sửa được cả ba dạng gắn sai của guard v4:
  - không còn ca nào trong 9 ca gắn sai cũ (5 bị loại thêm, 4 đổi lý do);
  - 4 claim prompt v4 không còn bị loại;
  - không còn bắt nhầm A1/R1, vì v5 không có hai luật này.
- Trên 2 lần chạy prompt v4, guard v4 loại thêm 17 claim bằng N1 (8 và 9), còn v5 không loại claim nào.
  - Theo parser: 5/17 là dạng liệt kê (B1, ví dụ "... mốc tương ứng là 178 và 2"). 12/17 còn lại có mọi số gắn với tên cột đứng trước (B4), ví dụ "sttl là 254 ... mốc p90 là 31, đồng thời dttl là 0", tức dạng tên cột đứng sau ở gần hơn.
  - Dưới v5, mọi số được gắn của 17 claim đều khớp feature được gắn. Các claim này chỉ được xem lướt, không có bảng đọc tay.
- Ca bắt nhầm mới (it1 evt-00248) là giá phải trả của việc chỉ gắn với mốc đứng trước số. Guard v4 gắn đúng ca này theo khoảng cách ký tự.
- Theo khai báo, v5 không được sửa theo kết quả này. Đề xuất cho v6, chưa khai báo và chưa chạy: mở rộng B2 cho mẫu "N cho/for/của X", tức số rồi một giới từ rồi tên cột. Muốn kiểm chứng thì phải khai báo file mới và chấm trên dữ liệu chưa dùng (cửa sổ 7).

## Vòng lặp loop-gen-v2 (prompt v3 so với v4) theo chỉ số đã sửa

Số liệu ở `loop2-attribution-v2.json`, tạo bằng `python -m llm.lab.generation_eval loop2-attribution`. Chỉ số cũ tái tạo đúng `llm/lab/reports/loop-gen-v2/loop2-metrics.json`.

Bảng dưới tính trên claim giữ lại, ghi theo dạng claim có số gán sai / claim giữ lại (số đã kiểm):

| Lần chạy | Chỉ số cũ `number_attribution` | Chỉ số sửa `number_attribution_v2` |
|---|---|---|
| v3-a | 0/198 (52) | 1/198 = 0,51% (51) |
| v4-a | 2/180 = 1,11% (108) | 0/180 (107) |
| v3-b | 0/191 (50) | 0/191 (50) |
| v4-b | 2/185 = 1,08% (97) | 0/185 (97) |

- Với chỉ số sửa, 4 cờ của prompt v4 biến mất. Ở v3-a xuất hiện 1 ca gán sai thật mà chỉ số cũ bỏ sót: evt-00784, mốc 29 của dttl gán cho cả sttl. Ca này cũng là ca N1 v5 loại thêm ở bảng trên.
- Áp lại điều kiện (a) của `generation-loop.v2.json` (max(v4) < min(v3)): v4 = [0%, 0%], v3 = [0,51%, 0%].
  - Kết quả là **"chưa phân định"**, vì max(v4) = 0 không nhỏ hơn min(v3) = 0. Với chỉ số cũ kết quả là "v4 không tốt hơn".
  - Theo luật chọn, "chưa phân định" vẫn giữ prompt v3. Các điều kiện (b)-(f) đã đạt từ trước.
- Đây là phân tích sau khi đã thấy kết quả, với chỉ số thiết kế từ chính các cờ sai đó. Vì vậy nó không đổi kết luận "giữ prompt v3" của loop-gen-v2. Nó chỉ cho thấy (a) không còn là bằng chứng chống v4: cả hai prompt đều có rất ít số gán sai trên 29 event dev.

## Giới hạn

- Đọc tay bởi một người (tác giả guard), chưa có người chấm thứ hai. Mẫu nhỏ: 7 item đổi kết quả trên 2.414 claim, khoảng tin cậy của độ chính xác rất rộng.
- Item thiết kế parser nằm trong chính 12 lần chạy này, nên chấm lại ở đây không phải xác nhận. Quyết định áp dụng chỉ dựa trên cửa sổ 7, task riêng.
- N1 bỏ qua có chủ ý số của trường gọi bằng bí danh hoặc tên mô tả ("TTL nguồn là 31", "2 gói tin"), và số không có mốc đứng trước. Đây là bỏ sót đã biết, đổi lại ít bắt nhầm hơn.
- Phát lại lần chạy prompt v4 dựa trên mã hóa lại số đã điền. Kiểm tra tái tạo với guard gốc đạt, nhưng text placeholder gốc của model không được lưu, nên ca model ghép `{sttl}` với `{dttl.p50}` vẫn chưa kiểm được.
- Mặc định CLI và CI vẫn là guard v1. Không đổi kết luận của `confirmation.v3`, `generation-loop.v1`, `generation-loop.v2`, `guard-v3-rescore` hay `guard-v4-rescore`.
