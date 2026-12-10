# Bộ replay xác nhận thứ ba cho RAG lab (validation v2, 1.000 event liên tiếp, cửa sổ 7)

Khai báo trước ở `llm/lab/confirmation.v4.json` (commit `74dce17`, đã push trước khi thuê máy). Dựng trên máy CPU thuê
ngày 2026-12-10 bằng `simulator.build_demo_cohort` của PR #115 (commit `6ee80be`), cùng luật chọn với
`data/fixtures/unsw-v2-demo-val` nhưng loại cửa sổ 197 (fixture demo, đã dùng khi thiết kế RAG lab v1-v3) và 142
(`data/fixtures/unsw-v2-confirm-val`, đã dùng để xác nhận v3 và chỉnh prompt/guard sinh brief). Builder chọn cửa sổ 7 như
khai báo (`confirmation-selection.json`).

- Dataset v2 dựng lại từ raw khớp 12/12 hash (`rebuild-hash-check.json`); 3 test của builder chạy trên máy thuê đều qua.
- `stime` 1421930275-1421930676 (22/01/2015), event 7000-7999 của validation. 80 attack (prevalence 0,08), đủ 9 loại:
  Exploits 24, Fuzzers 20, Reconnaissance 11, DoS 7, Generic 6, Analysis 5, Backdoor 5, Shellcode 1, Worms 1.
- Không trùng `record_id` nào với `unsw-v2-confirm-val` (cửa sổ 142) hay `unsw-v2-demo-val` (cửa sổ 197).
- `runtime/`: Event không nhãn, schema giống hệt fixture demo. `evaluator/ground_truth.csv`: nhãn theo `event_id`, chỉ cho
  evaluator. `selection.json`: thống kê mọi cửa sổ ứng viên (205).
- Môi trường máy thuê khác lần trước ở hai điểm không ảnh hưởng output: venv dùng pip 24.0 mặc định (pip 26.3 sau khi
  nâng cấp bị segfault lúc cài), và pytest chạy với `-p no:capture` vì `import readline` của Python trong image bị segfault.
  Phiên bản pandas, numpy, scikit-learn, pyarrow, PyYAML giống `data/requirements-prepare-split.txt`.

Không phải benchmark: validation đã dùng để chọn model và ngưỡng (V_A). Chỉ dùng một lần để xác nhận variant retrieval theo
`llm/lab/protocol.v4.json`/`protocol.v5.json` và bước sinh brief theo `llm/lab/generation-loop.v2.json`, như khai báo ở
`llm/lab/confirmation.v4.json`; không dùng để thiết kế hay chỉnh prompt, guard, luật, ngưỡng, biến thể hoặc KB.
