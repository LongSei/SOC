# Thí nghiệm: giảm phụ thuộc TTL và hiệu chỉnh ngưỡng theo giai đoạn (issue #194)

Vùng B (`ml/`). A chuẩn bị code và protocol; Minh (B) duyệt kết luận và quyết định bước tiếp theo. Thư mục này chỉ
thêm file mới: không sửa bundle production, registry, `ml/train_compare.py`, `ml/preprocess.py` hay code khác của B
(chỉ import).

- Protocol khai báo trước: [`../v1.0.0-B-ttl-ablation-recal.prereg.json`](../v1.0.0-B-ttl-ablation-recal.prereg.json)
- Script: [`ttl_ablation_recal.py`](ttl_ablation_recal.py)
- Chạy trên máy thuê: [`run_remote.sh`](run_remote.sh)
- Test (dữ liệu tổng hợp, chạy trong CI): [`tests/ml/test_ttl_ablation_recal.py`](../../../tests/ml/test_ttl_ablation_recal.py)
- Report sau khi chạy: `ml/reports/v1.0.0-B-ttl-ablation-recal/`

## Giả thuyết

1. **H1 (ablation).** DEC04 dựa gần như hoàn toàn vào TTL của testbed: luật `sttl >= 62` khớp mọi cảnh báo trên cohort
   demo (#160), dịch TTL -1 hop làm recall V_B rơi khoảng 20 điểm (#158). Nếu bỏ TTL thô (`sttl`, `dttl`) hoặc thay
   bằng số hop suy ra, model train lại vẫn giữ recall >= 0,995 với FPR gần DEC04, và bền hơn khi TTL đổi.
2. **H2 (số hop).** Số hop (khoảng cách tới TTL khởi đầu chuẩn gần nhất 32/64/128/255) bỏ được "dấu vân tay hệ điều
   hành" của máy tấn công trong testbed nhưng vẫn giữ thông tin khoảng cách mạng. H2 sai nếu V2/V4 vẫn rơi mạnh khi
   dịch hop hoặc khi TTL bị thay bằng giá trị benign.
3. **H3 (ngưỡng theo cửa sổ).** Ngưỡng tính lại trên cửa sổ nhãn gần đây giữ recall và giảm FPR khi luồng chuyển từ
   P1 sang P2 (ngưỡng P1 không dùng được cho P2 ở #126: 0,828 so với 0,426 cần thiết).

## Biến thể

| Mã | Feature | Ghi chú |
|---|---:|---|
| V0 | 43 | DEC04 train lại cùng recipe, cùng seed: kiểm tái lập (so score với bundle seed 42, TP/FN/FP 5009/8/1350 tại t_R) |
| V1 | 41 | bỏ `sttl`, `dttl`; vẫn giữ `ct_state_ttl` |
| V2 | 43 | `sttl`, `dttl` thay bằng `s_hops`, `d_hops`; vẫn giữ `ct_state_ttl` |
| V3 | 40 | bỏ `sttl`, `dttl`, `ct_state_ttl` (cột dẫn xuất TTL duy nhất trong 43 feature); trùng no_ttl của #156/#158 |
| V4 | 42 | phụ: V3 cộng `s_hops`, `d_hops` (Minh có thể bỏ) |

Recipe giữ nguyên của B: `Preprocessor(EVENT_43_FORBIDDEN_COLUMNS)` fit train-only, `estimator_pair(seed)["baseline"]`,
seed 42-46, t_R theo luật DEC04 (ngưỡng lớn nhất giữ recall >= 0,998 trên V_A, nhỏ nhất qua seed 42-44).

Hiệu chỉnh ngưỡng: luồng validation sắp theo `stime`, khối 10.000 dòng; ngưỡng cố định so với ngưỡng tính lại trên
20.000 dòng V_A gần nhất (tối thiểu 50 attack, nếu thiếu thì giữ ngưỡng cũ). Chấm trên V_B của khối >= 1. Cửa sổ
5.000/50.000, trễ nhãn 1 khối, mục tiêu 0,995 và ngưỡng theo cả đợt chỉ để mô tả. Nhánh S1 (mô tả) tái hiện #126:
train P1, chạy P2.

Chỉ số: recall, FPR, precision, AP và PR-AUC hình thang trên V_B, V_B ∩ P1, V_B ∩ P2 (và V_A); recall theo
`attack_cat`; Wilson 95% và CI cụm time15; phụ thuộc TTL (tỷ lệ alert cũng bị luật `sttl` bắt, recall khi TTL đổi
thành 31/29/0, tỷ lệ alert biến mất, drop recall khi dịch hop ±1). Testbed OOD (#190) chưa có, sẽ cần protocol mới.

## Cách chạy

Không train trên máy cá nhân. Kiểm code (vài chục giây, dữ liệu tổng hợp, không phải kết quả):

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/ml/test_ttl_ablation_recal.py
.venv/bin/python ml/experiments/ttl_ablation/ttl_ablation_recal.py --smoke --output-dir runs/ttl-ablation-smoke
```

Thí nghiệm thật trên máy thuê CPU: đưa mã nguồn ở commit đã push vào `/root/soc` (kèm file `COMMIT`), 8 file raw
UNSW-NB15 vào `/root/raw`, rồi `bash ml/experiments/ttl_ablation/run_remote.sh`. Script dựng dataset v2, xóa
`test_*` ngay, kiểm hash 8 artifact train/validation, chạy test rồi chạy thí nghiệm; đầu ra ở `/root/out`.

Ước tính trên máy khoảng 20 vCPU: dựng dataset khoảng 3 phút; mỗi biến thể khoảng 2-3 phút (fit Preprocessor và
5 lần fit HGB khoảng 9 giây mỗi lần như #158); nhánh S1 khoảng 4 phút; tổng khoảng 25-35 phút kể cả cài đặt.

## Quyết định cần B đưa ra

1. Có chấp nhận định nghĩa số hop (32/64/128/255, `t <= 0` thành -1) và việc giữ `ct_state_ttl` ở V1/V2 không?
2. Luật chọn E1-E4 có phù hợp không (recall >= 0,995; FPR <= V0 + 0,25 điểm; mọi seed >= 0,995; drop hop -1 < 2 điểm)?
3. Nếu có biến thể đủ điều kiện: có đưa vào shadow (bundle mới do B train và đăng ký qua PR registry, qua cổng R1-R6)
   không? Thí nghiệm này không xuất bundle.
4. Nếu ngưỡng theo cửa sổ được đề xuất: kích thước cửa sổ, nguồn nhãn (analyst xác nhận) và độ trễ nhãn thực tế là
   bao nhiêu? Cần protocol riêng trước khi bật ở shadow.
5. Contract Event không đổi với mọi biến thể (vẫn nhận 43 feature). V1/V3 chỉ bỏ cột khi suy luận; V2/V4 cần thêm
   bước tính hop ở serving và kiểm feature parity (`ml/feature_parity.py`) trước shadow.
