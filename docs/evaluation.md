# Đánh giá và giới hạn kết luận

| Nhóm | Chỉ số và bằng chứng |
|---|---|
| Kết quả chính | Recall@K, Precision@K; cùng N/K/cohort và baseline |
| Giới hạn bảo vệ | FPR cùng recall; lỗi brief nghiêm trọng, đủ mẫu số |
| Hệ thống và người dùng | Alert/brief latency riêng; throughput/completion/lỗi; user A/B thời gian, độ đúng và căn cứ |
| ML | Precision, Recall, F1, AP/PR-AUC theo protocol, FPR, confusion matrix, rare slices |
| LLM | Hit@k, evidence/completeness/citation/grounding, rubric, tỷ lệ brief đạt, chấm đôi và bất đồng |

Report Final đầy đủ và rubric tại docs/reference/SOC_Copilot_Final_Report.docx; bản Team Spec nguồn được giữ trong cùng thư mục để đối chiếu. Source requirements tại docs/reference/approved-project-definition.txt. Các target chưa có giá trị nằm trong shared policy; chốt cùng protocol trước freeze v0.4.0. Không tự điền tỷ lệ minh họa thành yêu cầu giảng viên.

Preprocessing fit train-only; thresholds/prompt tuning dùng development/validation. Không optimize bằng test cuối. Fault-mutated events có expected behavior riêng, không mặc nhiên giữ nhãn detection. Detection, performance, faults, brief và user tasks có manifest/mẫu số riêng. Báo missing/timeout/fallback; không âm thầm bỏ lỗi.

ML labels không phải đáp án brief. Người không chuyên chỉ chấm theo input và nguồn nêu rõ; phần cần suy luận nghiệp vụ ghi Chưa kết luận. User tasks cần người thử, không suy từ dataset hoặc LLM judge để thay thế. Mẫu nhỏ chỉ kết luận thăm dò, không khẳng định năng suất SOC.
