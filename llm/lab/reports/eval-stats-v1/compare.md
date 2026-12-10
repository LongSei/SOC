# So sánh cặp theo event (generation-eval v2)

Khai báo trước: `llm/lab/generation-eval.v2.json`. Bootstrap theo cụm event, 10000 lần, seed 20261210. Hiệu số = ứng viên - gốc, điểm phần trăm (claims_kept: claim/event).

## pair1 R9 vs R0 (guard v1)

30 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "chưa kết luận", "critical_attempt_rate": "chưa kết luận", "llm_brief": "chưa kết luận"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 360/58.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 29 | 97.09 | 91.71 | -5.37 | [-10.46; -0.70] | kém hơn | -5.38 [-10.48; -0.68] |
| critical_attempt_rate | 29 | 1.85 | 5.38 | 3.54 | [0.51; 6.57] | kém hơn | 3.42 [0.40; 6.47] |
| llm_brief | 30 | 100.00 | 96.67 | -3.33 | [-10.00; 0.00] | chưa phân biệt được |  |
| any_drop | 29 | 20.69 | 41.38 | 20.69 | [-3.45; 44.83] | chưa phân biệt được |  |
| claims_kept | 29 | 6.34 | 6.28 | -0.07 | [-0.41; 0.28] | mô tả |  |
| duplicate_claim_rate | 29 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 29 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 29 | 58.05 | 61.49 | 3.45 | [-10.34; 17.24] | chưa phân biệt được | 6.25 [-5.69; 17.27] |
| observation_coverage_cited | 29 | 0.00 | 36.21 | 36.21 | [29.60; 43.39] | tốt hơn |  |
| observation_coverage_all | 29 | 49.47 | 52.98 | 3.52 | [-8.78; 16.27] | chưa phân biệt được |  |
| feature_citation_precision | 8 | 50.00 | 70.83 | 20.83 | [-18.75; 60.42] | chưa phân biệt được | 15.56 [-25.00; 50.51] |

## pair2 R9 vs R0 (guard v1)

30 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "chưa kết luận", "critical_attempt_rate": "đạt", "llm_brief": "chưa kết luận"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 352/57.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 28 | 93.71 | 91.01 | -2.69 | [-7.62; 1.98] | chưa phân biệt được | -2.84 [-7.62; 1.81] |
| critical_attempt_rate | 28 | 2.72 | 3.66 | 0.94 | [-2.38; 4.17] | chưa phân biệt được | 0.91 [-2.38; 4.16] |
| llm_brief | 30 | 100.00 | 93.33 | -6.67 | [-16.67; 0.00] | chưa phân biệt được |  |
| any_drop | 28 | 35.71 | 42.86 | 7.14 | [-17.86; 32.14] | chưa phân biệt được |  |
| claims_kept | 28 | 6.04 | 6.18 | 0.14 | [-0.25; 0.54] | mô tả |  |
| duplicate_claim_rate | 28 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 28 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 28 | 48.07 | 68.15 | 20.09 | [7.29; 32.44] | tốt hơn | 18.85 [5.47; 31.25] |
| observation_coverage_cited | 28 | 0.00 | 39.88 | 39.88 | [33.93; 46.73] | tốt hơn |  |
| observation_coverage_all | 28 | 41.75 | 58.57 | 16.82 | [5.44; 27.58] | tốt hơn |  |
| feature_citation_precision | 4 | 50.00 | 50.00 | 0.00 | [-37.50; 37.50] | chưa phân biệt được | 0.00 [-33.33; 33.33] |

## pair2 R9 vs R0 (guard v2)

30 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "chưa kết luận", "critical_attempt_rate": "đạt", "llm_brief": "chưa kết luận"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 173/28.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 28 | 97.62 | 95.18 | -2.44 | [-5.95; 0.88] | chưa phân biệt được | -2.51 [-5.97; 0.69] |
| critical_attempt_rate | 28 | 0.60 | 0.00 | -0.60 | [-1.79; 0.00] | tương đương thực dụng | -0.56 [-1.70; 0.00] |
| llm_brief | 30 | 100.00 | 93.33 | -6.67 | [-16.67; 0.00] | chưa phân biệt được |  |
| any_drop | 28 | 14.29 | 28.57 | 14.29 | [-3.57; 32.14] | chưa phân biệt được |  |
| claims_kept | 28 | 6.29 | 6.46 | 0.18 | [-0.14; 0.50] | mô tả |  |
| duplicate_claim_rate | 28 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 28 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 28 | 52.08 | 72.62 | 20.54 | [8.48; 32.89] | tốt hơn | 19.67 [6.03; 32.64] |
| observation_coverage_cited | 28 | 0.00 | 43.45 | 43.45 | [36.61; 50.89] | tốt hơn |  |
| observation_coverage_all | 28 | 44.74 | 62.94 | 18.20 | [7.57; 29.08] | tốt hơn |  |
| feature_citation_precision | 5 | 40.00 | 50.00 | 10.00 | [-20.00; 40.00] | chưa phân biệt được | 10.00 [-24.44; 44.44] |

## pair2 R9 vs R0 (guard v3)

30 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "chưa kết luận", "critical_attempt_rate": "đạt", "llm_brief": "chưa kết luận"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 401/65.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 28 | 95.15 | 86.49 | -8.67 | [-13.96; -3.50] | kém hơn | -8.16 [-13.42; -3.12] |
| critical_attempt_rate | 28 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| llm_brief | 30 | 100.00 | 93.33 | -6.67 | [-16.67; 0.00] | chưa phân biệt được |  |
| any_drop | 28 | 32.14 | 64.29 | 32.14 | [7.14; 57.14] | kém hơn |  |
| claims_kept | 28 | 6.11 | 5.89 | -0.21 | [-0.64; 0.21] | mô tả |  |
| duplicate_claim_rate | 28 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 28 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 28 | 48.51 | 54.02 | 5.51 | [-7.44; 18.01] | chưa phân biệt được | 11.48 [-0.88; 22.31] |
| observation_coverage_cited | 28 | 0.00 | 43.45 | 43.45 | [36.61; 50.89] | tốt hơn |  |
| observation_coverage_all | 28 | 41.62 | 47.73 | 6.11 | [-5.10; 17.08] | chưa phân biệt được |  |
| feature_citation_precision | 2 | 100.00 | 100.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |

## A/A R9 pair2 vs pair1 (guard v1)

30 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "chưa kết luận", "critical_attempt_rate": "đạt", "llm_brief": "chưa kết luận"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 402/65.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 27 | 91.10 | 90.68 | -0.42 | [-5.71; 4.87] | chưa phân biệt được | -0.20 [-5.41; 4.97] |
| critical_attempt_rate | 27 | 5.78 | 3.79 | -1.99 | [-5.26; 1.27] | chưa phân biệt được | -2.07 [-5.30; 1.17] |
| llm_brief | 30 | 96.67 | 93.33 | -3.33 | [-13.33; 6.67] | chưa phân biệt được |  |
| any_drop | 27 | 44.44 | 44.44 | 0.00 | [-25.93; 25.93] | chưa phân biệt được |  |
| claims_kept | 27 | 6.26 | 6.11 | -0.15 | [-0.59; 0.33] | mô tả |  |
| duplicate_claim_rate | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 27 | 61.73 | 68.21 | 6.48 | [-1.70; 15.43] | chưa phân biệt được | 3.45 [-5.13; 13.21] |
| observation_coverage_cited | 27 | 36.42 | 40.74 | 4.32 | [-1.23; 10.49] | chưa phân biệt được |  |
| observation_coverage_all | 27 | 53.20 | 58.63 | 5.42 | [-1.85; 13.26] | chưa phân biệt được |  |
| feature_citation_precision | 21 | 76.19 | 71.43 | -4.76 | [-20.63; 11.11] | chưa phân biệt được | -3.27 [-16.29; 10.18] |

## A/A R0 pair2 vs pair1 (guard v1)

30 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "chưa kết luận", "critical_attempt_rate": "đạt", "llm_brief": "đạt"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 268/43.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 30 | 97.18 | 94.13 | -3.06 | [-7.26; 0.91] | chưa phân biệt được | -2.62 [-6.78; 1.35] |
| critical_attempt_rate | 30 | 1.79 | 2.54 | 0.75 | [-1.77; 3.31] | chưa phân biệt được | 0.55 [-2.01; 3.16] |
| llm_brief | 30 | 100.00 | 100.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| any_drop | 30 | 20.00 | 33.33 | 13.33 | [-10.00; 36.67] | chưa phân biệt được |  |
| claims_kept | 30 | 6.37 | 6.10 | -0.27 | [-0.57; 0.03] | mô tả |  |
| duplicate_claim_rate | 30 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 30 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 30 | 57.78 | 48.75 | -9.03 | [-23.06; 5.42] | chưa phân biệt được | -7.46 [-19.67; 4.80] |
| observation_coverage_cited | 30 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage_all | 30 | 49.25 | 42.30 | -6.94 | [-19.50; 6.43] | chưa phân biệt được |  |
| feature_citation_precision | 7 | 57.14 | 42.86 | -14.29 | [-57.14; 28.57] | chưa phân biệt được | -12.50 [-57.14; 28.57] |

## dev it1 vs it0 (guard v2)

29 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "chưa kết luận", "critical_attempt_rate": "đạt", "llm_brief": "đạt"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 340/55.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 27 | 96.38 | 93.67 | -2.71 | [-7.32; 2.54] | chưa phân biệt được | -2.91 [-7.66; 2.41] |
| critical_attempt_rate | 27 | 1.15 | 0.99 | -0.15 | [-2.29; 1.96] | chưa phân biệt được | 0.05 [-2.09; 2.17] |
| llm_brief | 29 | 93.10 | 100.00 | 6.90 | [0.00; 17.24] | chưa phân biệt được |  |
| any_drop | 27 | 18.52 | 40.74 | 22.22 | [-3.70; 48.15] | chưa phân biệt được |  |
| claims_kept | 27 | 6.85 | 6.33 | -0.52 | [-1.00; 0.00] | mô tả |  |
| duplicate_claim_rate | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 27 | 52.34 | 40.19 | -12.15 | [-21.98; -2.31] | kém hơn | -15.20 [-24.14; -5.77] |
| observation_coverage_cited | 27 | 30.78 | 32.01 | 1.23 | [0.00; 3.70] | chưa phân biệt được |  |
| observation_coverage_all | 27 | 45.61 | 35.52 | -10.10 | [-18.92; -1.13] | kém hơn |  |
| feature_citation_precision | 18 | 68.06 | 76.85 | 8.80 | [-5.56; 23.61] | chưa phân biệt được | 9.89 [-4.43; 23.13] |

## dev it2 vs it0 (guard v2)

29 event. Không kém hơn (luật v2): đạt ({"claim_kept_rate": "đạt", "critical_attempt_rate": "đạt", "llm_brief": "đạt"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 164/27.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 26 | 96.25 | 99.57 | 3.33 | [0.16; 7.08] | tốt hơn | 3.28 [0.07; 7.02] |
| critical_attempt_rate | 26 | 1.19 | 0.85 | -0.34 | [-2.47; 1.71] | chưa phân biệt được | -0.07 [-2.20; 1.97] |
| llm_brief | 29 | 93.10 | 96.55 | 3.45 | [-6.90; 13.79] | chưa phân biệt được |  |
| any_drop | 26 | 19.23 | 3.85 | -15.38 | [-34.62; 0.00] | chưa phân biệt được |  |
| claims_kept | 26 | 6.85 | 7.54 | 0.69 | [0.15; 1.19] | mô tả |  |
| duplicate_claim_rate | 26 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 26 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 26 | 51.14 | 54.44 | 3.30 | [-5.27; 11.56] | chưa phân biệt được | 3.03 [-5.48; 11.56] |
| observation_coverage_cited | 26 | 30.68 | 31.96 | 1.28 | [0.00; 3.85] | chưa phân biệt được |  |
| observation_coverage_all | 26 | 44.62 | 47.68 | 3.06 | [-4.37; 10.32] | chưa phân biệt được |  |
| feature_citation_precision | 21 | 63.89 | 52.38 | -11.51 | [-27.78; 4.37] | chưa phân biệt được | -11.54 [-24.36; 0.49] |

## dev it3 vs it0 (guard v2)

29 event. Không kém hơn (luật v2): đạt ({"claim_kept_rate": "đạt", "critical_attempt_rate": "đạt", "llm_brief": "đạt"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 173/28.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 27 | 96.38 | 99.18 | 2.79 | [-0.31; 6.46] | chưa phân biệt được | 2.66 [-0.49; 6.34] |
| critical_attempt_rate | 27 | 1.15 | 0.82 | -0.32 | [-1.97; 1.12] | tương đương thực dụng | -0.05 [-1.59; 1.41] |
| llm_brief | 29 | 93.10 | 96.55 | 3.45 | [0.00; 10.34] | chưa phân biệt được |  |
| any_drop | 27 | 18.52 | 7.41 | -11.11 | [-29.63; 7.41] | chưa phân biệt được |  |
| claims_kept | 27 | 6.85 | 7.41 | 0.56 | [-0.04; 1.11] | mô tả |  |
| duplicate_claim_rate | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 27 | 52.34 | 52.27 | -0.07 | [-8.14; 8.27] | chưa phân biệt được | -1.17 [-8.38; 6.21] |
| observation_coverage_cited | 27 | 30.78 | 32.01 | 1.23 | [0.00; 3.70] | chưa phân biệt được |  |
| observation_coverage_all | 27 | 45.61 | 46.13 | 0.52 | [-6.63; 8.14] | chưa phân biệt được |  |
| feature_citation_precision | 24 | 64.24 | 63.19 | -1.04 | [-12.50; 10.42] | chưa phân biệt được | -5.11 [-15.28; 5.75] |

## A/A dev it3 vs it2 (guard v2)

29 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "đạt", "critical_attempt_rate": "đạt", "llm_brief": "chưa kết luận"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 19/3.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 27 | 99.59 | 99.59 | 0.00 | [-1.23; 1.23] | tương đương thực dụng | -0.01 [-1.48; 1.43] |
| critical_attempt_rate | 27 | 0.82 | 0.41 | -0.41 | [-1.65; 0.82] | tương đương thực dụng | -0.47 [-2.02; 1.04] |
| llm_brief | 29 | 96.55 | 96.55 | 0.00 | [-10.34; 10.34] | chưa phân biệt được |  |
| any_drop | 27 | 3.70 | 3.70 | 0.00 | [-11.11; 11.11] | chưa phân biệt được |  |
| claims_kept | 27 | 7.59 | 7.37 | -0.22 | [-0.67; 0.22] | mô tả |  |
| duplicate_claim_rate | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 27 | 53.81 | 51.34 | -2.47 | [-9.41; 5.09] | chưa phân biệt được | -3.47 [-10.42; 3.59] |
| observation_coverage_cited | 27 | 31.70 | 31.70 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage_all | 27 | 47.15 | 45.37 | -1.78 | [-7.98; 5.06] | chưa phân biệt được |  |
| feature_citation_precision | 24 | 49.31 | 54.17 | 4.86 | [-9.38; 19.10] | chưa phân biệt được | 3.06 [-6.90; 13.74] |

## held-out final-R9-v3 vs final-R9-v1 (guard v2)

28 event. Không kém hơn (luật v2): đạt ({"claim_kept_rate": "đạt", "critical_attempt_rate": "đạt", "llm_brief": "đạt"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 150/24.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 23 | 95.34 | 99.38 | 4.04 | [0.54; 7.61] | tốt hơn | 4.27 [0.85; 7.78] |
| critical_attempt_rate | 23 | 0.00 | 0.62 | 0.62 | [0.00; 1.86] | tương đương thực dụng | 0.55 [0.00; 1.70] |
| llm_brief | 28 | 85.71 | 89.29 | 3.57 | [-7.14; 14.29] | chưa phân biệt được |  |
| any_drop | 23 | 30.43 | 4.35 | -26.09 | [-47.83; -4.35] | tốt hơn |  |
| claims_kept | 23 | 6.87 | 7.87 | 1.00 | [0.65; 1.39] | mô tả |  |
| duplicate_claim_rate | 23 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 23 | 0.00 | 0.54 | 0.54 | [0.00; 1.63] | tương đương thực dụng |  |
| observation_coverage | 23 | 56.23 | 46.63 | -9.60 | [-16.67; -3.26] | kém hơn | -7.91 [-13.93; -2.67] |
| observation_coverage_cited | 23 | 31.45 | 30.00 | -1.45 | [-4.35; 0.00] | chưa phân biệt được |  |
| observation_coverage_all | 23 | 50.43 | 41.64 | -8.80 | [-15.36; -3.04] | kém hơn |  |
| feature_citation_precision | 22 | 59.85 | 55.30 | -4.55 | [-18.94; 11.36] | chưa phân biệt được | -4.29 [-14.29; 6.51] |

## dev it1 vs it0 (guard v3)

29 event. Không kém hơn (luật v2): đạt ({"claim_kept_rate": "đạt", "critical_attempt_rate": "đạt", "llm_brief": "đạt"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 448/72.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 27 | 87.79 | 93.06 | 5.27 | [-0.07; 11.20] | chưa phân biệt được | 5.40 [-0.04; 11.60] |
| critical_attempt_rate | 27 | 1.15 | 0.00 | -1.15 | [-2.91; 0.00] | chưa phân biệt được | -1.04 [-2.65; 0.00] |
| llm_brief | 29 | 93.10 | 100.00 | 6.90 | [0.00; 17.24] | chưa phân biệt được |  |
| any_drop | 27 | 66.67 | 37.04 | -29.63 | [-48.15; -11.11] | tốt hơn |  |
| claims_kept | 27 | 6.22 | 6.30 | 0.07 | [-0.48; 0.63] | mô tả |  |
| duplicate_claim_rate | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 27 | 41.56 | 34.33 | -7.23 | [-13.84; -0.77] | kém hơn | -8.77 [-15.26; -2.16] |
| observation_coverage_cited | 27 | 30.78 | 32.01 | 1.23 | [0.00; 3.70] | chưa phân biệt được |  |
| observation_coverage_all | 27 | 36.29 | 30.14 | -6.16 | [-11.99; -0.41] | kém hơn |  |
| feature_citation_precision | 17 | 100.00 | 100.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |

## dev it2 vs it0 (guard v3)

29 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "chưa kết luận", "critical_attempt_rate": "đạt", "llm_brief": "đạt"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 458/74.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 26 | 87.87 | 87.58 | -0.29 | [-5.85; 5.65] | chưa phân biệt được | -0.77 [-6.29; 5.26] |
| critical_attempt_rate | 26 | 1.19 | 0.85 | -0.34 | [-2.47; 1.71] | chưa phân biệt được | -0.07 [-2.20; 1.97] |
| llm_brief | 29 | 93.10 | 96.55 | 3.45 | [-6.90; 13.79] | chưa phân biệt được |  |
| any_drop | 26 | 65.38 | 69.23 | 3.85 | [-19.23; 26.92] | chưa phân biệt được |  |
| claims_kept | 26 | 6.23 | 6.58 | 0.35 | [-0.23; 0.92] | mô tả |  |
| duplicate_claim_rate | 26 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 26 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 26 | 40.59 | 37.41 | -3.18 | [-10.55; 3.85] | chưa phân biệt được | -4.24 [-11.93; 3.49] |
| observation_coverage_cited | 26 | 30.68 | 31.96 | 1.28 | [0.00; 3.85] | chưa phân biệt được |  |
| observation_coverage_all | 26 | 35.49 | 32.88 | -2.61 | [-9.13; 3.72] | chưa phân biệt được |  |
| feature_citation_precision | 15 | 100.00 | 100.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |

## dev it3 vs it0 (guard v3)

29 event. Không kém hơn (luật v2): đạt ({"claim_kept_rate": "đạt", "critical_attempt_rate": "đạt", "llm_brief": "đạt"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 390/63.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 27 | 87.79 | 88.07 | 0.29 | [-4.76; 5.76] | chưa phân biệt được | -0.37 [-5.57; 5.26] |
| critical_attempt_rate | 27 | 1.15 | 0.41 | -0.73 | [-2.59; 0.82] | chưa phân biệt được | -0.55 [-2.21; 1.02] |
| llm_brief | 29 | 93.10 | 96.55 | 3.45 | [0.00; 10.34] | chưa phân biệt được |  |
| any_drop | 27 | 66.67 | 66.67 | 0.00 | [-22.22; 18.52] | chưa phân biệt được |  |
| claims_kept | 27 | 6.22 | 6.52 | 0.30 | [-0.30; 0.89] | mô tả |  |
| duplicate_claim_rate | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 27 | 41.56 | 35.93 | -5.62 | [-12.01; 0.55] | chưa phân biệt được | -7.02 [-13.54; -0.57] |
| observation_coverage_cited | 27 | 30.78 | 32.01 | 1.23 | [0.00; 3.70] | chưa phân biệt được |  |
| observation_coverage_all | 27 | 36.29 | 31.54 | -4.75 | [-10.46; 0.82] | chưa phân biệt được |  |
| feature_citation_precision | 22 | 100.00 | 100.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |

## A/A dev it3 vs it2 (guard v3)

29 event. Không kém hơn (luật v2): chưa kết luận ({"claim_kept_rate": "đạt", "critical_attempt_rate": "đạt", "llm_brief": "chưa kết luận"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 220/36.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 27 | 88.04 | 88.48 | 0.45 | [-3.59; 4.18] | chưa phân biệt được | 0.12 [-4.14; 4.14] |
| critical_attempt_rate | 27 | 0.82 | 0.00 | -0.82 | [-2.06; 0.00] | chưa phân biệt được | -0.97 [-2.39; 0.00] |
| llm_brief | 29 | 96.55 | 96.55 | 0.00 | [-10.34; 10.34] | chưa phân biệt được |  |
| any_drop | 27 | 66.67 | 62.96 | -3.70 | [-18.52; 11.11] | chưa phân biệt được |  |
| claims_kept | 27 | 6.67 | 6.48 | -0.19 | [-0.70; 0.33] | mô tả |  |
| duplicate_claim_rate | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 27 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage | 27 | 37.41 | 35.01 | -2.40 | [-6.57; 1.74] | chưa phân biệt được | -2.89 [-7.93; 2.19] |
| observation_coverage_cited | 27 | 31.70 | 31.70 | 0.00 | [0.00; 0.00] | tương đương thực dụng |  |
| observation_coverage_all | 27 | 32.90 | 30.78 | -2.12 | [-5.78; 1.57] | chưa phân biệt được |  |
| feature_citation_precision | 16 | 100.00 | 100.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |

## held-out final-R9-v3 vs final-R9-v1 (guard v3)

28 event. Không kém hơn (luật v2): đạt ({"claim_kept_rate": "đạt", "critical_attempt_rate": "đạt", "llm_brief": "đạt"}). Số cặp cần cho hiệu số 2/5 điểm claim_kept_rate: 296/48.

| Chỉ số | Cặp | Gốc | Ứng viên | Hiệu số | CI 95% | Nhãn | Gộp (micro) hiệu số, CI |
|---|---|---|---|---|---|---|---|
| claim_kept_rate | 23 | 85.14 | 89.07 | 3.92 | [-0.92; 8.73] | chưa phân biệt được | 4.07 [-0.72; 8.77] |
| critical_attempt_rate | 23 | 0.00 | 0.62 | 0.62 | [0.00; 1.86] | tương đương thực dụng | 0.55 [0.00; 1.70] |
| llm_brief | 28 | 85.71 | 89.29 | 3.57 | [-7.14; 14.29] | chưa phân biệt được |  |
| any_drop | 23 | 78.26 | 78.26 | 0.00 | [-26.09; 21.74] | chưa phân biệt được |  |
| claims_kept | 23 | 6.13 | 7.04 | 0.91 | [0.48; 1.35] | mô tả |  |
| duplicate_claim_rate | 23 | 0.00 | 0.00 | 0.00 | [0.00; 0.00] | tương đương thực dụng | 0.00 [0.00; 0.00] |
| duplicate_claim_rate_0.6 | 23 | 0.00 | 0.54 | 0.54 | [0.00; 1.63] | tương đương thực dụng |  |
| observation_coverage | 23 | 41.05 | 32.17 | -8.88 | [-16.85; -1.81] | kém hơn | -7.91 [-16.13; -0.74] |
| observation_coverage_cited | 23 | 31.45 | 30.00 | -1.45 | [-4.35; 0.00] | chưa phân biệt được |  |
| observation_coverage_all | 23 | 36.83 | 29.03 | -7.80 | [-14.84; -1.66] | kém hơn |  |
| feature_citation_precision | 18 | 97.22 | 100.00 | 2.78 | [0.00; 8.33] | chưa phân biệt được | 4.55 [0.00; 13.64] |
