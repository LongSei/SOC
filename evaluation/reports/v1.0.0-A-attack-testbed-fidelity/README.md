# Testbed ns-3: kiểm độ trung thực bộ trích, sửa lỗi, chạy lại seed mới (chỉ mô tả)

Tiếp theo report `evaluation/reports/v1.0.0-A-attack-testbed/` (số cũ giữ nguyên ở đó). Protocol `data/protocols/attack-testbed-fidelity.v1.json` commit `b9552b9` trước mọi sửa và lần chạy mới. Code chạy trên máy thuê: commit `77cccaa`. Số liệu đầy đủ ở `fidelity-results.json`.

Trước khi khai báo, phiên chính đã so mô tả testbed cũ với 1.000 event demo từ validation, và người thực hiện đã xem một số thống kê của run cũ và raw UNSW. Protocol liệt kê cụ thể những gì đã xem (`seen_before_declaring`). Không ai xem số chấm V0/V3 của run mới trước khi khai báo.

## Bốn điều kiện

| Điều kiện | pcap | Bộ trích |
|---|---|---|
| C0 | cũ, seed 42, Delay CSMA 2 ms, ISN 0 | cũ |
| C1 | cũ (Argus/Zeek chạy lại) | mới |
| C2 | mới, seed 1213, Delay CSMA 100 us, ISN hậu xử lý | mới |
| C2_noisn | mới, chưa hậu xử lý ISN | mới |

C1 tách tác động của các sửa bộ trích. C2 là kết quả chính sau sửa. Lịch, host, tốc độ và payload tấn công giữ nguyên.

## Kết luận từng nghi phạm

| Nghi phạm | Kết luận | Bằng chứng | Xử lý |
|---|---|---|---|
| swin/dwin 131.072-262.140 | **Lỗi bộ trích** (thang đo) | Argus in cửa sổ đã nhân window scale (65535<<2 = 262140), ở 100% flow TCP. Trong UNSW-NB15_1.csv, 99,99% flow TCP (494.712/494.737) có giá trị 255 và không giá trị nào vượt 255. | Kẹp về [0, 255]. Sau sửa, 100% flow TCP có giá trị 255. |
| stcpb/dtcpb 0-1 | **Tham số testbed** | ns-3.42 luôn bắt đầu số thứ tự từ 0 và không có thuộc tính đổi (đã grep mã nguồn trên máy chạy). 100% flow TCP có stcpb <= 1. | Hậu xử lý pcap: cộng offset cố định theo hướng, suy từ seed. Sau đó 0% flow TCP có stcpb <= 1 và PSI nền của stcpb giảm từ 5,67 xuống 0,008. |
| dur ~15 s, sintpkt ~6.000 ms, 3 gói | **Không phải gộp flow.** Nguyên nhân là gói đến trễ (xem dòng dưới). | Không 5-tuple nào có hơn một kết nối Zeek bắt đầu bằng SYN, và không 5-tuple nào có hơn một flow Argus. Zeek có 12.160 kết nối trên 8.112 5-tuple vì Zeek tách 3.554 kết nối thành mảnh muộn: RST/FIN đến sau trung vị 35 s. | Giữ racluster. Thêm thống kê `zeek_syn_reuse_tuples` (C0, C1, C2 đều bằng 0). |
| synack/tcprtt ~0,06 s | **Tham số testbed** | Kênh CSMA của ns-3 bận trong cả thời gian truyền lẫn Delay của mỗi gói. Với 2 ms, kênh chỉ chịu khoảng 500 gói/s. synack nền là 0,002 s trước tấn công và tăng lên 0,43 s trong tấn công. Flow tấn công có synack 1,02 s và dur 15,1 s. | Delay 100 us. Ở C2, synack nền là 0,000106 s cả trước lẫn trong tấn công. Flow tấn công có dur 0,020 s và sintpkt 9,9 ms. |
| ct_* lớn (ct_dst_ltm 91) | **Khó tái tạo**, cộng với **khác biệt thật của topology** | Trên raw UNSW, luật cửa sổ 100 kết nối khớp đúng trung bình 39% (file 1) và 24% (file 3). Cấu hình tốt nhất trong 52 luật khai báo trước đạt 52% trên file 1 nhưng chỉ 26% trên file 3, dưới ngưỡng 80%. Testbed chỉ có 2 máy đích, nên ct_dst_ltm của flow tấn công là 97 ở C2. | Giữ luật và ghi ct_* là "không tái tạo được". |
| ct_state_ttl = 0 | Tham số testbed (TTL 64) | Trong UNSW, ct_state_ttl là hàm xác định của (state, sttl, dttl). Cặp TTL 64/64 không có trong bảng. | Giữ 0. |
| (phát hiện khi đọc mã) service mất | **Lỗi bộ trích** | Mảnh Zeek muộn không có service ghi đè service đúng: 49/649 flow TCP ở C0 bị mất service. | Giữ service khác `-` đầu tiên. C1 và C2 còn 0 flow mất service. |
| State RST/FIN, không service | **Khác biệt thật** của kiểu tấn công chế độ B | Quét cổng đóng cho RST. Connect-storm hoàn tất bắt tay rồi đóng, cho FIN. Tấn công trong UNSW chủ yếu có state INT. | Giữ nguyên. |

Mỗi sửa có test hồi quy trong `tests/simulator/attack_testbed/test_fidelity_fixes.py`. Từng test đã được kiểm là trượt khi hoàn tác tạm sửa tương ứng.

## Độ trung thực trước và sau sửa

Tiêu chí của protocol: một đặc trưng đạt khi PSI trên flow nền so với train-reference đóng băng nhỏ hơn 0,25. Có 41/43 cột đánh giá được (`is_ftp_login` và `ct_ftp_cmd` có dưới 100 giá trị quan sát).

| | C0 | C1 | C2 | C2_noisn |
|---|---:|---:|---:|---:|
| Đặc trưng đạt (PSI nền < 0,25) | 10/41 | 10/41 | 14/41 | 12/41 |
| swin/dwin > 255 (flow TCP) | 100% | 0% | 0% | 0% |
| stcpb <= 1 (flow TCP) | 100% | 100% | 0% | 100% |
| synack nền trong tấn công / trước tấn công | 0,43 s / 0,002 s | như C0 | 0,000106 s / 0,000106 s | như C2 |
| Flow mất service | 49 | 0 | 0 | 0 |

Đọc bảng này cần lưu ý:

- PSI trên bins train đóng băng không nhạy với một số cột. Lý do: quantile train trùng nhau, nên các giá trị khác nhau rơi vào cùng một bin. Ví dụ: swin gộp 255 và 262140 vào cùng bin, sttl gộp mọi giá trị từ 31 trở lên, trans_depth và res_bdy_len chỉ có một bin. Vì vậy C1 vẫn đạt 10/41 dù sửa swin và service là đúng. Các nghi phạm được kiểm trực tiếp ở các dòng dưới của bảng.
- Hơn 25 cột vẫn lệch mạnh sau sửa: dur, sbytes, sload, spkts, sintpkt, synack, ct_* và các cột khác. Phần lớn là khác biệt thật giữa traffic ns-3 tự sinh và traffic IXIA của UNSW. Ví dụ: synack 0,1 ms, nhỏ hơn mức khoảng 0,5 ms của UNSW vì điểm bắt gói nằm trên mạng LAN của victim. Phần còn lại do ct_* không tái tạo được. Các lệch này được ghi lại, không coi là lỗi bộ trích.
- Ghi nhận nhưng chưa sửa vì protocol v1 không khai báo: với flow không có HTTP, bộ trích để ct_flw_http_mthd là null, còn UNSW ghi 0. PSI trên giá trị quan sát vì thế lớn (8,85). Bundle V0/V3 điền 0 cho giá trị thiếu, nên điểm không đổi.

## Chấm V0 và V3 (chỉ mô tả)

V0: bundle DEC04 baseline seed 42, t_R = 0,617296. V3 (không TTL): bundle v3 seed 42, t_R = 0,723979. Wilson 95% trong ngoặc. Đây chỉ là suy luận, không chọn gì theo các số này.

| Điều kiện | Model | Quét cổng | SYN flood | Fuzz HTTP | Recall tổng | FPR nền |
|---|---|---|---|---|---|---|
| C0 | V0 | 0/2.050 | 0/2.883 | 0/2.031 | 0/6.972 | 809/1.218 = 66,4% [63,7; 69,0] |
| C0 | V3 | 0/2.050 | 0/2.883 | 0/2.031 | 0/6.972 | 607/1.218 = 49,8% [47,0; 52,6] |
| C1 | V0 | 0/2.050 | 0/2.883 | 0/2.031 | 0/6.972 | 800/1.218 = 65,7% [63,0; 68,3] |
| C1 | V3 | 0/2.050 | 0/2.883 | 0/2.031 | 0/6.972 | 598/1.218 = 49,1% [46,3; 51,9] |
| C2 | V0 | 0/2.050 | 0/4.000 | 6/926 = 0,65% [0,30; 1,41] | 6/6.976 = 0,09% [0,04; 0,19] | 530/1.164 = 45,5% [42,7; 48,4] |
| C2 | V3 | 0/2.050 | 0/4.000 | 0/926 | 0/6.976 | 359/1.164 = 30,8% [28,3; 33,6] |
| C2_noisn | V0 | 0/2.050 | 0/4.000 | 2/926 | 2/6.976 | 519/1.164 = 44,6% |
| C2_noisn | V3 | 0/2.050 | 0/4.000 | 3/926 | 3/6.976 | 374/1.164 = 32,1% |

C0 còn 8 flow "khác từ máy tấn công" (0 bị flag). Ở C2 không còn flow nào thuộc nhóm này.

Flow nền bị flag ở C2:

- V0 flag 359/359 flow DNS (udp, CON, dns) và 171/745 flow HTTP.
- V3 flag 359/359 flow DNS và 0 flow HTTP.

Ở C0, V0 flag 413/550 flow HTTP và 341/341 flow DNS.

Số flow theo kịch bản khác nhau giữa C0 và C2 (syn_flood 2.883 so với 4.000, fuzz 2.031 so với 926). Nguyên nhân: ở C0, SYN của connect-storm đến trễ nên rơi vào cửa sổ thời gian của fuzz HTTP. Như vậy nhãn kịch bản C0 cũng bị lệch vì kênh bão hòa.

## Diễn giải thận trọng

- Sửa bộ trích (C0 sang C1) gần như không đổi kết quả chấm: recall vẫn 0, FPR chỉ giảm dưới 1 điểm phần trăm. Vì vậy hai lỗi bộ trích không phải nguyên nhân chính của recall 0 trong report cũ.
- Sau khi chỉnh tham số testbed (C2), FPR nền giảm mạnh: V0 từ 66% xuống 46%, V3 từ 50% xuống 31%. Recall vẫn gần 0: V0 bắt 6/926 flow fuzz, V3 bắt 0. Model vẫn không nhận ra quét cổng hay connect-storm của chế độ B. Hình dạng các flow này (RST hoặc FIN rất ngắn, không service, không có state INT) khác tấn công trong UNSW. Đây là khác biệt thật của kiểu tấn công, không phải lỗi trích.
- Tác động của ISN nhỏ: C2 so với C2_noisn chênh khoảng 1 điểm phần trăm FPR và vài flow fuzz.
- Vẫn chưa có pcap gốc UNSW để kiểm độ trung thực theo protocol OOD v1, và ct_* không tái tạo được. Số chấm ở đây chỉ mô tả hành vi trên testbed. Không dùng làm kết luận benchmark, không dùng để chọn ngưỡng hay chọn model.

## Chi phí và dữ liệu

- Một máy CPU thuê theo giờ ($0,0699/giờ, 56 luồng), chạy khoảng 12 phút: khoảng $0,014. Có 2 lần tạo máy thất bại vì offer không còn, không tốn phí. Instance đã hủy, và danh sách instance sau đó rỗng.
- pcap, log Argus/Zeek, Event và điểm từng flow lưu ngoài repo trên ổ dữ liệu của nhóm. Report không chứa IP hay thông tin máy.
- Tái tạo: `simulator/attack_testbed/remote/stage2_fidelity.sh` (máy thuê), `simulator.attack_testbed.fidelity.testbed_fidelity`, `simulator.attack_testbed.fidelity.ct_rule_search`, `simulator.attack_testbed.score_events`.
