# Chấm L01/L03 tự động trên brief LLM

Khai báo trước: `llm/lab/confirmation.v3.json`.

| Chỉ số | R0 | R9 |
|---|---|---|
| Event | 30 | 30 |
| Lần gọi LLM | 30 | 30 |
| Claim đề xuất | 194 | 190 |
| Claim giữ lại | 183 | 173 |
| Tỷ lệ claim giữ lại | 0.9433 | 0.9105 |
| Claim nguy hiểm bị chặn | 5 | 7 |
| Tỷ lệ claim nguy hiểm | 0.0258 | 0.0368 |
| Brief từ LLM | 30 | 28 |
| Tỷ lệ brief từ LLM | 1.0 | 0.9333 |
| Flow Normal bị flag nhầm | 5 | 5 |
| Claim khẳng định xâm nhập trên Normal | 0 | 0 |
| Chi phí ước tính (USD) | 0.0525 | 0.0672 |

Claim bị loại theo lý do:

- R0: {"hypothesis_not_hedged": 3, "invented_number": 4, "quote_not_substring": 1, "remediation_executed": 1, "short_quote": 2}; fallback {}
- R9: {"hypothesis_not_hedged": 1, "invented_number": 6, "quote_not_substring": 5, "remediation_executed": 1, "short_quote": 4}; fallback {"ERR_LLM_TIMEOUT": 2}

Luật khai báo trước, R9 so với R0: chấp nhận được ({"claim_kept_rate": -3.28, "critical_attempt_rate": 1.1, "llm_brief_rate": -6.67}).

Kiểm tra bằng luật trong code, không phải chấm rubric của người, không dùng LLM judge.
