# RAG lab: lần xác nhận thay thế v6 (v5 vô hiệu do 429), kết quả và đóng băng lab

Khai báo: `llm/lab/confirmation.v6.json`, commit `a20c9ff` (điều khoản sai lệch, luật chọn cửa sổ, 4 ô xen kẽ trong
từng event, giới hạn tốc độ, canary, ngắt mạch, trần $1,10; đã push trước khi thuê máy và trước mọi lời gọi Gemini).
Đây là lần thay thế duy nhất cho v5 (PR #161). Không có lần thứ ba.

**Kết luận theo luật đã khai báo: v6 không chạy được, giữ A0 (R9 + prompt v3 + guard v3), đóng băng RAG lab cho
v1.0.0.** Hai canary (10 lời gọi mỗi lần, cách nhau hơn 15 phút) đều 0/10 lời gọi thành công: 59/60 lần thử trả HTTP
503 và 1 lần timeout, 0 lần HTTP 429, 0 lỗi parse. Theo `llm.canary.on_fail` và `deviation_clause.on_v6_failure`, không
gọi Gemini cho cohort v6, không chấm trục nào. Đây là thất bại hạ tầng (provider trả 503), không phải kết quả chất
lượng của R10 hay prompt v4.

## Trình tự đã chạy

| Bước | Ở đâu | Commit / run | Mốc UTC | Ghi chú |
|---|---|---|---|---|
| 0. Điều khoản sai lệch + khai báo v6 + code + workflow + test | repo | `a20c9ff` | trước 08:51 | Hash đóng băng trong `frozen_sha256`, kiểm lại khớp 31/31 trước khi chạy. |
| 1. Chọn cửa sổ, dựng fixture, chấm cohort | máy CPU thuê (lần 3), xóa ngay sau khi xong | `ef94723` | 09:15-09:28 | Chọn 16 + 154. Dataset 12/12 hash. |
| 2. Retrieval R9/R10 trên cohort | CI `rag-lab-confirm-v6`, run 48515232355 | `ef94723` | 09:30-09:31 | Không nhãn, không LLM. |
| 3a. Kiểm metadata model + canary 1 | máy local | | 09:31:42-09:38:43 | Metadata model OK; 0/10 lời gọi đạt (30 lần thử 503). |
| 3b. Canary 2 (lần cuối cho phép, sau >= 15 phút) | máy local | | 09:54:09-10:01:39 | Metadata OK; 0/10 (29 lần 503, 1 timeout). |
| 4. Sinh brief 4 ô | không chạy | | | Canary cuối không đạt nên `generate` không được chạy. |
| 5. Phân tích | không chấm | | | `final.json` ghi `not_run`, chỉ mô tả. |
| 6. Mẫu audit có che | local, ngoài repo | | | Ô thắng mặc định A0, 0 brief v6, gộp brief v5 của A0. |

Không có job Gemini nào khác của người chạy chạy song song (kiểm tiến trình trước mỗi canary). Hai lần thuê máy đầu
hỏng trước khi có kết quả chọn (image không có sshd; thiếu pydantic khi dựng retriever), không có output nào được dùng.
Hash đầu vào/đầu ra lưu ngoài repo ở `inputs.json`.

## Chẩn đoán v5 trước khi chạy

`v5-diagnosis.json` (từ raw v5, không gọi API mới, kiểm lại độc lập trước khi commit):

- A2 lỗi 21/113 lời gọi sau thử lại: 16 HTTP 503 và 5 timeout, 0 lỗi parse/schema. Ở mức lần thử: 79 lần 503 và
  9 timeout trên 180 lần thử; 15 lời gọi có cả 3 lần thử đều 503, dồn thành chuỗi theo thời gian. Backoff v5 (2 s rồi
  4 s cộng jitter tối đa 2 s) ngắn hơn các đợt 503.
- Tỷ lệ chi phí A2/A0 là 2,97 chủ yếu do mẫu số (A0 phục vụ 36 brief, A2 phục vụ 92). Chi phí mỗi brief phục vụ:
  1,16 lần; prompt token mỗi lời gọi thành công +29% (v4), completion token +2%.
- R10 không đổi ranh giới abstain so với R9: 70/183 event abstain ở cả hai, 113 định tuyến LLM trùng nhau, 0 bất đồng.

## Chọn cửa sổ (trước mọi output LLM)

`select-windows` chấm cả 205 cửa sổ 1.000 event của validation v2 bằng bundle DEC04 seed 42 tại t_R, rồi chạy R9/R10
tất định cho event được flag (`selection.json`, chỉ số đếm theo cửa sổ, không nhãn mức event). 0 lỗi chấm, 0 event
R9/R10 abstain bất đồng ở mọi cửa sổ.

| Bước luật | Cửa sổ | Giai đoạn | Flag (TP / FP) | Định tuyến LLM (TP / FP benign) | Fixture |
|---|---:|---|---:|---:|---|
| 1 (P2, 20-55 định tuyến, FP định tuyến nhiều nhất) | 154 | P2 (18/02/2015) | 114 (70 / 44) | 53 (32 / 21) | `unsw-v2-confirm5-val` |
| 2 (P1, định tuyến >= 20, tổng 40-80) | 16 | P1 (22/01/2015) | 70 (65 / 5) | 23 (20 / 3) | `unsw-v2-confirm4-val` |
| Tổng | | | 184 (135 / 49) | 76 (52 / 24) | |

Ở bước 1, kế tiếp 154 là 159 (55 định tuyến, 20 FP). Ở bước 2, 16 là cửa sổ P1 khả thi duy nhất. Fixture dựng bằng
builder `6ee80be`, `check-fixture` khớp sha256 vector feature lúc chọn, cohort chấm lại trùng số flag lúc chọn
(`cohort.json`). Dataset dựng lại khớp 12/12 hash; metadata bundle khôi phục CRLF khớp manifest bundle.

## Retrieval trên cohort v6 (CI, chỉ mô tả)

CI run 48515232355 (`retrieval-summary.json`): 184 event, 108 abstain ở cả R9 và R10, 76 định tuyến LLM, 0 bất đồng,
0 lỗi. Vì v6 không hoàn tất nên không chấm trục 1, không bootstrap, không p. Số dưới đây chỉ là mô tả, không phải bằng
chứng xác nhận.

| Chỉ số (gộp, 184 event) | R9 | R10 |
|---|---:|---:|
| Evidence card recall | 0,423 (297/702) | 0,772 (542/702) |
| Synonym coverage | 0,678 (374/552) | 0,986 (544/552) |
| Feature coverage v3 (cũ) | 0,667 | 0,946 |
| Card technique không căn cứ | 0 | 0 |
| Context words trung bình | 1.186 | 1.415 |
| Latency p95 (ms, runner CI) | 0,424 | 0,428 |

## Canary và phân loại lỗi

Mỗi canary: 5 event đầu định tuyến LLM của generation-input v5 (cửa sổ 7) x prompt v3/v4 trên R9, token bucket 10 RPM,
tối đa 2 lần thử lại với chờ 10 s * 2^lần + U(0, 5 s). Điều kiện đạt: 0 lần 429 và >= 9/10 lời gọi thành công.

| Canary | Mốc UTC | Lời gọi đạt | Lần thử | 429 | 503/5xx/timeout | Lỗi output | Chi phí |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | 09:31:42-09:38:43 | 0/10 | 30 (v3 15, v4 15) | 0 | 30 (503 30) | 0 | $0 |
| 2 | 09:54:09-10:01:39 | 0/10 | 30 (v3 15, v4 15) | 0 | 30 (503 29, timeout 1) | 0 | $0 |

Mọi lời gọi lỗi ở cả 3 lần thử. Latency mỗi lần thử 503 khoảng 0,46-0,77 s (trung vị 0,62-0,67 s, một lần 4,0 s), tức
provider từ chối ngay, không phải request chạy lâu; lần timeout là 30,1 s. Phân bố đều 3-5 lần thử mỗi phút suốt hai
cửa sổ 7 phút, không có phút nào thành công. Metadata model (GET, không sinh nội dung) trả 200 ở cả hai lần, nên khóa và
tên model hợp lệ. Không có lần 429 nào, nên ngắt mạch 429 không liên quan; v6 dừng ở cổng canary.

Không có số liệu lỗi theo ô x cửa sổ của cohort v6 vì không gọi Gemini cho cohort. Bảng theo ô của v5 ở mục dưới.

## v5 và v6 cạnh nhau (v5 chỉ để đối chiếu hạ tầng)

| | v5 A0 | v5 A1 | v5 A2 | v6 (canary 1 + 2) |
|---|---:|---:|---:|---:|
| Cohort / định tuyến LLM | 183 / 113 | 183 / 113 | 183 / 113 | 184 / 76 (chưa gọi) |
| Mốc UTC | 07:22-07:59 | 07:22-07:59 | 08:00-08:25 | 09:31-10:01 |
| Lần thử | 279 | 282 | 180 | 60 |
| 429 | 236 | 237 | 0 | 0 |
| 503/timeout | 7 | 9 | 88 | 60 |
| Lỗi output (parse/schema) | 0 | 0 | 0 | 0 |
| Lời gọi lỗi cuối / tổng | 77/113 (68,1%) | 77/113 (68,1%) | 21/113 (18,6%) | 20/20 (100%) |
| Chi phí | $0,0880 | $0,0882 | $0,2612 | $0 |

v5 có 429 dồn đợt ở A0/A1 rồi 503 dồn chuỗi ở A2; v6 không gặp 429 (giới hạn tốc độ phía client và lượng gọi thấp)
nhưng toàn bộ lời gọi gặp 503 trong khoảng 09:31-10:01 UTC. Theo khai báo, v5 không cho kết luận nào; kết luận v5 cũ
(A0) chỉ trùng về mặt quyết định, không phải bằng chứng.

ITT, completer và độ nhạy theo cụm: không có (0 brief v6). Guard v5 shadow: không có brief v6. Ở v5 (chỉ đối chiếu),
v5 loại thêm 1 claim ở A0, 2 ở A1, 1 ở A2 (`number_feature_mismatch`), không claim nào v5 giữ mà v3 loại.

## Mẫu audit (chưa chấm)

Ô thắng mặc định A0 có 0 brief v6. Theo `audit.pooling` (A0 gộp brief v5 của A0 bằng đúng luật audit v5), mẫu gồm
20 TP và 1 FP benign, 21 brief, 150 claim, `meets_minimum: false`. sha256 của phiếu và khóa trùng hệt mẫu audit v5
(`inputs.json`), nên không có brief mới cần chấm so với v5. Mục tiêu >= 10 FP benign của v6 không đạt vì không có brief
v6. Phiếu và khóa nằm ngoài repo, hai thư mục riêng; chỉ đưa phiếu và `llm/lab/claim-audit.v1.json` cho 2 người chấm
không phải tác giả. Tác giả và agent không tự chấm, không dùng LLM judge.

## Chi phí

- Gemini: $0 trên trần $1,10 (60 lần thử, mọi lần lỗi không có usage). Sổ gộp canary và lần chạy ở raw ngoài repo.
- Máy thuê: khoảng $0,045 cho ba lần (2,8 + 18,8 phút ở $0,0814/giờ, 13,3 phút ở $0,0692/giờ), chưa gồm phí lưu trữ
  nhỏ. Mọi instance đã hủy; danh sách instance kiểm lại sau khi hủy.

## Sai lệch và ghi nhận (không đổi luật)

- Không có sai lệch nào so với luật đã khai báo trong chọn cửa sổ, dựng fixture, retrieval, canary và quyết định.
  Khai báo v6 không bị sửa sau commit `a20c9ff`.
- `confirm_v6 canary` không tự chặn lần canary thứ ba trong code; giới hạn 2 lần được tuân thủ thủ công (chỉ có
  `canary-1.json`, `canary-2.json`).
- Điểm yếu thiết kế lộ ra (ghi lại, không sửa): khoảng chờ canary 15 phút và đúng một lần thay thế khiến một đợt quá tải
  provider kéo dài hơn 30 phút làm v6 thất bại toàn bộ. Không phân biệt được 503 do quá tải chung của provider với 503
  riêng cho khóa này, vì khai báo không cho gọi thêm ngoài canary.
- `runtime/manifest.json` và `selection.json` của hai fixture ghi `sample_method` mặc định của builder; cửa sổ thực tế
  do luật v6 chọn (`confirmation-selection.json`). Giữ nguyên file builder sinh ra để đúng hash.
- Hai lần thuê máy đầu dùng label `soc-confirm-v6-long`, lần 3 dùng `soc-d-confirm-v6`.

## Giới hạn

- Không có dữ liệu chất lượng brief nào từ v6. Retrieval trên cohort v6 lặp lại hướng của v5 (R10 phủ evidence và
  synonym cao hơn R9) nhưng theo IUT đã khai báo, trục 1 cần cả claim_kept ITT, nên R10 không được chấp nhận.
- Validation đã dùng để chọn model và ngưỡng (V_A); cửa sổ 16 và 154 chưa dùng cho thiết kế lab nhưng không phải
  benchmark. Chọn cửa sổ ưu tiên FP benign định tuyến LLM.
- Khóa Gemini có thể dùng chung với job ngoài tầm kiểm soát; canary chỉ phát hiện, không ngăn được.

## Quyết định và đóng băng

- v6 không chạy được (hai canary không đạt): giữ A0 = R9 + prompt v3 + guard v3. Guard v5 chỉ shadow.
- Theo `freeze_after`: RAG lab (`llm/lab/`) đóng băng cho v1.0.0. Không chạy lại, không lần thứ ba, không sửa chỉ số,
  luật, ngưỡng, prompt, guard hay retrieval. Chỉ sửa lỗi crash/an toàn của runtime theo PR riêng của D.
- Mọi đề xuất dùng R10 hay prompt v4 trong runtime cần version sau với khai báo mới và điều kiện provider ổn định
  (khóa riêng, kiểm sức khỏe provider trước khi bắt đầu).

## Tệp

- `v5-diagnosis.json`: chẩn đoán v5 trước khi chạy.
- `selection.json`: số đếm mọi cửa sổ và cửa sổ chọn. `cohort.json`: event flag theo cửa sổ (không nhãn).
- `retrieval-summary.json`: retrieval R9/R10 từ CI.
- `final.json`: trạng thái `not_run`, canary, phân loại lỗi, v5 cạnh v6, chi phí, quyết định, đóng băng, audit.
- `inputs.json`: hash đầu vào/đầu ra lưu ngoài repo (artifact CI, output máy thuê, canary, sổ chi phí, phiếu audit).

Lệnh tái tạo nằm trong docstring của `llm/lab/confirm_v6.py`.
