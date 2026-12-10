# Bộ replay xác nhận thứ tư cho RAG lab (validation v2, 1.000 event liên tiếp, cửa sổ 178)

Khai báo trước ở `llm/lab/confirmation.v5.json` (commit `4968329`, đã push trước khi thuê máy). Dựng trên máy thuê
ngày 2026-12-10 bằng `simulator.build_demo_cohort` ở commit `6ee80be` (cùng builder, cùng luật chọn với
`data/fixtures/unsw-v2-confirm2-val` của PR #142), loại cửa sổ 197, 142 và 7. Builder chọn cửa sổ 178 như khai báo
(`confirmation-selection.json`).

- Dataset v2 dựng lại từ raw khớp 12/12 hash (`rebuild-hash-check.json`); 3 test của builder chạy trên máy thuê đều qua.
- `stime` 1424251151-1424251575 (18/02/2015, giai đoạn thu P2), event 178000-178999 của validation. 66 attack
  (prevalence 0,066), đủ 9 loại: Exploits 31, Reconnaissance 17, Generic 5, DoS 4, Fuzzers 4, Shellcode 2, Analysis 1,
  Backdoor 1, Worms 1.
- Không trùng `record_id` nào với `unsw-v2-confirm2-val` (cửa sổ 7), `unsw-v2-confirm-val` (142) hay `unsw-v2-demo-val`
  (197). 1.000 event hợp lệ theo `runtime/event.schema.json` (giống hệt schema của các fixture trước).
- Ba cột FTP/HTTP để trống ở nhiều flow (null: `ct_ftp_cmd` và `is_ftp_login` 977/1.000, `ct_flw_http_mthd`
  872/1.000), khác cửa sổ 7 (giai đoạn P1); bundle chấm cả 1.000 event không lỗi.
- `source_validation_features_sha256` trùng các fixture trước và 12 file CSV khớp hash, nên dữ liệu nguồn giống nhau.
  `source_dataset_manifest_sha256` (hash của split_manifest.json lần dựng) khác fixture cửa sổ 7; chưa xác định trường
  nào trong manifest đó khác (lần này `--input-root` trỏ thẳng vào thư mục 8 file raw).
- `runtime/`: Event không nhãn. `evaluator/ground_truth.csv`: nhãn theo `event_id`, chỉ cho evaluator.
  `selection.json`: thống kê mọi cửa sổ ứng viên (205).

Cùng lần thuê máy, bundle DEC04 seed 42 (t_R = 0,617296224162088; metadata khôi phục CRLF khớp sha256 manifest bundle)
chấm 1.000 event của cửa sổ 7 và cửa sổ này: 99 và 84 event được flag, 0 lỗi chấm. Danh sách ở
`llm/lab/reports/confirm-final/cohort.json`.

Không phải benchmark: validation đã dùng để chọn model và ngưỡng (V_A). Chỉ dùng một lần cho xác nhận cuối theo
`llm/lab/confirmation.v5.json`; không dùng để thiết kế hay chỉnh prompt, guard, luật, ngưỡng, biến thể hoặc KB.
