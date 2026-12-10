# Nghiên cứu cải thiện ML và RAG (2026-12-10)

Bốn hướng nghiên cứu chạy song song: ML, retrieval, sinh brief, KB và profiler. Chỉ đọc code, report và artifact có sẵn, chạy phân tích nhẹ, tìm tài liệu. Không train, không gọi API trả phí, không sửa code. Số liệu dưới đây là phân tích sơ bộ. Muốn áp dụng thì phải có protocol khai báo trước và chạy trên validation hoặc cửa sổ mới, không dùng final test.

## 1. RAG: retrieval và KB (owner D, Hưng)

**Nguyên nhân cite sai thẻ feature đã xác định:**
- Gộp 7 lần chạy: 142/142 claim cite sai thẻ đều do thẻ đúng không có trong context. Guard v3 xác nhận độc lập: 159/159 ca `card_absent` (`llm/lab/reports/guard-v3-rescore/`).
- Ô explain chỉ có 2 thẻ (`per_slot=2`), chọn theo `_deviation_strength` (`llm/lab/profiler.py`). Điểm này là khoảng cách log so với mốc train nên phụ thuộc thang đo: `dload=0` (p10 = 11.435) được 9,3 điểm, còn `sload=5,1e8` (p90 = 2,4e6) chỉ được 5,4. Vì thế feature_coverage tối đa là 2/3 = 66,7%, đúng con số đã đo.
- 55/110 event được flag ở cửa sổ 142 có ô explain là {dbytes, dload}, hai feature cùng nghĩa "đích không trả lời".
- Prompt gửi `profile_observations`, nên model viết theo quan sát. Nhưng thẻ feature làm bằng chứng cho quan sát hầu như không vào context: high_rate_source 3/50, short_flow 0/50.
- KB không thiếu thẻ: có đủ 43/43 cột.

| # | Đề xuất | Lợi ích / công sức / rủi ro | Cách đo (khai báo trước, cửa sổ mới) |
|---|---|---|---|
| R1 | Ô bằng chứng tất định: mỗi quan sát đã kích hoạt lấy 1 thẻ feature evidence, chỗ còn lại lấy feature lệch; trần 6 thẻ (variant R10) | cao / thấp / prompt dài thêm ~250 từ | `evidence_card_recall` (tất định). Ước tính trên claim cũ: thẻ đúng sẽ có trong context cho 94% ca cite sai; đây là cận trên. Kèm feature/observation coverage, p95 ≤ 5 ms |
| R2 | Điểm lệch không phụ thuộc thang (đuôi phân vị train), gộp các feature cùng nghĩa trong một quan sát | cao / thấp-vừa / đổi metric feature_coverage | Tỷ lệ cặp thẻ trùng quan sát; định nghĩa lại metric trước khi chạy |
| R3 | Sửa luật profiler | cao / thấp-vừa / phải sinh lại quantile | Tỷ lệ kích hoạt trên train (không dùng nhãn); observation_coverage trước và sau, báo cả mẫu số |
| R4 | Bảng cạnh quan sát sang kỹ thuật v2 (xem dưới) | vừa / thấp / tỷ lệ "có căn cứ" của R9 đổi theo cấu tạo | Hai người không phải tác giả chấm mù khoảng 50 cặp, báo kappa |
| R5 | Viết lại thẻ feature: bỏ dãy decile bị gộp, thêm câu phân biệt sload/dload; dọn nhãn phase của playbook theo CSF 2.0 | vừa / thấp-vừa / thấp | Lý do loại `invented_number`, cite sai thẻ, L03 |
| không đề xuất | Rerank cross-encoder/ColBERT cho ô explain; Self-RAG/CRAG dùng LLM | lỗi nằm ở bước chọn thẻ tất định; rerank thêm ~500 ms | |

Chi tiết R3:
- `high_rate_source` chỉ nên bật khi `dur > p10` hoặc đủ số gói. Lý do: 50/52 lần bật trên attack trùng với `single_packet_probe`, vì `sload` phình lên khi `dur` gần 0.
- `http_large_body` cần quantile có điều kiện > 0. Lý do: p90 của `res_bdy_len` bằng 0, nên quan sát này bật ở 95/101 flow HTTP.
- `missing_ftp_http_fields` (bật ở 87,6% flow) nên thành cờ chất lượng dữ liệu, không phải quan sát.
- `incomplete_handshake` chỉ nên áp cho tcp.

Review bảng 17 cạnh, tần suất tính trên cửa sổ 142, chỉ 98 attack nên mẫu nhỏ:
- **Giữ:** `single_packet_probe`/`no_response` -> T1046, T1595; `incomplete_handshake` -> T1046 (weak); `repeated_dst_connections` -> T1499 (weak).
- **Hạ xuống weak hoặc đổi sang sub-technique:**
  - `high_rate_source` -> T1498.001. 55/55 lần bật riêng lẻ là Normal.
  - `repeated_service_connections` -> T1499.002. 97/111 lần bật là Normal.
  - `fanout_same_source`: các cột `ct_src_*` không đếm số đích khác nhau.
- **Chuyển sang unmapped:**
  - `same_ip_port` -> T1499: T1499 không nhắc land attack; 4/4 lần bật là Normal.
  - `ftp_activity` -> T1210: T1210 là lateral movement.
  - `large_upload` -> T1570.
- `ttl_anomaly` giữ unmapped. sttl=31 có 866/866 là Normal: đây là artifact của testbed, không phải technique.

## 2. RAG: sinh brief (owner D)

| # | Đề xuất | Lợi ích / công sức / rủi ro | API |
|---|---|---|---|
| G1 | Sửa cách đánh giá: so cặp ở mức event, bootstrap theo cụm event, báo CI; thêm citation precision, tỷ lệ trùng lặp, độ phủ quan sát | cao / thấp / thấp | 0 (chấm lại offline) |
| G2 | Guard v3+ gắn số với feature (dạng ngoặc, "đạt"), kiểm chiều so sánh với train-quantiles, rào đón theo mệnh đề chính, bắt mệnh lệnh chặn, áp guard cho limitations | cao / vừa / bắt nhầm nhiều hơn | 0 |
| G3 | Prompt v4: mỗi claim khai trường `features` (enum), số viết dạng `{sload}` để code điền | cao / vừa / JSON gò bó có thể làm giảm chất lượng | ~114 lần gọi, ~$0,27 |
| G4 | NLI nhỏ chạy local (mDeBERTa-XNLI) làm chỉ số chẩn đoán claim và câu cite | vừa / vừa / cặp Việt-Anh chưa kiểm chứng | 0, nhưng cần người chấm 150-200 cặp |

- Ví dụ guard v2 giữ lại số đúng nhưng gán sai feature: evt-00487 "sttl là 62 ... (thường là 29)". 29 là mốc của dttl; mốc của sttl là 31.
- Cỡ mẫu: phân biệt 5% với 3% claim bị loại cần hơn 200 event. 30 event mỗi variant chỉ phân biệt được chênh lệch lớn, cỡ 5,8% so với 0,5%.

## 3. ML phát hiện (owner B, Minh; A hỗ trợ đánh giá)

Điểm yếu tìm thấy, chưa kiểm chứng trên dataset đầy đủ:
1. **Phụ thuộc mạnh vào TTL.** Trên fixture demo (P2, 1.000 event), một luật `sttl ∈ {62,63,254,255}` cho TP 263/263, FP 24; model production cho TP 262, FP 15. Một nghiên cứu (Morshed 2026, IJCA) báo recall của họ Generic giảm từ 99,8% còn 23,3% khi bỏ feature TTL và để họ này ra ngoài train.
2. **FP có sàn và dồn vào đợt ghi P2.** Hạ ngưỡng từ 0,55 xuống 0,10 chỉ tăng FP từ 2.761 lên 2.871 (`ml/v0.4.0-B-error-analysis-fixed`). FPR P2 2,51% so với P1 0,32% (#126). Ngưỡng tối ưu cho P1 là 0,828, cho P2 là 0,426.
3. **Ngưỡng High (t_H) vượt trần FPR 0,25% trên dữ liệu không dùng để chọn:** V_B 0,274%, final test 0,262-0,276%. t_H được chọn sát trần trên V_A (0,2495%).
4. **Ba cột FTP/HTTP mang dấu vết cách ghi** (P2 để trống, P1 ghi 0). PSI 10-13; drift báo alarm ở 40/41 cửa sổ.
5. **Model đã bão hòa:** AP 0,987, baseline và candidate gần như ngang nhau. Score chưa hiệu chuẩn. Bundle production ở ngưỡng 0,85 bỏ sót 139 attack trên validation (ngưỡng chọn in-sample theo F2), so với 12 của baseline seed 42 ở t_R (V_A 4 + V_B 8). Đính chính sau kiểm tra: bản đầu ghi "khoảng 9" là sai (9 là FN của seed 43 trên riêng V_A).

| # | Đề xuất | Lợi ích / công sức / rủi ro | Cách đo trên validation | Chi phí |
|---|---|---|---|---|
| M1 | Báo recall/FPR riêng theo đợt ghi P1/P2 cạnh số gộp | cao / thấp / thấp | Slice V_A/V_B + CI Wilson | CI |
| M2 | Ghép FP với feature (sttl/dttl/service/state) để kiểm giả thuyết FP là Normal mang TTL 254/252 | cao / thấp / thấp | Đếm trên V_A, xác nhận trên V_B | Vast CPU ~$0,01 |
| M3 | Ablation bỏ nhóm TTL (và sport/dsport); chạy lại protocol temporal P1 -> P2 | cao (đo shortcut) / thấp-vừa / vừa | AP, recall@t_R, FPR trên V_B | Vast ~$0,02-0,05 |
| M4 | Mã hóa lại ba cột FTP/HTTP (cờ "trống" + giá trị nhất quán) hoặc bỏ | vừa-cao / thấp / thấp | FPR và ngưỡng cần thiết P1 -> P2, PSI | Vast ~$0,02 |
| M5 | Chọn t_H có biên an toàn: cận trên Wilson của FPR trên V_A ≤ trần | vừa / thấp / thấp | Chỉ dùng score validation đã có | CI |
| M6 | Hiệu chuẩn (isotonic/Platt fit trên V_A, đo Brier/ECE trên V_B) và điều chỉnh theo prior của từng đợt (Saerens EM) | vừa / thấp / thấp | ECE, sai số chuyển ngưỡng P1 -> P2 | CI |
| M7 | Nâng bundle DEC04 (ngưỡng t_R) lên production qua gate #127 | vừa (FN 139 -> 12) / thấp / FP tăng 1.921 -> 2.709, tổng alert +7,8% | Gate R1-R6 | 3/3 agent tư vấn bỏ phiếu PROMOTE_WITH_CONDITIONS (xem dưới); A+B quyết, C xem tải alert |
| M8 | Tier-2 trả tập category có bảo đảm coverage (conformal) hoặc từ chối trả lời | vừa / vừa / thấp | Coverage và kích thước tập trên V_B | CI |

## Thứ tự đề xuất
1. **R1 + R2 (ô bằng chứng):** sửa đúng nguyên nhân cite sai thẻ; tất định, không tốn API.
2. **G1:** sửa cách đánh giá trước khi chạy thêm thí nghiệm Gemini nào.
3. **M1, M2, M3 cho B:** đo xem model phụ thuộc TTL và đợt ghi đến đâu; chi phí rất thấp.
4. **R3, R4, R5 kèm review độc lập của D.**
5. **G3** chỉ chạy sau R1, vì cần ngân sách Gemini riêng.

## Tài liệu chính
- RAG:
  - ALCE https://arxiv.org/abs/2305.14627
  - RARR https://arxiv.org/abs/2210.08726
  - AIS https://arxiv.org/abs/2112.12870
  - AttrScore https://arxiv.org/abs/2305.06311
  - MiniCheck https://arxiv.org/abs/2404.10774
  - Attribute First https://arxiv.org/abs/2403.17104
  - Let Me Speak Freely https://arxiv.org/abs/2408.02442
  - eRAG https://arxiv.org/abs/2404.13781
  - Lost in the Middle https://arxiv.org/abs/2307.03172
  - Multi-Meta-RAG https://arxiv.org/abs/2406.13213
  - Error bars cho eval https://arxiv.org/abs/2411.00640
- ML:
  - Morshed 2026 https://ijcaonline.org/archives/volume187/number155/morshed-ijca-2026-e04de6503f89.pdf
  - Arp et al. (USENIX Sec 2022) https://www.usenix.org/conference/usenixsecurity22/presentation/arp
  - TESSERACT https://www.usenix.org/conference/usenixsecurity19/presentation/pendlebury
  - Layeghy & Portmann https://arxiv.org/abs/2205.04112
  - Conformal (Angelopoulos & Bates) https://arxiv.org/abs/2107.07511
- MITRE ATT&CK:
  - T1046 https://attack.mitre.org/techniques/T1046
  - T1595 https://attack.mitre.org/techniques/T1595
  - T1498.001 https://attack.mitre.org/techniques/T1498/001/
  - T1499.001 https://attack.mitre.org/techniques/T1499/001/
  - T1499.002 https://attack.mitre.org/techniques/T1499/002/
  - T1210 https://attack.mitre.org/techniques/T1210

Một số link do agent ghi theo hiểu biết sẵn có, chưa mở lại để kiểm; bài Morshed đăng trên IJCA, uy tín hạn chế. Tỷ lệ theo quan sát lấy từ mẫu nhỏ.

## Đính chính và quyết định bổ sung (2026-12-10)
Ba agent tư vấn bỏ phiếu độc lập cho M7, và cả ba đều ra **PROMOTE_WITH_CONDITIONS** (độ tin cậy 0,7-0,75). Phiếu của agent chỉ để tư vấn, không thay human review. Các số họ đã kiểm lại:
- Production ở 0,85: FN 139, FP 1.921. Đây là số in-sample, không tái lập được vì manifest không ghi run hash.
- Seed 42 ở t_R: FN 12, FP 2.709, tổng alert 12.661 so với 11.746.

Điều kiện chung của cả ba phiếu:
1. Phụ thuộc #116 (khôi phục đúng byte bundle), rồi tới #121 và #127. Gate phải chạy lại trên bundle đúng byte và ra kết quả eligible.
2. Chỉ dùng binary-review tại t_R; t_H tắt vì FPR vượt trần 0,25%.
3. Bundle cũ chuyển sang shadow để có đường rollback.
4. C xác nhận chịu được tải thêm khoảng 8% alert; D kiểm brief hiển thị đúng model_version mới; monitor FPR tách theo P1/P2.
