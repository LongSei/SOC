# Protocol v6: R15 (ô bằng chứng + chỗ dành cho feature lệch nhất, khử đồng nghĩa), CI 48484994158

- Khai báo trước: `llm/lab/protocol.v6.json` (commit `398c885`, đã push trước mọi lần chạy). Code R15, chỉ số phụ và luật v6
  ở commit `8b8cedf`; workflow `rag-lab` chạy trên commit này, kết luận success (gồm 405 test lab). Workflow `ci` cùng commit
  cũng success.
- Không gọi LLM, không dùng API trả phí, không dùng máy thuê. Generation offline (tất định) chạy cho R9, R10, R15 ở cả hai
  cửa sổ, 0 lần gọi provider.
- Cả hai cửa sổ 197 và 142 đã dùng để chẩn đoán và thiết kế v4 và v6, nên **mọi số dưới đây là kết quả dev**.
- Verdict tính trên held-out của từng cửa sổ. Cửa sổ 197: 277 event được flag, held-out 136. Cửa sổ 142: 110 event được
  flag, held-out 73. Không chạy trên cửa sổ 7 (`data/fixtures/unsw-v2-confirm2-val`).
- Số đầy đủ ở `summary.md`. Report gốc của hai lần chạy ở `rag-lab-report.json`, khóa theo cửa sổ.

## Kết quả held-out

Luật v6 (khai báo trước): evidence_card_recall >= 65%; feature_coverage định nghĩa v3 không thấp hơn R9 quá 2 điểm; 0 card
technique không căn cứ; p95 <= 1 ms; số từ context trung bình <= R9 + 350. Phải đạt ở cả hai cửa sổ.

| Cửa sổ | Variant | evidence_card_recall | Phủ feature lệch (v3) | Phủ theo nhóm đồng nghĩa (phụ) | Card technique không căn cứ | p95 ms | Từ context TB | Verdict |
|---|---|---|---|---|---|---|---|---|
| 197 | R9 | 13,1% (153/1172) | 66,7% (272/408) | 67,4% (275/408) | 0/300 | 0,482 | 2181 | mốc |
| 197 | R10 | 65,0% (762/1172) | 47,1% (192/408) | 76,0% (310/408) | 0/300 | 0,484 | 2494 (+312) | đối chiếu |
| 197 | R15 | 60,4% (708/1172) | 46,8% (191/408) | 75,7% (309/408) | 0/300 | 0,489 | 2478 (+296) | **không đạt** |
| 142 | R9 | 22,0% (106/482) | 66,7% (146/219) | 67,1% (147/219) | 0/113 | 0,479 | 1889 | mốc |
| 142 | R10 | 69,7% (336/482) | 74,9% (164/219) | 90,9% (199/219) | 0/113 | 0,460 | 2166 (+277) | đối chiếu |
| 142 | R15 | 61,2% (295/482) | 73,5% (161/219) | 89,5% (196/219) | 0/113 | 0,469 | 2159 (+270) | **không đạt** |

- Cửa sổ 197: R15 trượt hai điều kiện, evidence_card_recall 60,4% (< 65%) và feature_coverage v3 thấp hơn R9 19,86 điểm.
- Cửa sổ 142: R15 trượt một điều kiện, evidence_card_recall 61,2% (< 65%). feature_coverage v3 cao hơn R9 6,85 điểm.
- Ba điều kiện còn lại đạt ở cả hai cửa sổ: 0 card technique không căn cứ, p95 dưới 0,5 ms, số từ context tăng 270-296.
- Ở cả hai cửa sổ, ba variant như nhau ở supported_technique_recall (100%), response_detection_analysis (85,3% ở 197, 64,4%
  ở 142) và technique trên Normal bị flag nhầm (2/6 ở 197, 5/7 ở 142), vì R15 chỉ đổi ô explain.
- Phủ quan sát (mô tả): R15 84,8% so với R10 81,8% ở 197; 81,7% so với 81,2% ở 142.
- R9 và R10 không đổi: trong cùng artifact, ô của R9 và R10 ở `v6/`, `v6-dev142/` trùng từng event với `v4/`, `v4-confirm/`;
  các số held-out của R9 và R10 bằng số của lần chạy v4 (CI 48480883927), trừ latency.

## Kết luận theo luật khai báo trước

- **R15 không "đạt luật trên dev".** R15 trượt ở held-out của cả hai cửa sổ.
- Theo `fixtures.confirmation.rule` của protocol v6, **R15 không được đưa vào xác nhận trên cửa sổ 7.** v6 không có ứng viên
  retrieval nào cho cửa sổ 7.
- Không variant nào được đề xuất áp vào runtime.

## Vì sao trượt (phân tích sau khi chạy, chỉ mô tả, không đổi kết luận)

- **Chỗ dành riêng không lấy được feature nằm trong top-3 của feature_coverage v3.**
  - Ở held-out 197, top-3 theo thứ tự profiler cũ chủ yếu là `dload` (130/136 event), `dbytes` (118) và `dmeansz` (98).
  - `dload=0` bị khử vì đồng nghĩa cùng chiều với `dbytes=0` đã có trong ô. Đây đúng là thiết kế.
  - `dmeansz` không vào ô ở bất kỳ variant nào (R9, R10, R15 đều 0/98). Theo vị trí phân vị, `dmeansz=0` chỉ lệch nhẹ nên
    không thắng `sttl`/`ct_state_ttl`/`ackdat`.
  - Vì vậy feature_coverage v3 của R15 (46,8%) gần như bằng R10 (47,1%).
  - Chỉ số phụ theo nhóm đồng nghĩa cho thấy phần "mất" `dload` là trùng nghĩa: R15 75,7%, R10 76,0%, R9 67,4%. Nhưng luật v6
    dùng định nghĩa v3, nên kết luận không đổi.
- **Feature được chọn vào chỗ dành riêng (held-out).**
  - Ở 197: `sttl` 57, `ct_state_ttl` 49, `ackdat` 18, `ct_src_dport_ltm` 7, còn lại 5.
  - Ở 142: `ackdat` 36, `ct_state_ttl` 15, `ct_dst_sport_ltm` 11, `sintpkt` 6, còn lại 5.
  - Không event nào phải trả chỗ cho bằng chứng.
- **Giữ 1 chỗ làm mất thẻ bằng chứng thứ 6.**
  - Thẻ R10 bị R15 bỏ nhiều nhất là `state`, bằng chứng của `incomplete_handshake`: 50 event ở 197 và 22 event ở 142.
  - Vì thế evidence_card_recall của `incomplete_handshake` về 0% ở cả hai cửa sổ, `repeated_dst_connections` giảm từ 65,4% xuống
    30,9% (197) và từ 69,4% xuống 33,3% (142).
  - `ttl_anomaly` tăng từ 41,5% lên 52,6% ở 197 nhờ `sttl` vào chỗ dành riêng, nhưng không bù được.
  - Giới hạn trong protocol đã nêu trước rủi ro này cho 197. Ở 142 (trung bình 4,32 quan sát/event) evidence_card_recall vẫn
    giảm 8,5 điểm, vì chỗ dành riêng thay thẻ bằng chứng ở các event có từ 6 quan sát.
- **Hướng có thể thử (chưa khai báo, cần protocol mới trước khi chạy).**
  - Tăng `explain_max` lên 7 để chỗ dành riêng không lấy chỗ của bằng chứng. Số từ context của R10 đã +312 ở 197, ngưỡng là
    +350, nên phải khai báo lại trần số từ.
  - Xem lại cách đo feature_coverage: top-3 theo `_deviation_strength` cũ chứa `dload`/`dmeansz`, mà cả hai đều đi theo
    `dbytes=0`.
  - Đây chỉ là gợi ý, không phải kết quả.

## Giới hạn

- Hai cửa sổ đều đã dùng để thiết kế, held-out nhỏ (136 và 73 event), một lần chạy, không có khoảng tin cậy.
- evidence_card_recall chỉ đo thẻ có mặt trong context, không đo model có cite đúng thẻ hay không.
- feature_coverage_same_meaning là chỉ số phụ do v6 khai báo, không dùng để đổi verdict.
- Phân tích top-3 và thẻ bị bỏ ở trên tính sau khi chạy từ `retrievals.jsonl` và `generation-input.json` của artifact (lưu ngoài
  repo), chỉ mô tả.
- Latency đo trên runner CI dùng chung.
