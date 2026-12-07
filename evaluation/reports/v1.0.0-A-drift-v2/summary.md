# Drift reference và kiểm chứng alarm — v0.6-A

- Nguồn: `ds-v2`; không đọc nhãn. PSI warn ≥ 0.1, alarm ≥ 0.25 (khai báo trước).
- Số dòng: train 1,647,531, validation 205,941, test 205,942.

## 1. Train → validation/test (sanity của reference)

| Split | Max PSI | Feature | Trạng thái |
|---|---:|---|---|
| validation | 0.00036 | proto | ok |
| test | 0.00020 | spkts | ok |

## 2. Cửa sổ thời gian (10,000 event, validation+test theo `stime`)

- 41 cửa sổ: ok 1, warn 0, alarm 40.
- Bỏ 3 cột ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd: ok 15, warn 21, alarm 5.
- Tỷ lệ thiếu của 3 cột này ở train: {'ct_flw_http_mthd': 0.4534, 'is_ftp_login': 0.4925, 'ct_ftp_cmd': 0.4925}. Theo thời gian, tỷ lệ thiếu nhảy giữa khoảng 0% và khoảng 98% (theo file nguồn UNSW), trong khi train trộn ~50%, nên PSI rất lớn. Đây là thay đổi về chất lượng dữ liệu theo giai đoạn ghi, cần alarm riêng về missingness.
- Split ngẫu nhiên nên train trộn mọi thời điểm; cửa sổ ngắn lệch so với trung bình là dao động tự nhiên của lưu lượng, không phải lỗi model.

| Cửa sổ | stime | Max PSI | Feature | Trạng thái | Max PSI (bỏ 3 cột) | Feature | Trạng thái | NaN is_ftp_login |
|---:|---|---:|---|---|---:|---|---|---:|
| 0 | 1421927414–1421929454 | 4.5205 | is_ftp_login | alarm | 0.0980 | dbytes | ok | 0% |
| 1 | 1421929454–1421931405 | 4.5205 | is_ftp_login | alarm | 0.0920 | ct_dst_src_ltm | ok | 0% |
| 2 | 1421931405–1421933461 | 4.5205 | is_ftp_login | alarm | 0.2670 | ct_srv_dst | alarm | 0% |
| 3 | 1421933461–1421935582 | 4.5205 | is_ftp_login | alarm | 0.5995 | ct_srv_dst | alarm | 0% |
| 4 | 1421935582–1421937875 | 4.5205 | is_ftp_login | alarm | 0.1294 | ct_dst_src_ltm | warn | 0% |
| 5 | 1421937875–1421940302 | 4.5205 | is_ftp_login | alarm | 0.2501 | ct_dst_src_ltm | alarm | 0% |
| 6 | 1421940302–1421942671 | 4.5205 | is_ftp_login | alarm | 0.2067 | ct_dst_src_ltm | warn | 0% |
| 7 | 1421942671–1421944919 | 4.5205 | is_ftp_login | alarm | 0.0875 | state | ok | 0% |
| 8 | 1421944919–1421946492 | 4.5205 | is_ftp_login | alarm | 0.6660 | ct_src_dport_ltm | alarm | 0% |
| 9 | 1421946492–1421948721 | 4.5205 | is_ftp_login | alarm | 0.1238 | dpkts | warn | 0% |
| 10 | 1421948721–1421950985 | 4.5205 | is_ftp_login | alarm | 0.2202 | ct_dst_src_ltm | warn | 0% |
| 11 | 1421950985–1421953233 | 4.5205 | is_ftp_login | alarm | 0.1668 | ct_dst_src_ltm | warn | 0% |
| 12 | 1421953233–1421956227 | 4.5205 | is_ftp_login | alarm | 0.3703 | ct_srv_dst | alarm | 0% |
| 13 | 1421956227–1421958529 | 4.5205 | is_ftp_login | alarm | 0.1500 | ct_dst_src_ltm | warn | 0% |
| 14 | 1421958529–1421960725 | 4.5205 | is_ftp_login | alarm | 0.1025 | dpkts | warn | 0% |
| 15 | 1421960725–1421962946 | 4.5205 | is_ftp_login | alarm | 0.1079 | state | warn | 0% |
| 16 | 1421962946–1421964977 | 4.5205 | is_ftp_login | alarm | 0.1170 | dpkts | warn | 0% |
| 17 | 1421964977–1421967313 | 4.5205 | is_ftp_login | alarm | 0.1438 | ct_dst_src_ltm | warn | 0% |
| 18 | 1421967313–1421969558 | 4.5205 | is_ftp_login | alarm | 0.1110 | dload | warn | 0% |
| 19 | 1421969558–1421971625 | 4.5205 | is_ftp_login | alarm | 0.1510 | dmeansz | warn | 0% |
| 20 | 1421971625–1424222024 | 0.0852 | dpkts | ok | 0.0852 | dpkts | ok | 52% |
| 21 | 1424222024–1424223950 | 4.0884 | ct_flw_http_mthd | alarm | 0.0950 | ackdat | ok | 98% |
| 22 | 1424223950–1424225923 | 4.0839 | ct_flw_http_mthd | alarm | 0.0950 | ackdat | ok | 98% |
| 23 | 1424225923–1424228035 | 4.0798 | ct_flw_http_mthd | alarm | 0.0680 | ct_dst_src_ltm | ok | 98% |
| 24 | 1424228035–1424230029 | 4.0869 | ct_flw_http_mthd | alarm | 0.1135 | ct_dst_src_ltm | warn | 98% |
| 25 | 1424230029–1424231973 | 4.0943 | ct_flw_http_mthd | alarm | 0.1788 | ct_srv_dst | warn | 98% |
| 26 | 1424231974–1424233993 | 4.1661 | ct_flw_http_mthd | alarm | 0.2038 | ct_srv_dst | warn | 98% |
| 27 | 1424233993–1424236084 | 4.1437 | ct_flw_http_mthd | alarm | 0.0689 | ct_dst_src_ltm | ok | 98% |
| 28 | 1424236084–1424238077 | 4.0961 | ct_flw_http_mthd | alarm | 0.0913 | dpkts | ok | 98% |
| 29 | 1424238077–1424239987 | 4.0813 | ct_flw_http_mthd | alarm | 0.1555 | ct_srv_dst | warn | 98% |
| 30 | 1424239987–1424242009 | 4.1232 | ct_flw_http_mthd | alarm | 0.0767 | dmeansz | ok | 98% |
| 31 | 1424242009–1424244057 | 4.1486 | ct_flw_http_mthd | alarm | 0.0875 | ct_dst_src_ltm | ok | 98% |
| 32 | 1424244058–1424245878 | 4.0916 | ct_flw_http_mthd | alarm | 0.0914 | ackdat | ok | 98% |
| 33 | 1424245878–1424247756 | 4.0745 | ct_flw_http_mthd | alarm | 0.1207 | ct_srv_dst | warn | 98% |
| 34 | 1424247756–1424249858 | 4.0840 | ct_flw_http_mthd | alarm | 0.0621 | ackdat | ok | 98% |
| 35 | 1424249858–1424251816 | 4.0795 | ct_flw_http_mthd | alarm | 0.1266 | spkts | warn | 98% |
| 36 | 1424251816–1424253759 | 4.0862 | ct_flw_http_mthd | alarm | 0.1352 | ct_srv_dst | warn | 98% |
| 37 | 1424253759–1424255804 | 4.0766 | ct_flw_http_mthd | alarm | 0.1208 | ct_dst_src_ltm | warn | 98% |
| 38 | 1424255804–1424257854 | 4.0835 | ct_flw_http_mthd | alarm | 0.0789 | ct_dst_src_ltm | ok | 98% |
| 39 | 1424257855–1424259810 | 4.0952 | ct_flw_http_mthd | alarm | 0.0826 | ackdat | ok | 98% |
| 40 | 1424259810–1424261773 | 4.0792 | ct_flw_http_mthd | alarm | 0.1470 | ct_srv_dst | warn | 98% |

### Monitor v2: tách drift feature và thay đổi missingness

- Drift feature (PSI trên giá trị quan sát được cho 3 cột thiếu): ok 3, warn 13, alarm 25.
- Thay đổi missingness >= 20% so với cửa sổ trước: cửa sổ [20, 21]. Đây là tín hiệu chất lượng dữ liệu riêng, không bị bỏ đi.
- Cửa sổ có cột thiếu dưới 500 giá trị quan sát (không tính PSI cho cột đó, không được coi là ổn định): [21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40].

| Cửa sổ | Max PSI v2 | Feature | Trạng thái v2 | Missingness đổi | Cột |
|---:|---:|---|---|---|---|
| 0 | 0.0980 | dbytes | ok |  |  |
| 1 | 0.1339 | ct_flw_http_mthd | warn |  |  |
| 2 | 0.2670 | ct_srv_dst | alarm |  |  |
| 3 | 0.5995 | ct_srv_dst | alarm |  |  |
| 4 | 0.1294 | ct_dst_src_ltm | warn |  |  |
| 5 | 0.2501 | ct_dst_src_ltm | alarm |  |  |
| 6 | 0.2067 | ct_dst_src_ltm | warn |  |  |
| 7 | 0.0875 | state | ok |  |  |
| 8 | 0.6660 | ct_src_dport_ltm | alarm |  |  |
| 9 | 0.1238 | dpkts | warn |  |  |
| 10 | 0.2202 | ct_dst_src_ltm | warn |  |  |
| 11 | 0.1668 | ct_dst_src_ltm | warn |  |  |
| 12 | 0.3703 | ct_srv_dst | alarm |  |  |
| 13 | 0.1500 | ct_dst_src_ltm | warn |  |  |
| 14 | 0.1025 | dpkts | warn |  |  |
| 15 | 0.1079 | state | warn |  |  |
| 16 | 0.1170 | dpkts | warn |  |  |
| 17 | 0.1438 | ct_dst_src_ltm | warn |  |  |
| 18 | 0.1110 | dload | warn |  |  |
| 19 | 0.1510 | dmeansz | warn |  |  |
| 20 | 0.0852 | dpkts | ok | có | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd |
| 21 | 8.8485 | ct_flw_http_mthd | alarm | có | ct_flw_http_mthd, is_ftp_login, ct_ftp_cmd |
| 22 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 23 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 24 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 25 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 26 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 27 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 28 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 29 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 30 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 31 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 32 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 33 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 34 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 35 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 36 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 37 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 38 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 39 | 8.8485 | ct_flw_http_mthd | alarm |  |  |
| 40 | 8.8485 | ct_flw_http_mthd | alarm |  |  |

## 3. Kịch bản kiểm alarm (dữ liệu sửa có chủ đích, không gán nhãn detection)

Tất cả đạt: **True**; monitor v2: **True**

| Kịch bản | Kỳ vọng | Quan sát | Feature | Max PSI | Đạt | Quan sát v2 | Đạt v2 |
|---|---|---|---|---:|---|---|---|
| no_change_resample | ok | ok | spkts | 0.0002 | True | ok | True |
| sbytes_x3 | alarm | alarm | sbytes | 1.7327 | True | alarm | True |
| dur_plus_1s | alarm | alarm | dur | 6.8731 | True | alarm | True |
| proto_half_udp | alarm | alarm | proto | 0.5320 | True | alarm | True |
| service_30pct_missing | alarm | alarm | service | 2.5127 | True | alarm | True |
| sbytes_x3_on_2pct | ok | ok | sbytes | 0.0008 | True | ok | True |

Giới hạn: PSI theo từng feature, không đo drift đa biến hay concept drift (cần nhãn). Ngưỡng alarm cho production phải hiệu chỉnh lại trên shadow traffic thật.
