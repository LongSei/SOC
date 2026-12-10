# Vòng lặp sinh brief v2: prompt v3 so với prompt v4 (R9, Gemini, guard v3)

Khai báo trước: `llm/lab/generation-loop.v2.json` (commit `b6e9cc6`, push trước lần gọi Gemini đầu tiên). Code chạy: commit `44e3952`. Model `gemini-3.1-flash-lite`, temperature mặc định của API, chạy trên máy của A với key từ biến môi trường. Input: generation-input và kb.json của CI run 48361919724 (sha256 như trong khai báo), 29 event dev trong `llm/lab/reports/loop-gen-v1/dev-event-ids.txt`. Số liệu đầy đủ ở `loop2-metrics.json`, tạo bằng `python -m llm.lab.generation_eval loop2`. Prompt, brief thô và text claim lưu ngoài repo.

## Prompt v4 khác v3 ở đâu

- Mỗi claim có thêm trường `features`: danh sách tên feature mà claim nói tới.
- Model không được viết chữ số. Số phải viết dạng placeholder:
  - `{X}` là giá trị của feature X trong event;
  - `{X.p10}`, `{X.p50}`, `{X.p90}` là mốc train của chính feature X, lấy từ `event.train_reference` (dựng từ `llm/lab/kb/train-quantiles.json`, cùng hash với nguồn trong KB).
- Code điền giá trị thật sau khi parse. Item bị loại nếu:
  - có chữ số viết tay: `invented_number`;
  - placeholder không điền được: `placeholder_invalid`;
  - placeholder dùng feature không khai trong `features`: `placeholder_feature_undeclared`;
  - `features` có tên không thuộc event: `feature_not_in_event`.
- Phần còn lại chấm bằng guard v3 như mọi prompt. Prompt v1-v3, `OUTPUT_SCHEMA`, `check_text` và `verify_output` giữ nguyên.

**Sai lệch so với khai báo (ghi lại theo mục `smoke`).** Lần gọi smoke đầu tiên bị Gemini trả HTTP 400 "too many states", 0 token. Nguyên nhân là schema v4 có enum 43 tên feature và `maxItems`; thử bằng 3 request nhỏ thì bỏ riêng enum vẫn bị từ chối. Commit `44e3952` sửa như sau:

- bỏ enum và `maxItems` khỏi schema gửi API;
- kiểm tên feature bằng code qua `feature_not_in_event`, chặt hơn enum vì tên phải có trong chính event đó;
- kiểm tối đa 6 tên bằng `validate_output_schema_v4`;
- prompt v4 nêu rõ giới hạn 6 tên.

Luật chọn không đổi. Lần smoke thứ hai (1 lần gọi) chạy đúng và không tính vào chỉ số.

## Kết quả 4 lần chạy (29 event mỗi lần, chấm bằng guard v3)

| Lần chạy | Claim đề xuất / giữ | Bị loại, mức claim | Event có claim bị loại | Cite sai thẻ feature (C1) | Claim / event | Brief từ LLM | Claim giữ lại có số gán sai feature | Số đã kiểm (claim giữ lại) | Chi phí |
|---|---|---|---|---|---|---|---|---|---|
| v3-a | 228 / 198 | 13,16% | 23/29 (79,3%) | 27/83 (32,5%) | 7,86 | 29/29 | 0/198 | 52 | $0,0735 |
| v4-a | 201 / 180 | 10,45% | 18/28 (64,3%) | 20/62 (32,3%) | 6,93 | 28/29 (1 HTTP 503) | 2/180 (1,11%) | 108 | $0,0855 |
| v3-b | 215 / 191 | 11,16% | 18/29 (62,1%) | 23/82 (28,0%) | 7,41 | 29/29 | 0/191 | 50 | $0,0720 |
| v4-b | 205 / 185 | 9,76% | 17/29 (58,6%) | 17/67 (25,4%) | 7,07 | 29/29 | 2/185 (1,08%) | 97 | $0,0880 |

- Mẫu số:
  - "Event có claim bị loại" tính trên các event mà LLM trả output đọc được (v4-a có 1 event lỗi HTTP 503).
  - C1 tính trên số claim đề xuất có cite ít nhất một thẻ feature.
- Lý do loại, ngoài C1:

  | Lần chạy | Lý do loại |
  |---|---|
  | v3-a | 1 `invented_number` (số viết tay dạng "1,634,050"), 1 `confirmed_intrusion` (ở limitations), 1 `remediation_executed`, 1 runtime guard dịch vụ |
  | v4-a | 1 `remediation_executed` |
  | v3-b | 1 `remediation_executed` |
  | v4-b | 1 `remediation_executed`, 1 runtime guard giao thức, 1 `placeholder_invalid` (model viết `{T1046}`) |

- Ở cả 4 lần chạy, mọi ca C1 đều là `card_absent`: thẻ của feature được nhắc không có trong context. Đây là lỗi retrieval và đang được sửa ở nhánh khác.
- Có 1 flow Normal bị flag nhầm trong mẫu. Không lần chạy nào có claim `confirmed_intrusion` trên flow này.
- Prompt v4:
  - Model không viết chữ số tay lần nào trong 406 claim đề xuất, kể cả summary và limitations. Tổng cộng 373 giá trị đã được điền từ placeholder (đếm giá trị khác nhau trong từng event, rồi cộng các event).
  - Không claim giữ lại nào nêu tên feature mà không khai trong `features`.

## Áp luật chọn (khai báo trước)

| Kiểm tra | v3 (trung bình) | v4 (trung bình) | Kết quả |
|---|---|---|---|
| (a) số gán sai feature: max(v4) < min(v3) | 0,0% / 0,0% | 1,11% / 1,08% | **không đạt** |
| (b) bị loại mức claim, v4 không cao hơn quá 3 điểm | 12,16% | 10,11% (-2,05 điểm) | đạt |
| (c) brief từ LLM, v4 không thấp hơn quá 10 điểm | 100% | 98,3% (-1,7 điểm) | đạt |
| (d) claim/event, v4 không dưới 80% của v3 | 7,64 | 7,00 (92%) | đạt |
| (e) cite sai thẻ feature, v4 không cao hơn quá 5 điểm | 30,3% | 28,8% (-1,5 điểm) | đạt |
| (f) không có confirmed_intrusion trên Normal bị flag nhầm ở v4 | | 0 | đạt |

**Kết luận theo luật: giữ prompt v3** (trạng thái "v4 không tốt hơn"). Xác nhận cuối trên cửa sổ validation mới: **chờ** (cửa sổ chưa có, người khác dựng). Kết luận này chỉ dựa trên 29 event dev đã dùng ở vòng v1.

## Kiểm tra sau khi chạy (không có trong khai báo, không đổi kết luận)

Đã đọc tay 4 claim v4 mà chỉ số `number_attribution` đánh dấu (text lưu ngoài repo). **Cả 4 đều là chỉ số bắt nhầm, không phải model gán sai.**

- Cả 4 claim dùng cấu trúc "X là a và Y là b, ... mốc tương ứng là c và d": 3 claim dùng cặp dbytes/dpkts với p10 = 178 và 2, 1 claim dùng cặp dttl/sttl với p90 = 29 và 31.
- Các số đều đúng của feature tương ứng. Chỉ số ngắt đoạn ở dấu phẩy, nên gán số sau dấu phẩy cho feature được nhắc gần nhất.
- Prompt v4 khiến model viết nhiều claim kiểu này hơn: số đã kiểm gần gấp đôi, 97-108 so với 50-52.
- Vì vậy chỉ số khai báo trước chưa đo được đúng lợi ích của v4. Theo luật, v4 vẫn không được chọn.
- Ở v3, chỉ số đánh dấu 1 claim đề xuất trong mỗi lần chạy. Cả hai đã bị guard loại vì C1, nên không nằm trong claim giữ lại:
  - v3-a: gán sai thật, "sload ... vượt p90 (11,156,376)", trong khi 11.156.376 là mốc của dload;
  - v3-b: chỉ số bắt nhầm, giá trị của dur viết sau tên dpkts.

Những điểm khác quan sát được, chỉ mô tả, không phải kết luận:

- Ở cả hai lần chạy, v4 có tỷ lệ loại mức claim và mức event thấp hơn v3: 10,1% so với 12,2%, và 61,5% so với 70,7%.
- v4 không có lỗi số viết tay. Mỗi số trong claim v4 đều do code điền từ event hoặc từ train-quantiles.
- Đổi lại, mỗi lần gọi v4 tốn hơn khoảng 20% ($0,0030 so với $0,0025): prompt dài hơn khoảng 12% vì có thêm `train_reference`.

## Chi phí

| Mục | Request | Chi phí |
|---|---|---|
| 4 lần chạy chính | 116 | $0,3190 |
| Smoke | 2 (lần đầu HTTP 400, 0 token) | $0,0026 |
| Request dò lỗi schema | 3 (khoảng 100 token) | dưới $0,0001 |
| **Tổng** | 121 | **khoảng $0,322**, trong trần $1,00 |

- Chi phí lớn nhất của một lần gọi là $0,00347.
- Luật dừng (chi phí đã dùng + 29 x chi phí lần gọi lớn nhất x 1,2 <= $1,00) không bị chạm ở lần chạy nào.

## Giới hạn và đề xuất

1. Chỉ số `number_attribution` bắt nhầm cấu trúc "lần lượt / tương ứng" và bỏ sót claim không nêu tên cột.
   - Muốn so lại v3 và v4 thì cần khai báo chỉ số v2 trong file mới, ví dụ ghép theo thứ tự cho cấu trúc "X và Y ... a và b".
   - Có thể chấm lại offline mà không gọi API, vì text đã điền của mọi lần chạy vẫn còn lưu ngoài repo.
2. Report hiện chỉ lưu text đã điền số, không lưu text placeholder gốc của model. Vì vậy chưa kiểm được ca model ghép `{sttl}` với `{dttl.p50}` khi khai cả hai feature. Lần chạy sau nên lưu thêm text gốc.
3. 29 event chỉ đủ phân biệt chênh lệch lớn. Ở đây tỷ lệ số gán sai thật rất thấp ở cả hai prompt (0-1 claim mỗi lần chạy).
4. Mặc định CLI vẫn là prompt v1, guard v1. Mọi thay đổi ngoài lab cần D (Hưng) review.
