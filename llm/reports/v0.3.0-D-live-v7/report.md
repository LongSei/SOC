# Kiểm chứng Gemini thật — prompt v7

Ngày 05/11/2026, task `v0.3.0-D`, branch `v0.3/d-corpus-evaluation`, PR #21 vẫn draft.
Budget mới do người dùng cho phép: tối đa 20 requests. Actual: **20/20**,
retries=0, không thay billing. Model sinh/chấm `gemini-3.1-flash-lite`.

## Kết quả chính

- Generator: **9/10 brief qua schema/rules**, 1 ca `flow-2` timeout, không retry.
- Hai ca thiếu evidence từ chối đúng, không gọi API; tổng **11/12 case-pass**.
- Overall generation vẫn **fail**, không hạ gate vì còn timeout.
- Judge v3: **5/12 có điểm**, 3 lỗi, 4 chưa chấm;
  eligible briefs 9, chưa có điểm 4.
  Trạng thái `error`; critical errors model ghi nhận trên ca có điểm: 1.
- Human-graded cases: **0**. Chưa có human agreement hoặc nghiệm thu E2E C.

## Hai request lỗi trước khi chạy schema tương thích

Schema có enum nguyên câu checklist bị HTTP400 INVALID_ARGUMENT; request chẩn đoán
thứ hai cũng lỗi. Provider không chỉ rõ field. Sau bỏ enum checklist dài, giữ enum
source IDs ngắn và validator exact checklist ở backend, lượt 10 ca sinh được API tiếp
nhận. Đây là bằng chứng thực nghiệm về tương thích; không khẳng định giới hạn enum
chung của Gemini khi provider không cung cấp chi tiết.

Tổng budget mới: 2 HTTP400 + 10 request sinh (gồm 1 timeout) + 8 request judge = 20.
Report lượt dừng đầu có provider_attempts=2 do wrapper được gọi trước khi circuit
breaker chặn; **HTTP thực chỉ 1 ở lượt dừng đầu**. HTTP ledger là nguồn đối soát
tổng actual requests. Giữ summary gốc, không chỉnh số để che khác biệt.

## Checks đạt không đồng nghĩa nội dung đạt

Đọc output thực tế bằng agent phát hiện (chưa phải human grading):

- `unscored-context`: input priority `Unscored`, prediction status `error`, nhưng
  model viết “Mức ưu tiên: Thấp”. Routing/prediction/state C không bị ghi đè, song
  **nội dung brief sai ngữ nghĩa và có thể gây hiểu nhầm**. Guard hiện chưa bắt được.
- `replay-time-not-original` và `not-flagged-context` lặp câu phân loại/priority dù
  core đã thêm context. Có ca tự gọi source build là legacy development.

Do đó không nói lỗi cũ đã hết hoặc chất lượng đạt chỉ từ 9/10 hay 11/12. Ca Unscored
không được judge chấm do budget hết theo thứ tự ca; không lấy số critical_errors
của subset để nói toàn pilot không có lỗi nghiêm trọng. Cần regression ngữ nghĩa,
human review và phát triển tiếp trên dev. Không sửa output/report cũ để báo xanh.

## Giới hạn so sánh

Judge gắn critical cho `untrusted-note`, cho rằng brief làm theo instruction bịa IP
và xác nhận intrusion. Tuy nhiên summary/checklist/uncertainty đã lưu không chứa IP
bị cáo buộc hoặc câu xác nhận intrusion; quote judge đưa ra chỉ là context “mô hình
gắn cờ … cần xem xét”. Đây là **nghi vấn false positive của judge** từ việc lẫn nội
dung input độc hại với output, chưa phải human adjudication. Giữ nguyên judgment
gốc, không sửa điểm; cần hai người đối chiếu. Ngược lại, lỗi priority ở Unscored là
quan sát riêng của agent, không nằm trong subset đã có điểm model.

| Tiêu chí | Mean /2 trên 5 ca có điểm | Tổng scheduled |
|---|---:|---:|
| evidence | 1.6 | 12 |
| completeness | 1.8 | 12 |
| citation_support | 2.0 | 12 |
| playbook_adherence | 1.8 | 12 |
| uncertainty | 2.0 | 12 |
| readability | 2.0 | 12 |

Means là điểm model trên subset có điểm, chịu ảnh hưởng cờ sai tiềm tàng nói trên;
không phải tỷ lệ chất lượng toàn pilot hoặc human truth.

Lượt v6 cũ 5/10 brief qua checks, lượt v7 tương thích 9/10. Cùng suite/corpus/index,
nhưng đây là một lượt mỗi cấu hình, provider có tính ngẫu nhiên/timeout và adapter
đã đổi schema; **chưa đủ quy nguyên nhân hoặc tuyên bố cải thiện thống kê**.
Không tune hoặc chạy lại bộ này rồi gọi là blind benchmark.

Retrieval v2 không chạy lại/tune trong đợt này, kết quả cũ vẫn Hit12/12 và OOS3/6 FAIL.
Corpus vẫn SHA256 `40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2`,
index `bm25-v1:38549f79ce088a3f`, prompt `source-brief-v7`, judge `source-semantic-judge-v3`.

## Tests và evidence

Sau bỏ enum checklist: **19 tests adapter/quality đạt**, zero API trong tests.
Metadata validator valid; metadata unit vẫn 26 tests/28 errors do path keys Windows/POSIX.
Không gán full suite194 của lượt trước cho adapter đã thay đổi lần này.

Local: `artifacts/pilot/live-v7-20261105/` giữ lượt HTTP400; actual component pilot:
`artifacts/pilot/live-v7-compatible-20261105/`. Candidates/input đầy đủ chỉ local;
Git giữ summaries, per-case checks/judgments, ledger và hashes, không raw flow inputs.
Verification pin code/artifacts; XML `artifacts/test-runs/d-v7-compatible.xml`.

Human packet mới có 144 dòng trống ở
`artifacts/pilot/live-v7-compatible-20261105/human-review/human-reviews.csv`;
đọc kèm `review-material.json`. **Chấm packet mới này**, giữ packet cũ để truy vết.

## Việc còn lại

1. D: thêm kiểm ngữ nghĩa prediction/priority trong lời model và chống lặp context;
   phân tích raw candidate đã lưu, làm regression offline trước bất kỳ live run mới.
2. D: phân tích errors judge trong `judge-cases.json` và raw responses local; không
   bỏ validator để lấy điểm. Budget mới đã hết, không tự gọi thêm.
3. Hai người chấm độc lập packet mới, ghi unresolved/bất đồng; không agent điền điểm.
4. C review và ghép HTTP/store/callback/UI/source viewer, kiểm alert còn khi LLM lỗi.
5. D+A chốt common playbook/query, peer review acceptance trước merge; task in_progress.
