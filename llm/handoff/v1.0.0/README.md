# Gói bàn giao D — v1.0.0, issue #49

**Review candidate, chưa release.** Chủ nhiệm phần D: HungND-flocus; reviewer C: xhatsu.
Đọc `artifact-manifest.json`, `gallery.json`, `acceptance-matrix.json` và runbook này.
Không coi nhãn “final handoff” là final evaluation đã đạt. C là writer state duy nhất.

## 1. Thành phần được bàn giao

- `artifact-manifest.json`: SHA256 code D/tests/UI brief, executable contract C,
  profile/config, query/rubric, requirements và evidence lịch sử; nguồn/publisher/
  revision/hash/section-page guidance và quyền sử dụng theo bản ghi có sẵn.
- Profile source: `llm/runtime/public-pdfs-reviewed.v1.json`, k=3, coverage=0.75,
  prompt source-brief-v7; corpus/index lấy trực tiếp từ profile, không viết lại bằng tay.
- Ba tài liệu CISA/NIST/Zeek là corpus development, chưa thay common corpus DEC03.
  Quyền dùng theo `llm/corpus/source-rights.v1.json`; không tái phân phối raw/build.
  Đây là bàn giao lại bản ghi nguồn, không phải xác minh URL/quyền mới trong lượt này.
- `gallery.json`: mẫu lịch sử có quy tắc chọn; chỉ metadata và hashes input/output,
  không sao chép raw runtime/prompt. Người review dùng local run đúng hashes để xem đầy đủ.
- `acceptance-matrix.json`: evidence có sẵn, dependency, owner và cách kiểm lại.
- Monitoring/error/recovery: `llm/RUNBOOK.md` (v0.6). Không đổi inference/prompt/corpus
  trong PR bàn giao này; không dùng report lịch sử để chứng minh chất lượng code mới.

## 2. Nhận và kiểm snapshot (offline, không cần API key)

Dùng Python 3.10+; repo này được kiểm trên Python 3.12/Windows, venv hiện có.
Dependencies D hiện là version ranges ngoại trừ pypdf; chưa có environment lock đầy đủ.
Requirements không thay clean-install evidence của C. Với môi trường mới, tạo venv riêng
và cài `llm/requirements-test.txt` cùng dependencies backend của checkout C tương ứng.

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.handoff_bundle verify --manifest llm/handoff/v1.0.0/artifact-manifest.json
.venv/Scripts/python.exe -m pytest tests/llm/test_handoff_bundle.py -q -p no:cacheprovider
```

Verify exit 0 chỉ xác nhận các file được kê trong inventory; sửa/thiếu file trả exit 1.
Không kiểm raw corpus, quyền dùng, semantic quality, human review hoặc release gates.
Khi code đổi phải review diff, chạy checks chịu tác động rồi tạo inventory mới:

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.handoff_bundle build --manifest artifacts/handoff/next-inventory.json
```

Không ghi đè inventory bàn giao chỉ để che hash mismatch. Không có .env/key trong gói.
Manifest không tự liệt kê chính nó; PACKAGE_MANIFEST.sha256 pin file manifest cuối.

## 3. Tái dựng corpus local và kiểm runtime

Nhận ba raw PDF đúng tên/vị trí từ `llm/corpus/sources.reviewed.v1.json` qua kênh được phép.
Kiểm SHA256 từng file so với manifest; URL current hoặc file khác hash không thay snapshot.
Giữ nguyên guidance/reviewer provenance đã ghi; không coi nó là review chất lượng briefs.

```powershell
.venv/Scripts/python.exe -X utf8 -m llm.corpus_build --manifest llm/corpus/sources.reviewed.v1.json --output-dir artifacts/corpus/builds/reviewer-unique-run --max-words 400 --overlap-words 60
.venv/Scripts/python.exe -X utf8 -m llm.runtime_config --config llm/runtime/public-pdfs-reviewed.v1.json
```

Lệnh build dùng output mới. Lệnh runtime profile yêu cầu corpus ở đường dẫn pin gốc:
`artifacts/corpus/builds/public-pdfs-reviewed-v1/corpus.json`. Reviewer đối chiếu corpus
hash trước khi đặt build tại vị trí đó; nếu đã tồn tại không ghi đè. Không sửa profile
cho khớp corpus mới rồi coi snapshot cũ đã được tái lập. Chạy runtime config không gọi LLM.

## 4. Tích hợp bắt buộc qua C

C nhận Event → ML/policy → commit alert → tạo BriefJob → D → callback C → UI brief.
C phải đưa snapshot và generator vào BriefWorker; chỉ C ghi queue/alert/brief/audit.
Mode gemini thiếu key trả failure, không chuyển ngầm sang stub. Key do người vận hành
đặt local/secret store, không đưa vào command history, prompt, PR, report hoặc telemetry.

Checkout D hiện chưa chứa toàn bộ queue/hardening ở PR C #51. Tham chiếu adapter
`app/backend/services/brief_worker.py` trên branch C và runbook C của candidate tích hợp;
không bịa lệnh start backend production trên checkout D. `llm.demo`/`prototype` là harness,
không thay clean install/demo v1.0.0-C. Sau khi C ghép adapter, xác minh profile actual
khớp artifact-manifest và budget/sink được truyền thực sự, không chỉ có code hỗ trợ.

Checklist reviewer C:

1. Gửi Event hợp lệ không nhãn, ghi run/event/alert/job IDs; thấy alert trước brief.
2. Đọc brief qua API C, xác nhận IDs và model/prompt/corpus/index; mở nguồn trên UI.
3. Đối chiếu claim với allowed_evidence và source passage; source tồn tại chưa đủ support.
4. No-source/429/503/timeout/bad JSON giữ alert/score/priority/case; typed failure rõ.
5. Callback cùng result là duplicate, xung đột result cũ bị 409; kiểm thêm lease/restart
   và stale result giữa nhiều job trên queue thật. Đối soát audit và denominator.
6. Cung cấp fresh run/digests/commit/peer review; output cũ dán nhãn pre-generated.

Không gọi live provider trong lệnh verification. Chạy live phải có budget DEC05 đã chốt,
run ID mới và key cấu hình riêng. Không dùng fixture synthetic làm benchmark UNSW final.

## 5. Chất lượng, rubric và user study

Pilot lịch sử 12 ca: 5 success, 7 failure, trong đó 2 no-source không gọi provider;
7/12 “checks pass” bao gồm expected failures, không phải 7 brief grounded thành công.
Báo cáo v0.5 ghi 5/12=41.7%, chưa đạt pass 60%/completion 80%; R2/adjudication còn thiếu.
Báo cáo này dựa trên v6/index cũ dù metadata v0.5 ghi v7: giữ nguyên lịch sử, không dùng
nó xác nhận v7. Gallery pin versions từ generation-summary gốc, không lấy runtime hiện tại.

Rubric evidence/completeness/citation/playbook/uncertainty/readability là sáu trục chấm
brief. Một số issue cũng dùng L05/L06 cho retrieval Hit@k và pass/all inputs. Báo cáo final
phải ghi cả tên metric và rubric axis để tránh đánh đồng; A+D thống nhất mapping trước
final run, không tự sửa criteria đã khóa. No-source/timeout/bad JSON báo riêng và vẫn tính
required-input denominator; không mặc nhiên gọi lỗi hệ thống là hallucination.

User protocol có ở `llm/evaluation/v0.4.0-D-user-study-protocol.md`; các CSV dưới artifacts
mới là templates, không phải participant data. C+D cần tuyển 6–8 người, counterbalance,
thu time/answers/evidence/timeout đúng protocol, hai người chấm độc lập subset chọn trước.
U03 hiện mô tả questionnaire trong protocol nhưng issue yêu cầu evidence correctness:
cần C+D xác nhận cách báo từng đại lượng, không dùng điểm hài lòng thay correctness.
Không xuất PII vào Git. Người tham gia thiếu hoặc R2 trống là missing, không fake pass.

## 6. Giới hạn sử dụng và bàn giao tiếp

Prototype hỗ trợ đọc network-flow và tra nguồn; chưa chứng minh năng suất SOC, khả năng
zero-day, confirmed intrusion, score đã calibration hay remediation. Không bịa IP/time/unit.
Token/cost monitoring là ước tính, ngưỡng chặn lời gọi sau; deadline hợp tác chưa hủy cứng
socket/retrieval và chưa bao gồm queue/callback C. DEC05 phải quyết định giới hạn thực.

D/A: chốt DEC03/final cohort, metric index. D/C: review/mapping U01–03, R2 và user study.
C: clean deployment, queue/restart/late result, UI source review và demo live.
Giữ v1.0.0-D in_progress, release not_released cho đến review/merge và đủ acceptance.
