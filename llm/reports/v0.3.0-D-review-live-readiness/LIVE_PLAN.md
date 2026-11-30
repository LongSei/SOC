# Kế hoạch kiểm chứng live development — chưa được phép chạy

## Trạng thái và ngân sách đề xuất

Suite 12 ca component; 10 request generation tối đa, 0 judge, 0 smoke phụ, retry=0.
Đây là đề xuất, không tái dùng quyền/budget20 request lịch sử đã hết.
Không tự bắt đầu chỉ vì máy có key hoặc suite ghi ready_for_live.
Chỉ chạy khi người dùng xác nhận ngân sách mới và candidate snapshot đã được review.

Model cấu hình hiện tại: gemini-3.1-flash-lite (chưa kiểm availability/key trong lượt này).
Timeout I/O đề xuất30s, max_output_tokens2048; không coi là hard total deadline hay billing cap.
Version alias cấu hình không chứng minh resolved provider revision. Không công bố giá/chi phí
ước lượng thành invoice. Không có monetary cap được duyệt trong kế hoạch này.

## Trước khi gọi API

1. Chốt commit candidate chứa guard #67 và các producer/consumer cần thiết; ghi dirty/source hashes.
   Nếu main/worker/prompt/corpus/model/config thay đổi, tạo suite/plan mới và kiểm lại;
   không đổi hashes của kế hoạch này để che khác biệt.
2. Kiểm runtime source-brief-v7, corpus40eb…, indexbdde…, k3/coverage.75.
   Pin pypdf6.21.4, nguồn đúng bytes; không tự phân phối PDF/build.
3. Kiểm suite_sha256/job_sha256 so live-plan.proposed.json, validate_suite và source hashes.
   Lệnh prepare có sẵn dùng model B local, không gọi provider:
```powershell
.venv/Scripts/python.exe -B -X utf8 -m llm.prepare_pilot --replay data/fixtures/unsw-v2-development/runtime/replay.jsonl --corpus artifacts/corpus/builds/public-pdfs-reviewed-v1/corpus.json --output artifacts/<new-preparation>/suite.json --run-id <new-dev-run-id> --min-query-coverage 0.75
```
4. Đặt key trong file local được ignore, không gửi chat hoặc command-line. Kiểm Settings
   thực tế có retries0/timeout30/max tokens2048; environment ưu tiên hơn .env.
5. Xác nhận max_requests mới; output/run/response-recording directories phải mới.
   Mọi lần gọi smoke/judge riêng phải có ngân sách riêng, không cộng ngầm ngoài10.

## Khi đã được phép — lệnh tham khảo chưa chạy

```powershell
.venv/Scripts/python.exe -B -X utf8 -m llm.evaluate --suite artifacts/issue33-readiness-20261130/suite.proposed.json --corpus artifacts/corpus/builds/public-pdfs-reviewed-v1/corpus.json --mode live --max-requests 10 --env-file llm/.env --record-responses artifacts/<new-live-responses> --output-dir artifacts/<new-live-run>
```

Chỉ dùng suite này nếu candidate/hashes còn đúng. CLI yêu cầu retries0.
Không retry mù sau timeout/callback failure hoặc chạy lại đến khi đẹp. Giữ error/not_run
và mọi required input trong denominator. Recording candidate là opt-in local có thể
chứa dữ liệu nhạy cảm, không publish raw; ghi nhận call budget kể cả HTTP lỗi.

Evaluator gọi component D, không gửi các pilot IDs này làm callback vào C thật.
Output `live-provider` chỉ phản ánh đường gọi, không tự chứng minh grounding.
Wrapper BudgetGenerator/RecordingGenerator và worker #58 còn cần kiểm deadline/telemetry
sau tích hợp; không dùng run này tuyên bố end-to-end cancellation/SLO.

## Sau run

- Đối soát tất cả12 cases, provider calls<=10, no-source2 ca0 calls; giữ actual errors/timeout.
- Báo brief success, expected refusal và checks-pass riêng; không gọi expected failure là brief đạt.
- Giữ versions/code/config, latency scope, usage có/thiếu, và HTTP attempts thực nếu có.
- Xuất packet bằng exact corpus/index của actual run:
```powershell
.venv/Scripts/python.exe -B -X utf8 -m llm.review_packet --run-dir artifacts/<new-live-run> --corpus artifacts/corpus/builds/public-pdfs-reviewed-v1/corpus.json --output-dir artifacts/<new-human-review>
```
- R1/R2 chấm riêng rồi adjudicate. Không dùng judge làm R2, không chuyển điểm v6 sang run mới.
- Kết quả mới chỉ là development revalidation. Live backend C/queue/restart/IDs và final
  common benchmark/user study là evidence riêng. Không tự đóng #33/release vì run pass.
