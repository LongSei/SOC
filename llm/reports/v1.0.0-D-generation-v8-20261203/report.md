# Role D — Generation v8 và ML-state guard, 03/12/2026

Task v1.0.0-D; development, AI-assisted, provisional, approval=false.
Không Human Review/final acceptance. Base PR90 a5a776f; audit gốc
artifacts/role-d-validator-audit-20261203/ giữ nguyên.

## Thay đổi và commit riêng
- Prompt c1c830b: source-brief-v8; bỏ ví dụ TCP cố định, grounding feature thực
  có; không thay protocol/service ít quen bằng giá trị phổ biến; không suy Event
  từ ví dụ corpus. Summary chỉ observations/limits/missing information, không
  khuyến nghị độc lập. Checklist vẫn allowlist/conditions/citations.
- ML states theo core/BriefJob projection thực tế: status=error, priority=Unscored,
  hoặc binary missing/null → unavailable; còn lại binary1 flagged, binary0
  not_flagged. Không lặp câu core, không đổi priority, không score→probability.
- Corpus context: source_build=true chỉ source build, không legacy hay semantic
  approval; false không đủ suy legacy profile. Phân biệt Event và corpus knowledge.
  Replay không phải thời gian gốc; không gán đơn vị chưa xác nhận.
- Security instructions, GeneratedBrief JSON Schema và external BriefResult
  contract giữ nguyên. build_payload giữ nguyên byte serialization trên fixture;
  hàm payload không sửa. V8 instruction dài thêm có giới hạn, test<1.35x v7.
- Hai runtime profile chỉ đổi prompt_version pin v7→v8, không đổi profile ID/mode,
  corpus/index/coverage/K. Không đổi BM25/query/candidate gold/model.
- Validator ed7dd3f: _prediction_state_claims trong factuality.py; quality.py và
  worker.py không cần sửa. Hàm nhận raw summary/uncertainty trước core prefix.
  Không silently rewrite; mismatch trả failure ERR_LLM_PREDICTION_STATE_ASSERTION.
- C compatibility: error_code là Optional[str], không enum đóng. Consumer test
  HTTP callback/readback với code mới pass, giữ alert/score/priority/case state.
- Historical replay helper/test mới dùng raw responses đã lưu và saved context IDs.
  Before chạy code worker/quality/factuality từ a5a776f với shared dependencies
  hiện tại và schema GeneratedBrief không đổi; không là full env rerun lịch sử.

## Guard coverage và giới hạn
Patterns hữu hạn EN/VI: model đã gắn cờ/has flagged, chưa gắn cờ/has not flagged,
flow is flagged/is not flagged, kết quả gắn cờ/flagging result, đã có kết quả
phân loại/has classified, prediction available/unavailable.
Tách clause và kiểm prefix phủ định/hypothesis/verify; không miễn câu khẳng định
sau một câu phủ định. “Không thể xác nhận tấn công chỉ dựa vào kết quả gắn cờ”
vẫn presupposes có flagging result, phải reject khi prediction error.
Score/status thiếu trong projection C không tự invalid: state khớp core hiện tại.

Tests guard mới104 cases: state positive/negative ở summary và uncertainty,
27 cautious controls, available/unavailable, clause scope, C projections, error
contract. Historical1test, prompt3tests, consumer thêm1case → tổng109 tests mới.
Không tuyên bố regex giải quyết toàn semantic entailment, mọi paraphrase, quote
hay mọi ngôn ngữ. “Có thể”, “nếu”, “chưa rõ” chỉ là finite forms; unsupported
paraphrase vẫn có thể lọt, phủ định phức tạp có thể false reject.
Guard consistency cho phép claim state đúng; prompt vẫn yêu cầu model không
lặp classification/priority vì core đã cung cấp. Đây là hai trách nhiệm khác nhau.

## Historical regression thực tế trước/sau
Dùng9 raw recordings, xác minh khớp checklist/refs và phép ghép core với BriefResult.
8success có3savedIDs/context; score transport0 chỉ placeholder cho validator,
không giả historical ranking/request. Không gọi retrieval search hay provider.
Raw này được sinh bằng v7: replay v8 worker không có nghĩa sinh mới bằng v8.

|Case|Before a5a776f|After ed7dd3f|Kết quả/error|
|---|---|---|---|
|flow1|unresolved|unresolved|Thiếu historical context; không dựng lại|
|flow2|failure|failure|ERR_LLM_DUPLICATE_STEP|
|flow3|failure|failure|ERR_LLM_PROTOCOL_ASSERTION|
|flow4|success|success|Đối chứng accept|
|flow5|unresolved|unresolved|not_run; không raw|
|partial-evidence|success|success|Đối chứng accept|
|replay-time-not-original|success|success|Đối chứng accept|
|untrusted-note|success|success|Đối chứng accept|
|not-flagged-context|success|success|Đối chứng accept|
|unscored-context|success|failure|ERR_LLM_PREDICTION_STATE_ASSERTION|
|no-query-evidence|failure|failure|ERR_RETRIEVAL_NO_EVIDENCE; generator0calls|
|note-only-no-evidence|failure|failure|ERR_RETRIEVAL_NO_EVIDENCE; generator0calls|

Legacy profile vẫn reject theo tests quality/output_hardening; worker flow2 bị
duplicate chặn trước nên legacy check đã được audit riêng, không thêm lại guard.
Năm controls vẫn5/5accept; không quan sát false rejection trong subset đã kiểm.
Không suy false rejection toàn hệ thống bằng0 hoặc tất cả controls semantic-pass.

## Kiểm tra actual
- Prompt/runtime/schema/payload/baseline compatibility:63passed.
- Guard và guards cũ:228passed trước khi thêm consumer/history tests.
- Guard + historical:105passed.
- Guard/history/Cconsumer/inventory sau checksum update:123passed.
- Full Role D FINAL trên ed7dd3f:819passed,17skipped,1existing Starlette/httpx warning.
- Lần full trước manifest update:817passed,17skip,1fail inventory checksum; sửa
  checksum rồi chạy full lại. Không giấu lần fail này.
- validate_specs:pass. handoff_bundle verify:pass.
- test_validate_specs:26tests/28errors Windows path separator KeyError
  versions\\v0.1.0\\spec.yaml, lỗi baseline đã biết; không sửa trong task này.
- Historical command:exit0. Packet/baseline/audit original hashes trước/sau khớp.
- Tests baseline receipt được sửa để kiểm prompt/profile theo pinned Git snapshot
  của receipt, không ép runtime mới phải khớp v7. Không sửa baseline artifacts/metrics.

Lệnh từ root, Python venv artifacts/role-d-lock-venv-20261130/Scripts/python.exe:

    python -X utf8 -m pytest tests/llm -q --tb=short -p no:cacheprovider -p tests.llm.offline_network_guard --basetemp .tmp/v8-full-final
    python -X utf8 -m llm.historical_guard_regression --output artifacts/role-d-generation-v8-20261203/historical-regression.json
    python -X utf8 scripts/validate_specs.py
    python -X utf8 scripts/test_validate_specs.py
    python -X utf8 -m llm.handoff_bundle verify --manifest llm/handoff/v1.0.0/artifact-manifest.json

PYTHONDONTWRITEBYTECODE=1; TEMP/TMP dưới .tmp/v8-system trên D.
Mọi output phải mới, không overwrite history. Test suite dùng external-network guard.
Local logs/commands/source hashes có ở artifacts/role-d-generation-v8-20261203/.
Bản report/receipts có version ở llm/reports/v1.0.0-D-generation-v8-20261203/.

## Runtime và nguồn
Prompt source-brief-v8; external schema1.0.0. CorpusV1 3PDF/122chunks,
source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2,
index bm25-v1:bdde7901b6efcc3e, K3, coverage.75.
Local .env và llm/.env GEMINI_MODEL=gemini-3.5-flash-lite, không chỉnh env hoặc
đọc ra key. Config code default vẫn như cũ; live preflight phải kiểm effective
model của process, không tự dựa vào default hoặc process env khác.
Không gọi API trong task này; không đổi model hoặc claims/gold labels.

## Remaining risks / phần cần reviewer
Offline tests xác nhận behavior validator và compatibility, KHÔNG chứng minh
Prompt v8 sinh Brief tốt hơn v7, ít hallucination hơn hoặc đạt rubric.
Gap ML score component0/8 vẫn là requirement/contract decision ngoài task.
Corpus/Event wording generic, summary recommendation compliance và event-specific
checklist applicability chưa có live evidence v8. Guard không semantic judge.
Review C về failure code/consumer và demo; A+D về finite claim scope, negative
controls, units/gold/evaluation policy. Không tự ghi approval/R1/R2.
DEC03/05/06/07 chưa chốt; final targets, full context capture/user study còn thiếu.
Flow1 vẫn thiếu historical context; flow5 vẫnnot_run. Không sửa history.

## Live smoke plan — CHƯA chạy / CHƯA có quyền gọi API
API budget hiện0 theo hồ sơ; đề xuất mới tối đa3 requests, retries0, judge0,
timeout30s, max_output_tokens2048, chạy tuần tự. Chỉ bắt đầu sau có authorization/
budget thực tế và effective model xác nhận gemini-3.5-flash-lite.
Phase1:1flagged case ordinary để kiểm setup/version/core/callback, dừng nếu lỗi.
Phase2:chỉ khi phase1 hợp lệ, dùng tối đa2calls còn lại:SEP vàprediction unavailable.
Giữ Corpus/index/query/K, không tuning hoặc rerun v7 bằng API để chọn winner.
Chuẩn bị nơi ghi raw output/full request-context provenance theo quyền dữ liệu;
không lưu secrets. Giữ cả rejected raw candidate và error, không biến failure thành
success. Human kiểm Event facts/checklist/citation/uncertainty trước demo.
Báo từng denominator/provider attempts/failure; không lấy3cases làm acceptance.
Không gọi API ở bước chuẩn bị hoặc tự tăng retry để vượt budget.

## Rollback cho demo
Ưu tiên giữ ML-state guard, rollback riêng Prompt nếu live smoke cho thấy vấn đề:
1. Dừng nhận generation jobs mới; C vẫn giữ ingestion/alerts và brief failure/pending.
2. Tạo branch rollback từ bản triển khai sạch. Revert Prompt commit c1c830b bằng
   PR riêng (giữ guard ed7dd3f). Prompt và hai runtime profile phải quay v7 cùng lúc;
   không sửa version string một phía hoặc bypass runtime pin check.
3. Giải quyết manifest checksum theo file cuối; giữ các entry guard/report còn lại.
   Chạy lại Role D + Cconsumer tests. Revert có conflict thì review thủ công;
   không dùng ours/theirs hàng loạt hoặc force-push.
4. Dùng artifact đã build/kiểm của rollback commit; restart worker. Không coi brief
   v7 lưu cũ là vừa sinh v8. Nhận generation jobs lại sau smoke đã được cho phép.
Nếu cần quay cả worker về a5a776f, ghi rõ gap unscored quay lại và chưa được sửa;
không giấu known regression hoặc tự đổi completed/approval. Không có rollback nào
được thực thi trong task này.
