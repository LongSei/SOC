# 6. Lab offline từ nền tảng đến chẩn đoán và đo chất lượng

[Flow học](README.md) · Sau: [Capstone](07-defense-capstone.md).

Các lab dùng synthetic fixtures hoặc tests hiện có; không gọi Gemini, không cần key, không sửa packet chấm thật/corpus runtime. Đừng đánh dấu completed nếu mới đọc expected result. Output bài học không thay evidence final acceptance.

## 6.1 Môi trường và nguyên tắc

Chạy từ root SOC trong venv có dependencies theo `prototype/requirements.lock.txt` và `llm/requirements-corpus.txt`. Giáo trình không yêu cầu cài Python/dependencies hệ thống hoặc tự nâng lock.

PowerShell:

```powershell
$py = '.venv/Scripts/python.exe'
& $py -X utf8 -B -m pytest --version
git status --short
git rev-parse HEAD
```

Nếu chưa có venv đúng, đọc runbook cài môi trường; không coi venv bất kỳ đã đúng pins. Một số venv có browser dependencies riêng không đồng nghĩa nó khớp environment đã xác minh trước.

Pytest labs dùng `-p tests.llm.offline_network_guard` để chặn external sockets trong tests. Guard cho loopback để Windows asyncio/ASGI có thể hoạt động. Đây là fixture test, không phải network isolation của toàn OS.

Các Python blocks ghi “chạy độc lập” có thể dán vào Python trong venv, hoặc lưu file học cục bộ dưới artifacts và chạy từ root. Script imports repo cần root trong import path; chạy `python -c`/stdin từ root thuận tiện hơn chạy file trong artifacts nếu chưa cấu hình PYTHONPATH.

## Lab 0 — Diagnostic không nhìn đáp án

Trước đọc code, tự trả lời: event/alert/job/result khác nhau ra sao; ai ghi DB; score .9 có nghĩa gì; nguồn công khai có đủ quyền phân phối không; k tăng có chắc tốt không; schema pass có phải fact đúng không; zero observed errors có là zero risk không?

Chấm theo scale0–4 ở README. Giữ câu trả lời gốc; cuối khóa trả lời lại và giải thích thay đổi. Nếu nhầm ownership/GT/Unscored, quay chương1.

## Lab 1 — Trace một job

Đọc fixture `tests/llm/fixtures/brief_job.dev.json` bằng file viewer, không cần gửi API.

Tạo bảng từng field: nơi C tạo → nơi D dùng → có gửi provider không → nơi C/UI nhận. Ghi bốn IDs, prediction/priority, features, replay time và versions.

Bài gây lỗi: giả sử job_id đúng nhưng event_id sai ở callback; nêu vì sao “có ID” chưa đủ. Tìm check consumer thật thay vì tự đoán status code.

**Qua bài:** giải thích được payload projection trong prompt.py và kiểm tuple ở C. Nộp sơ đồ, không cần screenshot demo.

## Lab 2 — Worker với fake generator, hoàn toàn offline

Python dưới chạy độc lập từ root trong venv. Đây là lab synthetic dùng legacy development để không cần raw PDFs. Fake chỉ chọn bước có sẵn; không đọc .env hoặc tạo GeminiGenerator.

```python
import json
from llm.input_validation import load_job
from llm.retrieval import Retriever, DEFAULT_CORPUS
from llm.worker import BriefWorker

class LabGenerator:
    model_version = "test-learning-offline"
    def __init__(self):
        self.calls = 0
    def generate(self, payload):
        self.calls += 1
        data = json.loads(payload)
        steps = data["allowed_checklist_items"][:1]
        assert steps, "Fixture needs development guidance"
        refs = list(dict.fromkeys(s.rsplit("[", 1)[1].rstrip("]") for s in steps))
        return json.dumps({
            "summary": "Quan sát dữ liệu được cung cấp; cần đối chiếu thêm ngữ cảnh.",
            "checklist": steps,
            "uncertainty": "Corpus development; chưa có bằng chứng xác nhận xâm nhập.",
            "source_references": refs,
        }, ensure_ascii=False)

job = load_job("tests/llm/fixtures/brief_job.dev.json")
before = job.model_dump()
gen = LabGenerator()
result = BriefWorker(Retriever(DEFAULT_CORPUS), gen).process(job)
assert result.status == "success"
assert gen.calls == 1
assert job.model_dump() == before
for field in ("job_id", "run_id", "event_id", "alert_id"):
    assert getattr(result, field) == getattr(job, field)
print({"status": result.status, "provider_calls": 0, "fake_calls": gen.calls})
```

Dừng tại breakpoint trước/giữa/sau process. Dự đoán summary sau core prefix. Vì sao fake_calls=1 không là HTTP request? Result success này chứng minh gì và chưa chứng minh gì?

## Lab 3 — Input invalid và no-evidence

Chạy tests đã tồn tại:

```powershell
& $py -X utf8 -B -m pytest tests/llm/test_input_validation.py tests/llm/test_worker.py -q -p no:cacheprovider -p tests.llm.offline_network_guard
```

Đọc ba assertions: nested labels bị reject trước generator; no evidence không gọi generator; input không bị mutate.

Bài mở rộng trong workspace học: tạo bản copy fixture, thử NaN, blank ID, mismatched run_id, unknown priority. Viết expected exception/error trước chạy. Không sửa fixture Git của nhóm để học.

**Qua bài:** phân biệt input rejection ngoài process result với typed generation failure; không gọi tất cả là LLM timeout.

## Lab 4 — Tính BM25 và invariants bằng tay

Chạy Python độc lập, không import provider:

```python
import math

def term_score(N, df, tf, length, average, k1=1.5, b=.75):
    idf = math.log(1 + (N - df + .5) / (df + .5))
    return idf * tf * (k1 + 1) / (tf + k1 * (1-b + b*length/average))

base = term_score(3, 2, 2, 100, 100)
longer = term_score(3, 2, 2, 200, 100)
once = term_score(3, 2, 1, 100, 100)
assert abs(base - .6714337560653366) < 1e-9
assert longer < base
assert once < base < 2*once
print({"once": once, "twice": base, "longer": longer})
```

Giải thích từng bất đẳng thức. Thử b=0: length normalization mất; b=1: fully normalized theo công thức. Đây là tính tay synthetic, không tự đổi retriever settings.

Đọc bm25_tokens, search, query_for_features. Viết query nào bị mất từ bởi stopwords/normalization. Kiểm tie-break khi score bằng nhau.

## Lab 5 — Corpus deterministic và provenance

Dùng synthetic corpus fixtures, không cần tải PDF:

```powershell
& $py -X utf8 -B -m pytest tests/llm/test_corpus_build.py tests/llm/test_retrieval.py tests/llm/test_query_scope.py -q -p no:cacheprovider -p tests.llm.offline_network_guard
```

Tìm tests cho deterministic build, corruption/hash mismatch, unreviewed guidance, page provenance, invalid coverage và unknown source ID.

Bài tự làm: chuẩn bị 2–3 Markdown nguồn synthetic trong folder học, kèm manifest đúng schema được đọc từ tests/llm/conftest.py. Đổi một byte của source mà giữ hash, dự đoán build reject. Cập nhật hash và build vào thư mục mới, so corpus versions. Không tự gán reviewed_by là người thật; dùng nhãn synthetic-test-only rõ ràng.

Bài advanced: một hướng dẫn có câu điều kiện ở paragraph trước, hành động ở sau. Quan sát khi chunk boundary cắt đôi. Đề xuất kiểm precondition, không chỉ tăng overlap vô hạn.

**Qua bài:** giải thích hash integrity khác quality/rights, raw hash khác normalized text hash.

## Lab 6 — Failure localization qua output biến thể

Từ Lab2 tạo các FakeGenerator riêng:
- Trả chuỗi không là JSON.
- Trả JSON thêm field priority.
- Trả citation ID không nằm trong passages.
- Trả checklist đã viết lại.
- Summary có protocol tường minh trái input.
- Summary có IP không nằm trong evidence.

Chạy biến thể trên cùng synthetic job; ghi error_code và phase. Đừng giả mọi biến thể được cùng guard bắt; đọc code để dự đoán pattern hiện có.

```powershell
& $py -X utf8 -B -m pytest tests/llm/test_quality.py tests/llm/test_priority_prose.py tests/llm/test_worker.py -q -p no:cacheprovider -p tests.llm.offline_network_guard
```

Thử một câu vô hại có phủ định/quote priority để phân tích false positive. Nếu rule không bắt một paraphrase sai, lưu như counterexample học tập; không tuyên bố vulnerability đã xác nhận ở deployment.

**Qua bài:** trình bày ma trận bad syntax / bad schema / bad citation / bad meaning và lớp bảo vệ nào cần human review.

## Lab 7 — Replay khác live generation

Đọc [offline_replay.py](../offline_replay.py). Xem nó lấy saved candidate, gỡ core prefix có xác minh và dùng saved sources; không retrieval/generation mới.

```powershell
& $py -X utf8 -B -m pytest tests/llm/test_offline_replay.py -q -p no:cacheprovider -p tests.llm.offline_network_guard
```

Có thể chạy CLI với synthetic packet dưới tests/llm/fixtures/offline-replay/packet.json, output path mới trong artifacts; CLI không tạo parent folder nên chuẩn bị folder học trước.

Không dùng actual live packet khi chưa có quyền/đúng hashes. Không sửa original form/output. Report replay cần provider_calls=0, original state, guard result và limitation semantic_pass_rate chưa có.

**Qua bài:** giải thích được “sửa guard → 3 candidate cũ bị reject” khác “model mới đã tạo brief tốt hơn”.

## Lab 8 — Reliability và consumer state

```powershell
& $py -X utf8 -B -m pytest tests/llm/test_monitoring_fallback_v060d.py tests/app/test_failsafe_and_brief.py tests/app/test_brief_worker_modes.py tests/app/test_brief_queue_actions.py -q -p no:cacheprovider -p tests.llm.offline_network_guard
```

Đọc trước test faults/budget/late response, đoán fake attempt counts và final states. Lập timeline cho 429→retry→timeout; ghi call budget đã tiêu bao nhiêu. Phân biệt IO timeout, cooperative deadline và hard cancellation.

Các tests có thể dùng monkeypatch/ASGI/fake transports; không trình bày như outage provider thật hoặc clean deployment.

**Qua bài:** chỉ ra score/priority/case/IDs trước-sau failure và vì sao telemetry sink fail không được discard result.

## Lab 9 — Tự tính metrics và rubric

Python độc lập dùng pure logic:

```python
from llm.evaluate import retrieval_metrics
from llm.evaluation_rules import ratio, rubric_verdict, CRITERIA

cases = [
    (["A", "B"], ["C", "A", "D"]),
    (["E"], ["E", "F", "G"]),
    (["H", "I", "J"], ["K", "L", "M"]),
]
rows = [retrieval_metrics(g, r) for g, r in cases]
assert abs(sum(x["hit_at_k"] for x in rows)/3 - 2/3) < 1e-12
assert abs(sum(x["recall_at_k"] for x in rows)/3 - .5) < 1e-12
assert abs(sum(x["mrr_at_k"] for x in rows)/3 - .5) < 1e-12
assert ratio(0, 0)["value"] is None
scores = {key: 2 for key in CRITERIA}
applicable = {key: True for key in CRITERIA}
assert rubric_verdict(scores, applicable=applicable) == "PASS"
scores["citation_support"] = 1
assert rubric_verdict(scores, applicable=applicable) == "FAIL"
print({"synthetic_only": True, "hit_at_3": 2/3, "recall_at_3": .5})
```

Viết lại bằng tay trước chạy. Tạo thêm một no-answer, một unresolved rubric, một critical error. Giải thích vì sao denominator0 không đạt100%, tổng11/12 vẫn có thể fail.

Bài chấm nội dung: tự soạn 3 brief synthetic trên cùng input—đúng, overclaim, citation tồn tại nhưng không support. Tách claims/fields/steps, chấm rubric và trích evidence. Đây là bài luyện cá nhân, không ghi tên mình như R1/R2 chính thức.

## Lab 10 — Audit paired reviews và user denominators

Đọc evaluation/brief_reviews.py, đặc biệt expected cells, slots, missing/unresolved và duplicate identity. Form completeness không đồng nghĩa independence được xác thực hoặc semantic quality.

```powershell
& $py -X utf8 -B -m pytest tests/llm/test_evaluation_rules.py -q -p no:cacheprovider -p tests.llm.offline_network_guard
```

Bài giấy: hai reviewer có 12 cases, 6 axes. Nếu mỗi người thiếu 2 cases khác nhau, paired coverage không thể suy bằng cách lấy trung bình individual completion. Liệt kê giao của cases đủ cả hai.

User exercise: 4 assigned tasks×3 câu, một task missing; 8 answers đúng,6 supports đúng. Tính U02=8/12, U03=6/12 và báo time denominator chỉ những tasks có log. Không bịa time của missing.

## Lab 11 — Đọc UI/source error mà không sửa C

Theo SourceReference.tsx: mô tả visible message cho401/403/404/409. Vẽ đường source_id+corpus_version→C resolver→UI. Nếu source ở snapshot mới có cùng title, giải thích vì sao không tự dùng hỗ trợ brief cũ.

Đọc tests/llm/test_source_reference_ui.py để hiểu browser fixture và điều kiện opt-in. Bài bắt buộc là đọc/assertions; không yêu cầu cài browser hoặc chạy toàn UI suite khi chưa có environment.

**Qua bài:** phân biệt API fixtures/browser rendering với auth integration thật.

## Lab 12 — Reproducibility và incident report

Tạo report học tập có code SHA, environment, commands thực tế, exits, fixture/config hashes, expected/observed và limitations. Người khác phải đọc và tái hiện được bằng synthetic fixtures không key.

Không nhập mọi report cũ thành kết quả commit mới. Khi output artifacts thiếu, ghi missing. Khi suite có lỗi nền Windows, giữ lỗi và phân biệt scope; không sửa tooling A/C chỉ để bài của mình xanh.

Nộp một incident report theo mẫu:

```text
Triệu chứng:
Ảnh hưởng và trạng thái alert:
Hypotheses:
Evidence và commit/run IDs:
Phép thử phân biệt:
Actual findings:
Fix/proposal và trade-off:
Regression cần chạy:
Điều chưa chứng minh:
Owner/reviewer và bước tiếp:
```

## 6.2 Đánh giá kết thúc lab

Một bài đạt cần dự đoán trước chạy, actual output, giải thích dựa trên code và ít nhất một giới hạn. Chỉ screenshot “tests green” chưa đủ.

Mọi command ở chương là hướng dẫn thực hành. Chạy các nhóm nhỏ theo bài; không cần chạy lại toàn suite sau mỗi lần đọc. Nếu source thay đổi/failure mới, chọn lại tests chịu tác động. Không có yêu cầu gọi API hoặc train model trong giáo trình.
