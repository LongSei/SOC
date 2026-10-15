# Cách phối hợp

Các thành viên ngang quyền. Mỗi Issue có một editor và reviewer khác người viết. Chốt task/owned paths/input/output/acceptance IDs trước khi code; không sửa nội bộ component khác để né interface. Shared file được giao editor theo Issue, không phải ai cũng sửa đồng thời.

PR nhỏ trên nhánh riêng; mô tả task, thay đổi contract, cách kiểm tra và evidence. Khi schema/model/policy/prompt thay đổi cần consumer review và đánh giá phù hợp. Required checks không thay review ngữ nghĩa. CI chưa có thì ghi đúng trạng thái chưa triển khai; không tuyên bố được bảo vệ bởi checks.

Hoàn thành cần output đúng contract, tests có kết quả, consumer dùng được, evidence gắn commit/run, docs được cập nhật và lỗi được ghi. Benchmark không đạt vẫn phải lưu report; không đổi target để hợp thức hóa. Secrets, dataset/model lớn và log runtime không đưa vào Git. Feature allowlist không nhận ground truth vào inference/LLM.

Freeze cần pin references và chốt protocol/targets đúng stage. Release là hành vi riêng: spec frozen, tests/reports có bằng chứng, artifact digests và review độc lập. Giữ snapshot frozen qua Git tag/commit; shared version mới không được âm thầm đổi lịch sử mốc cũ.


Quy tắc snapshot: tạo snapshot trước khi chuyển spec sang frozen, gồm toàn bộ file phụ thuộc cần thiết (policy, ownership, catalog, schemas/fixtures). Cập nhật references và tính hashes khi spec còn proposed. Sau freeze không sửa snapshot/reference của mốc cũ; mốc mới dùng shared version mới. Không đợi shared file đã đổi mới tìm cách sửa spec cũ để qua kiểm tra.
