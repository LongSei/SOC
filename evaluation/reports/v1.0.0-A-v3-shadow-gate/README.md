# V3 bỏ TTL vào shadow: online-monitor và cổng thay model (v1.0.0-A)

Task `v1.0.0-A-v3-shadow-gate`, branch `v1.0/a-v3-shadow-gate` từ `v1.0/rc-final`. Phụ thuộc #208 (bundle V3, branch `v1.0/b-v3-candidate` @ `84eba87`) và #204 (thí nghiệm chọn V3). Theo quyết định review vòng 7, mục P1: V3 vào stage shadow cạnh shadow hiện có, production bị chặn (R6) vì chưa có xác nhận sạch; ns-3 không thuộc cổng.

Mọi số ở đây là mô tả. Cohort demo lấy từ validation và đã được xem khi chọn model/ngưỡng; V_B đã dùng để chọn V3 ở #204.

## Vòng MLOps đã chạy

```
[Kiểm tra ngoài phân phối]  TTL benign đổi -> V0 sập recall (#204)
            |
            v
[Candidate V3 bỏ TTL]  #204 chọn, #208 xuất bundle seed 42 (t_R chọn trên V_A)
            |
            v
[Registry stage shadow]  ml/registry/models.v1.json: V3 đứng trước shadow v0.2.0_f2_optimized,
            |            production DEC04 giữ nguyên
            v
[online-monitor shadow]  CI run 48985181114: production DEC04 phục vụ, V3 chấm song song,
            |            cohort demo + shifted, parity, PSI, ttl_drift
            v
[Cổng R1-R5]  CI run 48985181135 (model-promotion, push): eligible_for_promotion_pr
            |
            v
[R6 lên production]  BỊ CHẶN: V_B không độc lập (đã dùng ở #204), chưa có xác nhận sạch.
                     Từ protocol v2 máy tự chặn qua promotion_blocked (xem mục R6).
```

## Thay đổi

- Lấy đúng file từ `origin/v1.0/b-v3-candidate` (`84eba87`): `ml/reports/v1.0.0-B-v3-candidate/bundles/v3/seed-42/` (5 file), `ml/feature_parity.py`, `ml/reports/v1.0.0-B-feature-parity/feature-parity.json`. Không lấy cả branch.
- Registry: thêm `v1.0.0-B-v3-nottl-seed-42`, stage `shadow`, manifest sha256 `d91683202b73daffd8cfcbb45c1fda5c60064707632ace14e99d0411ad6912b3`, ngưỡng 0.7239787995642257, bằng chứng `metadata.json` pointer `/evaluation/at_threshold/V_B`. Đặt trước entry shadow cũ để online monitor và workflow model-promotion chọn V3 làm candidate. Production DEC04 và entry khác giữ nguyên.
- Test vùng A (`tests/evaluation/test_online_pipeline_registry.py`, `tests/evaluation/test_promotion_gate.py`) chịu được entry shadow thêm sau.
- Bundle load qua `ml.adapter.PredictionAdapter` với t_R của registry; model_version và hash manifest khớp.

## CI (commit `f848ecc68d2c7f19d6837945bfe0693ff8d087d7`)

| Workflow | Run | Kết quả | Ghi chú |
|---|---|---|---|
| online-monitor | 48985181114 | success | candidate = V3 (registry stage shadow), production = DEC04 |
| model-promotion | 48985181135 (push) | success | gate R1-R5 với V3; không có base nên bước R6 không chạy |
| ci | 48985181069 | failure | `tests/app/test_ml_serving_guard.py` giả định đúng 1 model shadow |
| container | 48985181070 | failure | bước rollback: `deployment/container_smoke.py --stage shadow` cần đúng 1 model shadow |

## CI sau khi sửa (commit `8c68bbe7ce4b695eeee7793e8781d124cb2049ac`)

| Workflow | Run push | Run pull_request | Kết quả |
|---|---|---|---|
| ci | 48988691179 | 48988696507 | success |
| container | 48988691157 | 48988696520 | success (gồm bước rollback `container_smoke.py model --stage shadow`) |
| online-monitor | 48988691274 | - | success |
| model-promotion | 48988691169 | 48988696491 | success; run PR: protocol `model-promotion.v2.json` (sha256 `ab32568970d4...` khớp file), candidate V3, R1-R5 `eligible_for_promotion_pr`, R6 (base `rc-final`) `production_changed: false`, đạt |
| release-gate | - | 48988696583 | success |

File trong thư mục này: `online-report-summary.json` (tóm tắt online-report và run id), `promotion-decision.json` (bản sao quyết định gate từ run 48985181135), `r6-transition.json`, `cluster-ci.json`. File đầy đủ nằm trong artifact của run.

## Quyết định cổng cho V3

| Điều kiện | Kết quả | Số |
|---|---|---|
| R1 registry | đạt | schema hợp lệ, đúng 1 production, V3 ở shadow |
| R2 bundle | đạt | sha256 manifest V3 và DEC04 khớp registry; cả hai load qua adapter |
| R3 offline | đạt (máy) | V_B tại 0.72398: recall 0.99721 (TP 5003, FN 14), FPR 1.391%. V_B là tái lập sau khi chọn, không độc lập |
| R4 vận hành shadow | đạt | cohort demo và shifted đủ; parity đạt; candidate_errors 0; prediction error báo Not flagged 0; 4 acceptance đều true |
| R5 chất lượng shadow | đạt | demo: recall 1.000 vs 1.000; alert 286 vs 286 (tỷ số 1.00) |
| R6 lên production | **bị chặn (máy, protocol v2)** | V3 có `promotion_blocked` trong registry; xem dưới |

Quyết định máy: `eligible_for_promotion_pr`. Quyết định của nhóm: V3 ở lại shadow.

### R6

- Trên branch này production không đổi: `transition` cho `production_changed: false`, đạt.
- Protocol v1 (trước commit `d9155a8`), kiểm giả định (head đặt V3 production, DEC04 xuống shadow, dùng quyết định của run 48985181135): `check_transition` trả **đạt**. Máy không biết "chưa có xác nhận sạch".
- Protocol v2 (mục "R6 tự chặn" bên dưới): cùng kiểm giả định trả **không đạt**, exit 1.

## Số shadow chính (cohort demo, 1.000 event, 263 attack)

| | Production DEC04 (t_R 0.61730) | Candidate V3 (t_R 0.72398) |
|---|---|---|
| Recall | 1.000 (263/263) | 1.000 (263/263) |
| Alert | 286 | 286 |
| FP | 23 | 23 |
| FPR (P2) | 3.12% [2.09%; 4.64%] | 3.12% |
| Precision | 0.920 | 0.920 |

- Đồng thuận demo 1.000 (286 cả hai gắn cờ, 714 cả hai không); Spearman score 0.784.
- Cohort shifted (nhân sbytes, dbytes, sload, dload; không có nhãn): production gắn cờ 286, V3 gắn cờ 294 (8 event chỉ V3 gắn cờ), đồng thuận 0.992.
- Drift: 4/4 cửa sổ alarm ở cả hai cohort (kênh dữ liệu, độc lập với model); ttl_drift 0 cửa sổ alarm.
- Shadow trong run model-promotion cho cùng số với run online-monitor.

## CI theo cụm (mô tả, không thuộc luật pass)

Code `evaluation/cluster_ci.py` từ PR #199 (commit `d9147b5`, chưa có trong `rc-final`), chạy từ file tạm ngoài repo.

- R5 (demo): dự đoán từng event chấm lại bằng đúng hai bundle theo registry; số tp/fp khớp online-report. Cohort demo trải 313 giây nên khóa 15 phút chỉ cho 2 cụm: mọi chỉ số `insufficient_clusters` (cần >= 5 cụm), không có CI.
- R3 (V_B): `not_available`, vì score từng dòng V_B không có trong repo. Bối cảnh từ #208 (không tính lại ở đây, CI cụm time15 95%, điểm %): seed 42 dRecall V3-V0 -0.120 [-0.292; +0.041], dFPR +0.069 [+0.045; +0.094]; 5 seed mới dRecall -0.136 [-0.225; -0.053], dFPR +0.045 [+0.024; +0.069].

## Đích rollback tách khỏi stage shadow (sửa vùng C, A làm thay, cần Dung review)

Registry gộp hai nghĩa của stage `shadow`: "candidate chạy song song" và "đích rollback". Code và test vùng C giả định đúng một model shadow, nên ci và container đỏ ở commit `f848ecc` (`deployment/container_smoke.py --stage shadow`: "registry cần đúng 1 model shadow, có 2"; `tests/app/test_ml_serving_guard.py` lỗi lúc collect; 1 test trong `tests/app/test_container_files.py`).

Cách sửa (protocol `data/protocols/model-promotion.v2.json`, người dùng A cho phép sửa vùng B và C):

- Registry: trường tùy chọn `rollback_target: true`, đặt trên `v0.2.0_f2_optimized` (commit `90f920d`). Validate (`evaluation/promotion_gate.py`): tối đa một entry, giá trị chỉ `true`, entry đó ở stage shadow (không phải production).
- `deployment/container_smoke.py` (commit `8c68bbe`): `--stage shadow` chọn entry `rollback_target: true`; không entry nào có trường này thì giữ hành vi cũ (đúng 1 model shadow). Đánh dấu sai (hai entry, giá trị khác true, không ở shadow) thì smoke báo lỗi.
- `tests/app/test_ml_serving_guard.py` lấy bundle rollback theo cùng luật. `deployment/RUNBOOK.md` mục rollback ghi luật mới.
- Test mới (`tests/app/test_container_files.py`): chọn đúng entry đánh dấu khi có 2 shadow (cả khi đảo thứ tự); không đánh dấu thì 1 shadow vẫn chạy, 2 shadow vẫn báo lỗi như cũ; 3 trường hợp đánh dấu sai bị từ chối.
- Không sửa `.github/`. Workflow container vẫn gọi `container_smoke.py model --stage shadow`.

## R6 tự chặn (protocol v2)

- Protocol mới `data/protocols/model-promotion.v2.json` (commit `ed0da19`, trước code). v1 giữ nguyên; R2-R5 và hằng số không đổi.
- Registry: trường tùy chọn `promotion_blocked: {reason, until}` trên V3. `reason`: V_B đã dùng để chọn ở #204, chưa có xác nhận sạch. `until`: có xác nhận trên dữ liệu chưa dùng để chọn, khai báo trước, B và C duyệt; gỡ chặn bằng PR riêng xóa trường trước PR nâng model.
- Luật (commit `d9155a8`): entry có `promotion_blocked` không được ở production (lỗi schema R1); R6 trượt khi PR đổi production sang entry có `promotion_blocked` ở registry base hoặc head. Vì kiểm cả base, xóa trường trong cùng PR nâng model vẫn bị chặn.
- Bằng chứng (`r6-transition.json`): base = registry đã commit, head giả định V3 production và DEC04 xuống shadow, quyết định gate là `eligible_for_promotion_pr` của run 48985181135. Kết quả `passed: false`, exit 1, 3 lý do (head không hợp lệ, `promotion_blocked` ở base và ở head). Head xóa trường trong cùng PR: vẫn `passed: false`, 1 lý do (`promotion_blocked` ở base).
- Test (`tests/evaluation/test_promotion_gate.py`): R6 trượt khi đưa entry `promotion_blocked` lên production (kể cả xóa trường cùng PR); R6 vẫn đạt với candidate không bị chặn; schema của hai trường; protocol v2 giữ R2-R5 của v1; PR giả định đưa V3 lên production với quyết định gate thật bị chặn.
- Giới hạn: máy chỉ kiểm có/không có `promotion_blocked`, không kiểm bằng chứng xác nhận sạch. Workflow `model-promotion` không đổi: comment đầu file và bộ lọc `paths` vẫn ghi protocol v1 (vùng C sửa sau nếu cần); workflow vẫn chạy khi PR sửa registry hoặc `promotion_gate.py`, và `promotion-decision.json` ghi đường dẫn và sha256 protocol v2.

## Câu được nói / không được nói

Được nói:

- Bỏ TTL loại được đường tắt gây sập (V0 0,22% -> V3 99,74% recall khi TTL benign) mà vẫn đạt luật không kém hơn khai báo trước (#208) và qua cổng shadow R1-R5.
- V3 đã chạy shadow cạnh production trên sản phẩm thật trong CI; trên cohort demo V3 cho cùng recall và cùng số alert với DEC04.
- R6 bị chặn vì V_B đã dùng để chọn ở #204; V3 chưa có xác nhận sạch.

Không được nói:

- V3 đã xác nhận trên dữ liệu chưa thấy (V_B không độc lập, cohort demo lấy từ validation).
- V3 sẵn sàng production, hay cổng "duyệt" V3 lên production.
- V3 tổng quát hóa ngoài phân phối hay trên ns-3 (ns-3 chỉ là phụ lục mô tả, không thuộc cổng).
- R5 là bằng chứng thống kê (demo 1.000 event, 2 cụm thời gian).

## Tái lập

```sh
python -m evaluation.promotion_gate validate --registry ml/registry/models.v1.json
gh run download 48985181114 -n online-monitor-48985181114
gh run download 48985181135 -n model-promotion-48985181135
python -m evaluation.promotion_gate gate --registry ml/registry/models.v1.json \
  --candidate v1.0.0-B-v3-nottl-seed-42 --shadow-report <online-report.json> \
  --output promotion-decision.json
```
