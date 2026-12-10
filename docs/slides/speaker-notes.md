# SOC Copilot - Thuyết trình - speaker notes

## 1. SOC Copilot (`cover`)

Xin chào thầy cô và các bạn. Nhóm 6 trình bày đề tài 6, SOC Copilot: trợ lý phân loại và giải thích alert an ninh mạng. Mô hình ML xếp hạng alert, LLM viết brief có dẫn nguồn, còn analyst là người ra quyết định. Nhóm gồm Phạm Huy Châu Long, Nguyễn Đức Dũng, Nguyễn Đức Hưng và Lò Châu Minh. Phần đầu là slide, cuối video là demo sản phẩm chạy thật.

## 2. Một analyst, ~10.000 flow mỗi ngày, chỉ xem kịp ~50 alert (`problem`)

Bối cảnh: một mạng nhỏ khoảng 10.000 flow mỗi ngày, trong khi một analyst chỉ xem kịp khoảng 50 alert. Từ đó ra bốn yêu cầu. Một, bắt gần như mọi attack: lọt attack nguy hiểm hơn báo nhầm, nên nhóm ưu tiên recall. Hai, xếp alert theo mức ưu tiên: không đọc hết được, nên phải biết xem gì trước. Ba, giải thích từng alert bằng brief và checklist lấy từ playbook, có dẫn nguồn. Bốn, không im lặng khi lỗi: event lỗi không bao giờ bị coi là bình thường.

## 3. Từ network event đến quyết định của analyst (`product`)

Sản phẩm đi qua năm bước. Một, event vào với 43 feature flow, không kèm nhãn, và được kiểm schema. Hai, mô hình HistGradientBoosting do nhóm tự train trên UNSW-NB15 chấm điểm. Ba, backend áp policy theo ngưỡng để tạo alert, và lưu alert trước khi gọi LLM. Bốn, Gemini kết hợp BM25 trên playbook của CISA, NIST và Zeek viết brief có dẫn nguồn. Năm, analyst xác nhận, đánh dấu báo nhầm, chuyển cấp hoặc đóng case. Mọi thao tác đều được ghi audit: ML gợi ý, LLM giải thích, con người quyết định.

## 4. Bốn thành phần, năm contract có version (`architecture`)

Hệ thống gồm bốn thành phần, nói chuyện qua năm contract có version. Dữ liệu và simulator lấy từ UNSW-NB15 đã chia split, replay event qua HTTP vào backend bằng contract Event. Backend API kiểm input, áp policy, lưu alert và audit. Backend gọi mô hình ML, một bundle có checksum chấm score qua adapter, và nhận lại Prediction. Alert được gửi lên dashboard, nơi analyst xem, xác nhận, chuyển cấp và đóng case. Backend gửi BriefJob cho phần LLM và RAG, dùng BM25 trên playbook, Gemini và guard, rồi nhận BriefResult. Backend và dashboard thuộc phần ứng dụng; evaluator, drift và metrics chỉ đọc dữ liệu ngoài luồng chính, chỉ backend được ghi event, alert, case và audit.

## 5. Bốn quyết định định hình hệ thống (`decisions`)

Từ kiến trúc đó, nhóm chốt bốn quyết định. Một, alert lưu trước, brief là phần phụ: alert và BriefJob ghi trong một transaction qua outbox SQLite, nên LLM hỏng thì alert vẫn còn. Hai, không mặc định Normal: ML lỗi hoặc thiếu score thì alert thành Unscored, và vẫn nằm trong mẫu số khi đánh giá. Ba, một tầng alert với ngưỡng t_R bằng 0,617, ngưỡng cao nhất còn giữ recall ít nhất 99,8% trên validation, alert xếp theo score. Bốn, chốt trước khi xem test: ngưỡng và protocol freeze trên validation, dataset, bundle và protocol đều có SHA-256. Tiếp theo, Lò Châu Minh trình bày cách hệ thống xử lý lỗi và kết quả ML.

## 6. Mỗi tình huống lỗi có một đường xử lý an toàn (`failsafe`)

Đây là cách hệ thống xử lý khi AI không chắc chắn hoặc hỏng. ML lỗi thì alert thành Unscored và được xem trước. LLM không đủ bằng chứng thì từ chối, ghi rõ vào trường uncertainty. LLM lỗi, timeout hay hàng đợi đầy thì brief báo mã lỗi, còn alert giữ nguyên. Input sai schema hoặc chèn nhãn bị chặn với mã 422. Riêng giá trị phân loại lạ hiện chỉ map sang token unknown; cờ ngoài phân phối mới là đề xuất. Phần demo cuối video sẽ cho thấy các tình huống này chạy thật.

## 7. Bắt 99,8% attack, 50 alert đầu đều là attack thật (`ml`)

Đây là kết quả ML trên tập test giữ kín, chạy đúng một lần. Thẻ thứ nhất: tại ngưỡng t_R, mô hình bắt 99,8% attack, chỉ lọt 14 đến 20 trên 9.965 attack, vượt mục tiêu 99,5%. Thẻ thứ hai: với seed 42, ở mọi batch có attack, 50 alert đầu đều là attack, tức chạm trần. Thẻ thứ ba: chấm điểm với p95 39 mili giây; bundle có SHA-256 và adapter từ chối nạp khi lệch checksum. Dòng dưới cùng: test có 205.942 event, ba seed lệch nhau dưới 0,2 điểm phần trăm, và ngưỡng đã khóa trên validation trước khi chạm vào test.

## 8. Analyst xem 50 alert đầu là gặp attack thật (`recall`)

Biểu đồ này là góc nhìn của analyst, seed 42. Test chia theo thời gian thành 21 batch, mỗi batch 10.000 event, và analyst xem 50 alert đầu theo score. Cột xám là số attack thật trong batch, phần xanh là 50 alert được xem. 13 trên 21 batch có attack, và ở cả 13 batch, 50 alert được xem đều là attack thật. Vì mỗi batch chỉ xem được 50, trần của Recall@50 là 13 nhân 50, tức 650 trên 9.965 attack, bằng 6,52%, và hệ thống chạm đúng trần đó.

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

Nhóm cũng nói rõ những gì chưa làm được. Một: mới đánh giá trong phân phối, trên dữ liệu lab năm 2015; cờ ngoài phân phối và giám sát drift hằng ngày mới là đề xuất. Hai: ngày bị tấn công có 730 đến 1.257 alert, gấp 15 đến 25 lần sức xem của một người, vì alert lành dồn vào đúng những ngày đó. Ba: v8 đã chạy Gemini ở worker; candidate paired ba ca còn hạn chế nên chưa tích hợp main. Phần LLM chưa có Independent Human Review/User Study hoặc current E2E Gemini backend/UI đầy đủ. Bốn: backend vẫn đang serve bundle cũ 37 feature, chưa phải bundle 43 feature đã đánh giá.

## 12. Demo sản phẩm chạy thật (`demo`)

Phần slide đến đây là hết. Tiếp theo là demo sản phẩm chạy thật với ba tình huống: luồng bình thường từ event đến khi analyst xử lý alert, tình huống AI không chắc chắn hoặc lỗi, và một sự cố hệ thống cùng cách hệ thống phát hiện và phục hồi.
