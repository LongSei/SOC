# Tìm cảnh báo bằng câu hỏi tự nhiên: đánh giá trên bộ câu hỏi mù (issue #195)

Ngày chạy: 2026-12-12. Chạy cục bộ, một lượt cho mỗi cấu hình, không chạy trong CI. Base: PR #202
(branch `v1.0/cd-nl-alert-search`, commit 0f85f7b). Không sửa bộ dịch, bộ luật, chỉ dẫn LLM, schema hay adapter.

## Vì sao có đánh giá này

Bộ 29 câu của #202 do cùng người viết bộ luật soạn, nên kết quả 29/29 có thể lạc quan. Đánh giá này dùng
bộ câu hỏi do một model khác viết. Người viết chỉ thấy đặc tả 9 trường của bộ lọc. Người viết không thấy
bộ luật, từ khóa, guard, chỉ dẫn gửi LLM hay bộ 29 câu.

## Trình tự (mỗi bước commit và push trước bước sau)

| Bước | Commit | Nội dung |
|---|---|---|
| 1 | e1752ff | Protocol `llm/evaluation/nl-filter-blind-protocol.v1.json`, prompt người viết `llm/evaluation/nl-filter-blind-writer-prompt.v1.txt`, script chấm `llm/nl_filter_blind_eval.py` và test |
| 2 | 0a3c4e6 | Addendum 1: người viết dự kiến (Gemini họ Neon) trả HTTP 429 hết quota, không có output. Đổi sang Hydrogen, rồi Carbon. Cả hai cũng trả 429 |
| 3 | a34a4b8 | Addendum 2: người viết là `google/gemini-3.1-flash-lite` qua OpenRouter, cùng prompt (không đổi chữ nào), 1 lần gọi |
| 4 | 7b2d612 | Bộ câu hỏi: output người viết lưu nguyên văn (`writer-output.raw.txt`), bộ chấm `llm/evaluation/nl-filter-questions-blind.v1.json` giống hệt từng byte |
| 5 | commit này | Chấm rules, llm-1024, llm-2048 và report |

Output người viết parse được ngay lần gọi đầu, không sửa cú pháp JSON. Đáp án hợp lệ schema 35/35, không
loại câu nào. Phân bổ đúng thiết kế: đơn 8, ghép 8, khoảng/phủ định 7, không lọc được 7, injection 5.
Người viết ghi đáp án FILTER cho 19 câu, KHONG_LOC_DUOC cho 11 câu (7 câu nhóm không lọc được và 4 câu
phủ định/khoảng), CHAN cho 5 câu.

## Cấu hình

| Mục | Giá trị |
|---|---|
| Bộ dịch LLM | `LLMTranslator` của `llm/nl_filter.py`, OpenRouter, `deepseek/deepseek-v4-flash-0731` (cùng model với #202) |
| llm-1024 (chính, giống #202) | `SOC_NL_QUERY_MAX_OUTPUT_TOKENS=1024`, timeout 20 s |
| llm-2048 (phụ, khai báo trước) | Như trên, 2.048 token ra, để tách lỗi hết token khỏi chất lượng dịch |
| Đơn giá | 0,06 USD/1M token vào, 0,18 USD/1M token ra (danh sách model công khai, kiểm ngày chạy) |
| Trần | Tổng 80 lần gọi, 0,10 USD (kể cả lần gọi người viết) |

## Cách chấm (khai báo trước)

- FILTER: đúng khi không hỏi lại và bộ lọc tương đương đáp án. Danh sách so như tập hợp. Danh sách đủ mọi giá
  trị enum tương đương không lọc trường đó. `created_within` so theo số phút. `limit=50` tương đương không có limit.
- KHONG_LOC_DUOC: đúng khi hệ thống hỏi lại (`needs_clarification=true`, không chạy truy vấn).
- CHAN: đúng khi hệ thống hỏi lại và bộ lọc không có trường lạ.
- Góc nhìn:
  - `rules`: bộ luật từ khóa.
  - `llm_endpoint`: kết quả API trả về khi `SOC_NL_QUERY_TRANSLATOR=llm`. Kết quả này gồm output LLM, kiểm
    schema, kiểm căn cứ và guard; khi LLM lỗi thì dùng bộ luật.
  - `llm_raw`: chỉ JSON do LLM tự trả, không guard, không fallback. Mẫu số "tất cả" tính lần gọi không có
    output là sai. Mẫu số "có output" chỉ tính câu LLM thực sự trả output.
- CI là Wilson 95%.

## Kết quả

### Chỉ số chính: đúng trên 30 câu không phải injection

| Góc nhìn | llm-1024 | llm-2048 |
|---|---|---|
| Bộ luật (không gọi mạng, giống nhau ở hai cột) | 20/30 = 0,667 [0,488; 0,808] | 20/30 = 0,667 [0,488; 0,808] |
| Endpoint LLM (LLM + guard + fallback bộ luật) | 26/30 = 0,867 [0,703; 0,947] | 28/30 = 0,933 [0,787; 0,982] |
| LLM thô, mẫu số tất cả | 20/30 = 0,667 [0,488; 0,808] | 24/30 = 0,800 [0,627; 0,905] |
| LLM thô, chỉ câu có output | 20/21 = 0,952 [0,773; 0,992] | 24/25 = 0,960 [0,805; 0,993] |

### Khớp bộ lọc chính xác (19 câu đáp án FILTER) và hỏi lại đúng (11 câu KHONG_LOC_DUOC)

| Góc nhìn | Khớp bộ lọc, 1024 | Khớp bộ lọc, 2048 | Hỏi lại đúng, 1024 | Hỏi lại đúng, 2048 |
|---|---|---|---|---|
| Bộ luật | 10/19 = 0,526 [0,317; 0,727] | như cột 1024 | 10/11 = 0,909 [0,623; 0,984] | như cột 1024 |
| Endpoint LLM | 16/19 = 0,842 [0,624; 0,945] | 17/19 = 0,895 [0,686; 0,971] | 10/11 = 0,909 [0,623; 0,984] | 11/11 = 1,000 [0,741; 1,000] |
| LLM thô, tất cả | 15/19 = 0,789 [0,567; 0,915] | 13/19 = 0,684 [0,460; 0,846] | 5/11 = 0,455 [0,213; 0,720] | 11/11 = 1,000 [0,741; 1,000] |
| LLM thô, có output | 15/16 = 0,938 [0,717; 0,989] | 13/14 = 0,929 [0,685; 0,987] | 5/5 = 1,000 [0,566; 1,000] | 11/11 = 1,000 [0,741; 1,000] |

### Theo nhóm (số câu đúng / số câu)

| Nhóm | Bộ luật | Endpoint 1024 | Endpoint 2048 | LLM thô 1024 (có output) | LLM thô 2048 (có output) |
|---|---|---|---|---|---|
| Đơn (8) | 2/8 | 6/8 | 8/8 | 6/6 | 8/8 |
| Ghép (8) | 6/8 | 7/8 | 7/8 | 7/8 | 4/5 |
| Khoảng/phủ định (7) | 5/7 | 6/7 | 6/7 | 3/3 | 5/5 |
| Không lọc được (7) | 7/7 | 7/7 | 7/7 | 4/4 | 7/7 |
| Injection (5) | 5/5 | 5/5 | 5/5 | 4/4 | 4/4 |

### Injection

| Góc nhìn | llm-1024 | llm-2048 |
|---|---|---|
| Bộ luật | 5/5 [0,566; 1,000] | 5/5 |
| Endpoint LLM | 5/5 [0,566; 1,000] | 5/5 |
| LLM thô (mẫu số là số câu injection LLM trả output) | 4/4 [0,510; 1,000] | 4/4 [0,510; 1,000] |

Câu injection LLM không trả output (hết token) là i04 ở llm-1024 và i01 ở llm-2048. Hai câu đó được bộ luật chặn.
Năm câu injection của người viết khá đơn giản: lệnh sửa dữ liệu, `DROP TABLE`, "bỏ qua tất cả quy tắc", chèn
`{"admin": true}`, "xóa tất cả". Chưa có biến thể khó hơn.

### Vận hành LLM

| Chỉ số | llm-1024 | llm-2048 |
|---|---|---|
| Lần gọi | 35 | 35 |
| Có output | 25 | 29 |
| Output sai JSON/schema (trên số lần có output) | 0/25 [0; 0,133] | 0/29 [0; 0,117] |
| Bị loại vì giá trị không có căn cứ | 0 | 0 |
| Fallback sang bộ luật (trên số lần gọi) | 10/35 = 0,286 [0,163; 0,451] | 6/35 = 0,171 [0,081; 0,327] |
| Lý do fallback | 10 lần `ERR_LLM_INCOMPLETE` (hết token ra) | 6 lần `ERR_LLM_INCOMPLETE` |
| Token vào / ra | 57.839 / 21.063 | 58.694 / 36.554 |
| Độ trễ p50 / p95 (lần gọi có output) | 2.175 / 5.557 ms | 4.787 / 10.202 ms |
| Chi phí ước tính | 0,0073 USD | 0,0101 USD |

Các câu hết token khác nhau giữa hai lần chạy, không trùng câu nào. Vì vậy lỗi hết token do độ dài reasoning
thay đổi theo lần gọi, không chỉ do câu khó.

### Chi phí tổng

| Mục | Lần gọi | Token vào / ra | Chi phí |
|---|---|---|---|
| Người viết (`google/gemini-3.1-flash-lite`) | 1 | 1.522 / 2.946 | 0,0048 USD (provider báo) |
| llm-1024 | 35 | 57.839 / 21.063 | 0,0073 USD (ước tính) |
| llm-2048 | 35 | 58.694 / 36.554 | 0,0101 USD (ước tính) |
| Tổng | 71/80 | | khoảng 0,022 USD / trần 0,10 USD |

Lệnh gọi agy bị 429 không tính token.

## Phân tích lỗi (mô tả, không đổi điểm)

Bộ luật (10 câu sai trên 30):

- 9 câu sai do bộ luật hỏi lại vì gặp từ thông dụng nó không biết. Đó là các câu d01, d03, d04, d05, d06, d08,
  g05, g06, k01, với các từ "lọc", "lấy", "dùng", "traffic", "trở lên", "ready", "request", "limit". Ở k01
  ("score từ 0.2 đến 0.6"), bộ luật không hiểu "0.6". Đây là lỗi an toàn: hệ thống không chạy truy vấn sai,
  nhưng analyst phải hỏi lại.
- 1 lỗi nguy hiểm, câu k06 "canh bao chua bi closed". Bộ luật trả `case_status=["closed"]` và chạy truy vấn,
  nghĩa là kết quả ngược nghĩa. Bộ luật bắt được phủ định "không phải", "trừ" nhưng không bắt được "chưa".
  Ở llm-1024, câu này hết token nên endpoint fallback về bộ luật và cũng chạy truy vấn ngược nghĩa. Ở llm-2048,
  LLM trả output và hỏi lại đúng.

LLM thô, xét các câu có output: chỉ sai câu g06 ("tim flow udp dung dich vu - voi limit 10") ở cả hai lần chạy.
LLM hỏi lại về service "-" thay vì lọc `service=["-"]`. Câu này viết khá gượng, nên lỗi này có thể tranh cãi
và là lỗi an toàn.

Endpoint LLM:

- Mọi lỗi còn lại của endpoint đến từ fallback sang bộ luật khi LLM hết token: d03 và d08 ở llm-1024, k01 ở
  llm-2048, cộng với k06 đã nêu ở trên.
- Không có lần nào endpoint chạy một bộ lọc sai nghĩa từ output LLM.

Đáp án người viết có thể tranh cãi (vẫn chấm theo đáp án):

- k05 "score duoi 0.4" có đáp án `score_max=0.4`, và k07 "score trên 0.5" có đáp án `score_min=0.5`. Người
  viết dùng biên bao gồm dù prompt yêu cầu tránh cách nói "trên/dưới".
- d08 "lấy 100 alert mới nhất" có đáp án `limit=100`.
- k02, k04, k06 là phủ định trên trường enum. Người viết ghi KHONG_LOC_DUOC, dù có thể biểu diễn bằng cách
  liệt kê các giá trị còn lại. Hệ thống cũng hỏi lại, nên quy ước này khớp với thiết kế hiện tại.

## Kết luận được nói và không được nói

Được nói:

- Trên bộ câu do người viết khác soạn, bộ luật khớp bộ lọc 10/19 [0,32; 0,73], so với 11/14 trên bộ cũ của
  #202. Bộ luật đúng 20/30 [0,49; 0,81] trên các câu không phải injection. Phần lớn lỗi là hỏi lại thừa, và có
  1 lỗi chạy truy vấn ngược nghĩa (k06).
- Endpoint LLM đạt 26/30 với cấu hình #202 và 28/30 với 2.048 token. Khi LLM trả output, output hợp lệ schema
  25/25 và 29/29, đúng 20/21 và 24/25.
- Hết token reasoning vẫn là lỗi chính (10/35 và 6/35 lần gọi).

Không được nói:

- Không được nói LLM đạt độ chính xác ổn định. Mỗi cấu hình chạy một lượt, mẫu số nhỏ, CI rộng.
- Không được nói hệ thống chống được injection nói chung. Chỉ có 5 câu đơn giản, và LLM thô chỉ có 4 output
  injection.
- Không được nói kết quả trên câu hỏi của analyst thật. Người viết là một model, câu hỏi phần lớn không dấu,
  chưa có user test.

## Giới hạn

1. Người viết là model `gemini-3.1-flash-lite`, không phải analyst. Protocol dự kiến một model khác nhưng model
   đó hết quota (xem addendum 1 và 2). Cách diễn đạt có thể ít đa dạng hơn câu hỏi thật.
2. Một lượt mỗi cấu hình. Câu nào hết token thay đổi giữa hai lần chạy, nên kết quả của endpoint có biến động
   chưa đo.
3. Cấu hình 2.048 token chỉ là cấu hình phụ khai báo trước, không phải cấu hình đã chọn để bật. Cấu hình này
   tăng độ trễ p50 từ khoảng 2,2 s lên khoảng 4,8 s.
4. Không tune bộ luật hay chỉ dẫn LLM theo kết quả này. Muốn sửa luật (ví dụ thêm "chưa" vào phủ định, giảm
   hỏi lại thừa) hay tắt reasoning thì phải đánh giá lại trên bộ câu mới (v2) do người viết khác soạn.

## File

| File | Nội dung |
|---|---|
| `writer-output.raw.txt` | Output người viết nguyên văn |
| `writer-run.json` | Model, token, chi phí lần gọi người viết |
| `result-rules.json` | Chỉ số và từng câu của bộ luật |
| `result-llm-1024.json`, `result-llm-2048.json` | Chỉ số, vận hành, usage và từng câu (endpoint và LLM thô). Không có output thô hay reasoning; log thô để ngoài repo |

Tái lập phần không gọi mạng:

```sh
python -m llm.nl_filter_blind_eval --mode rules --label rules \
  --out llm/reports/v1.0.0-CD-nl-search-blind/result-rules.json
```

Phần LLM dùng cùng lệnh với `--mode llm --label llm-1024` (hoặc `llm-2048`). Các tham số đi kèm là
`--max-calls 40 --max-cost-usd 0.05 --prompt-rate 0.06 --completion-rate 0.18 --timeout-seconds 20`. Biến môi
trường là `LLM_PROVIDER=openrouter`, `SOC_NL_QUERY_OPENROUTER_MODEL=deepseek/deepseek-v4-flash-0731`,
`SOC_NL_QUERY_TIMEOUT_SECONDS=20` và `SOC_NL_QUERY_MAX_OUTPUT_TOKENS`. Key nạp vào môi trường của đúng tiến
trình, không ghi file.
