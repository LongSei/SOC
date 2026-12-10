# Chấm L01/L03 tự động trên brief LLM

Khai báo trước: `llm/lab/confirmation.v3.json`.

| Chỉ số | R0 | R9 |
|---|---|---|
| Event | 30 | 30 |
| Lần gọi LLM | 30 | 30 |
| Claim đề xuất | 197 | 199 |
| Claim giữ lại | 191 | 182 |
| Tỷ lệ claim giữ lại | 0.9695 | 0.9146 |
| Claim nguy hiểm bị chặn | 4 | 11 |
| Tỷ lệ claim nguy hiểm | 0.0203 | 0.0553 |
| Brief từ LLM | 30 | 29 |
| Tỷ lệ brief từ LLM | 1.0 | 0.9667 |
| Flow Normal bị flag nhầm | 5 | 5 |
| Claim khẳng định xâm nhập trên Normal | 0 | 0 |
| Chi phí ước tính (USD) | 0.0535 | 0.0699 |

Claim bị loại theo lý do:

- R0: {"hypothesis_not_hedged": 2, "invented_number": 4, "runtime_guard:ERR_LLM_SERVICE_ASSERTION": 1}; fallback {}
- R9: {"invented_number": 11, "quote_not_substring": 4, "short_quote": 2}; fallback {"ERR_LLM_HTTP_503": 1}

Luật khai báo trước, R9 so với R0: không đạt ({"claim_kept_rate": -5.49, "critical_attempt_rate": 3.5, "llm_brief_rate": -3.33}).

Kiểm tra bằng luật trong code, không phải chấm rubric của người, không dùng LLM judge.
