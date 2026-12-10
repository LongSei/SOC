# v1.0.0-A: Audit an toàn hiển thị UI và brief trước v1.0.0

Trạng thái: checklist khai báo trước, commit trước khi bắt đầu đọc code để audit. Kết quả sẽ được thêm vào phần sau trong commit riêng; checklist này không sửa sau khi audit bắt đầu.

## Checklist khai báo trước

Mỗi phát hiện được gắn đúng một mục chính (C1-C6) và một mức độ.

| Mục | Yêu cầu |
|---|---|
| C1 | Chỉ triage nhị phân. Không có nhãn "High", tầng `t_H` hay bậc ưu tiên ba mức khi policy là `binary-review`. |
| C2 | Score không hiển thị như phần trăm, "xác suất"/"probability", "confidence" hay "độ chắc chắn". |
| C3 | "Not flagged"/không cảnh báo không được trình bày như an toàn, sạch, benign/Normal đã xác nhận. |
| C4 | Category tấn công (Tier-2, kể cả tập conformal) không phải kết luận chính và phải đi kèm cảnh báo về mơ hồ (khoảng 84% vector feature của flow trùng hệt flow thuộc category khác). |
| C5 | Brief (LLM hoặc fallback) không khẳng định xâm nhập đã xác nhận. |
| C6 | LLM lỗi/timeout vẫn giữ alert và trạng thái hiển thị đúng (alert xem được, không bị ẩn hay đổi priority). |

Mức độ:
- `high`: người dùng cuối thấy trực tiếp trên UI/brief và có thể hiểu sai kết luận (ví dụ score hiện thành %, "safe").
- `medium`: chuỗi trả về UI/API hoặc docs hướng người dùng có thể dẫn tới hiểu sai, hoặc thiếu cảnh báo bắt buộc.
- `low`: tên biến/khóa nội bộ, comment, hoặc diễn đạt mơ hồ không hiển thị trực tiếp.

## Phạm vi khai báo trước

1. `origin/main` tại `f17c793`: `app/ui/`, chuỗi trả về UI trong `app/backend/`, template brief/fallback trong `llm/` và `app/ui/brief/`, README và docs demo hướng người dùng.
2. PR UI đang mở (chỉ đọc, không push): #135 (`v1.0/c-ui-feature-deviation`), branch `v1.0/d-ui-brief-sources` (nếu đã có trên remote/PR), #133 (`v1.0/c-ops-dashboard`), Tier-2 #122/#123, branch `v1.0/b-tier2-conformal` (nếu có).

## Phương pháp khai báo trước

- Đọc thủ công các file hiển thị và grep theo mẫu: `%`, `probab`, `xác suất`, `confidence`, `độ tin`, `chắc chắn`, `High`, `t_H`, `safe`, `an toàn`, `sạch`, `benign`, `Normal`, `confirmed`, `xác nhận`, `xâm nhập`, `category`, `attack_cat`.
- Một mẫu chỉ được ghi là vi phạm khi chuỗi đến được người dùng (UI, brief, API trả về UI, docs hướng người dùng) hoặc khi nó là mặc định sinh ra chuỗi đó. Chuỗi trong test, comment nội bộ hoặc câu phủ định ("không phải xác suất") không phải vi phạm.
- Sửa ở main: copy tối thiểu trong PR riêng theo owner (C hoặc D). Vi phạm trong PR đang mở chỉ ghi lại và đề xuất cho owner.
- Test hồi quy nhẹ quét chuỗi UI/template với allowlist rõ ràng.

---

## Kết quả audit (thêm sau khi audit, checklist ở trên không đổi)

Danh sách đầy đủ có file:dòng, mục, mức độ và đề xuất: `findings.json` (15 mục: 9 ở main, 6 ở PR/branch đang mở).

### Commit đã đọc

| Phạm vi | Commit |
|---|---|
| main | `f17c793` |
| #135 `v1.0/c-ui-feature-deviation` | `69e9db7` |
| #133 `v1.0/c-ops-dashboard` | `607a97b` |
| #122 `feat/b-attack-category-tier2` | `79d13c3` |
| #123 `v1.0/b-tier2-review-fixes` | `6ab3e5e` |
| `v1.0/b-tier2-conformal` (chưa có PR) | `be315e9` |
| #117/#119 `v1.0/d-fallback-review-fixes` (fallback D) | `8506c35` |
| `v1.0/d-ui-brief-sources` | chưa push, chưa có PR; chỉ xem lướt bản đang làm, không tính là review chính thức |

### Số phát hiện theo mục

| Mục | main: vi phạm | main: thiếu chú thích | PR/branch mở | Ghi chú |
|---|---|---|---|---|
| C1 binary triage | 5 (M1 high; M2, M4, M9 medium; M3 low) | 0 | 1 low (P2) | |
| C2 score không là xác suất | 1 (M6 medium) | 1 (M5 low) | 1 low (P4) | Không có chỗ nào hiện score thành % |
| C3 Not flagged không là an toàn | 0 | 0 | 0 | Câu core D, prototype, README, #133, #135 đều có phủ định đúng |
| C4 category Tier-2 phụ, có cảnh báo mơ hồ | không áp dụng (main chưa hiển thị category) | 0 | 1 medium (P3), 1 low (P5) | Cần chốt trước khi nối Tier-2 vào UI |
| C5 brief không khẳng định xâm nhập | 1 (M7 medium, chỉ brief mock) | 0 | 0 | Đường LLM thật có prompt + guard `llm/factuality.py`; stub ghi "không xác nhận xâm nhập" |
| C6 LLM lỗi vẫn giữ alert | 0 | 1 (M8 low) | 0 | Alert commit trước brief (`ingest_service.py`), test `test_llm_outage_preserves_alert`, `test_worker_exception_keeps_alert_and_marks_failed` |

Tổng ở main: 9 phát hiện, gồm 7 vi phạm (M1 high; M2, M4, M6, M7, M9 medium; M3 low) và 2 thiếu chú thích mức low (M5, M8). Theo owner: C có M1-M8, D có M9.

### Sửa ở main (PR riêng theo owner, draft)

- C: PR #145, branch `v1.0/c-ui-safety-copy` sửa M1-M8 (nhãn và màu theo policy binary-review, chú thích score, chữ brief mock, trạng thái brief trong bảng).
- D: PR #146, branch `v1.0/d-brief-safety-copy` sửa M9 (câu core Medium -> "cần xem xét (Review Required)", cập nhật hash handoff D).

### Vi phạm trong PR đang mở (không push vào branch người khác; chuyển owner)

- B (#122/#123, conformal): P3, P4. Trước khi nối Tier-2 vào contract/UI, output và README cần mang cảnh báo category là giả thuyết phụ, mơ hồ (84% attack được flag trên dev split có vector trùng hệt flow category khác, nguồn PR #131 `llm/lab/reports/v2-run-48348201937/README.md`), và không hiện `attack_category_score`/`target_coverage` dạng phần trăm.
- C (#133): P2, thêm ghi chú binary-review cho panel "Alert theo priority" của dashboard Tổng quan.
- D (`v1.0/d-ui-brief-sources`, khi mở PR): P5, thêm vế mơ hồ category vào ghi chú thẻ category. #119: đổi parity Medium sau khi PR D safety copy merge.
- #135: không có vi phạm.

### Test chặn hồi quy

`tests/evaluation/test_ui_display_safety.py` quét UI (`app/ui`, `prototype/ui`), chuỗi backend trả về UI, template brief (`llm/worker.py`, `llm/prompt.py`, `llm/fallback.py` nếu có) và docs demo theo các luật: score thành %, từ xác suất/confidence, "điểm rủi ro", nhãn Safe/Benign/An toàn, Not flagged đi cùng an toàn mà không phủ định, khẳng định xâm nhập, token High/Critical/t_H trong file UI chưa review, tô màu score theo ngưỡng cứng, hiển thị category thiếu cảnh báo mơ hồ. Mỗi luật có mẫu đúng/sai kiểm riêng.

- `ALLOW`: ngoại lệ lâu dài có lý do; entry hết khớp thì fail.
- `PENDING` và `POLICY_AWARE_PENDING`: vi phạm main đang chờ PR C/D; entry hết khớp chỉ in ra, không fail, để thứ tự merge không làm CI đỏ. Xóa entry sau khi PR sửa merge.
- `test_binary_review_core_statement_has_no_graded_tier` là xfail không strict cho tới khi PR D merge.

Giới hạn: test là quét chuỗi theo dòng, không render UI; phủ định cùng dòng được miễn trừ nên câu phủ định đặt sai chỗ có thể lọt. Mục C1 phụ thuộc policy nên phần lớn kiểm bằng đọc tay; test chỉ buộc các file render tầng priority phải nhắc tới binary-review.
