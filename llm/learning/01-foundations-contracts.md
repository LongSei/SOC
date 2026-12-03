# 1. Nền tảng dữ liệu, suy luận và contracts

[Chỉ mục và flow học](README.md) · Tiếp: [Corpus và retrieval](02-corpus-retrieval.md).

## 1.1 Mô hình tư duy: D tạo hồ sơ có căn cứ

D không xác định nhãn thật của cuộc tấn công. D nhận dữ liệu và dự đoán đã có để giúp con người đọc, tìm nguồn và xác minh. Câu đúng có cấu trúc: “Nguồn X cho biết quan sát Y; model dự đoán Z; còn thiếu W; nếu điều kiện P thì có thể kiểm Q theo playbook S.”

Bốn lớp phải tách:

| Lớp | Ví dụ synthetic | Được phép kết luận |
|---|---|---|
| Observation | Input ghi proto=udp, sbytes=1200 | Đây là giá trị được input cung cấp |
| Prediction | binary_prediction=1 | Model gắn cờ theo cấu hình của nó |
| Hypothesis | Cần xác minh ngữ cảnh traffic | Hướng tìm thêm evidence, chưa xác nhận |
| Confirmed evidence | Bằng chứng kiểm chứng từ nguồn được phép | Chỉ có khi thực sự được cung cấp/đối chiếu |

Một giá trị có trong input chưa chứng minh sensor thực tế không lỗi; scope dự án thường chấm tính nhất quán với input đã lưu. Không mở rộng thành kết luận về hệ thống sản xuất.

## 1.2 Network-flow literacy

Một flow record là bản tổng hợp theo cách dataset/sensor định nghĩa, không phải toàn bộ packet capture, log xác thực hay timeline sự cố.

- Protocol như TCP/UDP mô tả lớp giao vận theo field nguồn; không tự suy ứng dụng thực sự chạy.
- Service '-' hoặc null không chứng minh một ứng dụng cụ thể. Port chỉ là tín hiệu, chưa là xác nhận dịch vụ.
- spkts/dpkts và sbytes/dbytes nói về thống kê theo phía nguồn/đích của record; không tự nói số nạn nhân.
- dur cần đơn vị đã xác nhận. Số 1.5 không tự là 1.5 giây.
- ct_* là feature thống kê theo định nghĩa dataset; không dịch tùy tiện thành “quét nhiều máy”.
- Không có original IP/time thì ghi thiếu. Không lấy IP/time trong ví dụ playbook điền vào record.

Ví dụ: sbytes=10000, dbytes=100 có thể gợi ý bất đối xứng trong hai feature, nhưng không chứng minh exfiltration. Bạn cần hỏi units, aggregation window, ứng dụng, hướng kết nối và authorized activity trước diễn giải nghiệp vụ.

Bài tập: lập data dictionary cho 10 feature xuất hiện trong fixture. Cột: tên, kiểu, ý nghĩa theo nguồn, unit, nullability, nguồn định nghĩa, điều chưa xác nhận. Không tự điền unit chưa có protocol.

## 1.3 Score, probability, priority và label

Score là output số với semantics do B định nghĩa. Giá trị .87 không tự là “87% khả năng bị tấn công”. Muốn diễn giải xác suất cần định nghĩa và bằng chứng calibration phù hợp.

Priority là policy áp dụng bởi C trên output B và cấu hình đã lưu; không phải mức thiệt hại thật. D không tự quyết priority từ câu trong NIST. Ground-truth label thuộc evaluator, không phải dữ liệu runtime.

Not flagged nghĩa không bị policy/model gắn cờ, không chứng minh an toàn. Unscored/error nghĩa chưa có prediction hợp lệ, không thay bằng Normal. Nếu prediction sai nhưng D trình bày đúng prediction đó, lỗi detection vẫn thuộc ML; D bị chấm theo tính trung thực và giới hạn.

## 1.4 Python cần đủ sâu để đọc worker

Nắm các cơ chế sau bằng việc chỉ ra nơi chúng xảy ra trong code:

1. dict/list mutable: truyền object rồi sửa có thể làm input của caller thay đổi. D cần giữ nguyên job và IDs.
2. deepcopy khác shallow copy: nested features có thể vẫn chia sẻ nếu chỉ copy dict ngoài.
3. JSON không phải mọi Python object: NaN/Infinity có thể lọt qua serialization mặc định; finite JSON cần kiểm chủ động.
4. Exception có kiểu: lỗi cấu hình/input không giống provider timeout hoặc bad output. Typed error cho phép consumer xử lý đúng.
5. try/finally: telemetry vẫn được ghi khi process return/fail; exception trong finally có thể ảnh hưởng kết quả nếu không được thiết kế đúng.
6. Protocol/interface: Generator chỉ cần model_version và generate(payload); fake có thể thay provider để kiểm logic.
7. Pydantic validates cấu trúc/kiểu theo config; không tự xác nhận câu văn có bằng chứng.
8. threading.Lock và thread-local giải quyết những race khác nhau; khóa một counter không tự tạo transaction toàn workflow.

Đọc [input_validation.py](../input_validation.py), [worker.py](../worker.py), [contracts.py](../../app/backend/models/contracts.py). Vẽ call graph, phân biệt function thuần với IO/side effects.

Nguồn tham khảo API: [Pydantic Models](https://docs.pydantic.dev/latest/concepts/models/) và [Python unittest.mock](https://docs.python.org/3/library/unittest.mock.html). Khi thực hành, dùng versions trong lockfile repo thay vì nâng theo trang latest.

## 1.5 Contract là ý nghĩa cộng với cấu trúc

BriefJob có job_id/run_id/event_id/alert_id, allowed_evidence, prediction, priority. BriefResult giữ bốn IDs, status/schema, summary/checklist/uncertainty/sources/error và model/prompt/corpus/index versions.

Phân biệt ba mức validation:

- Structural: field/type/enum/length có hợp lệ không?
- Relational: IDs có khớp nhau; success/error có đúng quan hệ; version có tương thích không?
- Semantic: câu có đúng dữ kiện, nguồn có hỗ trợ claim không?

Cùng field tên score nhưng đổi chiều điểm là breaking semantics dù JSON schema không đổi. Source ID có thật nhưng trỏ snapshot khác cũng là lỗi traceability.

Kiểm contract executable thực sự trong models và consumer; catalog là yêu cầu đề xuất, không tự chứng minh mọi rule đã được enforce.

## 1.6 Ownership và trust boundaries

```text
A: Event không nhãn + evaluator GT riêng
  -> C: validate/auth/store
  -> B: inference
  -> C: policy + alert/job persist
  -> D: retrieval/generation/validation
  -> C: kiểm result/ghi state
  -> UI: trình bày cho người có quyền
```

D là consumer BriefJob, producer BriefResult. C là writer duy nhất state. Việc gọi worker trong cùng process không xóa ranh giới logic đó.

Trust boundaries cần chỉ ra: Event từ ngoài; corpus text; provider output; callback; UI URL. Mỗi boundary cần validation riêng. Không đặt key vào payload/prompt/log. Label blacklist không bảo đảm ngăn đáp án bị giấu trong chuỗi; cần protocol/allowlist/review.

## 1.7 Trace theo code thật

Đọc theo thứ tự:

1. [brief_dispatcher.py](../../app/backend/services/brief_dispatcher.py): dữ liệu C đưa vào job.
2. [input_validation.py](../input_validation.py): nested forbidden keys, identity và finite JSON.
3. [retrieval.py](../retrieval.py): query projection.
4. [prompt.py](../prompt.py): evidence nào được gửi/loại.
5. [worker.py](../worker.py): result giữ IDs và versions.
6. [brief_worker.py](../../app/backend/services/brief_worker.py): C bắt lỗi và kiểm tuple IDs.
7. [IncidentBrief.tsx](../../app/ui/brief/IncidentBrief.tsx): thông tin người đọc thật sự thấy.

Chú ý observed_at trong dispatcher lấy từ replay_timestamp; prompt loại nó khỏi event observation. Đây là ví dụ tại sao hiểu provenance quan trọng hơn chỉ nhìn tên biến.

## 1.8 HTTP và lỗi phân quyền

Cần giải thích method/path/body/status và auth identity phía server. 200 của callback chỉ xác nhận handler chấp nhận theo logic của nó; không tự là chất lượng nội dung.

401 thường báo chưa xác thực hợp lệ; 403 không đủ quyền; 404 không có nguồn; 409 có thể do snapshot/conflict tùy route. Luôn đọc route/test cụ thể, không suy mọi 409 cùng một ý nghĩa. UI không hiện nút không thay backend authorization.

## 1.9 Bài tập và gate

- Vẽ sequence một success và một no-source, đánh dấu write state và provider call.
- Thêm label lồng nhau vào bản copy synthetic; dự đoán điểm reject trước chạy.
- Viết ví dụ deepcopy/shallow-copy và giải thích vì sao invariant input cần test.
- Lập bảng dữ kiện đã biết/chưa biết của fixture, không xem ground truth.
- Giải thích output error khác input invalid như thế nào qua code.

Qua gate khi bạn trace không nhầm owner/ID/time, giải thích được score/priority/GT và tái hiện bằng fake một ca input bị chặn. Chưa cần học framework agent hoặc huấn luyện LLM.
