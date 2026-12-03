# v0.5.0-D — correction de provenance và trạng thái đánh giá

`rubric-eval-pilot.json` và `retrieval-dev-eval.json` là **báo cáo lịch sử** từ
8457caa, giữ bytes để không sửa evidence sau khi đã quan sát. Không dùng chúng làm
final benchmark hoặc quality của gemini-3.5-flash-lite.
`pilot-reconciliation.v2.json` ghi correction và actual versions từ run gốc.

Pilot 05/11 là prompt v6/index 38549f79ce088a3f: 12 case, 5 success, 5 generation
rejections, 2 no-source refusals. Con số 5/12 là delivered-success fraction,
không phải semantic pass-rate đã chấm đôi. Report cũ khai v7 và R1 scores,
nhưng audit #68 chưa có receipt binding R1 với exact packet; R2 thiếu.
No-source/citation/units error codes không tự chứng minh critical content error.
Không dùng unit tests hoặc 100% điểm các ca thành công để khép L01–L06.

Packet hiện hành ở `artifacts/issue33-flash-lite-20261130/combined-human-review/`,
12 case (9 generation successes, 2 no-source failures, 1 not_run), 144 hàng trống.
Giữ đủ denominator; chưa có R1/R2/adjudication. Xem checklist v0.3 và handoff mới.
Không chuyển điểm cũ; không provider call khi budget 0.

`answer-keys.json` và UC fixtures là đề xuất synthetic development đã quan sát,
không final sample, không xác nhận output B thật. Đáp án tách runtime; validator
reject forbidden labels, không hứa tự strip evaluator metadata.
DEC03/05/06/07 chưa xác nhận; final evaluation và user study thật chưa chạy.
