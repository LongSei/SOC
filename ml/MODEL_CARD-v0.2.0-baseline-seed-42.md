# Model card: `v0.2.0-baseline-seed-42` (bundle DEC04 seed 42, chế độ binary-review)

Trạng thái: bản nháp cho B (owner `ml/`) review. A soạn thay theo quyết định vòng review 4 (K3 + K4). Card này mô tả
model đã có; không đổi trọng số, feature list, ngưỡng hay policy. Số liệu trích từ các file nguồn ghi ở từng mục; số
nào chưa đánh giá thì ghi chưa đánh giá.

## 1. Định danh

| Mục | Giá trị |
|---|---|
| model_version | `v0.2.0-baseline-seed-42` |
| preprocessing_version | `preproc-v0.2.0-paired-train-only` |
| Bundle | `ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42` |
| manifest.json sha256 | `0a74d868dcfa5868e17002a42f617b1c315daf635c202caca99a2144e1a43efa` |
| model.joblib sha256 | `9bb2a0b4fb89d7f0b5b313a01ae69289c6b9493434cf30025ccd1ac6866723bf` |
| Thuật toán | `sklearn.ensemble.HistGradientBoostingClassifier` (scikit-learn 1.9.1), 100 vòng (`n_iter_` = `max_iter` = 100), `learning_rate` 0,1, `max_leaf_nodes` 31, `min_samples_leaf` 20, `class_weight` balanced, `early_stopping` auto, `categorical_features` from_dtype, `random_state` 42 |
| Đầu ra | `predict_proba` lớp 1 (score), alert khi score >= t_R |
| Ngưỡng phục vụ | t_R = `0.617296224162088` (DEC04, `docs/decisions.yaml`, locked) |
| Chế độ | binary-review: score >= t_R thì "Review", dưới t_R thì "Not flagged". Tầng High (t_H) tắt |

Ghi chú byte: trên `main`, `metadata.json` và `training_receipt.json` của bundle bị chuẩn hóa LF nên lệch sha256 trong
`manifest.json` và adapter từ chối load. #116 trả lại bản đúng byte. Công cụ đánh giá trong repo chỉ khôi phục CRLF trên
bản sao khi hash sau khôi phục khớp đúng manifest (đã khớp cả hai file).

## 2. Mục đích và phạm vi dùng

- Dùng cho: xếp và lọc flow mạng dạng UNSW-NB15 (43 feature) để analyst SOC xem lại. Alert được lưu và xem được trước
  khi có brief LLM; LLM không đổi prediction hay priority và không thực thi remediation.
- Không dùng cho:
  - kết luận một flow là xâm nhập đã xác nhận;
  - tự động chặn, cách ly hay xử lý;
  - phân loại họ tấn công (model là nhị phân);
  - triển khai trên mạng khác testbed UNSW-NB15 mà chưa đánh giá lại (mục 7).
- "Not flagged" không chứng minh flow an toàn.

## 3. Dữ liệu

- UNSW-NB15 v2 của A (DEC01): dedup chính xác trên 49 cột; chia nhóm theo vector 43 feature, phân tầng, seed 42,
  80/10/10. Không có nhóm feature chung giữa train và validation
  (`data/reports/unsw-nb15-dataset-v2/verification.json`). Manifest sau chuẩn hóa LF:
  `78773e43e613f64b27c9e4515326aa36f507f9fbe8946dde600f58d59f66b0c3` (`docs/decisions.yaml`). Manifest của bundle
  ghi `92249537...` từ lúc train; khác biệt lịch sử này đã ghi trong DEC04.
- Số dòng: train 1.647.531 (Normal 1.567.817); validation 205.941, chia V_A 103.124 / V_B 102.817 theo
  sha256(record_id) mod 2; test 205.942 (chỉ dùng một lần ở v0.5.0).
- Hai đợt ghi của cùng testbed: P1 (22-23/01/2015) và P2 (17-18/02/2015). V_B: P1 51.104 dòng (714 attack), P2
  51.713 dòng (4.303 attack).
- Nhãn `label` và `attack_cat` chỉ dùng làm y khi train và trong evaluator; không là feature.

## 4. Feature và tiền xử lý

43 feature, đúng thứ tự trong `manifest.json` của bundle:

- Định danh dịch vụ và cổng: `sport`, `dsport`, `proto`, `state`, `service`.
- Khối lượng và thời gian: `dur`, `sbytes`, `dbytes`, `sloss`, `dloss`, `sload`, `dload`, `spkts`, `dpkts`, `smeansz`,
  `dmeansz`, `sjit`, `djit`, `sintpkt`, `dintpkt`, `tcprtt`, `synack`, `ackdat`.
- TCP: `swin`, `dwin`, `stcpb`, `dtcpb`.
- TTL: `sttl`, `dttl`, `ct_state_ttl`.
- Nội dung ứng dụng: `trans_depth`, `res_bdy_len`, `ct_flw_http_mthd`, `is_ftp_login`, `ct_ftp_cmd`.
- Đếm theo cửa sổ kết nối: `is_sm_ips_ports`, `ct_srv_src`, `ct_srv_dst`, `ct_dst_ltm`, `ct_src_ltm`,
  `ct_src_dport_ltm`, `ct_dst_sport_ltm`, `ct_dst_src_ltm`.

Tiền xử lý (kiểm từ `preprocessor.joblib` của bundle và `ml/preprocess.py`, `ml/features.py`):

- Preprocessor đời cũ: chỉ lưu `forbidden_columns` (`srcip`, `dstip`, `stime`, `ltime`, `label`, `attack_cat`) và
  `fill_values`. `fill_values` bằng 0 cho cả 43 cột; `fit` không học thống kê nào từ dữ liệu.
- Lúc transform, `ml/preprocess.py` đi nhánh tương thích cho preprocessor cũ: chuẩn hóa `sport`/`dsport` (`-` thành -1,
  hex được đọc, ngoài 0-65535 thành -1), rồi điền mọi ô trống bằng 0. `ml/features.py` ép `proto`, `state`, `service`
  sang kiểu category. Bundle không lưu vocabulary category cố định; ảnh hưởng của giá trị category chưa thấy khi train
  chưa được kiểm riêng.

### Luật "trống = 0" cho 3 cột FTP/HTTP (K4)

- Cột: `is_ftp_login`, `ct_ftp_cmd`, `ct_flw_http_mthd`.
- Luật: ô trống được hiểu là 0, tức "không áp dụng / không có lệnh". Bundle hiện đã làm đúng như vậy vì preprocessor
  điền 0 cho mọi ô trống. Đây không phải median tình cờ bằng 0: preprocessor đời cũ điền hằng số 0 cho mọi cột.
- Cơ sở dữ liệu (#115, `evaluation/reports/v1.0.0-A-missingness-encoding/README.md`):
  - P1 ghi 0 và không có ô trống.
  - P2 để trống và không có giá trị 0: `ct_flw_http_mthd` trống 92,8% ở P2 so với 0 ở 90,8% dòng P1; hai cột FTP
    trống 98,4% so với 0 ở 98,1%. Nghĩa là P2 đổi cách ghi từ 0 sang trống.
  - Phần giá trị dương cũng lệch giữa hai đợt (PSI 0,03-0,69), nên không phải mọi lệch phân phối đều do mã hóa.
  - `is_ftp_login` ở P2 có giá trị 2 và 4 (cột lẽ ra nhị phân). Bundle không kẹp về 0/1.
- Ablation #156: thêm cờ trống (`ftp_http_flag`) hoặc bỏ hẳn 3 cột (`ftp_http_drop`) đều `no_material_change` trên V_B
  và trong phần temporal.
- Yêu cầu cho mọi bundle sau: ghi luật này tường minh trong preprocessing. Preprocessor đời mới (`ml/preprocess.py`,
  format 2) điền median train cho cột số; với 3 cột này median train là 0 nên kết quả trùng, nhưng là trùng nhờ dữ liệu
  chứ không nhờ luật.

## 5. Ngưỡng

- t_R = `0.617296224162088`.
  - Luật DEC04: với mỗi seed 42/43/44, lấy ngưỡng lớn nhất giữ recall >= 99,8% trên V_A. t_R = nhỏ nhất qua 3 seed
    (seed 43 quyết định). Xác nhận recall >= 99,5% trên V_B ở mọi seed: đạt.
  - Nguồn: `ml/experiments/v0.4.0-B-threshold-sweep-v1/selection.json` (`/t_R/selected_common_threshold`) và `summary.md`.
- t_H = `0.9496288076093665` tồn tại trong DEC04 nhưng **tắt**:
  - FPR tại t_H vượt trần `fpr_max_alpha` 0,25%: V_B tối đa 0,274% qua 3 seed (`selection.json`), final test
    0,262-0,276% qua 3 seed (`evaluation/reports/v0.5.0-A-final-ml/summary.md`).
  - Bản ghi đề xuất nâng model (#132, `ml/registry/promotions/dec04-seed42-binary-review.v1.json`) đặt
    `high_tier: disabled` vì lý do này.
  - Ngưỡng `t_H_safe` đề xuất ở #138 chưa được B chấp nhận; High vẫn tắt.

## 6. Số liệu

Tất cả tại t_R, seed 42. Wilson 95% trong ngoặc vuông.

| Tập | Vai trò | TP | FN | FP | Recall | FPR | Nguồn |
|---|---|---:|---:|---:|---|---|---|
| V_A | chọn ngưỡng (in-sample) | 4.943 | 4 | 1.359 | 99,919% | 1,384% (1.359/98.177) | `selection.json` `/t_R/V_A_per_seed_metrics/0` |
| V_B | xác nhận | 5.009 | 8 | 1.350 | 99,840% [99,69; 99,92] | 1,380% [1,309; 1,455] (1.350/97.800) | `selection.json`; #138 |
| V_B ∩ P1 | theo đợt | 714 | 0 | 162 | 100,00% [99,46; 100,00] | 0,321% [0,276; 0,375] (162/50.390) | #138 |
| V_B ∩ P2 | theo đợt | 4.295 | 8 | 1.188 | 99,81% [99,63; 99,91] | 2,506% [2,369; 2,650] (1.188/47.410) | #138 |
| Final test | chấm một lần, ngưỡng đã freeze | 9.947 | 18 | 2.812 | 99,819% [99,715; 99,886] | 1,435% | `evaluation/reports/v0.5.0-A-final-ml/` |

- Average precision trên V_B: 0,9861 (#156, kiểm tái lập).
- Final test, recall@t_R theo họ hiếm (seed 42): Analysis 97,727% (220), Backdoor 100% (202), Fuzzers 99,535% (2.150),
  Shellcode 100% (153), Worms 100% (9). Seed 43/44 gần như trùng (recall 99,80-99,86%, FPR 1,43%).
- Final test không được dùng để chọn ngưỡng, chế độ hay bất kỳ quyết định nào trong card này.
- Chưa đánh giá: hiệu năng trên mạng khác UNSW-NB15; khoảng tin cậy theo cụm thời gian/phiên (K5 đang làm).

## 7. Giới hạn và rủi ro

### 7.1 Một testbed

Mọi số liệu đến từ một testbed (UNSW-NB15). P1 và P2 là hai đợt ghi của cùng testbed, nên không đo được dấu vết riêng
của testbed nếu không có dữ liệu mạng khác. Đánh giá CICIDS2017 đã hoãn (K6). Không suy ra hiệu năng trên mạng thật từ
các số ở mục 6.

### 7.2 TTL: dấu hiệu mạnh, dư thừa khi train lại, mong manh lúc suy luận

Hai câu hỏi khác nhau, phải đọc tách:

1. **Khi train lại, TTL dư thừa** (ablation #156, 3 seed, V_B): bỏ `sttl`, `dttl`, `ct_state_ttl` cho AP 0,9840 so với
   0,9862, FPR@t_R 1,388% so với 1,377%, recall@t_H 89,45% so với 90,62%. Thông tin TTL phần lớn có lại từ feature khác.
   Tuy vậy, chỉ một luật `sttl ∈ {62, 63, 254, 255}` đã cho recall 99,84% và FPR 1,94% trên V_B, và LOFO #155 cho thấy
   khi Generic không có trong train, model no_ttl chỉ bắt 48,3% Generic còn model đủ feature bắt khoảng 100%.
   Con số khoảng 100% này **không** chứng minh model đủ feature tổng quát được sang họ tấn công chưa thấy: nó phản ánh
   TTL của host tấn công trong testbed (trong UNSW-NB15, flow tấn công của mọi họ phần lớn mang chung hằng số `sttl`
   254/62 của các host tấn công), tức là rò rỉ đặc trưng testbed. Trên mạng khác, nơi TTL của kẻ tấn công không trùng hằng số testbed, không kỳ vọng mức này.
2. **Model đã train (bundle này) mong manh với TTL lúc suy luận** (mục 8): trên V_B, giảm `sttl`/`dttl` đi 1 làm recall
   từ 99,84% còn 79,41%; thay bộ TTL bằng giá trị Normal điển hình 31/29/0 còn 0,22%. Trên fixture user study (#150,
   bundle production 37 feature), cùng phép thay làm cả 262 TP và 15 FP rơi score xuống <= 2,3e-5.

Rủi ro khi triển khai:

- TTL giả mạo: kẻ tấn công đặt TTL ban đầu tùy ý.
- NAT, proxy, load balancer hay thiết bị trung gian ghi lại TTL.
- Số hop giữa sensor và host khác testbed; TTL mặc định của hệ điều hành khác (64/128/255).
- Các giá trị 62/254/252 phản ánh topology của testbed, không phải đặc tính của tấn công.

Monitor online: kênh `ttl_drift` (protocol `data/protocols/ttl-drift.v1.json`, #160, chưa merge) đo drift TTL theo
quần thể trên cửa sổ 250 flow, không cần nhãn.

- **Bắt được:** đổi định tuyến hay thiết bị trung gian làm lệch TTL của nhiều flow (thêm một hop, NAT). Trên V_B, dịch
  hop -1 được báo ở 264/264 cửa sổ, kể cả khi chỉ 20% flow bị đổi; cửa sổ sạch có 0/264 báo động giả.
- **Không bắt được:** giả mạo TTL ở từng flow hay ở một phần nhỏ flow. Kẻ tấn công đặt TTL giống Normal cho vài flow của
  mình thì phân phối cửa sổ gần như không đổi. Ngay cả khi mọi flow của cửa sổ bị đặt về 31/29/0, kênh chỉ báo 44,7%
  cửa sổ (118/264).
- Khi kênh báo, xử lý theo runbook chế độ suy giảm của #160: detector suy giảm, rủi ro bỏ sót tăng, không sửa ngưỡng
  âm thầm.

### 7.3 Sàn FP tập trung ở P2 và vùng chồng lấn Fuzzers-benign

- FPR@t_R trên V_B: P1 0,32%, P2 2,51%. Khoảng Newcombe 95% của chênh lệch +2,18 điểm % [2,04; 2,34] (#138).
- Cả 1.350 FP trên V_B mang `sttl` ∈ {62, 254} hoặc `dttl` = 252. 1.847 benign mang TTL này, 73% bị flag; 95.953
  benign còn lại có 0 FP (#138). Nhưng bỏ TTL khi train lại không làm FPR giảm (#156), nên vùng FP được xác định bởi
  nhiều feature tương quan, không riêng TTL.
- LOFO #155: model train không có Fuzzers có FPR V_B 0,20% (P2 0,34%), so với khoảng 1,3% (P2 khoảng 2,4%) ở các fold
  khác. Tức là các dòng Fuzzers trong train đi cùng phần lớn sàn FP, nhất là ở P2. Đây là quan sát tương quan; **chưa
  phải quan hệ nhân quả đã chứng minh**. Nghiên cứu chồng lấn Fuzzers-benign trên Train + V_A (K1) đang làm.
- Chuyển giao P1 -> P2 bị đánh giá `degrades` ở mọi cấu hình (#126, #156): ngưỡng chọn trên một đợt không mang sang
  đợt kia. Monitor cần tách FPR theo giai đoạn.

### 7.4 Fuzzers là điểm mù khi họ chưa thấy

- Khi Fuzzers vắng mặt trong train, model bắt 19,1% [16,9; 21,5] flow Fuzzers trên V_B; tầng vector chỉ thuộc Fuzzers
  còn 10,0% (LOFO #155). Analysis tầng tương ứng 8/28 (mẫu nhỏ).
- Với Fuzzers đã thấy, recall tại t_H chỉ 61,8% trên V_B (`summary.md` threshold sweep); đây là một lý do High không
  được dùng làm tín hiệu "an toàn để bỏ qua" cho phần dưới t_H.
- Kiểu tấn công mới chưa có trong UNSW-NB15 có thể rơi vào vùng giống Normal; novelty IsolationForest không giúp hơn
  hạ ngưỡng ở cùng ngân sách FPR (#155).

### 7.5 Score không phải xác suất

Score là `predict_proba` chưa hiệu chuẩn của model train với `class_weight` balanced. Không hiển thị như xác suất tấn
công hay mức thiệt hại. Hiệu chuẩn isotonic/Platt cải thiện ECE (#138) nhưng chưa được chấp nhận để hiển thị.

### 7.6 Không hiển thị category như kết luận

Model là nhị phân. `attack_cat` chỉ có trong evaluator. UI và brief LLM không được trình bày họ tấn công như kết luận
của model, không gọi một alert là xâm nhập đã xác nhận, và không bịa IP, thời gian hay feature.

## 8. Kiểm nhiễu TTL lúc suy luận (protocol `data/protocols/ttl-perturbation.v1.json`)

Chi tiết: `ml/reports/v1.0.0-B-ttl-perturbation/README.md`. Chỉ V_B (5.017 attack, 97.800 benign), không mở test.
So với biến thể no_ttl (40 feature, recipe như #156, t_R = 0.7210418988995893 chọn trên V_A theo luật DEC04).

| Nhiễu trên V_B | Recall@t_R DEC04 [Wilson 95%] | FPR@t_R DEC04 | Recall@t_R no_ttl | FPR@t_R no_ttl |
|---|---|---|---|---|
| Không nhiễu | 99,84% (5.009/5.017) [99,69; 99,92] | 1,380% | 99,74% | 1,395% |
| Thay `sttl`/`dttl`/`ct_state_ttl` = 31/29/0 | 0,22% (11/5.017) [0,12; 0,39] | 0,000% | 99,74% | 1,395% |
| Dịch `sttl`, `dttl` -1 (giống -2, -5, -10) | 79,41% (3.984/5.017) [78,27; 80,51] | 1,206% | 99,74% | 1,395% |
| Dịch +1 | 99,66% [99,46; 99,79] | 1,275% | 99,74% | 1,395% |
| Dịch +2 (giống +5, +10 về recall) | 99,48% [99,24; 99,65] | 1,520% (+2), 1,252% (+5, +10) | 99,74% | 1,395% |

- Luật khai báo trước kích hoạt ở k = -1, -2, -5: ghi **"mở lại quyết định giữ TTL trước v1.0.0"**. Đây là đề xuất cho
  B, không phải thay đổi model. Vế no_ttl của luật đúng theo cấu trúc (no_ttl không đọc cột TTL).
- Khi dịch -1, recall theo họ: Exploits 40,1%, DoS 69,2%, Analysis 75,9%, Generic 94,6%; Fuzzers, Reconnaissance,
  Shellcode, Backdoor gần như không đổi.
- Kết quả dịch giống hệt nhau từ -1 đến -10 không có nghĩa là độ suy giảm "bão hòa" theo số hop. Đây là hiệu ứng rời
  rạc của cây: điểm cắt của cây đặt sát các hằng số TTL của testbed (vd `sttl` 62 -> 61 đã vượt điểm cắt), nên dịch
  thêm không đổi nhánh nào. Dù vậy, kết quả vẫn xác nhận model mong manh: chỉ một hop khác testbed đã đủ làm mất khoảng
  20 điểm recall.
- Nhánh phụ: tính lại `ct_state_ttl` theo bảng (state, sttl, dttl) của train (99,89% dòng train thuộc khóa có một giá
  trị duy nhất) làm dịch -2 còn 50,27% recall.
- Đọc cùng #156: TTL dư thừa khi train lại, nhưng bundle này đã học dựa vào TTL; nếu TTL thực tế lệch testbed (thêm
  một hop, NAT, giả mạo) thì recall có thể giảm mạnh mà score vẫn trông bình thường.

### 8.1 Quyết định vòng review 5 (3/3)

- Giữ DEC04 (bundle này, đề xuất nâng ở #132) cho v1.0.0. Huấn luyện ML giữ đóng băng.
- Biến thể no_ttl được lưu lại cho sau v1.0.0, chỉ xét lại với protocol mới và dữ liệu mới hoặc dữ liệu ngoài testbed.
  Không chuyển sang no_ttl lúc này.
- Không chạy final test lần thứ hai. Final test đã chấm một lần cho DEC04 ở ngưỡng đã freeze; một model mới sẽ cần final
  test riêng sau khi chọn xong.
- Bù lại độ mong manh TTL bằng vận hành: kênh `ttl_drift` trong monitor và runbook chế độ suy giảm (mục 7.2).

## 9. Ảnh hưởng tới C và D

- C (UI shell/alerts, deployment): giữ nhãn "Review" / "Not flagged", không có tầng High; không hiển thị score như phần
  trăm xác suất; nên tách FPR theo giai đoạn trên dashboard; nối cảnh báo Grafana cho kênh `ttl_drift` và hiển thị
  trạng thái "detector suy giảm: rủi ro bỏ sót tăng" khi kênh báo (đề xuất chi tiết trong #160).
- D (brief): brief có thể nhắc TTL là tín hiệu model dựa vào nhiều, kèm giới hạn ở mục 7.2; không suy ra họ tấn công;
  không nói "Not flagged nghĩa là an toàn".

## 10. Nguồn

- DEC04: `docs/decisions.yaml`; threshold sweep: `ml/experiments/v0.4.0-B-threshold-sweep-v1/`.
- Final test: `evaluation/reports/v0.5.0-A-final-ml/` (v0.5.0).
- PR chưa merge (trích theo nhánh): #115 (mã hóa ô trống), #116 (bundle đúng byte), #126 (temporal shift), #127/#132
  (gate và đề xuất nâng DEC04), #138 (lát ML, FP, t_H, hiệu chuẩn), #150 (fixture user study), #155 (LOFO), #156
  (ablation TTL/cổng/FTP-HTTP).
- Nhiễu TTL: `ml/reports/v1.0.0-B-ttl-perturbation/`.
