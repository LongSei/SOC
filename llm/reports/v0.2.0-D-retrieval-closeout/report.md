# v0.2.0-D — evidence retrieval development và source consumer (#29)

Ngày 19/11/2026, branch `v0.3/d-corpus-evaluation`, PR #21. Implementation commit:
`91937b9dbf5cb4f368574471cf60e79ac0b7151b`. Tests chạy trên working tree trước
commit; source hashes được đối chiếu với Git blobs của commit này. Commit evidence
chỉ thêm báo cáo/handoff/checksums, không gán tests cho implementation đã đổi.

## Kết quả actual

| Kiểm tra | Kết quả | Giới hạn |
|---|---|---|
| D/prototype/app producer-consumer tests | 276 passed, 8 skipped | Tám browser cases được chạy riêng; warnings Starlette/pandas hiện có |
| Chrome headless, UI build cuối | 8 passed | API/browser fixtures synthetic; không phải người dùng chấm brief |
| TypeScript/Vite app UI | Exit 0 | Build local, không là CI/deployment acceptance |
| Inventory và raw PDF bytes | 3/3 source hashes khớp; notices PDF CISA/NIST khớp | Policy Zeek từ publisher; CISA copyright clearance để phân phối raw/build chưa được xác nhận |
| HTTP loopback tiến trình riêng | 3/3 Event đúng expected state; source resolve/auth/version/error đạt | B thật, retrieval PDF thật, generator stub; 0 provider calls, không phải live LLM/benchmark/load |
| Metadata validator | Valid | Không thay product/quality/human checks |
| Metadata unit | 26 tests, 28 errors | `KeyError: versions\\v0.1.0\\spec.yaml`, lỗi Windows/POSIX có từ trước task |

Run HTTP `issue29-source-5f1c917bae`: `evt-0001` → not_flagged, `evt-0013` →
brief_ready, `evt-0042` → brief_failed do fault injection. Retry giữ alert ID;
alert vẫn đọc được khi brief lỗi, score/priority không đổi. Citation CISA trả đúng
source ID/corpus/index/PDF page/hash và attribution. Thiếu key → 401, source lạ →
404, corpus version cũ → 409. Đây là ba input development đã định trước, không
lấy tên outcomes làm ground truth detection hoặc báo whole-cohort 50/50.

Browser kiểm text injection hiện literal, không tạo img/script DOM; link nguồn chỉ
HTTPS publisher allowlist, license link CC BY 4.0, 401/403/404/409/503 và brief thiếu
corpus version có thông báo phù hợp. `source-viewer.png` là UI synthetic đã xem
trực quan, không phải output sinh live. Consumer tests dùng handler/store/callback
C thật qua TestClient; smoke riêng có HTTP network/callback loopback thực.

## Nguồn và invariants

Inventory/rights: `source-inventory.json` và `llm/corpus/source-rights.v1.json`.
NIST notice chỉ mô tả copyright ở Hoa Kỳ; Zeek documentation theo CC BY 4.0 có
attribution/changes/external-content exceptions. CISA TLP:WHITE không là giấy phép
copyright. Không đưa PDF/build vào Git, không thay snapshot/hashes hoặc tự ghi
người review. Remote URL thay thế không chứng minh bytes local trùng remote.

Corpus `source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2`,
index `bm25-v1:bdde7901b6efcc3e`, prompt `source-brief-v7`, coverage .75/k3 giữ
nguyên. BriefJob/BriefResult v1.0.0; C vẫn là writer duy nhất, D không ghi state
hoặc đổi prediction/priority. Router D nhận guard quyền đọc do C cung cấp; branch
hiện tại dùng `require_api_key` của C, role branch #51 cần C gắn `require_reader`.
Chưa tuyên bố đã chạy ma trận roles của #51 trên bản ghép này.

## Acceptance và blockers

Development Hit@k/query comparison có evidence lịch sử ở
`llm/reports/v0.3.0-D-job-retrieval/`; lượt closeout không retune/re-run final.
Gold general triage chưa phân biệt đủ relevance theo event; chưa approved/common.
DEC03 và benchmark chính vẫn **blocked**. Danh sách đầu vào/người cung cấp/cách
kiểm lại ở `llm/corpus/v0.2.0-D-DEC03-blockers.md`.

Task `v0.2.0-D` in_progress, PR chưa merge, chưa có independent approval; release
v0.2.0 vẫn not_released. Reviewer C kiểm kỹ thuật/consumer; A+D chốt nguồn/query/gold.
CISA public redistribution và việc chuyển đúng build cho C chưa có xác nhận.
Không dùng việc viết report để ghi acceptance pass. Human rubric/Gemini E2E v0.3
là gate riêng, không thay bằng tests stub, LLM judge hoặc screenshot.

Verification chứa source/input hashes, actual commands/results và artifact digests.
Raw XML/DB/logs chỉ local trong `artifacts/issue29-closeout/`; gói Git giữ summary,
inventory và screenshot nhỏ. Không có API key hoặc runtime flow/prompt trong gói.
