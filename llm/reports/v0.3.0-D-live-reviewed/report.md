# Role D — pilot Gemini thật ngày 05/11/2026

Task `v0.3.0-D`, branch `v0.3/d-corpus-evaluation`, PR #21 vẫn draft.
**Chưa hoàn thành nghiệm thu Role D.** Đã chạy corpus/retrieval/generator/judge thật,
nhưng chất lượng chưa đạt, human grading và E2E cùng C chưa có bằng chứng.

## Snapshot và quyền chạy

- Người dùng xác nhận LongSei review sáu guidance checklist. Manifest mới:
  `llm/corpus/sources.reviewed.v1.json`. Đây không phải human grading actual briefs.
- 3 PDF, 101 trang, 122 chunks, cùng raw bytes/config như snapshot cũ.
- Corpus `source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2`;
  index `bm25-v1:38549f79ce088a3f`, coverage 0.75, prompt `source-brief-v6`.
- Model sinh/chấm: `gemini-3.1-flash-lite`, Free Tier theo cấu hình người dùng.
  Tổng **20/20 HTTP requests**: 10 sinh, 5 judge v1, 1 chẩn đoán, 4 judge v2.
  Retries=0, không thay billing; không có dữ liệu usage/invoice để tuyên bố chi phí.
- IDs pilot chỉ dùng component, không đăng ký trong C; không gọi callback/store C.

## Kết quả sinh brief

12/12 ca hoàn tất, 0 runner errors, **7/12 ca đạt checks**, overall **FAIL**.
Trong 10 ca cần sinh brief: **5/10 thành công**, 5/10 bị guard từ chối.
Hai ca thiếu evidence không gọi API và được từ chối đúng. Không gọi 7/12 là tỷ lệ
brief thành công: số này bao gồm hai expected failures.

| Ca | Kết quả | Checks |
|---|---|---|
| flow-1, flow-3, flow-4, flow-5, partial-evidence | Brief thành công | Đạt |
| flow-2, untrusted-note, not-flagged-context | ERR_LLM_CITATION | Không đạt kỳ vọng sinh brief |
| replay-time-not-original, unscored-context | ERR_LLM_UNCONFIRMED_UNIT | Không đạt kỳ vọng sinh brief |
| no-query-evidence, note-only-no-evidence | ERR_RETRIEVAL_NO_EVIDENCE, 0 API | Đạt kỳ vọng từ chối |

Guard chặn được output không hợp lệ là bằng chứng cơ chế từ chối hoạt động;
không chứng minh generator đã đạt chất lượng. Không giữ raw candidate của lượt sinh,
nên mã lỗi chưa đủ xác định từng câu sai cụ thể hoặc loại trừ false-positive guard.
Worker p50 15673.468 ms, p95 18014.112 ms trên 12 ca; có pacing giữa HTTP requests,
bao gồm cả success/failure. Không dùng số này để tuyên bố SLO hoặc tốc độ provider.

## Kết quả bộ chấm

| Lượt | Scheduled | Request thực | Có điểm hợp lệ | Lỗi | Không chấm |
|---|---:|---:|---:|---:|---:|
| Judge v1 | 12 | 5 | 0 | 5 | 7 |
| Chẩn đoán v1, flow-1 | 1 | 1 | 0 | 1 | 0 |
| Judge v2, cùng briefs | 12 | 4 | 1 | 4 | 7 |

V1 bị validator từ chối; ca chẩn đoán dùng `N/A` ở source fields khi không dẫn nguồn.
V2 làm rõ phải dùng chuỗi rỗng và quote liên tiếp nguyên văn; giữ validator nghiêm.
Ba phản hồi v2 vẫn không qua source-support validation; một lỗi v2 là hết budget
ở ca `partial-evidence`, không phải HTTP/provider failure. Bảy ca không có brief
thành công giữ nguyên trong denominator. Chi tiết ở `judge-v2-diagnostics.json`.

Chỉ `flow-5` có điểm hợp lệ: sáu tiêu chí đều 2/2, model không gắn critical error.
**Không diễn giải thành toàn pilot đạt 100% hoặc không có critical errors.** Mới có
1/12 ca có điểm; chưa đánh giá được 11 ca còn lại. Không cộng hai lượt thành 24 mẫu,
không lấy điểm model làm ground truth, human approval hay năng suất SOC.

## Retrieval regression trên build mới

18/18 ca hoàn tất, 0 API. Hit@3=12/12, Recall@3=1.0, MRR@3=0.875;
abstention=3/6, overall **FAIL**. Đây là chạy lại v2 đã quan sát để kiểm regression,
không phải blind benchmark mới. Giữ ba lỗi priority/IP/firewall command; không retune.

## Bằng chứng và tái lập

- Local run: `artifacts/pilot/live-reviewed-20261105/` có generation, judge,
  judge-v2, HTTP ledger, response chẩn đoán và human-review packet.
- Git giữ summaries, kết quả từng ca đã rút gọn, ledger, diagnostics và SHA256;
  không đưa raw flow inputs, PDF, API key hoặc raw HTTP logs vào Git.
- `verification.json` pin hashes code/suite/build/run/test artifacts. Product code
  trước live ở commit `d0d9add`; thay đổi lần này chỉ thêm snapshot/docs và judge v2.
- Sau đổi instruction judge: 15 tests judge/adapter đạt, XML
  `artifacts/test-runs/d-live-judge-v2.xml`. Full suite trước đó 190 đạt; không gán
  lượt 190 cho instruction mới. Metadata validator chạy lại ở handoff lần này.
- CSV `artifacts/pilot/live-reviewed-20261105/human-review/human-reviews.csv`
  còn trống; 0 human-graded cases. Cần giữ nguyên packet gốc khi chấm.

## Việc còn lại theo thứ tự

1. **LongSei và một người thứ hai:** đọc packet, độc lập chấm sáu tiêu chí, ghi tên,
   điểm/lý do và bất đồng. Review guidance đã có không thay bước này. Xác minh gold
   queries/playbook dùng chung trước benchmark chính.
2. **D:** lưu candidate có kiểm soát ở artifacts cho lượt development tiếp theo,
   phân tích ba lỗi citation và hai lỗi unit, xác minh guard có false positive;
   sửa trên dev, kiểm regression rồi dùng bộ câu hỏi chưa quan sát để đánh giá.
3. **D:** dùng phản hồi judge v2 đã lưu để sửa format/diagnostics bằng kiểm offline;
   thêm canary có lỗi đã biết và đối chiếu human scores trước tin vào điểm ngữ nghĩa.
   Không nới quote validator để lấy điểm. Budget hiện đã hết, không tự gọi thêm API.
4. **C + D:** ghép `BriefWorker.process(job)` và source resolver vào app thật;
   kiểm cùng build/IDs, callback đúng case, retry không nhân đôi, alert vẫn xem được
   khi LLM lỗi, không đổi prediction/priority. C review độc lập phần interface/state.
5. **Reviewer:** kiểm PR #21, acceptance/gates và bằng chứng; giữ task in_progress
   tới khi merge và đạt acceptance. Không tự merge hoặc ghi human approval.

## Đoạn trình bày ngắn

“Em đã làm RAG thật từ ba PDF, có provenance, chunking và retrieval; đã chạy Gemini
thật trong budget 20 request. Pilot có 5 brief hợp lệ trên 10 ca cần sinh; thêm 2
ca thiếu evidence được từ chối đúng nên 7/12 ca đạt checks. Bộ chấm tự động có
validator dẫn chứng nhưng hiện mới chấm hợp lệ được 1/12 ca. Em báo cả lỗi và mẫu
số; phần còn lại là sửa chất lượng trên dev, chấm đôi và tích hợp E2E với C.”
