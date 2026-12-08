# Kiểm mã hóa ô trống của 3 cột hay thiếu (08/12/2026)

Protocol khai báo trước: `data/protocols/missingness-encoding-check.v1.json`. Công cụ
`evaluation/missingness_encoding.py`, chạy trên máy CPU thuê ở commit `3a35e50` (raw Kaggle 8/8 checksum khớp,
dataset v2 build lại 12/12 CSV khớp `split_manifest`, xem `rebuild-hash-check.json`, `run-log.txt`).

## Kết luận theo luật đã khai báo: không đủ điều kiện kết luận

| Tiêu chí (ct_flw_http_mthd) | Giá trị | Đạt |
|---|---|---|
| 18/02/2015: tỷ lệ 0 < 1% | 0,00% | có |
| 18/02/2015: tỷ lệ trống >= 80% | 92,79% | có |
| 22/01/2015: tỷ lệ 0 >= 50% | 90,78% | có |
| 22/01/2015: tỷ lệ trống < 50% | 0,00% | có |
| PSI giá trị dương giữa hai ngày < 0,10 | 0,476 | **không** |

## Đọc kết quả

- **Đổi mã hóa là rõ:** ở cả 3 cột, ngày 22-23/01 không có ô trống nào, ngày 18/02 không có giá trị 0 nào; ô trống
  ngày 18/02 chiếm đúng phần mà ngày 22/01 là 0 (ct_flw_http_mthd 92,8% so với 90,8%; 2 cột ftp 98,4% so với 98,1%).
  Trong flow `service=http`, ô trống ngày 18/02 chỉ 7,2%.
- **Nhưng phần giá trị dương cũng khác giữa hai ngày** (ct_flw_http_mthd PSI 0,48, ct_ftp_cmd 0,69; is_ftp_login 0,03),
  tức traffic hai ngày khác nhau thật. Vì vậy, theo luật, không kết luận rằng PSI 8,85 ở các cửa sổ 18/02 chỉ do mã hóa;
  nhiều khả năng là cả hai. Không bật monitor v3 (điều kiện kích hoạt trong protocol không đạt); ngưỡng PSI giữ nguyên.
- Đánh số như report drift (từ 0): cửa sổ 0-19 chỉ có dữ liệu 22-23/01, không ô trống; cửa sổ 20 lẫn 23/01 và
  18/02 (46,5% trống); cửa sổ 21-40 thuộc 18/02 (89-90% trống), đúng các cửa sổ alarm của v2 và đúng 2 cửa sổ
  `missingness_step` (20, 21). Bảng cửa sổ trong `summary.md` của lần chạy này đánh số từ 1 (cửa sổ k ở đây là k-1 trong report drift); công cụ đã
  sửa để đánh số từ 0 ở commit sau.
- Quan sát phụ: ngày 18/02 `is_ftp_login` có giá trị 2 và 4 và phân phối trùng hệt `ct_ftp_cmd` (22.779 / 30 / 156),
  trong khi cột này lẽ ra là nhị phân; ngày 22/01 chỉ có giá trị 1. Có thể hai cột bị ghi lẫn ở nguồn.

## Đề xuất (cho B, discussion #108)

Dữ liệu ủng hộ việc coi ô trống của 3 cột này ở ngày 18/02 là "0 / không áp dụng" thay vì thiếu ngẫu nhiên. Bundle hiện
tại (`ml/bundle/preprocessor.joblib`) điền median train cho cột số và median của cả 3 cột đang là 0, nên input model đã
trùng với cách hiểu này; không có lỗi trong bundle hiện tại. Đề xuất cho B chỉ là ghi rõ luật "trống = 0" cho 3 cột
thay vì phụ thuộc vào việc median tình cờ bằng 0, và xem có nên kẹp `is_ftp_login` về 0/1 không. Đây là quyết định
preprocessing của B; A không tự đổi. Monitor drift cần reference theo giai đoạn ghi hoặc coi 3 cột là tín hiệu chất
lượng dữ liệu, vì phần giá trị dương cũng lệch thật.
