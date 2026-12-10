# Bộ replay xác nhận cho RAG lab (validation v2, 1.000 event liên tiếp, cửa sổ 142)

Khai báo trước ở `llm/lab/confirmation.v3.json` (commit `6270d48`). Dựng trên máy CPU thuê ngày 2026-12-10 bằng
`simulator.build_demo_cohort` của PR #115 (commit `6ee80be`), cùng luật chọn với `data/fixtures/unsw-v2-demo-val` nhưng
loại cửa sổ 197 (fixture demo, đã dùng khi thiết kế RAG lab v1-v3). Builder chọn cửa sổ 142 như khai báo
(`confirmation-selection.json`).

- Dataset v2 dựng lại từ raw khớp 12/12 hash (`rebuild-hash-check.json`); 3 test của builder chạy trên máy thuê đều qua.
- `stime` 1424236913-1424237308 (18/02/2015). 98 attack, đủ 9 loại: Exploits 30, Reconnaissance 16, Fuzzers 12,
  Generic 11, DoS 10, Analysis 7, Backdoor 7, Shellcode 4, Worms 1.
- `runtime/`: Event không nhãn, schema giống hệt fixture demo. `evaluator/ground_truth.csv`: nhãn theo `event_id`, chỉ cho
  evaluator. `selection.json`: thống kê mọi cửa sổ ứng viên.

Không phải benchmark: validation đã dùng để chọn model và ngưỡng (V_A). Chỉ dùng để xác nhận các ứng viên RAG lab v3 và
chấm brief LLM theo `llm/lab/confirmation.v3.json`; không dùng để thiết kế hay chỉnh luật.
