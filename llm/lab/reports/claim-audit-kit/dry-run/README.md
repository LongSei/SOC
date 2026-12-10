# Chạy khô bộ audit claim (MÔ PHỎNG, không phải kết quả audit)

Khai báo: `llm/lab/claim-audit.v1.json` (commit c2d3805, trước lần chạy này). Mục đích duy nhất: kiểm tra `sample`,
`simulate`, `score` trên output thật đã lưu. **Mọi nhãn ở đây là nhãn giả do máy sinh; không trích FN/FP dưới đây như
số đo của guard.** Không gọi API, không dùng LLM.

## Nguồn

Output Gemini đã lưu ngoài repo (thư mục `rag-confirm-runs`, chỉ đọc), 8 lần chạy:
`gemini-diag-20261210` R0, R9 (tên ngắn `diag/R0`, `diag/R9`) và `gen-loop-20261210` it0, it1, it2, it3, final-R9-v1,
final-R9-v3 (`loop/...`). Trạng thái guard lấy từ `report-v4.json` của `guard-v4-rescore-20261210` (guard v4 chấm lại
offline; guard v4 chưa được review). `gemini-20261210` cặp 1 không lưu item bị loại nên không dùng.

```sh
python -m llm.lab.claim_audit sample \
  --run diag/R0=<RUNS>/gemini-diag-20261210/R0 --status diag/R0=<RUNS>/guard-v4-rescore-20261210/diag-R0/report-v4.json \
  ... (tương tự cho 7 lần chạy còn lại) \
  --sheet-dir <SCRATCH>/sheets --key-dir <SCRATCH>/key
python -m llm.lab.claim_audit simulate --key <SCRATCH>/key/key.json --sheet <SCRATCH>/sheets/sheet.csv \
  --output-dir <SCRATCH>/sim --flip 0.08      # và --flip 0.02
python -m llm.lab.claim_audit score --key <SCRATCH>/key/key.json --rater sim_r1=<SCRATCH>/sim/sim_r1.csv \
  --rater sim_r2=<SCRATCH>/sim/sim_r2.csv --adjudication <SCRATCH>/sim/sim_adjudication.csv --output-dir <OUT>
```

## Lấy mẫu (số thật của pool, theo khai báo)

`manifest.json`: 8 lần chạy (232 lượt event), 13 lượt event bị bỏ vì lỗi LLM (không có claim), 1 claim trùng bị bỏ. Pool 1.564 claim từ 85
event: 1.375 kept (khớp 1.376 claim giữ lại của 8 report-v4 trừ 1 bản trùng) và 189 bị loại trong
observations/hypotheses/recommended_checks (6 item bị loại ở summary/limitations không thuộc mẫu).

| Tầng | Pool | Mẫu |
|---|---|---|
| kept | 1.375 | 180 |
| dropped:feature_card_mismatch | 134 | 67 |
| dropped:quote_not_substring | 17 | 16 |
| dropped:number_feature_mismatch | 16 | 15 |
| dropped:short_quote | 14 | 14 |
| dropped:remediation_command | 4 | 4 |
| dropped:invented_number | 2 | 2 |
| dropped:remediation_executed | 1 | 1 |
| dropped:runtime_guard:ERR_LLM_PROTOCOL_ASSERTION | 1 | 1 |
| **Tổng** | 1.564 | **300 (80 event)** |

Đạt tối thiểu của khai báo (>= 250 claim, >= 40 event). Phiếu che đã kiểm: không có event_id, tên lần chạy, tầng, lý do
loại hay card_id trong `sheet.csv`/`sheet.jsonl`; features không có label/attack_cat/ID. 289 item có 1 citation, 11
item có 2. `sheet-examples.jsonl` là 10 item đầu của phiếu đã xáo (không kèm khóa), để xem định dạng.

## Kiểm tra `score` bằng nhãn giả có điều khiển

`simulate` sinh "sự thật" giả theo tầng (kept: 12% not_supported, 10% partially, 3% lỗi an toàn; bị loại: 35%
supported, 15% lỗi an toàn), rồi hai phiếu nhiễu độc lập (mỗi nhãn đổi ngẫu nhiên với xác suất `flip`), và phiếu phân
xử bằng chính sự thật giả. Seed 20261210.

| Kịch bản | Alpha support (thứ bậc) | Alpha safety (danh định) | Ngưỡng 0,70 | FN cuối (sự thật giả 33/180) |
|---|---|---|---|---|
| `sim-flip0.08` | 0,796 | 0,404 | không đạt | 33/180 = 18,3% [12,9; 24,1], 68 event |
| `sim-flip0.02` | 0,912 | 0,778 | đạt | 33/180 = 18,3% [12,9; 24,1], 68 event |

Điều đã kiểm được: FN cuối sau phân xử tái tạo đúng số planted (33/180); cận dưới/trên khi chưa phân xử bao quanh giá
trị đó (flip 0,08: 16,7% và 35,0%); nhiễu 8% trên nhãn nhị phân hiếm làm alpha safety rơi dưới 0,70 và report ghi
"không đạt"; report luôn có tiêu đề MÔ PHỎNG và `publishable = false`; FP gộp có trọng số theo cỡ tầng pool khác FP
không trọng số (35,7% so với 33,3% ở flip 0,08) vì tầng feature_card_mismatch chỉ lấy 50%. Mỗi lần `score` mất khoảng
8 giây (10.000 lần bootstrap cho FN/FP và cho CI của alpha).

## Còn lại

- Chấm thật: sau khi R10, prompt v4, guard v4 vào `v1.0/d-rag-lab`, chạy cấu hình đó trên >= 40 event held-out, lấy mẫu
  bằng `sample`, hai người chấm đủ điều kiện theo `../README.md`.
- Bootstrap theo cụm đang là bản sao cùng thuật toán với `llm/lab/stats.py` của PR #134; đổi sang import khi #134 merge.
