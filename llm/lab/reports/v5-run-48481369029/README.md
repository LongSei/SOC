# RAG lab, protocol v5: luật profiler v2 và bảng cạnh v2 (CI 48481369029)

- Protocol: `llm/lab/protocol.v5.json`, khai báo trước ở commit `0477b26`. Code ở commit `1cfa4f7`, chạy trong CI
  https://github.com/LongSei/SOC/actions/runs/48481369029 (job xanh, cả 391 test lab đều qua).
- Variant: R9 là gốc. R12 = R9 + luật profiler v2. R13 = R9 + bảng cạnh v2. R14 = R9 + cả hai.
- Cả hai fixture là dev cho v5, vì review đã tính số trên chính hai cửa sổ này: cửa sổ 197 (`data/fixtures/unsw-v2-demo-val`)
  và cửa sổ 142 (`data/fixtures/unsw-v2-confirm-val`). Verdict cao nhất có thể đạt chỉ là "ứng viên (dev)".
- Chi phí: 0 USD. Không gọi LLM, không dùng máy thuê.
- File trong thư mục: `demo-197/` và `confirm-142/` chứa `rag-lab-report.json` và `summary.md` lấy nguyên từ artifact.
  `manifest.json` ghi hash của KB, fixture và file.

## Kết luận

**Không variant nào đạt luật v5, trên cả hai cửa sổ.** Luật profiler v2 làm đúng việc khai báo: F1 đến F4 đều đạt
trên cả hai cửa sổ. Nhưng R12 và R14 làm tụt chỉ số playbook phát hiện/phân tích. R13 làm tụt độ phủ quan sát, và trên
cửa sổ 142 còn tụt recall theo bảng v1. Không có gì được đề xuất áp vào runtime.

Các mức tụt này là tác dụng phụ của cách lab dựng truy vấn và giới hạn đồ thị (phân tích bên dưới). Chúng không cho
thấy luật hay cạnh mới sai. Muốn sửa phải khai báo protocol mới. Chạy lại v5 với luật khác là không được phép.

## Số liệu held-out (so với R9; điểm phần trăm)

Cột "t1" tính chỉ số căn cứ theo bảng cạnh v1, "t2" theo bảng v2, cả hai dùng profile của chính variant. Luật đòi
không chỉ số nào xấu đi quá 5 điểm ở CẢ t1 và t2.

### Cửa sổ 197 (1.000 event, 277 flag, held-out 136 trong đó 6 Normal)

| Variant | Không căn cứ t1/t2 | Recall t1/t2 | Phủ feature | Phủ quan sát t1/t2 | Playbook phát hiện | Normal có technique | p95 ms | Verdict |
|---|---|---|---|---|---|---|---|---|
| R9 | 0/300, 0/300 | 127/127, 127/127 | 66,7% | 57,1%, 49,8% | 85,3% (116/136) | 2/6 | 0,46 | gốc |
| R12 | 0/281, 0/281 | 100%, 100% | 66,7% | 53,2% (-3,8), 51,3% (+1,5) | 44,1% (-41,2) | 2/6 | 0,41 | không đề xuất |
| R13 | 0/300, 0/300 | 100%, 100% | 66,7% | 43,7% (-13,3), 43,7% (-6,1) | 85,3% | 2/6 | 0,45 | không đề xuất |
| R14 | 0/281, 0/281 | 100%, 100% | 66,7% | 49,5% (-7,6), 49,5% (-0,4) | 44,1% (-41,2) | 2/6 | 0,42 | không đề xuất |

### Cửa sổ 142 (1.000 event, 110 flag, held-out 73 trong đó 7 Normal)

| Variant | Không căn cứ t1/t2 | Recall t1/t2 | Phủ feature | Phủ quan sát t1/t2 | Playbook phát hiện | Normal có technique | p95 ms | Verdict |
|---|---|---|---|---|---|---|---|---|
| R9 | 0/113, 3/113 | 58/58, 55/55 | 66,7% | 62,1%, 56,2% | 64,4% (47/73) | 5/7 | 0,42 | gốc |
| R12 | 0/113, 3/113 | 100%, 100% | 66,7% | 66,9% (+4,8), 63,2% (+7,0) | 46,6% (-17,8) | 5/7 | 0,40 | không đề xuất |
| R13 | 0/110, 0/110 | 94,8% (-5,2), 100% | 66,7% | 54,3% (-7,8), 52,7% (-3,5) | 64,4% | 5/7 | 0,42 | không đề xuất |
| R14 | 0/110, 0/110 | 94,8% (-5,2), 100% | 66,7% | 64,9% (+2,8), 62,4% (+6,2) | 46,6% (-17,8) | 5/7 | 0,39 | không đề xuất |

Mẫu số phủ quan sát của R12/R14 nhỏ hơn R9 (637 so với 1.006 ở cửa sổ 197; 242 so với 372 ở cửa sổ 142), vì profile v2
bỏ các quan sát không hợp lệ. Cột ref (profile v1 + bảng v1) có trong `summary.md`. Như đã khai báo, cột này phạt
R12/R14 ở chính những quan sát v2 đã bỏ.

## Tỷ lệ kích hoạt trước/sau (mọi event replay, không dùng nhãn)

| Observation | Cửa sổ 197, v1 -> v2 | Cửa sổ 142, v1 -> v2 |
|---|---|---|
| high_rate_source | 281 -> 23 (258/281 lần bật ở v1 trùng single_packet_probe) | 107 -> 55 (52/107 trùng) |
| http_large_body | 83 -> 9 (trong 96 flow http_activity: 83 -> 9) | 95 -> 4 (trong 106 flow http_activity: 95 -> 4) |
| incomplete_handshake | 260 -> 0 (cả 260 lần bật ở v1 đều không phải tcp) | 62 -> 0 (cả 62 không phải tcp) |
| missing_ftp_http_fields | 884 -> 0 observation, thành 884 cờ chất lượng dữ liệu | 876 -> 0, thành 876 cờ |
| Các quan sát khác | không đổi | không đổi |

- F1-F4 đạt trên cả hai cửa sổ.
- Phát hiện mới: ở cả hai cửa sổ, mọi lần bật `incomplete_handshake` ở v1 đều rơi vào flow không phải tcp. Như vậy trên hai
  cửa sổ này, quan sát đó ở v1 không mô tả bắt tay TCP nào cả.
- Ngưỡng `http_large_body` v2 là res_bdy_len > 50.996 (p90 của dbytes trên train). Đây là proxy tất định, không phải
  quantile có điều kiện của res_bdy_len (giới hạn ghi trong protocol).

## Vì sao các variant không đạt (phân tích sau khi chạy, không đổi verdict)

1. **R12/R14 tụt playbook phát hiện/phân tích.** Truy vấn ô response ghép từ khóa kỹ thuật của các quan sát
   (`llm/lab/queries.py`, `OBSERVATION_TECHNIQUE_TERMS`). Khi profile v2 bỏ `high_rate_source` và
   `incomplete_handshake`, truy vấn đổi theo. Thẻ NIST `p40-1` (RS.MI, có gắn phase detection_analysis) bị thay bằng
   `p41-1` (RS.MI-02, chỉ có containment/eradication). Ở cửa sổ 197 held-out, R9 có `p40-1` ở 107/136 event, R12 chỉ
   còn 51/136. Chỉ số L04 vì vậy phụ thuộc vào việc quan sát nào bật, kể cả khi quan sát đó bật sai.
2. **R13 tụt độ phủ quan sát.** Graph expansion chỉ thêm `graph_max = 2` technique, xếp theo số quan sát trỏ tới. Bảng
   v2 bỏ các cạnh moderate tới T1498/T1499, nên T1499 chỉ còn một cạnh (repeated_dst_connections). T1498.001 cũng chỉ có
   một. Cả hai đều thua T1595, vốn có hai cạnh (single_packet_probe, no_response). Ở cửa sổ 197 held-out, R9 thêm T1499
   cho 63 event, R13 chỉ 2. Các quan sát repeated_dst_connections, high_rate_source, repeated_service_connections vì vậy
   mất card giải thích.
3. **R13 tụt recall theo bảng v1 ở cửa sổ 142 (-5,2 điểm).** Có 3 event mà quan sát duy nhất có cạnh ở v1 là
   `ftp_activity` (1 event) hoặc `large_upload` (2 event). Bảng v2 đã chuyển hai quan sát này sang unmapped. Theo bảng v1
   các event này đủ điều kiện, nhưng R13 để trống ô technique. Theo bảng v2, recall vẫn 100%. Đây đúng là hệ quả của việc
   bỏ cạnh. Luật v5 cố ý bắt kiểm cả hai bảng, nên kết quả ghi là không đạt.
4. Không variant nào làm tăng card không căn cứ, hay technique trên flow Normal bị flag nhầm. Latency p95 dưới 0,5 ms.
   Ở cửa sổ 142, R9 có 3/113 card không căn cứ theo bảng v2: đó là T1210 và T1570, được thêm qua cạnh v1 của
   `ftp_activity` và `large_upload`.

Hướng sửa có thể khai báo trong protocol mới, sẽ là thí nghiệm khác:
- Graph expansion lấy ít nhất một technique cho mỗi quan sát có cạnh, thay cho cách đếm top-2.
- Ô response luôn giữ một thẻ playbook detection_analysis, không phụ thuộc truy vấn.
- Chạy trên cửa sổ validation mới.

## Cạnh đã đổi (bảng v2, `llm/lab/kb/observation_techniques.v2.json`)

Mỗi trang đều đã được đối chiếu ngày 2026-12-10, và đối chiếu thêm với bundle STIX 20.1 đã ghim. Trong bundle,
T1498.001 và T1499.002 vẫn còn hiệu lực.

- `high_rate_source`: bỏ T1498 (moderate) và T1499 (weak). Thêm T1498.001 Direct Network Flood (weak),
  https://attack.mitre.org/techniques/T1498/001/ ("directly sending a high-volume of network traffic to a target").
- `repeated_service_connections`: bỏ T1499 (moderate) và T1498 (weak). Thêm T1499.002 Service Exhaustion Flood (weak),
  https://attack.mitre.org/techniques/T1499/002/ (flood dịch vụ mạng như DNS/web bằng request).
- `fanout_same_source`: hạ T1046 (https://attack.mitre.org/techniques/T1046/) và T1595.001
  (https://attack.mitre.org/techniques/T1595/001/) từ moderate xuống weak. Lý do: ct_src_* không đếm số đích khác nhau.
- Chuyển sang unmapped:
  - `same_ip_port`: trang T1499 (https://attack.mitre.org/techniques/T1499/) không nhắc land attack hay gói trùng địa
    chỉ/cổng.
  - `ftp_activity`: T1210 (https://attack.mitre.org/techniques/T1210/) thuộc tactic Lateral Movement và không nhắc FTP.
  - `large_upload`: T1570 (https://attack.mitre.org/techniques/T1570/) là chuyển công cụ giữa các máy trong môi trường
    đã bị xâm nhập. Nó được nhận ra qua ngữ cảnh host, không qua số byte của flow.
- Giữ nguyên:
  - single_packet_probe/no_response -> T1046, T1595 (https://attack.mitre.org/techniques/T1595/);
  - incomplete_handshake -> T1046 weak;
  - repeated_dst_connections -> T1499 weak;
  - http_activity/http_large_body -> T1190 weak (https://attack.mitre.org/techniques/T1190/);
  - ttl_anomaly vẫn unmapped.

## Thẻ feature v2

Đã cài sau cờ `python -m llm.lab.kb.build --feature-cards v2`, mặc định tắt và chưa bật trong v5.
- Chín thẻ có câu "all nine deciles" được đổi thành "at least 80% of train rows with a value equal X".
- Thẻ sload/dload có thêm câu nói rõ chiều: nguồn->đích hoặc đích->nguồn, đơn vị bit/giây. Thẻ sload lưu ý giá trị cực
  lớn khi dur gần 0.

Text đã kiểm bằng test và bằng bản dựng local từ nguồn ghim. Bật thẻ v2 làm đổi BM25 của mọi variant, nên cần
protocol riêng.

## Giới hạn

- Cả hai cửa sổ đều là dev. Event Normal bị flag nhầm ở held-out rất ít (6 và 7).
- Chỉ số căn cứ dựa trên bảng do dự án khai báo; chưa có người chấm độc lập (kappa).
- Phân tích nguyên nhân ở trên làm sau khi chạy, từ `retrievals.jsonl` (hash trong `manifest.json`). Nó không đổi
  verdict.
