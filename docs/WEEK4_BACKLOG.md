# Backlog công việc tuần 4

Đây là backlog đề xuất để chia nhỏ tasks.yaml; không bắt buộc tạo GitHub Issues. Chưa gán tên thật.

| ID | Editor | Review | Bàn giao và điều kiện |
|---|---|---|---|
| W4-01 | A | B+C | Event schema/types/units/errors và valid/invalid fixtures; chờ DEC01 cho features chính, fixture tạm ghi rõ |
| W4-02 | B | C | Prediction schema/mock/predict adapter và model bundle manifest; làm từ fixture |
| W4-03 | C | D | Alert/BriefJob schemas và app state enums; priority/case/brief tách riêng |
| W4-04 | D | C | BriefResult schema/mock worker và props UI brief; không ghi app state |
| W4-05 | A | B | CSV audit, split/replay manifests, no-label guard và simulator tối thiểu |
| W4-06 | B | A | Baseline phát triển train-only; train thật chờ split, adapter làm trước |
| W4-07 | C | A | Ingestion/store/UI cơ bản; valid/invalid/dedup/conflict; dùng mock Prediction |
| W4-08 | D | A | Corpus/query inventory và rubric checklist; thiếu bộ chung ghi blocked benchmark |
| W4-09 | C | B | CI metadata/schema/unit/contract stub; mỗi owner cung cấp tests cho component |
| W4-10 | C | A+B+D | Ghép replay→mock ML→alert→mock brief; trace và đối chiếu counts; report gắn commit |

W4-01–04 chỉ cần thống nhất boundary/fixtures để các implementation khác chạy song song. W4-10 chờ adapter dùng được; không chờ chất lượng model tối ưu. Mỗi PR thay contract có một editor và producer/consumer review. Gán tên thật và due date theo thời gian thực còn lại của tuần 4.
