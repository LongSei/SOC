# Bộ replay xác nhận thay thế v6, cửa sổ 154 (validation v2, 1.000 event liên tiếp, giai đoạn thu P2)

Khai báo trước ở `llm/lab/confirmation.v6.json` (commit `a20c9ff`, đã push trước khi thuê máy và trước mọi lời gọi
Gemini). Dựng trên máy thuê ngày 2026-12-10 bằng `simulator.build_demo_cohort` ở commit `6ee80be`, hàm `choose` thay
bằng hàm trả đúng cửa sổ do `python -m llm.lab.confirm_v6 select-windows` chọn theo `windows.selection_rule`
(`confirmation-selection.json`). Thống kê chọn của mọi cửa sổ ở `llm/lab/reports/confirm-v6/selection.json`.

- Luật v6 bước 1: trong các cửa sổ P2 có 20-55 event định tuyến LLM, 154 có nhiều FP benign định tuyến nhất (21; kế
  tiếp 159 có 20). 114 event flag (70 TP, 44 FP), 53 định tuyến LLM (32 TP, 21 FP benign), 0 event R9/R10 abstain
  bất đồng.
- Dataset v2 dựng lại từ raw khớp 12/12 hash (`rebuild-hash-check.json`); 3 test của builder qua trên máy thuê.
- `stime` 1424241594-1424241992 (18/02/2015, giai đoạn P2), event 154000-154999 của validation. 70 attack (prevalence
  0,07), 6 loại: Exploits 28, Fuzzers 26, Reconnaissance 8, DoS 3, Generic 3, Shellcode 2.
- Không trùng `record_id` với `unsw-v2-demo-val`, `unsw-v2-confirm-val`, `unsw-v2-confirm2-val`,
  `unsw-v2-confirm3-val` hay `unsw-v2-confirm4-val`. 1.000 event hợp lệ theo `runtime/event.schema.json` (giống hệt
  schema các fixture trước). Ba cột FTP/HTTP để trống ở nhiều flow (null: `ct_ftp_cmd` và `is_ftp_login` 984/1.000,
  `ct_flw_http_mthd` 999/1.000), như cửa sổ 178 cùng giai đoạn; bundle chấm cả 1.000 event không lỗi.
- `runtime/manifest.json` và `selection.json` ghi `sample_method`/`rule` mặc định của builder
  (`max_distinct_attack_categories_then_max_attacks_then_earliest`) vì builder không đổi; cửa sổ thực tế do luật v6
  chọn (`confirmation-selection.json`). Không sửa file builder sinh ra để giữ đúng hash.
- `check-fixture`: sha256 vector feature của fixture trùng cửa sổ đã chấm khi chọn
  (`386b2fba...`). Bundle DEC04 seed 42 (metadata khôi phục CRLF khớp sha256 manifest bundle) chấm 1.000 event:
  114 flag tại t_R = 0,617296224162088, trùng lúc chọn, 0 lỗi chấm (`llm/lab/reports/confirm-v6/cohort.json`).
- `runtime/`: Event không nhãn. `evaluator/ground_truth.csv`: nhãn theo `event_id`, chỉ cho evaluator.

Không phải benchmark: validation đã dùng để chọn model và ngưỡng (V_A). Chỉ dùng một lần cho xác nhận thay thế v6;
không dùng để thiết kế hay chỉnh prompt, guard, luật, ngưỡng, biến thể hoặc KB.
