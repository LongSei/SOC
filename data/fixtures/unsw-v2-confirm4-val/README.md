# Bộ replay xác nhận thay thế v6, cửa sổ 16 (validation v2, 1.000 event liên tiếp, giai đoạn thu P1)

Khai báo trước ở `llm/lab/confirmation.v6.json` (commit `a20c9ff`, đã push trước khi thuê máy và trước mọi lời gọi
Gemini). Dựng trên máy thuê ngày 2026-12-10 bằng `simulator.build_demo_cohort` ở commit `6ee80be`, hàm `choose` thay
bằng hàm trả đúng cửa sổ do `python -m llm.lab.confirm_v6 select-windows` chọn theo `windows.selection_rule`
(`confirmation-selection.json`). Thống kê chọn của mọi cửa sổ ở `llm/lab/reports/confirm-v6/selection.json`.

- Luật v6: cửa sổ P2 (20-55 event định tuyến LLM, nhiều FP benign định tuyến nhất) là 154; cửa sổ P1 khả thi duy nhất
  (định tuyến >= 20 và tổng 40-80) là 16: 70 event flag (65 TP, 5 FP), 23 định tuyến LLM (20 TP, 3 FP benign),
  0 event R9/R10 abstain bất đồng.
- Dataset v2 dựng lại từ raw khớp 12/12 hash (`rebuild-hash-check.json`); 3 test của builder qua trên máy thuê.
- `stime` 1421933929-1421934373 (22/01/2015, giai đoạn P1), event 16000-16999 của validation. 65 attack (prevalence
  0,065), 5 loại: Exploits 26, Fuzzers 20, Reconnaissance 11, DoS 5, Generic 3.
- Không trùng `record_id` với `unsw-v2-demo-val`, `unsw-v2-confirm-val`, `unsw-v2-confirm2-val`,
  `unsw-v2-confirm3-val` hay `unsw-v2-confirm5-val`. 1.000 event hợp lệ theo `runtime/event.schema.json` (giống hệt
  schema các fixture trước). Ba cột FTP/HTTP không trống ở flow nào.
- `runtime/manifest.json` và `selection.json` ghi `sample_method`/`rule` mặc định của builder
  (`max_distinct_attack_categories_then_max_attacks_then_earliest`) vì builder không đổi; cửa sổ thực tế do luật v6
  chọn (`confirmation-selection.json`). Không sửa file builder sinh ra để giữ đúng hash.
- `check-fixture`: sha256 vector feature của fixture trùng cửa sổ đã chấm khi chọn
  (`baa579c7...`). Bundle DEC04 seed 42 (metadata khôi phục CRLF khớp sha256 manifest bundle) chấm 1.000 event:
  70 flag tại t_R = 0,617296224162088, trùng lúc chọn, 0 lỗi chấm (`llm/lab/reports/confirm-v6/cohort.json`).
- `runtime/`: Event không nhãn. `evaluator/ground_truth.csv`: nhãn theo `event_id`, chỉ cho evaluator.

Không phải benchmark: validation đã dùng để chọn model và ngưỡng (V_A). Chỉ dùng một lần cho xác nhận thay thế v6;
không dùng để thiết kế hay chỉnh prompt, guard, luật, ngưỡng, biến thể hoặc KB.
