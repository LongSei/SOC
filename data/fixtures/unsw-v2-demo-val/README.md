# Bộ replay demo có nhãn (validation v2, 1.000 event liên tiếp)

Dựng bằng `python -m simulator.build_demo_cohort --dataset-root <dataset v2> --output-root <mới> --window 1000`
trên máy CPU thuê ở commit `3a35e50` (dataset build lại, 12/12 CSV khớp hash). Luật chọn khai báo trong docstring công cụ:
cửa sổ 1.000 event liên tiếp theo `stime` có nhiều loại tấn công nhất, hòa thì nhiều attack hơn, hòa nữa thì sớm nhất.

- Cửa sổ 197/205 của validation, `stime` 1424258734-1424259047 (18/02/2015, giai đoạn ghi có ô trống ở 3 cột).
- 263 attack (26,3%), đủ 9 loại: Generic 56, Exploits 41, Fuzzers 39, Reconnaissance 35, DoS 32, Analysis 29,
  Backdoor 29, Shellcode 1, Worms 1.
- `runtime/`: Event không nhãn, schema là bản sao byte-for-byte schema development backend dùng mặc định, nên backend
  nhận được mà không cần cấu hình thêm. `evaluator/ground_truth.csv`: nhãn theo `event_id`, chỉ cho evaluator.
- `selection.json`: thống kê cả 205 cửa sổ ứng viên.

Không phải benchmark: validation đã dùng để chọn model và ngưỡng (V_A). Tỷ lệ attack của cửa sổ được chọn cao hơn trung
bình vì luật chọn ưu tiên đa dạng loại tấn công. Dùng cho demo, e2e và đánh giá online (đối chiếu sản phẩm với offline).
