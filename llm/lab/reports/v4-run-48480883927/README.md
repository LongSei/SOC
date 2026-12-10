# Protocol v4: ô bằng chứng R10/R11, CI 48480883927

- Khai báo trước: `llm/lab/protocol.v4.json` (commit `86183fa`). Code R10/R11, `evidence_card_recall` và luật v4 ở commit `ab10157`; workflow `rag-lab` chạy trên commit này, kết luận success. Workflow `ci` cùng commit cũng success.
- Không gọi LLM, không dùng API trả phí, không dùng máy thuê. Generation chỉ chạy offline (tất định).
- Cả hai cửa sổ 197 và 142 đã dùng để chẩn đoán và thiết kế v4, nên **mọi số dưới đây là kết quả dev**, không phải bằng chứng xác nhận.
- Verdict tính trên held-out của từng cửa sổ. Cửa sổ 197: 277 event được flag, held-out 136. Cửa sổ 142: 110 event được flag, held-out 73.
- Số đầy đủ ở `summary.md`. Report gốc của hai lần chạy ở `rag-lab-report.json`, khóa theo cửa sổ.

## Kết quả held-out

| Cửa sổ | Variant | evidence_card_recall | Phủ feature lệch (v3) | Phủ quan sát | Card technique không căn cứ | p95 ms | Từ context TB | Verdict |
|---|---|---|---|---|---|---|---|---|
| 197 | R9 | 13,1% (153/1172) | 66,7% (272/408) | 57,1% (574/1006) | 0/300 | 0,488 | 2181 | mốc |
| 197 | R10 | 65,0% (762/1172) | 47,1% (192/408) | 81,8% (823/1006) | 0/300 | 0,486 | 2494 (+312) | không đạt |
| 197 | R11 | 63,4% (743/1172) | 39,2% (160/408) | 81,8% (823/1006) | 0/300 | 0,483 | 2492 (+310) | không đạt |
| 142 | R9 | 22,0% (106/482) | 66,7% (146/219) | 62,1% (231/372) | 0/113 | 0,464 | 1889 | mốc |
| 142 | R10 | 69,7% (336/482) | 74,9% (164/219) | 81,2% (302/372) | 0/113 | 0,462 | 2166 (+277) | đạt luật |
| 142 | R11 | 60,0% (289/482) | 49,3% (108/219) | 81,2% (302/372) | 0/113 | 0,472 | 2153 (+264) | không đạt |

Ở cả hai cửa sổ, ba variant cho kết quả như nhau ở các chỉ số supported_technique_recall (100%), response_detection_analysis (85,3% ở 197, 64,4% ở 142) và technique trên Normal bị flag nhầm (2/6 ở 197, 5/7 ở 142). Lý do: R10/R11 chỉ đổi ô explain.

## Kết luận theo luật khai báo trước

- **R10 không "đạt luật trên dev".** Theo `dev_decision`, variant phải đạt ở held-out của cả hai cửa sổ. R10 đạt ở 142 nhưng trượt ở 197, vì feature_coverage giảm 19,6 điểm (ngưỡng là 5).
- **R11 không đạt ở cả hai cửa sổ.** feature_coverage giảm 27,5 điểm ở 197 và 17,4 điểm ở 142.
- Mọi điều kiện khác đều đạt ở cả hai cửa sổ:
  - evidence_card_recall tăng 38-52 điểm, ngưỡng là 10;
  - unsupported_technique_rate vẫn bằng 0;
  - p95 dưới 0,5 ms, ngưỡng là 5 ms;
  - số từ context tăng 264-312, ngưỡng là 350.
- Không variant nào được đề xuất áp vào runtime. Theo protocol, chỉ chạy xác nhận trên `data/fixtures/unsw-v2-confirm2-val` khi có một variant đạt luật trên dev. Fixture này chưa có.

## Vì sao feature_coverage giảm (phân tích sau khi chạy, chỉ mô tả)

- Toàn bộ phần giảm của R10 đến từ **một feature: `dload`**. Ở held-out, R9 phủ `dload` trong top-3 feature lệch nhưng R10 thì không ở 118/136 event của cửa sổ 197 và 35/73 event của cửa sổ 142. Ngoài `dload`, không feature top-3 nào mà R9 phủ lại bị R10 làm mất.
- Lý do: `dload=0` đứng đầu theo `_deviation_strength` cũ, vì điểm log phụ thuộc thang đo. Nhưng nó cùng nghĩa với `dbytes=0` (đích không trả lời), mà `dbytes` đã có trong ô bằng chứng của `no_response`.
- Ở cửa sổ 197, mỗi event held-out có trung bình 6,45 quan sát, không tính `missing_ftp_http_fields`. 118/136 event có từ 6 quan sát trở lên, nên bước 1 đã lấp kín 6 chỗ và không còn chỗ cho feature lệch. Ở cửa sổ 142 trung bình chỉ 4,32 quan sát, còn chỗ cho feature lệch, nên feature_coverage của R10 tăng.
- feature_coverage v3 tính trên thứ tự cũ, nên phạt việc bỏ một feature trùng nghĩa. R11 bị phạt nặng hơn vì nó cố ý gộp `dload` vào `dbytes` (nhóm `dst_volume`) và xếp hạng theo `tail_rarity`. Theo đuôi phân vị (feature_coverage_tail, chỉ mô tả), R9 chỉ phủ 0,7% ở 197 và 3,6% ở 142, còn R10 phủ 47,8% và 34,7%, R11 phủ 52,2% và 47,0%.
- Đây là giải thích, không phải lý do đổi kết luận. Luật v4 giữ nguyên. Nếu muốn đổi định nghĩa feature_coverage (ví dụ đếm theo nhóm cùng nghĩa) hoặc đổi R10 (ví dụ giữ 1 chỗ cho feature lệch đầu), phải khai báo trong file protocol mới trước khi chạy.

## Ghi chú khác (mô tả)

- **Trần 6 thẻ cắt bớt quan sát nằm cuối thứ tự profiler.**
  - `dns_activity` có 0/13 ở 197 dưới mọi variant.
  - `incomplete_handshake` có 42,4% ở 197 và 62,9% ở 142.
  - `ttl_anomaly` có 41,5% ở 197 và 67,1% ở 142.
- **`no_response` dừng ở khoảng 50% theo cách dựng.** Quan sát này có hai feature evidence là `dbytes` và `dpkts`, mà ô bằng chứng chỉ lấy 1 thẻ cho mỗi quan sát.
- **R11 thấp hơn R10 ở `ttl_anomaly` và `ftp_activity` ở 142 (và `ttl_anomaly` ở 197).** Luật gộp (b) bỏ `dttl` khi `sttl` đã có thẻ, và bỏ các cột FTP khi `service` đã có thẻ. Điều này đúng như ghi chú trong protocol.
- **Generation offline (tất định) chạy đủ cho R9, R10, R11 trên cả hai cửa sổ.** Định tuyến giống nhau: ở 197 có 252 event route `llm` và 25 event `deterministic`; ở 142 là 87 và 23. Bước này chỉ kiểm đường ống. Chưa đo L01/L03 trên brief Gemini.

## Giới hạn

- Hai cửa sổ đều đã dùng để thiết kế, held-out nhỏ (136 và 73 event), một lần chạy, không có khoảng tin cậy.
- evidence_card_recall chỉ đo thẻ có mặt trong context, không đo model có cite đúng thẻ hay không. Với R10/R11 chỉ số này cao theo cách dựng.
- Latency đo trên runner CI dùng chung.
