# v1.0.0-A (K1): vùng chồng lấn Fuzzers-benign (chỉ train + V_A)

Đề xuất cho B (owner `ml/`). A không đổi model production, preprocessing, ngưỡng hay policy. Theo K7 (vòng review 4), train/trọng số đóng băng sau DEC04; đây chỉ là chẩn đoán.

- Protocol khai báo trước: `data/protocols/fuzzers-overlap.v1.json` (sha256 `b2df75e2...61d23e34`, commit `6d4d2ea`, push trước khi chạy).
- Tool: `evaluation/fuzzers_overlap.py` (helper chung `evaluation/hgb_retrain_common.py`), chạy tại commit `b78e93f` trên máy thuê; test nhẹ `tests/evaluation/test_fuzzers_overlap.py`.
- Dữ liệu: dataset v2 dựng lại từ raw, 12/12 hash khớp (`rebuild-hash-check.json`). **Chỉ train và V_A**: tool cắt validation còn V_A ngay sau khi đọc; không có số nào trên V_B trong report này (`V_B_rows_used: 0`). Test không mở.
- Model: HGB baseline 43 feature (siêu tham số clone từ bundle DEC04 seed 42), seed 42-46, train đầy đủ (score lấy từ K5 cùng commit) và train bỏ toàn bộ 17.512 dòng Fuzzers. Tái lập #155: t_R seed 42 của model đầy đủ 0,683783 và của model không Fuzzers 0,658194, trùng #155.
- File: `fuzzers-overlap.json` (toàn bộ số), `summary.md` (bảng sinh tự động), `run-log.txt`, `rebuild-hash-check.json`. Score từng dòng không commit.

## Kết luận theo luật khai báo trước

**`propose_K2_after_v1.0.0`** (seed 42, t_R = 0,683783, V_A: 1.312 FP / 98.177 benign = 1,336%).

| Điều kiện | Giá trị | Ngưỡng | Đạt |
|---|---:|---:|---|
| (i) FP ngoài va chạm vector trùng hệt với Fuzzers (train ∪ V_A), quy ra điểm FPR | 1,336 điểm (0 FP trùng hệt) | >= 0,5 điểm | có |
| (ii) FP truy được về va chạm chéo nhãn có thể kiểm (khóa exact43 hoặc strict trùng attack train) | 37 / 1.312 = 2,8% | >= 30% | không |

Như protocol đã ghi trước khi chạy (`expected_structure_declared_before_run`), dataset v2 không có nhóm 43 feature nào mang hai nhãn, nên (i) suy biến thành "FPR V_A tại t_R >= 0,5 điểm" và đúng theo cấu trúc. Điều kiện có thông tin là (ii) và nó **trượt**: FP không phải là bản sao (trùng hệt hay gần trùng kiểu strict) của dòng Fuzzers train. Đề xuất K2 vì vậy chỉ dựa trên (i): FP nằm ngoài vùng va chạm không thể tách, nên về nguyên tắc có thể giảm bằng can thiệp train, nhưng xem phần đánh đổi bên dưới trước khi làm. Seed 43-46 cho cùng kết quả (FP 1.304-1.353, truy được 36-37).

## (a) Va chạm chéo nhãn trong train

| Khóa | Benign train trùng khóa với Fuzzers train | Fuzzers train trùng khóa với benign train | Họ khác |
|---|---:|---:|---|
| exact43 (43 feature) | 0 / 1.567.817 | 0 / 17.512 | 0 với mọi họ |
| strict (bỏ sport, stcpb, dtcpb; gần trùng chính) | 705 (0,045%) | 642 (3,67%), 340 khóa chung | 0 với mọi họ khác |
| strict_noTTL (bỏ thêm sttl, dttl, ct_state_ttl) | 705 | 642 | Exploits 2, Generic 5, DoS 1 dòng benign |

- Toàn bộ va chạm strict benign-Fuzzers nằm ở tầng **sttl = 254** (705/705 benign, 642/642 Fuzzers) và chủ yếu ở **P2** (benign 664 P2 / 41 P1; Fuzzers 595 / 47).
- Gần như mọi Fuzzers train có sttl = 254 (17.457/17.512), trong khi chỉ 25.267 benign train (1,6%) có sttl = 254.
- Khoảng cách (mô tả, biểu diễn đã khai báo, 210 chiều): 4,9% Fuzzers train nằm trong 0,25 của một benign train (2,1% trong 0,1; 40,0% trong 1,0).
- Train-V_A: 0 benign V_A trùng exact43 với attack train; 37 benign V_A (0,038%) trùng strict với Fuzzers train; 42/1.033 Fuzzers V_A (4,1%) trùng strict với benign train.

## (b) FP của V_A tại t_R nằm ở đâu

| Tập (seed 42) | n | Trùng strict với Fuzzers train | Gần Fuzzers train hơn mọi benign train | Trong 0,25 của Fuzzers train |
|---|---:|---:|---:|---:|
| FP V_A | 1.312 | 37 (2,8%) | 374 (28,5%) [26,1; 31,0] | 49 (3,7%) |
| Benign V_A không FP (mẫu 5.000) | 5.000 | 0,000% (toàn bộ) | 0 (0,0%) | 0 (0,0%) |
| Fuzzers V_A (đối chiếu) | 1.033 | | 645 (62,4%) | 94 (9,1%) |

- FP theo tầng TTL: sttl = 254: 1.180 (75,0% của 1.573 benign V_A có sttl = 254 bị flag); sttl = 62: 131 (35,6% của 368); dttl = 252 riêng: 0; còn lại: 1 trên 96.236. Theo đợt: P1 176 / 50.579 (0,348%), P2 1.136 / 47.598 (2,387%).
- Đọc: FP không phải bản sao của Fuzzers mà là một vùng benign hiếm (sttl = 254, phần lớn P2) mà model học là giống Fuzzers; 28,5% FP gần Fuzzers train hơn mọi benign train, trong khi benign không bị flag thì 0%.

## (c) Phân rã mức giảm FPR V_A khi bỏ Fuzzers khỏi train

A = (full, t_full), A' = (full, t_full chọn trên V_A không có Fuzzers), B = (không Fuzzers, t_full), C = (không Fuzzers, t_noF). Shapley = trung bình hai thứ tự.

| Seed | t_full | t_noF | FPR A | FPR A' | FPR B | FPR C | Tổng giảm | Dịch biên ở ngưỡng cố định | Chọn lại ngưỡng |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 42 | 0,6838 | 0,6582 | 1,336% | 1,278% | 0,173% | 0,182% | 1,154 điểm | 1,130 điểm | 0,024 điểm |
| 43-46 | 0,617-0,672 | 0,527-0,681 | 1,328-1,378% | | 0,165-0,201% | 0,188-0,203% | 1,140-1,184 điểm | 1,047-1,149 điểm | 0,003-0,098 điểm |
| TB 5 seed | | | | | | | 1,153 điểm | **1,116 điểm (97%)** | 0,037 điểm (3%) |

- **Gần như toàn bộ mức giảm FPR là dịch biên quyết định ở ngưỡng cố định**: giữ nguyên t_R của model đầy đủ, chỉ bỏ Fuzzers khỏi train đã hạ FPR V_A từ 1,336% xuống 0,173% (seed 42). Chọn lại t_R chỉ đóng góp khoảng 3%.
- Theo tầng (seed 42): P1 0,348% -> 0,053% (dịch biên 0,292 điểm), P2 2,387% -> 0,319% (dịch biên 2,020 điểm); tầng sttl = 254: 75,0% -> 2,9% (dịch biên 71,1 điểm). Tầng sttl = 62 không giảm (35,6% -> 36,4%): 131 FP đó không do Fuzzers.
- Cái giá: recall Fuzzers V_A tụt từ 99,5% xuống 20,0% (seed 42; 19,7-21,9% ở mọi seed và cả hai ngưỡng); recall các họ khác giữ 99,8%.

## (d) Recall từng họ trên V_A (seed 42)

| Họ | full @ t_full | không Fuzzers @ t_noF | không Fuzzers @ t_full |
|---|---:|---:|---:|
| Generic | 1243/1243 (100%) | 100% | 100% |
| Exploits | 1397/1397 (100%) | 1394 (99,8%) | 99,8% |
| **Fuzzers** | 1028/1033 (99,5%) | **207 (20,0%)** | 205 (19,8%) |
| DoS | 316/316 (100%) | 315 (99,7%) | 99,7% |
| Reconnaissance | 680/681 (99,9%) | 99,9% | 99,9% |
| Analysis | 108/111 (97,3%) | 109 (98,2%) | 107 (96,4%) |
| Backdoor | 95/95 | 95/95 | 95/95 |
| Shellcode | 57/57 | 57/57 | 57/57 |
| Worms | 14/14 | 14/14 | 14/14 |

## Ý nghĩa cho B (không làm trong PR này)

- Luật cho phép đề xuất K2 sau v1.0.0, nhưng chỉ qua điều kiện (i) đã biết trước là suy biến. Điều kiện có thông tin (ii) trượt rõ (2,8% so với 30%): bỏ trùng lặp hay sửa nhãn các cặp va chạm strict sẽ chỉ chạm khoảng 0,04 điểm FPR.
- Mức sàn FP đến từ vùng benign sttl = 254 mà model khái quát từ Fuzzers. Bỏ Fuzzers xóa được vùng này nhưng mất 80 điểm recall Fuzzers, nên K2 (nếu B mở lại sau v1.0.0) phải là can thiệp có mục tiêu (ví dụ trọng số cho benign sttl = 254, hoặc feature tách được Fuzzers khỏi benign trong tầng này), khai báo trước và chấm cả FPR lẫn recall Fuzzers. Quyết định thuộc B; K7 vẫn đóng băng trọng số cho v1.0.0.
- Liên hệ #138/#156: vùng FP trùng tầng TTL nhưng bỏ cột TTL không xóa được vùng (feature tương quan khác vẫn mã hóa nó); K1 cho thấy nguồn của vùng là dữ liệu train Fuzzers chứ không phải bản thân cột TTL.

## Giới hạn

- FPR trên V_A tại ngưỡng chọn trên V_A là số trong mẫu, chỉ để chẩn đoán; số triển khai và CI theo cụm ở `evaluation/reports/v1.0.0-A-dec04-cluster-ci/` (K5).
- Khóa strict chỉ bắt gần trùng dạng bằng nhau; khoảng cách phụ thuộc biểu diễn đã khai báo và chỉ mô tả.
- Một testbed, hai đợt ghi; không phân biệt được artefact testbed với tín hiệu thật.

## Chạy lại

```sh
python -m evaluation.fuzzers_overlap --dataset-root DS --template-bundle BUNDLE_SEED42_TU_40b792c --output-dir OUT \
    --full-scores OUT_K5/scores-validation.npz
```

Máy thuê CPU 36 vCPU hiệu dụng / 63 GB; K1 chạy khoảng 6 phút (5 lần fit HGB khoảng 9 giây, khóa và va chạm 29 giây, khoảng cách 173 giây).
