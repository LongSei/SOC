# v1.0.0-A: kênh drift TTL không cần nhãn cho monitor (khóa trên V_A, kiểm trên V_B)

Protocol `data/protocols/ttl-drift.v1.json` được commit và push (commit `448d4a1`) trước khi chạy. Lần chạy trên máy
thuê dùng đúng commit đó. Dataset v2 dựng lại từ raw khớp 12/12 hash (`rebuild-hash-check.json`). 27 test của module
và của v3 chạy trên máy thuê đều qua (`run-log.txt`). Không đọc nhãn, không dùng test.

## Vì sao cần
- Vòng review 5 (3/3) giữ DEC04 cho v1.0.0, nhưng yêu cầu monitor có trigger drift TTL không cần nhãn.
- Lý do (#158, V_B): DEC04 có recall 99,84% khi không nhiễu, còn 79,41% khi dịch hop -1, và 0,22% khi TTL đặt về
  31/29/0.

## Kênh `ttl_drift`
Mỗi cửa sổ 250 event có sáu đặc trưng, không đọc nhãn:

| Đặc trưng | Ý nghĩa | Chiều alarm |
|---|---|---|
| `hi_ttl_share` | tỷ lệ `sttl` thuộc {62, 63, 254, 255} | thấp |
| `oos_triple` | tỷ lệ bộ (`sttl`, `dttl`, `ct_state_ttl`) ngoài support train (khóa xuất hiện >= 10 lần trong train) | cao |
| `oos_state_triple` | như trên nhưng khóa có thêm `state`. Đặc trưng **thêm** ngoài danh sách của vòng review | cao |
| `psi_sttl`, `psi_dttl` | PSI so với reference đầu run (500 event not_flagged, như v3) | cao |
| `flagged_in_support` | trong event flagged (cần >= 10), tỷ lệ có bộ TTL thuộc support train | thấp |

- **Support train:** 1.647.531 dòng. Có 32 bộ TTL và 55 bộ state+TTL thuộc support, phủ 99,997% dòng train
  (`ttl-support.v1.json`).
- **Model chấm trạng thái** (cho `flagged_in_support` và reference): phân giải như v3. Trên base này là `ml/bundle`
  (`v0.2.0_f2_optimized`, ngưỡng 0,85), chưa phải DEC04.

## Ngưỡng khóa trên V_A (`thresholds.ttl.v1.json`)
Luật biên khai báo trước:
- chiều cao: ngưỡng >= max(sàn; 1,5 x cực trị null V_A) và lớn hơn cực trị;
- chiều thấp: dưới cực trị với biên.

Dữ liệu khóa ngưỡng: 264 cửa sổ null liên tiếp của V_A (66 run).

| Đặc trưng | Cực trị null V_A | Ngưỡng |
|---|---:|---:|
| `hi_ttl_share` | min 0 | **tắt** |
| `oos_triple` | max 0 | >= 0,02 |
| `oos_state_triple` | max 0,004 | >= 0,02 |
| `psi_sttl` | max 0,081 | >= 0,5 |
| `psi_dttl` | max 1,164 | >= 1,75 |
| `flagged_in_support` | min 1,0 (149 cửa sổ có >= 10 flagged) | <= 0,75 |

`hi_ttl_share` bị tắt theo luật: null V_A đã có cửa sổ không chứa flow nào có `sttl` cao. Đó là cửa sổ chỉ có traffic
bình thường, nên đặc trưng này không tách được nhiễu khỏi null.

## Kết quả trên V_B
V_B có 264 cửa sổ null (66 run, 33 mỗi đợt). Mỗi nhiễu áp lên đúng 264 cửa sổ đó, reference giữ nguyên.

| Điều kiện khai báo trước | Kết quả | Đạt |
|---|---|---|
| T1: dịch hop -1, toàn cửa sổ, phát hiện >= 95% | **100% (264/264)**, Wilson 95% [98,57%; 100%] | đạt |
| T2: TTL benign 31/29/0, toàn cửa sổ, phát hiện >= 95% | **44,7% (118/264)**, Wilson [38,8%; 50,7%], bootstrap cụm run [34,5%; 55,3%] | **không đạt** |
| T3: báo động giả trên null V_B <= 1% | **0% (0/264)**, Wilson [0%; 1,43%], bootstrap cụm run [0%; 0%] | đạt (ước lượng điểm) |

T3 đạt theo ước lượng điểm như luật khai báo. Với 264 cửa sổ, cận trên Wilson là 1,43%, nên chưa chứng minh được
báo động giả dưới 1% ở mức tin cậy 95%.

### Độ nhạy khi chỉ một phần flow bị đổi (mô tả)
Tỷ lệ cửa sổ có ttl_drift alarm trên V_B, mỗi ô là k/264:

| Nhiễu | 100% flow | 50% flow | 20% flow | Kênh v3 (drift/any), 20% flow |
|---|---:|---:|---:|---:|
| hop -1 | 100% | 100% | 100% | 0,8% (2/264) |
| hop -2 | 100% | 100% | 100% | 0,8% |
| hop -5 | 100% | 100% | 100% | 0,8% |
| hop +1 | 65,5% | 58,0% | 41,7% | 0,8% |
| TTL benign 31/29/0 | 44,7% | 36,7% | 17,4% | 0,8% |

- **Dịch hop âm:** ở mọi mức đều bị bắt bởi `oos_triple` và `oos_state_triple` (264/264). Ví dụ 31/29 thành 30/28 là
  bộ chưa từng thấy trong train. `psi_sttl` bắt 226-229/264 cửa sổ ở mức 20%.
- **So với kênh drift v3** (40 feature, ngưỡng 2,35): v3 cũng bắt hop -1 khi đổi toàn cửa sổ (264/264), nhưng chỉ bắt
  69-72% ở mức 50% và 0,8% ở mức 20% (bằng mức báo động giả của nó). Ở mức đổi một phần, kênh TTL riêng là thứ duy nhất
  báo.
- **Hop +1** chỉ bắt được một phần (65,5% ở mức 100%), gần như toàn bộ ở P2 (132/132 cửa sổ P2, 41/132 cửa sổ P1).
  Lý do: 31 thành 32 và 29 thành 30 vẫn còn trong support train (ví dụ bộ `32|29|0` có 873 dòng), và bin PSI của
  reference không tách 31 với 32. Theo #158, DEC04 gần như không mất recall khi dịch +1 (99,66%).
- **TTL benign** chỉ được bắt qua đặc trưng thêm `oos_state_triple`, ví dụ flow INT không có phản hồi mà lại mang
  `dttl` 29. Theo đợt: P1 11,4% (15/132), P2 78,0% (103/132). Nếu chỉ dùng năm đặc trưng trong danh sách vòng review
  thì còn 1,5% (4/264).

### Null khác (mô tả)
- **Null V_A:** 0/264 theo cách dựng.
- **Null train:** 800 cửa sổ (200 run, mật độ 80%), alarm 0,5% (4/800). Cả 4 cửa sổ ở P2, do `psi_sttl`/`psi_dttl`.
- **Kênh v3 trên cùng null V_B:** 2/264, khớp #153.

## Diễn giải
- **Đổi định tuyến / thêm hop (TTL giảm):** được phát hiện ở mọi cửa sổ V_B, kể cả khi chỉ 20% flow bị đổi, và không
  có báo động giả nào trên null V_B. Đây đúng là kiểu dịch làm DEC04 mất khoảng 20 điểm recall.
- **TTL đặt về giá trị benign:** không đạt T2. Đây là giới hạn cấu trúc, không phải do ngưỡng:
  - flow benign trong testbed gần như toàn bộ là 31/29/0, attack chỉ khoảng 5% flow;
  - một cửa sổ mà mọi flow mang TTL benign trông giống hệt một cửa sổ chỉ có traffic bình thường; null có rất nhiều
    cửa sổ như vậy (vì thế `hi_ttl_share` bị tắt);
  - kênh chỉ bắt được khi TTL mới mâu thuẫn với `state` (`oos_state_triple`).

  Vì vậy kênh theo quần thể **không bảo vệ được trước kẻ tấn công giả mạo TTL kiểu Normal**, dù là toàn cửa sổ hay
  từng flow. Điều này khớp với câu đã ghi trong model card (#158): monitor bắt đổi định tuyến, không bắt giả mạo TTL.
- **Không chỉnh ngưỡng hay đặc trưng sau khi đã thấy V_B.** Muốn thử dấu hiệu khác cho TTL benign phải khai báo protocol
  mới. Ví dụ: tỷ lệ flagged sụp so với đầu run, hay luật nhất quán `ct_state_ttl` theo (`state`, `sttl`, `dttl`) của
  train. Cả hai có thể báo động giả khi traffic thật sự yên.

## Tích hợp
- `evaluation/monitor_live.py`: khi có `thresholds.ttl.v1.json` và `ttl-support.v1.json`, mỗi cửa sổ có thêm khối
  `ttl_drift` (`alarm`, `features`, `values`, `insufficient`, `flagged_events`). Event flagged là event có alert từ
  prediction thành công (trạng thái `brief_*` hoặc `internal_error`). Trường v2, khối `v3` và A1-A4 không đổi; test so
  báo cáo có và không có kênh TTL ngoài khối `ttl_drift` thì giống hệt.
- **Run mô tả `ttl_shift` trong CI:** bản sao cohort control, `sttl`/`dttl` -1 từ event index 1000. Kết quả CI ghi ở
  mục dưới.
- `evaluation/online_pipeline.py`: mỗi cohort có `ttl_drift` (reference 500 event not_flagged theo prediction được phục
  vụ). Chỉ mô tả, không vào acceptance v1.
- Runbook chế độ suy giảm: `RUNBOOK-degraded-mode.md`.

## Kết quả CI (mô tả)
Workflow `online-monitor`, run 48497719261 trên commit `a9c60df` (có ngưỡng), success. Cohort CI lấy từ validation trộn
V_A và V_B, nên số này không độc lập với bước khóa ngưỡng.

- **A1-A4 của v2:** vẫn đạt. Khối `v3` không đổi: control 0/5 alarm; shift báo 3/3 cửa sổ sau điểm chuyển qua
  capture_trace.
- **`ttl_drift` trên control:** 0/5 cửa sổ alarm. Trên shift (bytes/FTP-HTTP, không đổi TTL): 0/5.
- **Run `ttl_shift`** (control, `sttl`/`dttl` -1 từ event 1000):
  - cửa sổ trước điểm chuyển: 0/1;
  - cửa sổ giáp điểm chuyển (event 818-1067, 68/250 flow đã dịch): 1/1, qua `oos_triple` 0,272;
  - 3/3 cửa sổ sau điểm chuyển: alarm.
  - Kênh drift v3 trên cùng run chỉ báo 3 cửa sổ sau điểm chuyển, không báo cửa sổ giáp (max PSI drift 0,94 < 2,35).
- **`online_pipeline`:** cohort demo và shifted chỉ có 1.000 event; reference đóng ở event 755-762 nên không còn đủ 250
  event cho một cửa sổ. Khối `ttl_drift` có `reference_ready` true nhưng 0 cửa sổ.

## Giới hạn
- **Theo quần thể:** không bắt được giả mạo TTL ở từng flow hay ở phần nhỏ flow, và không bắt được TTL benign đặt
  toàn cửa sổ (T2).
- **Testbed:** support và hằng số TTL lấy từ testbed UNSW-NB15. Mạng thật cần dựng support từ traffic của chính nó và
  hiệu chỉnh lại.
- **Phụ thuộc model và reference:** `flagged_in_support` và reference dùng `ml/bundle`. Khi #132 đưa DEC04 lên
  production cần chạy lại theo protocol mới. `psi_*` không thấy dịch đã có trước khi reference đóng.
- **Mẫu số:** cửa sổ cùng run dùng chung reference, nên khoảng Wilson có thể hẹp hơn thực tế; có báo kèm bootstrap cụm
  run.
- **Null:** null liên tiếp chỉ có mật độ 5% luồng gốc, như v3.
- **Lưới chọn trước:** nhiễu hop chỉ dịch `sttl`/`dttl`, giữ nguyên `ct_state_ttl` và `state` như nhánh chính của #158.

## Tệp
- `thresholds.ttl.v1.json`: ngưỡng đã khóa; monitor đọc file này.
- `ttl-support.v1.json`: đếm khóa TTL trên train.
- `ttl-drift-report.json`: toàn bộ số theo tập, nhiễu, mức, đặc trưng, đợt; kèm kênh v3 trên cùng cửa sổ.
- `null-windows.csv`: từng cửa sổ null V_A/V_B.
- `summary.md`: bảng tự sinh.
- `run-log.txt`, `rebuild-hash-check.json`: nhật ký máy thuê.

Chi phí máy thuê: 1 instance 0,0603 USD/giờ trong khoảng 18 phút (07:21-07:39 UTC), ước tính 0,02 USD. Instance đã
hủy.
