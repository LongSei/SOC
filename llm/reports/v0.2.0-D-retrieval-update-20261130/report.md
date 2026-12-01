# Retrieval development — cập nhật #29 ngày 30/11/2026

Task v0.2.0-D; assignee HungND-flocus; branch `v0.2/d-retrieval-evidence`.
Base main `7008b0a`; implementation kiểm ở `04f37bba7c4e201bbe5c6be6698b77149eef7245`.
Đây là development regression trên bộ đã quan sát, không phải blind/final benchmark.
Giữ task in_progress, release not_released; chưa có independent approval.

## Phạm vi

Bổ sung counts (hits/answerable, correct/no-answer, false abstention) cho từng hệ thống/k
và pin coverage/k trong protocol. Sửa HTTP smoke D theo role auth C đã merge: ingest
credential riêng, đọc alert/brief bằng reader-capable credential, kiểm 401/403 nguồn/alert.
Không đổi runtime query, chunking, ranking, corpus, prompt, k, targets, contract hay backend C.
Các PR #55/#57/#58/#59 và code quality/user-study của các mốc sau được giữ riêng.

## Nguồn và khả năng tái lập

Ba PDF local khớp source inventory; notices đã kiểm offline, không xác minh quyền/URL mới.
Tái dựng bằng pypdf 6.21.4, max_words=400, overlap_words=60: 3 documents, 122 chunks,
corpus `source-sha256:40eb6d64e86a948c0bd6bb9baa66b9f004ba53093f59973a490b97c3bc9acaf2`,
index `bm25-v1:bdde7901b6efcc3e`, prompt `source-brief-v7`, coverage=.75, k=3.
7 guidance attachments trong chunks không phải 7 bước review độc lập (quote overlap).
Hai lượt comparison trên code commit có summary và cases/rankings byte-identical.
Input/source hashes và XML/log receipts ở verification.json; protocol ghi code_commit/dirty.
Không đưa raw PDF, extracted build, DB, key, prompt hoặc raw HTTP logs vào Git.

## Kết quả k=3

13 cases gồm 10 answerable và 3 no-answer; full Events/projections tương quan.
Gold general triage đã dùng trước đây, chưa common/independent approval.

| Hệ thống | Hit@3 | Mean Recall@3 | MRR@3 | Correct no-answer |
|---|---:|---:|---:|---:|
| Keyword + tên feature | 0/10 | 0 | 0 | 2/3 |
| BM25 + tên feature | 0/10 | 0 | 0 | 2/3 |
| BM25 + query evidence, coverage0 | 10/10 | 0.667 | 0.95 | 3/3 |
| BM25 + generic triage | 10/10 | 0.667 | 0.50 | 3/3 |
| Runtime coverage .75 | 10/10 | 0.667 | 0.95 | 3/3 |

Runtime false abstention 0/10. K recommendation vẫn 3 theo rule/targets development cũ;
không tự thay profile. Generic triage đạt cùng Hit/Recall nên chưa chứng minh relevance
riêng từng Event. No-answer của generic baseline có rule bỏ query khi không đủ evidence,
không chứng minh semantic understanding. Recall/MRR là mean theo query, không phải
micro tỷ lệ claims/briefs. Xem retrieval-summary.json để có tất cả k và counts.

## Consumer HTTP và kiểm thử

HTTP run `issue29-source-d6adc6aaea`: model B thật + PDF retrieval thật + generator stub,
0 provider calls. evt-0001 not_flagged; evt-0013 brief_ready; evt-0042 brief_failed.
Retry giữ cùng alert; failure giữ score/priority; source khớp ID/hash/page/versions.
Thiếu credential 401, ingest-only đọc alert/source 403, unknown source 404, stale snapshot 409.
Đây là prototype loopback với handlers C, không thay backend durable queue/restart/live LLM.

| Kiểm tra | Actual |
|---|---|
| tests/llm trên code commit | 231 passed, 13 skipped |
| tests/llm + tests/app + tests/prototype, cùng source bytes | 416 passed, 1 failed, 15 skipped |
| Metadata validator | Pass |
| Metadata unit suite | 26 tests, 28 errors/subtest errors |
| Raw source audit + rebuild/profile | 3/3 hashes; corpus/index khớp |

13 D skips là browser opt-in; không chạy browser/build vì UI không đổi.
Lỗi consumer `test_cli_exit_codes`: subprocess `python -I deployment/soc_db.py`
UnicodeEncodeError trên Windows, đã gặp ở baseline main trước sửa. Không sửa code C.
Metadata lỗi KeyError `versions\\v0.1.0\\spec.yaml` Windows/POSIX có sẵn.
Lượt setup đầu dùng basetemp có parent chưa tạo: 194 errors không được tính là pass;
đã chạy lại bằng thư mục riêng D:/temp. Environment là venv hiện có, chưa clean install.

## Tái hiện

Chạy từ root với venv D/C hiện có; dùng output và basetemp mới mỗi lượt:

```powershell
.venv/Scripts/python.exe -B -X utf8 -m llm.runtime_config
.venv/Scripts/python.exe -B -X utf8 -m llm.audit_sources --verify-files --output artifacts/<new-run>/inventory.json
.venv/Scripts/python.exe -B -X utf8 -m llm.corpus_build --manifest llm/corpus/sources.reviewed.v1.json --output-dir artifacts/<new-run>/rebuilt --max-words 400 --overlap-words 60
.venv/Scripts/python.exe -B -X utf8 -m llm.compare_job_retrieval --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --annotations llm/evaluation/event-query-dev.v1.json --retrieval-config llm/runtime/public-pdfs-reviewed.v1.json --output-dir artifacts/<new-run>/comparison
.venv/Scripts/python.exe -B -X utf8 -m tests.llm.run_source_http_smoke --output artifacts/<new-run>/http
.venv/Scripts/python.exe -B -X utf8 -m pytest tests/llm tests/app tests/prototype -q -p no:cacheprovider --basetemp=D:/temp/<new-run>
.venv/Scripts/python.exe -B -X utf8 scripts/test_validate_specs.py
.venv/Scripts/python.exe -B -X utf8 scripts/validate_specs.py
```

Nếu checkout LF làm đổi manifest bytes, dùng recipe CRLF lịch sử trong
handoffs/v0.2.0/v0.2.0-D-issue29-reproducibility.md. Không đổi pins để chấp nhận build khác.
Metadata/consumer trên Windows có thể gặp đúng lỗi đã ghi; không báo toàn bộ suite xanh.

## Phần cần người dùng/A/C

- A+D: review nguồn/query/gold hiện có và xác nhận DEC03 khi có common bộ chung.
  Đến đó main benchmark vẫn blocked_DEC03; không chặn review development #29.
- C: tái tạo/nhận đúng corpus hash qua kênh được phép, kiểm source reader và các HTTP checks;
  ghi review độc lập trên PR trước acceptance. Reviewer chưa nhận artifact không coi là đã nhận.
- C/A: xử lý riêng lỗi CLI encoding và metadata Windows; evidence lỗi giữ nguyên.
- Không cần key Gemini hoặc participant cho scope #29. R2/user study thuộc các mốc sau.
- Chunking/search nâng cao để sau, không retune bộ đã quan sát rồi gọi blind test.
