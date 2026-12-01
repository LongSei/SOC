# 3. LLM, context, structured output và kiểm tra nội dung

[Flow học](README.md) · Trước: [Retrieval](02-corpus-retrieval.md) · Sau: [Reliability](04-reliability-integration.md).

## 3.1 LLM đang tối ưu điều gì?

Một autoregressive language model biểu diễn phân phối token kế tiếp theo prefix/context. Với chuỗi y và context x:

```text
P(y|x) = tích_i P(y_i | x, y_<i)
NLL = -tổng_i log P(y_i | x, y_<i)
```

Đây là mô hình probability của chuỗi token, không phải probability rằng một claim về Event là đúng. Câu trôi chảy hoặc token có xác suất cao không thay source support.

Token là đơn vị tokenizer của model, không cố định là một từ hoặc ký tự. Tiếng Việt/JSON/source IDs có thể chia khác tiếng Anh. Không đổi 400 words của chunking thành 400 tokens; phải có tokenizer/usage phù hợp nếu muốn đo.

Một output limit không là guarantee đủ để hoàn tất JSON. Finish reason bị cắt/không STOP cần xử lý; cắt nửa output rồi cố sửa im lặng có thể làm mất evidence.

## 3.2 Transformer đủ sâu cho application engineer

Một attention head biến embeddings thành Q/K/V rồi tính:

```text
Attention(Q,K,V) = softmax(QK^T / sqrt(d_k)) V
```

Hiểu shapes, dot-product compatibility, scaling và việc softmax phân bổ trọng số. Multi-head học các phép chiếu khác nhau; positional information giúp phân biệt thứ tự. Đây là mô hình khái niệm nền từ [Attention Is All You Need](https://arxiv.org/abs/1706.03762); không suy model Gemini hiện tại dùng mọi chi tiết giống paper.

Attention không là causal explanation của prediction B hoặc chứng minh model đã đọc đúng evidence. Bạn không có quyền gán “model flag vì sbytes cao” nếu không có attribution từ B.

Bài tính tay: hai keys có logits [0,0] cho weights [.5,.5]; tăng một logit lên 2 được weights≈[.881,.119]. Weight cao chưa là truth score của value.

Cần biết pretraining học patterns, instruction tuning ảnh hưởng hành vi và inference context đưa thông tin vào lần sinh. RAG thêm context lúc inference, không đồng nghĩa train lại weights. Fine-tuning không thay yêu cầu truy provenance của Event hiện tại.

## 3.3 Context là tài nguyên và nguồn rủi ro

Context có instructions cố định, input Event, prediction/policy, retrieved passages và schema/checklist options. Thêm nhiều đoạn có thể tăng noise, mâu thuẫn và nguy cơ model lấy ví dụ nguồn thành dữ kiện Event.

Trong [prompt.py](../prompt.py), đọc SYSTEM_INSTRUCTION và build_payload:
- Loại routing IDs/replay time khỏi event observations gửi model.
- Giữ prediction/priority như dữ kiện hệ thống đã lưu.
- Gửi passages có provenance/usage limits.
- Chỉ cho chọn checklist từ allowed_checklist_items.
- Core gắn lại summary_context và versions/IDs.

Phải phân biệt generated prose, core-added context và UI metadata khi đánh giá completeness. Không phạt/cho qua dựa trên ngầm hiểu người chấm đã thấy phần ngoài packet.

Không hứa “system prompt nên model chắc chắn không bị injection”. Prompt là một lớp kiểm soát; model output vẫn cần kiểm.

## 3.4 Structured output: bốn cổng khác nhau

1. Transport thành công: HTTP trả được.
2. Parse thành công: có JSON.
3. Schema thành công: fields/types/bounds/extra đúng.
4. Nội dung hợp lệ: citations/checklist/claims không vi phạm kiểm tra và rubric.

Ví dụ JSON đúng schema nhưng viết “UDP là TCP” vẫn sai fact. Citation thuộc allowlist vẫn có thể không hỗ trợ summary. Checklist exact-match giúp hạn chế bước bịa nhưng chưa chứng minh bước liên quan Event hoặc reviewer đồng ý applicability.

[GeneratedBrief](../prompt.py) có extra=forbid/strict và field limits. [worker.py](../worker.py) kiểm source set/citation set, mỗi bước có citation, quality rules; tạo BriefResult success chỉ sau các kiểm đó.

## 3.5 Phân loại guards và điều chúng chưa làm

| Guard | Bắt được | Chưa chứng minh |
|---|---|---|
| Nested label keys | label/attack_cat/... ở cấu trúc được duyệt | Không có đáp án giấu trong free text |
| Citation set/allowlist | ID không nằm trong retrieved sources, kê source không dùng | Nguồn hỗ trợ mọi claim |
| Exact checklist | Bước không thuộc candidates hoặc duplicate | Bước tối ưu/ngữ nghĩa phù hợp với case |
| Explicit protocol | Một số claim protocol trái input | Mọi paraphrase/quan hệ semantic đều đúng |
| Priority prose | Một số cách model tự gán mức ưu tiên | Không có overclaim khác |
| Unknown dur units | Một số đơn vị bị gán khi chưa xác nhận | Mọi numeric/temporal claim đúng |
| IPv4 membership | Một số IPv4 mới ngoài evidence | IPv6/hostname/date hoặc mọi giá trị đều đúng |
| Source characterization | Literal legacy development sai ở source build | Mọi cách mô tả corpus đúng |

Bạn phải biết false negative: output sai lọt; false positive: output đúng bị từ chối. Không sửa output sai bằng cách xóa câu rồi báo model thành công nếu protocol không cho phép.

Thêm guard sau quan sát một lỗi là regression fix. Output cũ qua guard mới không thành một live sample mới. [offline_replay.py](../offline_replay.py) ghi rõ chỉ replay saved candidates, không chạy lại retrieval/generation.

## 3.6 Prompt injection và boundary phòng thủ

Direct injection có thể nằm trong input; indirect injection nằm trong corpus/source. Trong dự án, coi text chưa tin là data, không có quyền sửa nhiệm vụ, lộ secrets hoặc can thiệp state.

Thiết kế nhiều lớp: không đưa secrets/GT vào context; query/evidence projection có phạm vi; source provenance; fixed instructions; output schema/guards; C kiểm IDs/permissions/state; UI kiểm URL và render text phù hợp. Lớp sau vẫn cần ngay cả khi prompt tốt.

Nguồn đọc thêm: [OWASP Prompt Injection](https://genai.owasp.org/glossary/prompt-injection/). OWASP cung cấp threat vocabulary; tests vài payload không là chứng nhận miễn injection.

Bài threat model: attacker kiểm soát field nào? Nó đi vào query, passages hay prompt? Model có tool/action gì? Tác hại tối đa theo kiến trúc hiện tại? Boundary nào thực sự chặn? D không có tool remediation nên output văn bản không được biến thành command tự thực thi.

## 3.7 Model/API adapter

[gemini.py](../gemini.py) đóng gói request, instructions/schema, finish reason, bounded response size, typed errors, retry và usage/model metadata.

Học đọc request/response mà không in key/payload nhạy cảm. Request model name là cấu hình; provider modelVersion là metadata trả về khi có. Alias có thể khác snapshot, cần ghi thực tế thay vì suy từ tên.

Temperature/sampling có thể ảnh hưởng độ biến thiên ở những API hỗ trợ, nhưng code hiện không cấu hình temperature. Không ghi giáo trình như runtime đã có knob đó. Fake generator ổn định kiểm orchestration; không mô phỏng chính xác phân phối model thật.

Model version chưa có rate thì cost unknown. HTTP200 nhưng usage thiếu không phải dùng 0 tokens. Không thử model mới chỉ vì tên xuất hiện trong lịch sử; ngân sách hiện 0.

## 3.8 Một ca sai: truy nguyên đầy đủ

Triệu chứng: summary nói TCP trong khi input proto=udp.

Các hypotheses: input packet sai; dispatcher map sai; query/source nói về TCP; model sao chép source; validation bỏ sót; UI hiển thị result khác.

Thu evidence theo tuple IDs và versions. So Event→job→payload→raw saved candidate→validated result→UI. Chỉ khi xác định payload đúng/candidate sai mới quy generation. Nếu guard từ chối, kiểm failure đến C có giữ alert không.

Fix có thể là prompt/guard/query/source expectation; mỗi lựa chọn có trade-off. Không vừa đổi prompt+model+corpus+guard rồi quy cải thiện riêng cho model.

## 3.9 Gate generation

Tự đọc và giải thích tests [worker](../../tests/llm/test_worker.py), [quality](../../tests/llm/test_quality.py), [priority](../../tests/llm/test_priority_prose.py), [Gemini](../../tests/llm/test_gemini.py).

Tạo ma trận bốn output: bad JSON, schema đúng/citation sai, citation đúng/claim sai, toàn bộ checks qua nhưng vẫn cần human review. Chỉ rõ cổng nào bắt và giới hạn mỗi cổng.

Vấn đáp: tại sao output grammar đúng không là grounded? Tại sao không cho model trả priority rồi so với C? Tại sao dùng core context thay vì tin model trình bày classification? Nêu cả lợi ích lẫn giới hạn, không hứa tuyệt đối.
