# Testbed tấn công ns-3: kết quả chạy chế độ B (OOD, chỉ mô tả)

Liên quan #190. Protocol `data/protocols/attack-testbed-ood.v1.json` (commit `a5e546a`, trước mọi lần chạy). Số liệu trong `attack-testbed-results.json`.

## Trạng thái theo protocol: không dùng để kết luận

- **Chưa kiểm độ trung thực.** Không tìm được pcap gốc UNSW-NB15 cỡ nhỏ tải được, nên điều kiện tiên quyết (bộ trích khớp CSV gốc) chưa được kiểm. Theo protocol, kết quả dưới đây chỉ mô tả, không dùng để kết luận về model, chọn ngưỡng hay so benchmark.
- **Chế độ A không khả thi** trên máy thuê kiểu container (thiếu `CAP_NET_ADMIN`, `/dev/net/tun`). Chỉ chạy chế độ B: traffic tấn công và nền sinh bằng ứng dụng ns-3.
- Chế độ B là xấp xỉ: SYN flood là connect-storm mức flow, quét cổng và fuzz HTTP dùng socket app tự viết. Flow tấn công vì vậy chủ yếu là TCP kết thúc bằng RST, không có service. Đây không phải traffic công cụ tấn công thật.

## Cấu hình chạy

- ns-3.42 (module core, network, internet, applications, csma, tap-bridge), seed 42, thời lượng 120 giây, máy CPU thuê 28 core.
- pcap -> Argus 3 (`argus.conf` bật jitter, packet size, TCP perf) + `racluster` + Zeek -> `features.py` (43 feature) -> Event v1.0.0 -> bundle DEC04 baseline seed 42 tại t_R = 0.617296224162088.
- ns-3 từ chối chạy bằng root; trên máy thuê dùng một lần, `remote/bootstrap.sh` bỏ kiểm tra này trong script `ns3` trước khi build. Không ảnh hưởng mô phỏng.

## Hai lỗi phát hiện và sửa trước khi đọc số (giữ cả số cũ)

1. **Gán nhãn:** mục `_comment` đứng đầu `scenario_rules.modeB.json` khớp mọi flow (không có `src`), nên lần chạy từ xa gán **mọi** flow là benign. Sửa: bỏ qua mục không có `scenario`; thêm test hồi quy.
2. **Mã hóa giao thức:** `ra -nn` in số giao thức (6, 17) thay vì tên (tcp, udp) như UNSW-NB15 và bundle. Hệ quả: proto sai category và join service với Zeek thất bại (service luôn `-`). Sửa: đổi số IANA/EtherType sang tên, bỏ bản ghi quản lý `man` của Argus; thêm test.

Cả hai sửa dựa trên định nghĩa (khai báo kịch bản, encoding UNSW), không dựa trên score. Pcap và log Argus/Zeek giữ nguyên; chỉ chạy lại bước dựng Event và chấm điểm (suy luận, không train). Số của từng bước ở mục `runs` trong JSON.

## Kết quả sau sửa (chỉ mô tả)

8.190 flow: 6.972 tấn công, 1.218 nền.

| Kịch bản | Flow | Bị flag | Recall (Wilson 95%) | Score trung vị |
|---|---:|---:|---|---:|
| Quét cổng | 2.050 | 0 | 0 [0; 0,0019] | 0,0001 |
| SYN flood (connect-storm) | 2.883 | 0 | 0 [0; 0,0013] | 0,0002 |
| Fuzz HTTP | 2.031 | 0 | 0 [0; 0,0019] | 0,027 |
| Khác từ máy tấn công | 8 | 0 | 0 | 0,0002 |
| Nền (web, DNS, FTP) | 1.218 | 809 | FPR 66,4% [63,7; 69,0] | 0,81 |

Flow nền bị flag chủ yếu là HTTP (tcp, FIN, http: 413) và DNS (udp, CON, dns: 341). Flow tấn công gần như toàn bộ là tcp RST không service.

## Chẩn đoán TTL (sau khi xem kết quả, không khai báo trước)

Gán cùng một cặp TTL cho mọi flow rồi chấm lại; tỷ lệ flow bị flag:

| TTL gán | Nền | Quét cổng | SYN flood | Fuzz HTTP |
|---|---:|---:|---:|---:|
| Quan sát (64/64 của ns-3) | 66,4% | 0% | 0% | 0% |
| 254/252 | 76,9% | 0,4% | 0,1% | 0% |
| 62/252 | 69,4% | 0,1% | 0% | 0% |
| 31/29 | 0% | 0% | 0% | 0% |

Chỉ cần đổi TTL sang cặp 31/29 là mọi flow nền hết bị flag. Điều này khớp với #160 và #194: model coi "TTL giống máy benign của testbed UNSW" là dấu hiệu benign mạnh. Flow tấn công kiểu chế độ B không bị flag ở bất kỳ TTL nào, nên recall 0 ở đây còn phản ánh khác biệt hình dạng flow (RST ngắn, không service), không chỉ TTL.

## Diễn giải thận trọng

- Kết quả phù hợp với giả thuyết của #190: model dựa nhiều vào đặc điểm testbed UNSW (TTL), nên trên testbed khác nó vừa bỏ sót tấn công vừa báo nhầm nhiều traffic nền.
- Nhưng chưa kiểm độ trung thực, và traffic chế độ B không phải công cụ thật, nên chưa thể tách phần lỗi do model với phần do bộ trích hay do kịch bản.
- Bước tiếp theo có ý nghĩa:
  - kiểm độ trung thực khi có pcap gốc UNSW;
  - chạy chế độ A trên máy có quyền mạng (ví dụ runner CI, cần C duyệt workflow);
  - chấm biến thể không TTL (V3 trong #194) trên cùng testbed bằng protocol mới.

## Chi phí và dữ liệu

- 4 lần thuê máy CPU (một lần kẹt do image sai, hai lần dừng giữa chừng, một lần chạy xong), tổng khoảng $0,08. Mọi máy đã hủy.
- Dữ liệu thô (pcap, log Argus/Zeek, Event, điểm từng flow) lưu ngoài repo trên ổ dữ liệu của nhóm. Report không chứa IP thật hay thông tin máy.
