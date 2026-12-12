# Ablation TTL và hiệu chỉnh ngưỡng theo cửa sổ: kết quả (đề xuất, chờ B duyệt)

Issue #194. Vùng B. A chuẩn bị protocol, code và chạy; Minh (B) duyệt kết luận. Không đổi model production, ngưỡng
DEC04, policy, bundle hay registry. Không mở final test.

- Protocol khai báo trước: `ml/experiments/v1.0.0-B-ttl-ablation-recal.prereg.json` (commit `55e53d0`, trước khi chạy).
- Code chạy: commit `07d2ccae1212862b11d4ae94e93ccb2ec6659722`, `ml/experiments/ttl_ablation/ttl_ablation_recal.py`.
- Dataset v2 dựng lại trên máy thuê: 8/8 artifact train/validation khớp hash (`rebuild-hash-check.json`); `test_*`
  bị xóa ngay sau khi dựng, không đọc.
- Số liệu đầy đủ: `summary.md` (sinh tự động), `ttl-ablation-recal.json`, `recal-blocks.csv` (ngưỡng theo khối).
  Nhật ký: `run-log.txt`. Không commit model hay score từng dòng.

## Kiểm tái lập

V0 (recipe DEC04 train lại, seed 42) cho score trùng bundle DEC04 seed 42 (chênh lớn nhất 0), t_R tính lại đúng
0.617296224162088, và V_B tại t_R là TP 5009 / FN 8 / FP 1350 như #158. V3 trùng no_ttl của #158 (t_R
0.7210418988995893). Luật `sttl` chọn trên train cho ngưỡng 62, như simple-rule-baseline.

## Q1. Luật chọn biến thể (khai báo trước): **đề xuất B cân nhắc V3 cho shadow**

V3 bỏ `sttl`, `dttl`, `ct_state_ttl` (40 feature). V_B, seed 42, tại t_R của từng biến thể:

| Biến thể | Recall V_B | FPR V_B | AP | Recall khi TTL benign 31/29/0 | Drop recall hop -1 | FPR khi hop -1 | Đủ điều kiện E1-E4 |
|---|---:|---:|---:|---:|---:|---:|---|
| V0 (DEC04) | 99,84% | 1,380% | 0,9861 | 0,22% | 20,43 điểm | 1,21% | đối chứng |
| V1 bỏ sttl/dttl | 99,88% | 1,413% | 0,9857 | 1,53% | 0 | 1,41% | có |
| V2 hop thay sttl/dttl | 99,94% | 1,418% | 0,9860 | 0,20% | 0,10 điểm | **28,18%** | có |
| V3 bỏ cả ct_state_ttl | 99,74% | 1,395% | 0,9835 | **99,74%** | 0 | 1,39% | có, xếp đầu |
| V4 V3 + hop | 99,74% | 1,360% | 0,9849 | 99,28% | 24,64 điểm | **90,88%** | không (E4) |

Đọc kết quả:

1. **TTL thô không phải nguồn phụ thuộc duy nhất.** V1 bỏ `sttl`, `dttl` nhưng giữ `ct_state_ttl` vẫn mất gần hết
   recall khi bộ TTL đổi sang giá trị benign (1,53%). `ct_state_ttl` mang cùng đường tắt TTL. V1 không bị ảnh hưởng
   khi dịch hop chỉ vì nhiễu dịch hop của #158 giữ nguyên `ct_state_ttl`.
2. **Số hop không giải quyết được vấn đề (H2 không được ủng hộ).** Thay TTL bằng số hop vẫn để model học dấu vết
   testbed: dịch -1 hop làm FPR của V2 lên 28,18% và của V4 lên 90,88% (V4 còn mất 24,64 điểm recall). Hop của máy
   tấn công trong testbed (62 thành 2 hop, 254 thành 1 hop) là một hằng số khác của testbed.
3. **V3 là biến thể duy nhất bất biến với nhiễu TTL theo cấu trúc** (chênh score 0 dưới mọi nhiễu), với chi phí nhỏ
   trên validation: recall 99,74% so với 99,84% (CI cụm của hiệu [-0,25; +0,05] điểm), FPR 1,395% so với 1,380%
   ([-0,006; +0,034] điểm), AP 0,9835 so với 0,9861. Năm seed đều có recall V_B >= 99,64%.
4. **Overlap với luật `sttl` vẫn 99,64% ở V3.** Trên testbed này mọi attack đều có `sttl >= 62`, nên overlap cao
   không chứng minh model dùng TTL; nó cho thấy validation không đủ để phân biệt "học tấn công" với "học testbed".
   Cần testbed OOD (#190).

Giới hạn của luật đã khai báo (ghi sau khi chạy, không đổi kết luận): E4 chỉ xét drop recall dưới hop -1, không xét
FPR. V2 qua E4 dù FPR dưới hop -1 lên 28,18%. Kết luận chọn V3 không bị ảnh hưởng (V3 xếp đầu theo recall dưới
TTL benign), nhưng nếu B dùng lại luật này thì nên thêm điều kiện FPR dưới nhiễu trong protocol mới. V_B đã dùng
cho luật chọn nên số V_B của V3 lạc quan.

## Q2. Ngưỡng theo cửa sổ gần đây: **không đề xuất** (luật khai báo trước, áp trên V0)

V_B thuộc khối >= 1 của luồng validation theo thời gian (21 khối 10.000 dòng, khối 0 loại; 97.862 dòng V_B):

| V0 | Recall | FPR | FPR P1 | FPR P2 | Alert |
|---|---:|---:|---:|---:|---:|
| Ngưỡng cố định t_R | 99,83% | 1,343% | 0,140% | 2,506% | 5854 |
| Cửa sổ 20.000 dòng V_A | 99,65% | 1,225% | 0,107% | 2,305% | 5736 |
| Ngưỡng theo cả đợt (cần nhãn tương lai, mô tả) | 99,83% | 1,284% | 0,122% | 2,407% | 5799 |

Cửa sổ giảm FPR 0,118 điểm (CI cụm [-0,176; -0,065]) nhưng mất 0,18 điểm recall (CI [-0,39; -0,02]); không đạt
mốc giảm FPR 0,25 điểm. Ngay cả ngưỡng theo cả đợt cũng chỉ đưa FPR P2 từ 2,51% về 2,41%: FPR cao ở P2 không do
ngưỡng sai, mà do P2 có nhiều flow benign giống attack hơn (khớp #126 và #175).

Nhánh S1 (mô tả, train P1 rồi chạy P2, giống bối cảnh #126): với V0, ngưỡng chọn trên V_A P1 là 0,6875 trong khi
cần 0,3482 để giữ recall 0,995 trên V_B P2 (ngưỡng không chuyển được giữa hai đợt, cùng hướng với #126; số khác vì
mục tiêu ở đây là 0,998 và cách chọn khác). Cửa sổ nâng recall P2 từ 98,82% lên 99,64% với FPR 2,47% thành 2,62%.
Với V1, V2, V3 cửa sổ sụp: ngưỡng về gần 0 và FPR 84-90%, vì vài attack P2 có score gần 0 dưới model train trên P1
và mục tiêu recall 0,998 trên cửa sổ buộc ngưỡng xuống dưới chúng. Hiệu chỉnh theo cửa sổ cần chặn dưới cho ngưỡng
hoặc giới hạn ngân sách alert trước khi dùng ở bất kỳ đâu.

## Đề xuất cho B (chờ Minh duyệt)

1. Cân nhắc train V3 (40 feature, recipe DEC04, seed 42) thành bundle candidate qua PR registry của B, chạy shadow
   và cổng R1-R6. Thí nghiệm này không xuất bundle. V3 chỉ bỏ cột khi suy luận nên contract Event không đổi.
2. Không thay TTL bằng số hop.
3. Giữ ngưỡng cố định; không bật hiệu chỉnh theo cửa sổ. Nếu muốn thử lại thì cần protocol mới có chặn dưới ngưỡng
   hoặc ngân sách alert.
4. Đánh giá V3 so với DEC04 trên testbed OOD khi #190 có dữ liệu.

## Giới hạn

- Một testbed, hai đợt ghi; validation không đủ để chứng minh model bền trên mạng thật.
- Nhiễu TTL là mô phỏng (dịch hop, thay giá trị benign), không phải traffic thật đi qua mạng khác.
- Luồng thời gian dùng mẫu validation khoảng 10% flow, nhãn có ngay (trễ 0) ở cấu hình chính; trễ 1 khối chỉ mô tả.
- Chi phí máy thuê và thời gian: khoảng 22 phút trên máy chạy thật (dựng dataset 2 phút 20 giây, thí nghiệm 15 phút).
