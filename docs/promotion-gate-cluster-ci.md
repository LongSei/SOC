# Khoảng tin cậy theo cụm trong cổng thay model (chỉ báo cáo)

Issue #193. Protocol: `data/protocols/promotion-gate-cluster-ci.v1.json`. Code: `evaluation/cluster_ci.py`, gọi từ `evaluation/promotion_gate.py`.

## Vì sao

Gate R3 và R5 (`data/protocols/model-promotion.v1.json`) so chỉ số điểm với ngưỡng. Lỗi của model dồn theo host và theo khoảng thời gian, nên các flow không độc lập và CI i.i.d. theo dòng hẹp hơn thực tế (#159). Candidate có thể qua gate chỉ vì hơn production do mẫu. CI theo cụm cho người duyệt PR nâng model thấy độ chắc của khác biệt.

## Gate ghi gì

- `gates[R3_offline_validation].details.cluster_ci`: recall, FPR, precision của candidate tại ngưỡng registry trên tập xác nhận.
- `gates[R5_shadow_quality].details.cluster_ci`: recall, FPR, precision của production và candidate, hiệu recall, hiệu FPR và tỷ số số alert, ghép cặp trên cùng mẫu cụm.
- Mỗi chỉ số: điểm, CI 95% theo cụm, CI 95% i.i.d., tỷ số độ rộng, design effect, số cụm trong mẫu số. Dưới 5 cụm: `insufficient_clusters`, không ghi CI. Từ 5 đến 29 cụm: `few_clusters: true`.
- `informational_checks` so cận CI với hằng số của R3/R5 (recall_target 0,995; non-inferiority 0,005; trần alert 1,10). `affects_pass: false`.
- `promotion-summary.md` có mục "Khoảng tin cậy 95% theo cụm".

Luật pass, `decision` và mọi hằng số của model-promotion.v1 giữ nguyên. Đổi luật dựa trên CI theo cụm cần protocol mới được B và C đồng ý.

## Input

```sh
python -m evaluation.promotion_gate gate --registry ml/registry/models.v1.json --candidate VERSION \
    --shadow-report online-report.json --output promotion-decision.json \
    [--validation-events v_b_events.csv] [--shadow-events demo_events.jsonl]
```

- `--validation-events` (CSV hoặc JSONL): `label`, `score` (hoặc `pred`), tùy chọn `stime`, `srcip`, `dstip`, `period`.
- `--shadow-events`: `label`, `production_pred`, `candidate_pred` (rỗng là không có dự đoán, tính là không phát hiện và được đếm), tùy chọn `stime`, `srcip`, `dstip`, `period`.
- Khóa cụm: cặp host không thứ tự x khối 15 phút nếu có `srcip` và `dstip`; nếu không thì khối 15 phút theo `stime`. Có `period` thì lấy lại phân tầng theo đợt.
- Thiếu input hoặc input sai: `cluster_ci.status = not_available` kèm lý do; lỗi tính toán: `error`. Cả hai không làm gate fail.
- Nhãn, `stime`, `srcip`, `dstip`, `period` chỉ đọc trong evaluator.

## Trạng thái hiện tại (2026-12-12)

- Workflow `model-promotion` chưa truyền input per-event, nên cả R3 và R5 ghi `not_available`.
- R3 cần score từng dòng của V_B (B xuất từ lần chạy chọn ngưỡng, kèm `stime`, `srcip`, `dstip`, `period` từ metadata evaluator).
- R5 cần `online_pipeline` xuất dự đoán từng event của cohort demo. Cohort demo hiện có 1.000 event trong khoảng 5 phút và không có `srcip`/`dstip`, nên khóa 15 phút chỉ cho 1-2 cụm: R5 sẽ là `insufficient_clusters` cho đến khi có cohort dài hơn hoặc có khóa host.
