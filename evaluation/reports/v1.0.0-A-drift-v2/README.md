# Drift monitor v2 trên dữ liệu thật (07/12/2026)

`python -m evaluation.drift` ở commit `ec43ff0`, dataset build lại từ raw (hash khớp, xem
`../v1.0.0-A-rebuild-20261207/`). Ngưỡng PSI 0,10/0,25, `MISSING_STEP` 0,20 và `MIN_OBSERVED` 500
khai báo trước khi chạy; không chỉnh sau khi xem kết quả. Report v0.6 (`../v0.6.0-A-drift/`) giữ nguyên.

## Kết quả (41 cửa sổ 10.000 event, validation + test theo stime)

| Monitor | ok | warn | alarm |
|---|---:|---:|---:|
| Cũ, mọi cột | 1 | 0 | 40 |
| Cũ, bỏ hẳn 3 cột thiếu | 15 | 21 | 5 |
| **v2**: PSI trên giá trị quan sát được cho 3 cột thiếu | 3 | 13 | 25 |

- Thay đổi missingness được tách thành tín hiệu riêng: chỉ cửa sổ 20 và 21 (lúc nguồn đổi chế độ
  ghi), thay vì báo ở mọi cửa sổ.
- **v2 chưa sửa được hết báo động giả.** 20/25 alarm là `ct_flw_http_mthd` ở cửa sổ 21-40 (giai đoạn
  ghi thứ hai), PSI = 8,8485 giống hệt ở cả 20 cửa sổ. Trong giai đoạn này cột thiếu 88-94%;
  phần giá trị còn lại phân bố khác hẳn train. Giả thuyết (chưa kiểm): file nguồn giai đoạn này ghi
  giá trị 0 thành ô trống, nên "thiếu" thực chất là 0 và phần quan sát được chỉ còn giá trị dương.
  Nếu đúng thì đây là khác biệt mã hóa nguồn, không phải drift traffic.
- `is_ftp_login`, `ct_ftp_cmd` còn dưới 500 giá trị ở cửa sổ 21-40 nên không tính PSI (liệt kê trong
  `observed_psi_skipped`), không được coi là ổn định.
- 5 cửa sổ alarm ngoài 3 cột thiếu (cửa sổ 2, 3, 5, 8, 12; cột `ct_srv_dst`, `ct_srv_src`, `service`,
  `ct_dst_src_ltm`, `ct_src_dport_ltm`, `ct_dst_ltm`, `ct_src_ltm`) trùng đúng 5 cửa sổ của report v0.6: dao động theo cửa sổ của split ngẫu nhiên, không phải lỗi model.
- 6/6 kịch bản kiểm alarm đạt cho cả monitor cũ và v2 (4 kịch bản phải báo, 2 kịch bản không được báo).

## Việc tiếp theo (đề xuất, chưa làm)

Kiểm giả thuyết mã hóa bằng cách đếm giá trị 0 của `ct_flw_http_mthd` theo file nguồn. Nếu đúng,
khai báo trước một luật mới (ví dụ coi 3 cột là tín hiệu chất lượng dữ liệu theo giai đoạn ghi, hoặc
reference riêng cho từng giai đoạn) và đánh giá trên cohort khác, không chỉnh trên chính 41 cửa sổ này.

Tiêu đề `summary.md` còn ghi `v0.6-A` vì lấy từ template cũ của `drift.py` ở `ec43ff0`; template
đã sửa ở commit sau, nội dung report không đổi.
