# Vòng nhãn analyst: từ hành động trên alert đến model mới

Đề xuất của A cho issue #192. Tài liệu này không sửa code của B (`ml/`) hay C (`app/`); phần việc của từng bên ghi ở cuối. Số liệu mô phỏng nằm ở `evaluation/reports/v1.0.0-A-audit-sampling/summary.md` (protocol `data/protocols/audit-sampling.v1.json`).

## Vì sao không dùng thẳng nhãn analyst

1. **Chỉ alert mới có nhãn.** Analyst chỉ thao tác trên alert (`acknowledge`, `false_positive`, `escalate`, `close`, `request_evidence`). Attack bị bỏ sót không bao giờ có nhãn, nên recall tính từ nhãn này luôn bằng 100%. Trên V_B tại t_R, recall thật là 99,84%; ở ngưỡng 0,95 recall thật là 90,63% mà recall theo nhãn alert vẫn là 100%.
2. **Vòng tự tham chiếu.** Ngưỡng quyết định flow nào được gán nhãn. Train lại chỉ trên alert đã gán nhãn là học lại đúng vùng model đã thấy; vùng model bỏ sót không bao giờ vào tập train.
3. **Nhãn sai và đầu độc.** Analyst có thể gán nhầm. Kẻ tấn công có thể tạo nhiều traffic gần giống traffic của mình nhưng vô hại, để analyst đánh dấu `false_positive` hàng loạt, rồi model học bỏ qua cả nhóm đó.

## Vòng đề xuất

| Bước | Ai | Việc | Đầu ra |
|---|---|---|---|
| 1. Hàng đợi alert | Analyst, C lưu | Xử lý alert như hiện tại; mỗi hành động có verdict rõ (xem "Dữ liệu cần lưu") | Nhãn trên flow đã flag |
| 2. Mẫu kiểm luồng không flag | C chọn và lưu, analyst kiểm | Mỗi kỳ chọn flow không flag với xác suất chọn biết trước (`evaluation/audit_sampling.py`: `allocate`, `audit_draw`), analyst kiểm như một hàng đợi riêng | Nhãn trên flow không flag, kèm xác suất chọn |
| 3. Ước lượng mỗi kỳ | A | `estimate(...)`: FN, recall, FPR theo trọng số nghịch đảo xác suất chọn, CI Korn-Graubard; so cận trên CI với recall_target 0,995 | Báo cáo kỳ; báo động recall dưới mục tiêu thành issue cho B |
| 4. Dựng tập train mới | B | Gộp dữ liệu gốc với nhãn analyst theo quy tắc chống đầu độc bên dưới; preprocessing fit train-only như cũ | Dataset có manifest, hash, tỷ trọng nhãn mới |
| 5. Train và chọn ngưỡng | B | Như `docs/model-lifecycle.md` bước 1: chọn ngưỡng trên validation, không dùng test | Bundle mới |
| 6. Shadow | A | `evaluation/online_pipeline.py`, candidate chỉ ghi điểm | `online-report.json` |
| 7. Cổng R1-R6 | A | `evaluation/promotion_gate.py`, protocol `data/protocols/model-promotion.v1.json`; thêm kiểm trên cohort cố định (bên dưới) | `promotion-decision.json` |
| 8. Nâng model | B đề xuất, C duyệt | PR đổi stage trong registry | Như hiện tại |

Nguyên tắc giữ nguyên: LLM không đổi prediction hay priority; gate không tự deploy; mọi thay đổi production là PR có người duyệt.

## Cách lấy mẫu luồng không flag (bước 2)

- Mỗi flow không flag được chọn độc lập với xác suất `pi` biết trước, quyết định ngay khi flow đến: `u = HMAC-SHA256(salt, run_id:event_id) / 2^256`, chọn khi `u < pi`. Salt giữ kín ở phía C (không vào repo, không vào prompt hay log), đổi theo kỳ. Kẻ tấn công không đoán được flow nào bị kiểm; người kiểm toán có salt thì tái lập được mẫu.
- Phân tầng theo score: tầng gần ngưỡng kiểm dày hơn, tầng score rất thấp vẫn được kiểm với xác suất dương (bắt buộc để ước lượng không chệch).
- Ước lượng phải nhân trọng số `1/pi`. Mô phỏng cho thấy bỏ trọng số với thiết kế phân tầng làm recall ước lượng còn 86,46% khi thật là 99,84%.
- Kết quả mô phỏng v1: CI đúng (độ phủ >= 0,97) nhưng rộng. Với vài trăm đến vài nghìn flow kiểm mỗi kỳ, CI dùng được để **báo động** recall dưới 99,5%, không đủ hẹp để **chứng nhận** recall đạt 99,5%. Tỷ lệ cụ thể cho sản phẩm cần protocol v2 (xem summary của report).
- Flow analyst gọi là attack trong mẫu kiểm phải được người thứ hai kiểm độc lập trước khi tính. Mô phỏng: chỉ 0,1% flow benign bị gán nhầm cũng đủ kéo recall ước lượng từ 99,84% xuống khoảng 98,0% và làm độ phủ CI rơi về 0,03-0,60; kiểm hai người khôi phục độ phủ.

## Quy tắc chống đầu độc khi dựng tập train mới (bước 4)

1. **Giới hạn tỷ trọng nhãn mới.** Nhãn analyst mới chiếm tối đa một tỷ lệ cố định của tập train (đề xuất ban đầu 10%, B chốt trong protocol train), và tối đa một tỷ lệ cố định cho mỗi nhóm có thể bị điều khiển từ ngoài (cùng nguồn, cùng service, cùng kỳ). Phần vượt được lấy mẫu xuống, không bỏ dữ liệu gốc.
2. **Nhãn `false_positive` không tự động thành benign.** Chỉ vào tập train khi: (a) analyst ghi lý do, (b) không nằm trong cụm nhãn hàng loạt bất thường (nhiều flow giống nhau được đánh dấu trong thời gian ngắn), (c) với cụm lớn, có người thứ hai xác nhận. Nhãn từ mẫu kiểm ngẫu nhiên đáng tin hơn nhãn từ hàng đợi alert vì kẻ tấn công không chọn được flow nào vào mẫu.
3. **Cohort cố định để kiểm.** Giữ một cohort đóng băng có nhãn đã kiểm (ví dụ cohort demo từ validation và một cohort lấy từ mẫu kiểm đã qua hai người), không bao giờ đưa vào train. Mỗi model mới phải không tụt recall trên cohort này quá dung sai khai báo trước (đề xuất dùng cùng dung sai R5: recall >= recall production - 0,005), và báo riêng recall trên các nhóm chịu nhiều nhãn mới. Tụt trên cohort cố định trong khi điểm trên dữ liệu mới tăng là dấu hiệu đầu độc.
4. **Theo dõi bất đồng giữa analyst.** Một phần nhỏ mẫu kiểm và alert được giao cho hai analyst độc lập; báo tỷ lệ bất đồng theo analyst, theo loại hành động và theo kỳ. Bất đồng tăng hoặc một analyst lệch hẳn so với nhóm thì dừng dùng nhãn kỳ đó cho train cho tới khi xem lại.
5. **Không dùng nhãn kỳ hiện tại để chọn ngưỡng của chính kỳ đó.** Ngưỡng vẫn chọn trên validation tách riêng, như DEC04.
6. **Ghi nguồn của mọi nhãn trong tập train** (dữ liệu gốc, hàng đợi alert, mẫu kiểm ngẫu nhiên) để đánh giá lại hoặc gỡ nhãn của một kỳ khi phát hiện đầu độc.

## Dữ liệu cần lưu (đề xuất cho C)

Hiện tại bảng `analyst_actions` chỉ gắn với `alert_id` (cột `action_id`, `alert_id`, `action_type`, `reason`, `user_id`, `created_at_ms`), nên không có chỗ ghi nhãn cho flow không bị flag, và `close`/`acknowledge` không nói flow là attack hay benign. Đề xuất (C quyết định schema, không sửa ở PR này):

- **Bảng mẫu kiểm** (ví dụ `audit_samples`): `run_id`, `event_id`, `period_id`, `design_version` (ví dụ `soc-audit-sampling-v1`), `stratum`, `inclusion_prob`, `score`, `model_version`, `threshold`, `selected_at_ms`. Lưu cả số flow không flag theo tầng của kỳ (`N_h`) để ước lượng.
- **Verdict rõ ràng** cho mỗi lần kiểm (trên alert hoặc mẫu kiểm): `verdict` thuộc `attack | benign | unsure`, `reviewer_id` lấy từ credential phía server, `review_round` (1 hoặc 2), `reason`, thời điểm. `unsure` được báo riêng, không gộp vào benign.
- **Không ghi đè**: mỗi lần kiểm là một dòng mới; verdict cuối tính từ các dòng (ví dụ cả hai người đồng ý).
- **Salt** của bộ chọn giữ trong secret store, không trong DB dump, log hay brief.
- API đọc chỉ cho evaluator lấy mẫu kiểm và verdict theo kỳ (không trả feature thô ra ngoài nếu không cần).

## Việc của B

- Chốt trong protocol train: tỷ trọng tối đa của nhãn mới, cách lấy mẫu xuống theo nhóm, nguồn nhãn được phép (mẫu kiểm hai người, `false_positive` có lý do).
- Dựng tập train mới có manifest ghi số nhãn theo nguồn và theo kỳ; preprocessing fit train-only.
- Báo thêm recall trên cohort cố định và trên nhóm có nhiều nhãn mới trong `validation_evidence` của registry, để gate kiểm được.
- Không chọn ngưỡng trên mẫu kiểm của kỳ hiện tại.

## Việc của A

- Duy trì `evaluation/audit_sampling.py` và protocol; viết protocol v2 trước khi dùng cho sản phẩm (tiêu chí báo động thay cho tiêu chí độ rộng CI, sửa Hajek khi tầng rỗng với SRS, tỷ lệ theo số flow thật mỗi kỳ).
- Thêm vào gate (protocol mới, không sửa v1): kiểm cohort cố định và kiểm tỷ trọng nhãn mới từ manifest của B.
- Báo cáo kỳ: FN, recall, FPR ước lượng kèm CI, tỷ lệ bất đồng giữa analyst.

## Giới hạn

- Số liệu đến từ mô phỏng trên validation UNSW-NB15 với analyst giả lập; chưa có analyst thật.
- Trên mạng lớn, số flow kiểm cần thiết tăng theo số flow không flag; cần gộp nhiều kỳ hoặc kiểm theo nhóm flow, mỗi cách cần protocol riêng.
- Các tỷ lệ đề xuất (10% nhãn mới, dung sai 0,005) là điểm bắt đầu để B và C bàn, chưa được kiểm bằng thí nghiệm.
