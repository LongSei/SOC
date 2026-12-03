# Final ML trên test: kết quả (03/12/2026)

A chạy một lần theo `data/protocols/final-ml-tiered.v2.json` (sha `46ff775a…`, đã freeze trước khi có score).
Score do B xuất ở `ml/reports/v0.5.0-B-final-test-scores/` (commit `a8311ca`, có trong branch #75 tới `2f829a9`),
không truy cập nhãn test. Evaluator `evaluation/final_ml.py` ở commit `827f236` (sha `fe697569…`).

| File | Nội dung |
|---|---|
| `final-ml-report.json` | Toàn bộ output của evaluator (hash input, theo seed, theo batch) |
| `summary.md` | Bảng tóm tắt do evaluator sinh |
| `run-receipt.json` | Thời gian, Python, exit code, SHA-256 mọi input đã dùng |
| `stdout.txt` | Dòng worst-seed evaluator in ra; stderr rỗng |

Môi trường: một máy CPU thuê trên cloud, Python 3.11.18, evaluator chỉ dùng standard library. Thông tin máy
không ghi lại. Các hash dataset, score và code trong `run-receipt.json` khớp với protocol và manifest của B.

Lần gọi đầu thất bại trước khi đọc dữ liệu (`ModuleNotFoundError` do cờ `python -I` bỏ qua `PYTHONPATH`).
Lần đó không sinh output và không xem kết quả nào. Lần chạy dưới đây là lần đánh giá duy nhất.

## Guardrail (DEC04), exit code 2 = chưa đạt hết target

| Seed | Recall@t_R (≥ 99,5%) | Recall@t_H (≥ 90%) | FPR@t_H (≤ 0,25%) [Wilson 95%] | Missing |
|---:|---:|---:|---|---:|
| 42 | 99,819% ✔ | 90,547% ✔ | **0,262%** ✘ [0,241%, 0,286%] | 0 |
| 43 | 99,799% ✔ | 90,406% ✔ | **0,268%** ✘ [0,246%, 0,292%] | 0 |
| 44 | 99,860% ✔ | 90,587% ✔ | **0,276%** ✘ [0,253%, 0,300%] | 0 |

- **Không đạt FPR@t_H ở cả 3 seed.** Seed 44 có cả cận dưới Wilson trên 0,25%. Điều này khớp với caveat
  V_B đã ghi khi chốt DEC04 (FPR tối đa trên V_B 0,274%). Theo protocol, không chọn lại t_H sau khi xem test.
- Recall@t_R và Recall@t_H đạt ở cả 3 seed. FPR@t_R khoảng 1,43% (tầng Review không có target FPR).
- Lát hiếm: Fuzzers chỉ đạt recall@t_H khoảng 60,5% (support 2.150); Analysis đạt recall@t_R 96,8–98,2%.
  Backdoor, Shellcode, Worms đạt 100% ở cả hai ngưỡng (Worms chỉ có 9 mẫu).

## Recall@K / Precision@K (P01): kết quả chính OUTCOME

21 batch × 10.000 event theo `stime` (batch cuối 5.942). Attack chỉ nằm ở 13 batch (470–1.011 attack mỗi batch);
8 batch còn lại (batch 2–9) không có attack nào.

| Hệ (K = 50) | Seed 42 | Seed 43 | Seed 44 |
|---|---:|---:|---:|
| Baseline, gate t_R: attack trong top K / 9.965 | 650 (6,52%) | 649 (6,51%) | 650 (6,52%) |
| Candidate (đối chứng), xếp toàn batch | 649 | 649 | 650 |
| Thứ tự ngẫu nhiên (kỳ vọng) | 51,4 (0,52%) | 51,4 | 51,4 |

- **Recall@50 chạm trần.** Trần là 13 batch × 50 = 650 attack. Ở mọi batch có attack, 50 alert đầu đều là attack
  (precision trên alert hiển thị 100%). Ở K = 200, baseline đạt 2.599 / 2.600 có thể.
- Precision@K gộp = 61,9% chỉ vì P01 tính mẫu số K cho cả 8 batch không có attack. Trong 8 batch đó hệ không
  phát alert nào ở t_R, tức không có alert sai.
- So với đối chứng: hoà ở 12–13/13 batch, chênh tối đa 1 attack. Vì cả hai đều chạm trần, **chỉ số này không phân
  biệt được hai mô hình** trên UNSW test với K = 50. Đây là tính chất của dữ liệu (attack dồn vào một số khoảng
  thời gian, mỗi batch có attack nhiều hơn K rất nhiều), không phải bằng chứng baseline tốt hơn candidate.
- Không đổi K, N hay luật batch sau khi xem kết quả; nhận xét trên được ghi như giới hạn.

## Kết luận cho acceptance

- **OUTCOME (v0.5/v0.6/v1.0):** đã báo Recall@K và Precision@K trên N/K/cohort đã khoá, có đối chứng và mốc ngẫu nhiên.
  Không có target Recall@K (DEC04). Còn cần peer review (B).
- **GUARDRAILS, phần ML:** **không đạt** vì FPR@t_H > 0,25% ở cả 3 seed. Phần lỗi brief nghiêm trọng vẫn chờ phiếu của D.
- Không được ghi "đạt mục tiêu" cho FPR tầng High trong báo cáo hay release.
