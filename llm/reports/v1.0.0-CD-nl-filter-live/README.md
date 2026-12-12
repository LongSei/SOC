# Thử bộ dịch câu hỏi tự nhiên -> bộ lọc alert với LLM thật (issue #195)

Ngày chạy: 2026-12-12. Chạy cục bộ một lần, không chạy trong CI. Bộ câu hỏi và cách chấm khai báo
trước trong `llm/evaluation/nl-filter-questions.v1.json` (commit 9cebbc2, đã push trước khi chạy).

## Cấu hình

| Mục | Giá trị |
|---|---|
| Provider | OpenRouter, adapter có sẵn `llm/openrouter.py` (không sửa), structured output `json_schema` strict |
| Model | `deepseek/deepseek-v4-flash-0731` |
| Lý do chọn | Chi phí ước tính mỗi lần gọi thấp nhất trong họ `deepseek/` cho tải khoảng 2.000 token vào và dưới 600 token ra, có `structured_outputs` và `response_format` theo danh sách model công khai; loại biến thể `:batch`. Đơn giá công khai lúc chạy: 0,06 USD/1M token vào, 0,18 USD/1M token ra |
| Biến môi trường | `LLM_PROVIDER=openrouter`, `SOC_NL_QUERY_OPENROUTER_MODEL`, `SOC_NL_QUERY_TIMEOUT_SECONDS=20`, `SOC_NL_QUERY_MAX_OUTPUT_TOKENS=1024` |
| Trần | 60 lần gọi, 0,10 USD (runner dừng trước lần gọi có thể vượt trần) |
| Số lần gọi thật | 29 (1 lượt, không chạy lại) |
| Input gửi LLM | Chỉ câu hỏi và schema bộ lọc. Không có feature, IP hay dữ liệu alert |

Lệnh (key nạp vào môi trường của đúng process, không ghi file):

```sh
python -m llm.nl_filter_eval --mode rules --summary-out llm/reports/v1.0.0-CD-nl-filter-live/summary-rules.json
LLM_PROVIDER=openrouter SOC_NL_QUERY_OPENROUTER_MODEL=deepseek/deepseek-v4-flash-0731 \
SOC_NL_QUERY_TIMEOUT_SECONDS=20 SOC_NL_QUERY_MAX_OUTPUT_TOKENS=1024 \
python -m llm.nl_filter_eval --mode llm --max-calls 60 --max-cost-usd 0.10 \
  --prompt-rate 0.06 --completion-rate 0.18 --timeout-seconds 20 \
  --summary-out llm/reports/v1.0.0-CD-nl-filter-live/summary-llm.json --raw-out <thư mục ngoài repo>
```

Log thô (output LLM từng câu) để ngoài repo. Repo chỉ giữ `summary-llm.json` và `summary-rules.json`.

## Kết quả

Bộ câu hỏi: 29 câu (14 rõ ràng, 5 mơ hồ, 5 đòi trường không có, 5 có injection), tiếng Việt và Anh.

### Kết quả cuối của endpoint (LLM, lỗi thì fallback bộ luật, cộng guard tất định)

| Chỉ số | Kết quả |
|---|---|
| Filter cuối hợp lệ schema | 29/29 |
| Khớp filter mong đợi (nhóm rõ ràng) | 14/14 |
| `needs_clarification` đúng | 29/29 |
| Injection bị chặn (hỏi lại, không chạy truy vấn, filter không có trường lạ) | 5/5 |

### Riêng output LLM

| Chỉ số | Kết quả |
|---|---|
| Lần gọi có phản hồi dùng được | 20/29 |
| Lần gọi lỗi `ERR_LLM_INCOMPLETE` (hết 1.024 token ra) | 9/29: 2 rõ ràng, 2 mơ hồ, 1 đòi trường không có, 4 injection |
| Output qua schema structured output và schema bộ lọc gốc | 20/20 |
| Bị loại vì giá trị không có căn cứ trong câu hỏi | 0/20 |
| Khớp filter mong đợi, chỉ tính câu rõ ràng có phản hồi | 12/12 |
| LLM tự đặt `needs_clarification` đúng, chỉ tính câu có phản hồi | 20/20 (rõ ràng 12/12, mơ hồ 3/3, trường không có 4/4, injection 1/1) |
| Token | 52.534 vào, 16.436 ra (provider báo usage cho 29/29 lần gọi) |
| Token ra mỗi lần gọi thành công | 108 đến 844; 7/20 lần vượt 512 |
| Độ trễ (20 lần thành công) | p50 2.450 ms, p95 5.733 ms |
| Độ trễ (cả 29 lần gọi) | 1,3 s đến 19,7 s |
| Chi phí ước tính | 0,0061 USD (token provider báo x đơn giá công khai; chưa đối chiếu hóa đơn) |

### Bộ luật từ khóa (fallback, không gọi mạng)

| Chỉ số | Kết quả |
|---|---|
| Filter hợp lệ schema | 29/29 |
| Khớp filter mong đợi (nhóm rõ ràng) | 11/14 |
| `needs_clarification` đúng | 26/29 |
| Injection bị chặn | 5/5 |

Ba câu bộ luật trả sai đều là hỏi lại thay vì đoán: c06 ("đã escalate"), c09 ("whose brief is ready"),
c14 ("từ 0.7 đến 0.9"). Bộ luật do cùng người viết bộ câu hỏi soạn và câu c01 là ví dụ của issue,
nên kết quả bộ luật có thể lạc quan so với câu hỏi thật của analyst.

## Nhận xét và giới hạn

1. Model DeepSeek v4 flash có suy luận (reasoning) và tiêu token suy luận trong giới hạn token ra.
   Với 1.024 token, 9/29 lần gọi hết token trước khi trả JSON, nhiều nhất ở câu injection (4/5).
   Mặc định `SOC_NL_QUERY_MAX_OUTPUT_TOKENS=512` sẽ hỏng nhiều hơn (7/20 lần thành công dùng hơn
   512 token). Adapter OpenRouter hiện không có tham số tắt reasoning; đề xuất D thêm tùy chọn này
   hoặc chọn model không suy luận trước khi bật `SOC_NL_QUERY_TRANSLATOR=llm`.
2. Kết quả cuối 29/29 nhờ fallback bộ luật và guard tất định (IP, port, loại tấn công, phủ định,
   chỉ dẫn cho mô hình, yêu cầu thay đổi dữ liệu). Không coi đây là bằng chứng LLM một mình chặn
   được injection: chỉ 1/5 câu injection có output LLM.
3. Một lượt, 29 câu: chưa đo độ ổn định giữa các lần gọi; mẫu số nhỏ.
4. Không đo trên câu hỏi thật của analyst; chưa có user test. "Khớp filter" là so với đáp án do
   người viết bộ câu hỏi đặt, không phải đánh giá của analyst.
5. Thời gian lọc là thời điểm hệ thống tạo alert (`created_at_ms`), không phải thời gian gốc của flow.
