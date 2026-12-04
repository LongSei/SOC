# SOC Copilot - Thuyết trình - speaker notes

## 1. SOC Copilot (`cover`)

Xin chào thầy cô và các bạn. Nhóm em trình bày SOC Copilot, đề tài số 6: hỗ trợ trung tâm an ninh mạng phát hiện và xử lý xâm nhập. Ý chính: ML chấm điểm từng flow để xếp hạng alert, LLM viết brief có dẫn nguồn, còn quyết định cuối cùng luôn là của analyst. Phần đầu là slide, cuối video là demo sản phẩm chạy thật.

## 2. Một analyst, ~10.000 flow mỗi ngày, chỉ xem kịp ~50 alert (`problem`)

Bối cảnh: một mạng nhỏ, cỡ một phòng lab hoặc một phân đoạn mạng, khoảng 10 nghìn flow mỗi ngày, một analyst xem được khoảng 50 alert mỗi ngày. Từ đó ra bốn yêu cầu: bắt gần như mọi attack, xếp hạng alert để biết xem gì trước, giải thích từng alert bằng brief có nguồn, và khi hệ thống lỗi thì không được âm thầm coi event là bình thường. Dữ liệu là UNSW-NB15, phân loại nhị phân Normal và Malicious.

## 3. Từ network event đến quyết định của analyst (`product`)

Luồng sản phẩm có năm bước. Event đi vào với 43 feature và không có nhãn. Mô hình ML do nhóm tự train chấm điểm. Backend áp policy theo ngưỡng để tạo alert, và lưu alert trước rồi mới gọi LLM. LLM truy xuất playbook công khai của CISA, NIST và tài liệu Zeek để viết brief và checklist có dẫn nguồn. Cuối cùng analyst xác nhận, đánh dấu báo nhầm, chuyển cấp hoặc đóng case, mọi thao tác đều có audit.

## 4. Bốn thành phần, năm contract có version (`architecture`)

Hệ thống gồm bốn thành phần. Dữ liệu và simulator phát event qua HTTP. Backend API kiểm input, gọi mô hình ML để lấy score, áp policy, lưu alert và audit. Mô hình ML là một bundle có checksum, chấm điểm qua adapter. Thành phần LLM và RAG nhận BriefJob, truy xuất playbook và trả brief về backend. Dashboard thuộc phần ứng dụng cùng backend, là nơi analyst thao tác. Các thành phần nói chuyện qua contract có version: Event, Prediction, Alert, BriefJob và BriefResult. Vì chỉ backend được ghi dữ liệu, khi ML hay LLM hỏng thì alert vẫn được lưu, chỉ thiếu score hoặc brief.

## 5. Bốn quyết định định hình hệ thống (`decisions`)

Bốn quyết định quan trọng. Một: alert được lưu trước, brief chỉ là phần phụ, nên LLM hỏng không làm mất alert. Hai: không bao giờ mặc định Normal; ML lỗi thì alert thành Unscored. Ba: sản phẩm dùng một tầng alert với ngưỡng t_R chọn trên validation để giữ recall ít nhất 99,8%, alert xếp theo score. Bốn: mọi ngưỡng và protocol được chốt trước khi chạm vào test, và mọi file đều có hash để tái lập.

## 6. Mỗi tình huống lỗi có một đường xử lý an toàn (`failsafe`)

Đây là cách hệ thống xử lý khi AI không chắc chắn hoặc hỏng. ML lỗi thì alert thành Unscored và được xem trước. LLM không đủ bằng chứng thì từ chối, ghi rõ vào trường uncertainty. LLM lỗi, timeout hay hàng đợi đầy thì brief báo mã lỗi, còn alert giữ nguyên. Input sai schema hoặc chèn nhãn bị chặn với mã 422. Riêng giá trị phân loại lạ hiện chỉ map sang token unknown; cờ ngoài phân phối mới là đề xuất. Phần demo cuối video sẽ cho thấy các tình huống này chạy thật.

## 7. Bắt 99,8% attack, nhưng tầng High trượt mục tiêu FPR (`ml`)

Kết quả ML trên tập test giữ kín, chạy đúng một lần theo protocol đã chốt. Recall tại ngưỡng t_R đạt 99,8%, chỉ lọt 14 đến 20 trên gần 10 nghìn attack. Ở mọi batch có attack, 50 alert đầu tiên đều là attack thật. Nhưng tầng High không đạt mục tiêu FPR 0,25%, ra 0,26 đến 0,28%, nên nhóm bỏ tầng này chứ không chỉnh lại ngưỡng sau khi xem test. Cái giá phải trả là khoảng 143 alert lành trên 10 nghìn event lành.

## 8. Analyst xem 50 alert đầu là gặp attack thật (`recall`)

Biểu đồ này là góc nhìn của analyst. Chia test thành các batch 10 nghìn event, mỗi batch tương đương một ngày, và analyst chỉ xem 50 alert đầu theo score. Ở mọi batch có attack, 50 alert đầu đều là attack thật, tức là đạt trần. Nhưng ở batch có tấn công, tổng số alert gấp 15 đến 25 lần sức xem, nên khi bị tấn công lớn vẫn cần thêm người.

## 9. Đánh giá, cải tiến và giữ giới hạn kết luận (`llm`)

Thưa thầy, nhóm em dùng RAG để bổ sung hướng dẫn truy được nguồn, không giao LLM quyết định phân loại hay priority. Ba PDF gồm 101 trang và 122 chunks; query từ feature, BM25 lấy ba đoạn. Worker kiểm schema, checklist allowlist và các mẫu claim hữu hạn, rồi code gắn kết quả ML. Guard không phát hiện mọi hallucination.

Baseline V1 dùng v7, historical mixed-origin: delivery 9/12 toàn roster, 9/10 expected-success, từ chối đúng 2/2; L01 113/124, L02 58/79, proposed pass 0/12, human null. Citation text support 19/19 khác historical strict 17/19; mọi khuyến nghị chỉ 17/28, score 0/8. Retrieval là population riêng: 13 ca, 10 answerable, 9 áp dụng EventHit, qrels chưa human approve và chưa chọn winner.

Ngày 04/12, v8 tái sử dụng ba smoke đúng một lần và thêm bốn attempts rồi dừng tại duplicate checklist: sáu delivered, một failure, năm not_run; hai refusal chưa chạy. Tổng bảy attempts, 33.112 tokens, cost unknown. Đây không phải đủ 12 live executions.

Em dùng error analysis để triển khai candidate provenance, protocol/service grounding, dedup và guard opt-in trong worktree riêng. Paired đúng ba ca, mỗi phiên bản một output/case: delivery đều 3/3; L01 raw 30/35 thành 25/26, L02 22/26 thành 23/26, nhưng mọi khuyến nghị giảm 6/8 thành 6/9. Score vẫn 0/2 và proposed pass 0/3. Token tăng 773; latency cao hơn trong ba lần quan sát. Inventory claims đổi, nên không chứng minh statistical superiority hay chất lượng tổng thể tốt hơn.

Candidate còn summary recommendations generic và nguyên nhân lỗi ML chưa xác minh; partial-evidence chưa live lại. Historical SEP/TCP và ML-state có offline regression; không kết luận lỗi bị loại bỏ hoàn toàn. Focused tests 101 passed; broad 1.046 passed, 31 skipped, một lỗi Windows encoding cũng tái hiện trên main. Technical checks không thay semantic quality.

Vì vậy em giữ v8 trên main, candidate experimental cần verification thêm. Mọi semantic kết quả là development, AI-assisted, provisional, approval=false; chưa independent Human Review, User Study, RAG vs No-RAG hay current E2E Gemini backend/UI đầy đủ. Nhóm em chưa tuyên bố tăng năng suất Analyst.

## 10. Hệ thống chạy ổn định, lỗi được phát hiện và ghi lại (`system`)

Về toàn hệ thống: replay 50 event qua HTTP thì cả 50 đều có alert, gửi lặp vẫn giữ nguyên alert. 18 ca biên như input sai, retry, xung đột đều trả đúng mã lỗi. Latency p95 dưới 1,3 giây so với mục tiêu 2 giây, nhưng mới đo trên máy dev với mẫu nhỏ. CI chạy hơn 1.300 test ở mỗi commit, mọi file có hash. Vận hành có endpoint health, ready và metrics, backup-restore có kiểm integrity, và runbook cho 9 loại sự cố.

## 11. Những gì nhóm chưa làm được (`limits`)

Nhóm cũng nói rõ những gì chưa làm được. Một: mới đánh giá trong phân phối, trên dữ liệu lab năm 2015; cờ ngoài phân phối và giám sát drift hằng ngày mới là đề xuất. Hai: ngày không có tấn công vẫn có khoảng 143 alert lành, gấp ba sức xem của một người. Ba: v8 đã chạy Gemini ở worker; candidate paired ba ca còn hạn chế nên chưa tích hợp main. Phần LLM chưa có Independent Human Review/User Study hoặc current E2E Gemini backend/UI đầy đủ. Bốn: backend vẫn đang serve bundle cũ 37 feature, chưa phải bundle 43 feature đã đánh giá.

## 12. Demo sản phẩm chạy thật (`demo`)

Phần slide đến đây là hết. Tiếp theo là demo sản phẩm chạy thật với ba tình huống: luồng bình thường từ event đến khi analyst xử lý alert, tình huống AI không chắc chắn hoặc lỗi, và một sự cố hệ thống cùng cách hệ thống phát hiện và phục hồi.
