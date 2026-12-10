# Bản xem trước tích hợp `v1.0/a-integration-preview` (2026-12-10)

**Không merge branch này.** Branch chỉ dùng để quay clip e2e trên bản gộp các PR sản phẩm đang mở. Không có PR
vào `main`. Mỗi PR vẫn được review và merge riêng theo quy trình repo; khi một PR đổi head, bản này không tự cập nhật.

- Base: `origin/main` tại `f17c793`.
- Cách gộp: `git merge --no-ff` từng head theo thứ tự phụ thuộc ghi trong PR body (không squash, không rebase).
- Không gộp PR RAG lab (#131 và các PR có base `v1.0/d-rag-lab`).

## PR đã merge (theo thứ tự)

| Thứ tự | PR | Branch | Head đã merge | Xung đột |
|---:|---|---|---|---|
| 1 | #118 | `fix/manifest-sync-100` | `c3e131f` | không |
| 2 | #116 | `fix/b-ml-runtime-configuration` | `b425418` | không |
| 3 | #125 | `v1.0/c-metrics-events-api` | `ce2bee9` | PACKAGE_MANIFEST |
| 4 | #151 | `v1.0/c-brief-result-metric` (stack trên #125) | `3b2f1af` | không |
| 5 | #148 | `v1.0/b-feature-parity` | `f98c786` | PACKAGE_MANIFEST |
| 6 | #121 | `v1.0/a-online-monitor` (stack trên #115) | `0d62397` | PACKAGE_MANIFEST |
| 7 | #127 | `v1.0/a-model-promotion` (stack trên #121) | `fe555ce` | không |
| 8 | #132 | `v1.0/a-promote-dec04` (stack trên #127) | `bd23566` | PACKAGE_MANIFEST, `deployment/server.env.example` |
| 9 | #162 | `v1.0/a-monitor-status-export` (chồng #160 -> #153 -> #129 -> #121) | `814d2ec` | PACKAGE_MANIFEST |
| 10 | #163 | `v1.0/c-dashboard-model-health` (chồng #133 -> #130 -> #124) | `991b071` | PACKAGE_MANIFEST |
| 11 | #135 | `v1.0/c-ui-feature-deviation` | `69e9db7` | PACKAGE_MANIFEST |
| 12 | #137 | `v1.0/d-ui-brief-sources` | `c515ff1` | PACKAGE_MANIFEST |
| 13 | #145 | `v1.0/c-ui-safety-copy` | `779817f` | PACKAGE_MANIFEST, `FlowDetailsModal.tsx`, `llm/handoff/v1.0.0/artifact-manifest.json` |
| 14 | #146 | `v1.0/d-brief-safety-copy` | `fa8a2e4` | PACKAGE_MANIFEST |
| 15 | #149 | `v1.0/c-release-gate` | `4cfc35a` | PACKAGE_MANIFEST |
| 16 | #114 | `v1.0/a-e2e-scenarios` | `d60baba` | PACKAGE_MANIFEST |

PR có mặt vì là base của stack ở trên (merge head của PR trên cùng kéo theo các commit này, không merge riêng):
#115 `v1.0/a-demo-cohort-encoding` `6ee80be`, #124 `v1.0/c-container` `833f814`, #129 `v1.0/a-monitor-v2` `4948bc6`,
#130 `v1.0/c-monitoring-stack` `5c2bd22`, #133 `v1.0/c-ops-dashboard` `0f4efb1`, #153 `v1.0/a-monitor-psi-recal` `4f487f7`,
#160 `v1.0/a-monitor-ttl-drift` `f73c72f`.

## PR bị bỏ

Không bỏ PR nào trong danh sách ứng viên. Không có xung đột ý nghĩa contract/ML/policy phải bỏ PR.
Ngoài phạm vi theo yêu cầu: #131 và các PR base `v1.0/d-rag-lab` (RAG lab).

## Cách giải xung đột

- **`PACKAGE_MANIFEST.sha256`** (mọi lần): mọi path nằm trong hunk xung đột được tính lại sha256 từ nội dung file
  đã merge trong cây làm việc; dòng ngoài hunk giữ nguyên; giữ thứ tự byte của path. Sau mỗi merge kiểm
  `sha256sum -c` toàn bộ manifest: 0 dòng lệch. Không có path nào bị xóa.
- **#132 `deployment/server.env.example`**: #116 và #132 đặt cùng giá trị `SOC_ML_BUNDLE_DIR` (seed 42) và
  `SOC_ML_THRESHOLD_OVERRIDE` (t_R); chỉ khác chú thích. Lấy chú thích của #132 (đề xuất nâng production, có
  hướng dẫn rollback). Giá trị cấu hình không đổi nên không có ý nghĩa ML/policy khác.
- **#145 `app/ui/alerts/FlowDetailsModal.tsx`**: hai import khác nhau ở cùng dòng (`FeatureDeviationChart` của
  #135, `SCORE_HINT` của #145). Giữ cả hai.
- **#145 `llm/handoff/v1.0.0/artifact-manifest.json`**: xung đột đã biết ở dòng hash `app/ui/brief/IncidentBrief.tsx`.
  File `IncidentBrief.tsx` tự merge và trùng đúng bản của #137 (sha256 `c89f460a...`); dòng hash lấy theo file đã
  merge (tức phía #137), rồi dòng `artifact-manifest.json` trong PACKAGE_MANIFEST được tính lại.

## Commit chỉ cho bản xem trước (không thuộc PR nào)

`preview(ui): chỉ cho bản xem trước tích hợp, nối huy hiệu Đang tạo`: hai chỗ #145 ghi là C còn thiếu sau khi
#137 và #145 cùng merge:

1. `app/ui/App.tsx`: truyền `alert={briefAlert}` cho `IncidentBrief` (để panel hiện huy hiệu "Đang tạo" khi chưa có BriefResult).
2. `app/ui/alerts/AlertRow.tsx`: ô "Đang tạo" thành nút gọi `onViewBrief`.

Đây là thay đổi vùng C để quay clip, không đề xuất merge từ branch này; C quyết định có làm trong PR riêng hay không.

## Phần thêm cho clip (vùng A, `evaluation/e2e/`)

- `evaluation/e2e/clips.py`: 11 kịch bản S01-S11, mỗi kịch bản một clip có overlay tiếng Việt và bất biến tự động.
- `evaluation/e2e/llm_fault_launcher.py`: chạy uvicorn sau khi cài lỗi giả lập (503/429 của provider trong process,
  giữ generator stub tới khi có file). Không đổi code sản phẩm.
- `evaluation/e2e/encode_clips.py`: webm -> `SNN-<slug>.mp4`, trích khung hình để xem kiểm.
- `evaluation/e2e/scenarios.py`: thêm thuộc tính `launcher` cho `Server` (mặc định `uvicorn`, hành vi cũ giữ nguyên).
- `.github/workflows/e2e-clips.yml`: chạy khi push branch này: job clip (S01-S09, S11), job cổng phát hành (#149),
  job Grafana (S10, compose profile monitoring).

## Kiểm tra trên bản tích hợp

- `python scripts/test_validate_specs.py`: 31 test OK.
- `python scripts/validate_specs.py`: metadata hợp lệ.
- `shasum -a 256 -c PACKAGE_MANIFEST.sha256`: 0 dòng lệch.
- Test sản phẩm và clip chạy trên GitHub Actions (CI và `e2e-clips`), không chạy trên máy cá nhân. Kết quả
  ghi trong báo cáo clip, không ghi ở đây để tránh gán kết quả cho commit khác.
