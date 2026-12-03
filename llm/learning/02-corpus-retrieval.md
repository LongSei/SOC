# 2. Corpus, information retrieval và phân tích lỗi

[Flow học](README.md) · Trước: [Nền tảng](01-foundations-contracts.md) · Sau: [Generation](03-generation-validation.md).

## 2.1 RAG có những quyết định nào?

Một hệ RAG phải quyết định dùng nguồn nào, biến nguồn thành dữ liệu tìm kiếm ra sao, query đại diện nhu cầu gì, rank/filter thế nào, và khi nào không đủ evidence để sinh câu trả lời.

Không có yêu cầu RAG phải dùng vector database. Repo dùng lexical BM25 cho source corpus và overlap cho legacy development. Đây là lựa chọn implementation cần đo, không phải bằng chứng mọi câu hỏi đều được giải quyết.

Bài báo [RAG gốc](https://arxiv.org/abs/2005.11401) là đọc thêm về phối hợp truy xuất và generation. Pipeline ứng dụng trong repo không được khẳng định tái hiện nguyên kiến trúc hoặc cách train của bài báo.

## 2.2 Provenance: biết nguồn đến từ đâu

Pipeline repo: bytes gốc → extraction → sections/pages → chunks/guidance → build JSON → retrieval → source resolver.

Phải giữ được document_id, URL/publisher/revision, thời điểm nhận, raw SHA256, page/section, offsets và build config. Hash khớp chỉ chứng minh bytes theo cách hash đã định; không chứng minh nguồn đáng tin, có quyền phân phối, extraction đúng hay claim được hỗ trợ.

Source có chữ reviewed trong tên không đủ: review guidance khác duyệt corpus chung, khác semantic review của brief. Đọc metadata và confirmation thực tế.

[corpus_build.py](../corpus_build.py) hỗ trợ PDF/DOCX/Markdown/text/HTML. PDF có thể có hai cột, bảng, header/footer hoặc text order sai. Page PDF vật lý 1-based không chắc trùng số trang in. DOCX extraction này không tạo page thật; không bịa page để hoàn thành metadata.

Bài kiểm tra extraction: chọn trang có bảng/hai cột, so text với render gốc; ghi lỗi mất cột/negation/line break. Kiểm “không trang rỗng” chưa đủ.

## 2.3 Chunking là bài toán đánh đổi

Chunk quá nhỏ có thể mất điều kiện “chỉ khi...” hoặc chủ thể. Chunk quá lớn lấy nhiều nội dung thừa, tiêu tốn context và làm citation kém chính xác. Overlap giữ biên ngữ cảnh nhưng tạo trùng, tăng index và có thể làm top-k bị nhiều chunks gần giống chiếm hết.

Config hiện tại: max 400 whitespace words, overlap 60 words; **không phải 400 tokenizer tokens**. Đây là config development được pin, không là giá trị tối ưu phổ quát.

Ước lượng học tập với văn bản phẳng dài W, chunk C và overlap O, 0<=O<C: bước trượt C-O; số chunks xấp xỉ 1+ceil(max(0,W-C)/(C-O)). Ví dụ W=1000, C=400, O=60 cho 3 chunks. Builder thực còn chia theo section/page; dùng công thức để hiểu, không thay actual count.

Khi đổi chunking, source IDs/gold spans có thể thay. Cần build/version mới và remap gold hợp lệ, không dùng gold IDs cũ rồi coi retrieval miss là thuật toán kém.

## 2.4 Tính BM25 theo implementation hiện tại

Đọc [retrieval.py](../retrieval.py): bm25_tokens, constructor built-source và search. Công thức dưới diễn giải code repo, không giả mọi thư viện BM25 dùng cùng IDF/tokenizer.

Với query term t và passage d:

```text
IDF(t) = ln(1 + (N - df(t) + 0.5)/(df(t) + 0.5))
term_score = IDF(t) * tf(t,d)*(k1+1)
             / (tf(t,d) + k1*(1-b + b*len(d)/avgdl))
score(q,d) = tổng term_score trên các query terms
k1=1.5, b=0.75 trong source retriever hiện tại
```

N là số passages, df là số passages chứa term, tf là số lần term trong passage. k1 điều khiển mức saturation của tf; b điều khiển length normalization. Điểm này không là probability/confidence.

Ví dụ synthetic: N=3, df(network)=2, tf(network,d)=2, len(d)=avgdl. IDF=ln(1.6)≈.4700. tf factor=2*2.5/(2+1.5)=1.4286. Đóng góp≈.6714. Nếu tf=1 cùng độ dài thì≈.4700. Tăng tf không tăng tuyến tính mãi.

Tự tính lại khi passage dài gấp đôi avgdl: mẫu số lớn hơn nên cùng tf có đóng góp thấp hơn. Không kết luận passage dài luôn sai; đó là heuristic ranking.

Code dùng set query terms nên lặp một query word không tăng trọng số query term như tf của document. Tie-break source_id giúp thứ tự ổn định; thay tokenizer/stopwords/normalization thay ranking và cần pin version.

Đọc thêm nền tảng: [Introduction to Information Retrieval](https://nlp.stanford.edu/IR-book/information-retrieval-book.html), chương probabilistic retrieval và evaluation. Dùng để đặt câu hỏi về assumptions, đối chiếu code thay vì học thuộc tên BM25.

## 2.5 Query builder là một mô hình thủ công

query_for_features chọn vocabulary từ proto/service/bytes/packets/counts hợp lệ. Nó không đưa label/attack_cat hoặc routing IDs vào query; không dùng score để đoán attack category.

Ba loại query không tương đương: tên feature thô; vocabulary được ánh xạ từ observations; một câu hỏi do người dùng đặt. Gold cho loại này không tự chứng minh quality loại kia.

Ví dụ sbytes/dbytes lệch lớn được map sang asymmetric traffic/validate context. Đó là hướng tìm nguồn, không là verdict exfiltration.

Bài kiểm tra invariance: đổi event_id/run_id/priority/prediction nhưng giữ observations, xem retrieval có đổi không theo thiết kế hiện tại. Đổi proto/service hợp lệ có thể đổi query. Không kiểm invariance chỉ bằng fixture prediction rỗng rồi kết luận đã kiểm mọi metadata.

## 2.6 Coverage và abstention

Source retriever tính coverage lexical: tỷ lệ unique query terms sau tokenization xuất hiện đâu đó trong corpus. Dưới min_query_coverage thì trả rỗng.

Ngưỡng .75 có thể tránh query ngoài vocabulary, nhưng không đo liệu top-k hỗ trợ câu hỏi. Một query dùng từ chung như incident/evidence có coverage cao vẫn đòi IP hiện tại mà corpus không biết. Query paraphrase có coverage thấp dù có nguồn phù hợp.

query_scope.py thêm các rule giới hạn phạm vi. Đây vẫn là finite EN/VI heuristics, có false positives/negatives. Qua scope+coverage không là semantic entailment.

Phân biệt:
- Retrieval abstention: không trả passage.
- Guidance abstention: có passage nhưng không có bước được phép sử dụng.
- Generation refusal/failure: worker không giao brief thành công.
- Reviewer N/A: applicability của tiêu chí chấm.

Bốn trạng thái khác nhau, không cộng tất cả như successful grounded brief.

## 2.7 Relevance không chỉ một mức

Tài liệu liên quan chủ đề, passage trả lời đúng nhu cầu và passage hỗ trợ claim cụ thể là ba mức khác nhau.

Ví dụ cùng câu “cần thu thập evidence” relevant cho triage chung nhưng không giải thích vì sao Event UDP cụ thể bị model gắn cờ. Hit@3 có thể đạt nhờ gold rộng trong khi personalization chưa được chứng minh.

Đây là giới hạn thực tế của dev hiện tại: runtime và generic triage cùng Hit@3 10/10. Câu trả lời đúng khi bảo vệ là “có lexical retrieval tìm được nguồn theo gold development; chưa chứng minh query builder tốt hơn baseline hoặc relevance riêng từng event.”

## 2.8 Dense, hybrid, reranking — học sâu nhưng chưa triển khai

Dense retrieval biểu diễn query/document bằng vectors; cosine đo hướng tương đồng sau chuẩn hóa thích hợp. Similarity cao chưa chứng minh evidence đúng. Khác ngôn ngữ, domain và task có thể ảnh hưởng chất lượng; phải đánh giá.

Hybrid phối lexical+dense; fusion phải xử lý scale khác nhau. Ví dụ Reciprocal Rank Fusion cộng 1/(c+rank) theo từng ranking thay vì cộng thẳng BM25 score với cosine. c và retrieval depth là hyperparameters, cần chọn trên dev. Đọc [bản tác giả về RRF](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf) để phân biệt rank fusion với score calibration.

Reranker đánh giá lại một candidate set. Nếu passage đúng không nằm trong candidates thì reranker không thể đưa nó lên. Candidate Recall@M và top-k quality sau rerank cần đo riêng.

Những cơ chế này là đề xuất thí nghiệm học tập; repo hiện không được nói đã có embedding/vector DB/hybrid/reranker. Không cài dịch vụ hoặc đổi runtime chỉ để hoàn thành bài lý thuyết.

## 2.9 Thiết kế thí nghiệm retrieval có thể bảo vệ

1. Đóng băng source/config/gold dev và no-answer expectation.
2. Baseline tên feature/overlap hoặc BM25 thích hợp.
3. Chỉ đổi một yếu tố: query builder, k, coverage hoặc chunking.
4. Đánh giá Hit/Recall/MRR và no-answer, latency/index/context cost.
5. Phân tích từng miss, spurious hit, duplicate passages, source/gold ambiguity.
6. Chọn trên dev, giữ mọi cấu hình thử, đánh giá final riêng sau xác nhận.

K tăng thường cho cơ hội tìm nguồn cao hơn nhưng thêm noise/context/cost; không tối ưu riêng Hit. Không đổi gold để source bất kỳ thành relevant sau xem ranking.

## 2.10 Gate 2 phần retrieval

Bạn phải tính được một term BM25, giải thích tokenizer/tie-break và coverage; tái hiện một false hit và một false abstention bằng synthetic; đề xuất experiment phân biệt query-builder tốt hơn với gold quá chung.

Đọc tests [corpus build](../../tests/llm/test_corpus_build.py), [retrieval](../../tests/llm/test_retrieval.py), [query scope](../../tests/llm/test_query_scope.py). Viết ít nhất ba điều các tests đó chưa chứng minh về semantic relevance.
