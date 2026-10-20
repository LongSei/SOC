# Cách phối hợp

Bốn thành viên ngang quyền. Không bắt buộc GitHub Issues: nhận việc và theo dõi trạng thái tại `versions/<version>/implementation/tasks.yaml`; bàn giao qua Pull Request có task ID. `AGENTS.md` hướng dẫn agent dùng chung cho cả nhóm.

Mỗi task có assignee và reviewer khác người viết. Chốt owned paths, input/output, acceptance IDs và dependencies trước khi code. Shared files có một editor cho từng thay đổi; producer và consumer review ý nghĩa contract. Task assignment trong Git không phải khóa tự động: nếu cùng nhận một task/shared file, thống nhất editor trước khi sửa.

Dùng branch ngắn theo version/task như `v0.1/a-data-audit`, push thường xuyên lên branch và mở PR nhỏ. Không push trực tiếp main hoặc giữ bốn branch cá nhân suốt dự án. Agent có thể làm đến commit/push branch/PR trong task triển khai được ủy quyền; không tự merge, bypass checks, đổi protection hoặc phát hành version. Người review độc lập quyết định merge.

Task đang làm/chờ review là `in_progress`; thiếu dependency ghi `blocked` và ghi lý do trong handoff. `done` chỉ sau merge và đủ acceptance; cập nhật bằng PR nhỏ sau merge. Handoff riêng tại `handoffs/<version>/<task-id>-<slug>.md` để tránh bốn người sửa chung một work log. Không ghi runtime logs nhạy cảm vào handoff.

Schema + fixture → adapter/unit tests → consumer/integration tests → PR review → merge → cập nhật trạng thái. Mock giúp consumer làm trước; không thay producer thật tại mốc yêu cầu end-to-end thật. CI/checks chưa triển khai thì phải ghi đúng trạng thái; metadata xanh không thay benchmark/human review.

Trước bàn giao chạy `python scripts/test_validate_specs.py`, `python scripts/validate_specs.py` và tests chịu tác động khi có application code. Dùng môi trường Python riêng; ghi rõ lệnh chưa chạy/lý do. Giữ kết quả gắn đúng commit/run, đủ mẫu số và failures. Không dùng test cuối để chọn model/threshold/prompt, không bịa evidence hoặc sửa target để hợp thức hóa.

Spec còn proposed mới được đổi scope qua review. Tạo snapshot dependencies và pin hashes trước freeze; sau freeze không sửa snapshot/reference cũ. Release là hành vi riêng với artifact digests, reports và reviewer độc lập. Không commit secrets, dataset/model lớn hoặc runtime logs; dùng manifests/checksums và vị trí artifact phù hợp.
