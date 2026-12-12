# Testbed tấn công ns-3 cho kiểm thử OOD (vùng A)

Mục tiêu: kiểm model có học "tấn công" hay chỉ học đặc điểm của testbed
UNSW-NB15, bằng một testbed tách biệt hoàn toàn (TTL, IP, nhịp traffic khác).
Kết quả **chỉ dùng làm tập test OOD**: không train, không chọn ngưỡng, không
thay benchmark cuối. Liên quan issue #190.

Protocol khai báo trước: `data/protocols/attack-testbed-ood.v1.json` (commit
TRƯỚC khi chạy).

## Kiến trúc

```
                 ns-3 (seed cố định, topology 10.77.1.0/24)
   ┌───────────────────────────────────────────────────────────┐
   │ Chế độ A: TapBridge -> namespace thật, công cụ tấn công thật │  (cần quyền)
   │ Chế độ B: ứng dụng ns-3 sinh traffic tấn công + nền          │  (không cần quyền)
   └───────────────────────────────┬───────────────────────────┘
                                   │ pcap
                                   ▼
            pcap_to_features.sh  (Argus + Zeek)
                                   │ argus.csv + conn/http/ftp.log
                                   ▼
            features.py  ->  43 feature đúng encoding bundle DEC04
                                   │
                                   ▼
            build_events.py  ->  Event JSONL (contract v1.0.0, KHÔNG nhãn)
                                 +  ground_truth.jsonl (nhãn kịch bản, RIÊNG)
                                   │
                                   ▼
            score_events.py  ->  chấm bằng bundle DEC04 tại t_R
                                 recall theo kịch bản, FPR nền, phân bố score
```

Tách biệt bắt buộc: nhãn kịch bản, IP, thời gian nguồn **không bao giờ** vào
Event. Chúng ở `ground_truth.jsonl`, nối theo `event_id`.

## Hai chế độ và yêu cầu quyền

### Chế độ A (thực tế hơn)  - `scenarios/attack_testbed_modeA_tap.cc`
- ns-3 3.42 real-time scheduler + TapBridge nối container/namespace thật.
- Công cụ: `nmap` (quét), `hping3` (SYN flood), `slowhttptest`/`slowloris`
  (DoS chậm), `http_fuzzer.py` (fuzz HTTP); traffic nền web/DNS/FTP.
- **Cần `CAP_NET_ADMIN` và `/dev/net/tun`.** Khả thi trên runner GitHub Actions
  ubuntu (sudo/docker) và VM đầy đủ; thường KHÔNG khả thi trên container máy
  thuê hạn chế quyền. `run_remote.sh` tự dò quyền; thiếu thì ghi "không khả thi
  trên máy này" và dùng chế độ B.
- Tạo namespace/veth/tap do script hệ điều hành ngoài làm (`attacks/`), vì phụ
  thuộc máy chạy.

### Chế độ B (không cần quyền)  - `scenarios/attack_testbed_modeB.cc`
- Traffic tấn công + nền sinh bằng ứng dụng ns-3 (socket app): quét cổng,
  SYN-flood kiểu connect-storm, HTTP-like/fuzz; xuất pcap từ ns-3.
- Không cần NET_ADMIN/tun; chạy được trên container và CI.
- Khác biệt cần ghi rõ: SYN-flood chế độ B là connect-storm ở mức flow (không
  raw socket), tạo nhiều bản ghi trạng thái tới cùng `(dstip, dsport)`; không
  phải SYN flood nửa-mở thật như chế độ A.

### Guard (bắt buộc cho mọi script tấn công)  - `guard.py`
Mọi công cụ/ứng dụng tấn công từ chối đích ngoài subnet testbed khai báo (mặc
định `10.77.0.0/16`) và ngoài dải riêng. Dùng:

```sh
python -m simulator.attack_testbed.guard --cidr 10.77.1.0/24 10.77.1.2
```

Exit 0 nếu được phép, 2 nếu bị từ chối. Có unit test (`tests/.../test_guard.py`).
Đây là kiểm thử bảo mật trong mạng cô lập của chính nhóm.

## Bảng ánh xạ 43 feature

| Feature | Nguồn | Ghi chú |
|---|---|---|
| dur, sbytes, dbytes, sttl, dttl, sloss, dloss, sload, dload, spkts, dpkts, smeansz, dmeansz, sjit, djit, sintpkt, dintpkt, tcprtt, synack, ackdat | Argus (`ra`) | Trường flow trực tiếp của Argus, trùng tên nhãn ra |
| swin, dwin | Argus (`ra`), kẹp về [0, 255] | Argus in cửa sổ đã nhân window scale (65535<<2 = 262140); UNSW giữ trong [0, 255] (TCP gần như luôn 255). Luật kẹp suy từ phân phối, UNSW không công bố |
| stcpb, dtcpb | Argus (`ra`) trên pcap đã hậu xử lý ISN | ns-3 luôn dùng ISN 0; `pcap_isn.py` cộng offset cố định theo hướng (suy từ seed) vào seq/ack/SACK trước khi trích |
| proto, state | Argus | proto lowercase; state uppercase (unknown để OrdinalEncoder xử lý) |
| sport, dsport | Argus + parse repo | Parse cổng: `-1` sentinel, hex `0x`, ngoài dải -> `-1` |
| service | Zeek `conn.log` | lowercase; `-` nếu rỗng; khớp vocab bundle; giữ service khác `-` đầu tiên của 5-tuple (mảnh Zeek muộn không ghi đè) |
| trans_depth, res_bdy_len, ct_flw_http_mthd | Zeek `http.log` | trans_depth = max, res_bdy_len = tổng, ct_flw_http_mthd = số request GET/POST...; null nếu không có http |
| is_ftp_login, ct_ftp_cmd | Zeek `ftp.log` | is_ftp_login=1 nếu có user+password; ct_ftp_cmd = số command; null nếu không có ftp |
| is_sm_ips_ports | Tính | 1 nếu srcip==dstip và sport==dsport (testbed thường 0) |
| ct_srv_src, ct_srv_dst, ct_dst_ltm, ct_src_ltm, ct_src_dport_ltm, ct_dst_sport_ltm, ct_dst_src_ltm | Tính trên 100 kết nối gần nhất | **Khó tái tạo**: cửa sổ 100 bản ghi theo stime; khớp mô tả UNSW nhưng luật cửa sổ không công bố chính xác. Thử trên raw UNSW: luật này khớp đúng trung bình 39% (file 1) và 24% (file 3); cấu hình tốt nhất trong họ 52 luật khai báo trước chỉ đạt 26% trên file kiểm, nên giữ luật và ghi "không tái tạo được" (fidelity v1) |
| ct_state_ttl | Bảng tra (tùy chọn) từ TRAIN | **Khó tái tạo nhất**: UNSW không công bố luật tính; không có bảng tra thì trả 0 và đếm miss |

Nhóm "khó tái tạo" được fidelity báo riêng, không chặn verdict lõi nhưng phải
ghi vào report. Định nghĩa gốc: `NUSW-NB15_features.csv` của dataset.

## Kiểm độ trung thực (điều kiện tiên quyết)  - `fidelity/check_fidelity.py`

Trước khi tin số detection: chạy Argus+Zeek+features.py trên một phần pcap gốc
UNSW-NB15, join với CSV gốc theo `srcip/sport/dstip/dsport/stime` (dung sai
stime 1.0s), đo sai lệch từng feature. Ngưỡng (khai báo ở protocol): feature lõi
khớp (rel_tol 1e-6) trên >= 90% flow, >= 20 flow khớp. Không đạt thì DỪNG, không
công bố số detection như kết luận về model.

```sh
python -m simulator.attack_testbed.fidelity.check_fidelity \
  --argus ref/argus.csv --conn ref/conn.log --http ref/http.log --ftp ref/ftp.log \
  --reference-csv unsw_original_with_header.csv --output fidelity-report.json
```

## Kiểm độ trung thực trên chính testbed (protocol fidelity v1)

Protocol `data/protocols/attack-testbed-fidelity.v1.json`. Không có pcap gốc
UNSW nên so phân phối đặc trưng testbed với train-reference đóng băng của online
monitor và kiểm riêng từng nghi phạm:

```sh
python -m simulator.attack_testbed.fidelity.testbed_fidelity \
  --replay events/runtime/replay.jsonl --ground-truth events/ground_truth.jsonl \
  --reference evaluation/reports/v1.0.0-A-online-monitor/reference/train-reference.json \
  --argus features/argus.csv --conn features/conn.log --output fidelity.json
# Thử họ luật ct_* trên raw UNSW (không đọc nhãn):
python -m simulator.attack_testbed.fidelity.ct_rule_search \
  --select-csv UNSW-NB15_1.csv --check-csv UNSW-NB15_3.csv --output ct-rule-search.json
```

Tham số testbed đã chỉnh theo protocol này: Delay CSMA 2 ms -> 100 us
(`--csmaDelayUs`, kênh CSMA ns-3 bận cả thời gian lan truyền nên 2 ms làm kênh
bão hòa khi tấn công) và hậu xử lý ISN (`ISN_SEED`, mặc định bằng `SEED`; `off`
để tắt). Kết quả: `evaluation/reports/v1.0.0-A-attack-testbed-fidelity/`.

## Cách chạy (trên máy thuê/CI, KHÔNG chạy trên laptop)

```sh
# 0) chuẩn bị: giải nén ns-3.42, cài argus-client, zeek, venv Python
export NS3_DIR=/path/ns-allinone-3.42/ns-3.42
export BUNDLE=ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42
# fidelity tùy chọn:
export REF_PCAP=/path/unsw_small.pcap REF_CSV=/path/unsw_small.csv

bash simulator/attack_testbed/run_remote.sh
```

`run_remote.sh`: dò quyền chế độ A -> build ns-3 -> chạy chế độ B -> trích
feature -> fidelity (nếu có ref) -> dựng Event + ground truth -> chấm bằng bundle
DEC04. Output ở `ns3-testbed-work/`.

CI đề xuất: `ci/attack-testbed.yml.proposed` (chỉ `workflow_dispatch`). Chưa đặt
vào `.github/workflows/` vì đó là vùng C; cần C duyệt để chuyển vào.

## Giới hạn

- **Ngoài phạm vi: Exploits, Backdoor, Shellcode, Worms.** Các họ này cần lỗ
  hổng/payload khai thác thật; testbed này chỉ sinh traffic quét/DoS/fuzz/nền
  trong mạng cô lập. Ghi là giới hạn, không thay bằng nhãn giả.
- Feature khó tái tạo (bảng trên) có thể lệch so với UNSW gốc; fidelity định
  lượng và report nêu rõ.
- SYN-flood chế độ B không phải SYN flood nửa-mở thật (xem trên).
- Chỉ test OOD. Kết quả xấu hoặc dừng sớm vẫn lưu report và nêu giới hạn.
