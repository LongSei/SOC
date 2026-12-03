# B-1 alert-queue eligibility diagnostics (pre-queue)

**Status:** diagnostic only; no queue experiment was executed. No test labels or scores were read.

**Review correction:** DEC04 is pending A+B agreement. The existing full-validation figures are historical diagnostics only. MisdisposedAttack values below are legacy values that duplicate model FN; the corrected viewed-group metric has not yet been recomputed.

## Diagnostic settings used for this historical report

- Threshold: `score >= 0.85`; K: `50` per batch; batch size: `10000`.
- Primary batches: sort by `stime` ascending; `record_id` ascending breaks timestamp ties.
- `stime` is read from canonical `validation_metadata.csv` for evaluation batching only; it is not a model feature.
- Final partial batch (5,941 events) is retained.
- Random permutation with seed 42 is sensitivity analysis only.
- Priority is constant (`1`) because exported validation score files contain no priority field; group representative is max score, then event ID ascending.

## Queue coverage calculation

The score-ranked result follows the preregistered representative ordering. The theoretical ceiling selects the 50 largest groups in each batch and is not an executable queue result.

### Chronological primary partition

| Model | Seed | Alerts | Strict groups | Score-ranked gain (pp) | Theoretical max gain (pp) |
|---|---:|---:|---:|---:|---:|
| baseline | 42 | 11507 | 9989 | 4.0932 | 13.0964 |
| baseline | 43 | 11460 | 9942 | 1.7277 | 13.1501 |
| baseline | 44 | 11466 | 9948 | 2.0931 | 13.1432 |
| candidate | 42 | 11501 | 9983 | 1.6607 | 13.1032 |
| candidate | 43 | 11485 | 9967 | 1.7849 | 13.1215 |
| candidate | 44 | 11493 | 9975 | 1.6619 | 13.1123 |

Minimum frozen-order gain across six runs: **1.6607 pp** (all six are below 5 pp).
Minimum theoretical ceiling across six runs: **13.0964 pp** (all six exceed 5 pp).

### Random seed-42 sensitivity partition

| Model | Seed | Alerts | Strict groups | Score-ranked gain (pp) | Theoretical max gain (pp) |
|---|---:|---:|---:|---:|---:|
| baseline | 42 | 11507 | 11168 | 0.6257 | 2.9460 |
| baseline | 43 | 11460 | 11121 | 0.2705 | 2.9581 |
| baseline | 44 | 11466 | 11127 | 0.2704 | 2.9566 |
| candidate | 42 | 11501 | 11162 | 0.2087 | 2.9476 |
| candidate | 43 | 11485 | 11146 | 0.1916 | 2.9517 |
| candidate | 44 | 11493 | 11154 | 0.1914 | 2.9496 |

Minimum random-partition theoretical ceiling: **2.9460 pp** (below 5 pp for all six runs). This is sensitivity analysis, not the primary partition.

## Strict-key leakage and group purity

The train-majority label statistic is computed from all train rows sharing a strict key. A key is Attack-majority only when train Attack count is greater than train Benign count; Benign-majority is the converse; exact ties are reported separately. An `any positive occurrence` statistic is weaker and is not substituted for majority label.

- Validation rows whose strict key appears in train: **2,662**.
- Attack rows with strict key seen in train: **793/9,964**.
- Train-majority label is Attack (same label): **732/793**.
- Train-majority label is Benign (other label): **42/793**.
- Train-key label ties: **19/793**.
- Any positive train occurrence (weaker statistic): **768/793**; pure-positive train key: **705**.
- Attack rows unseen in train by strict key: **9,171**.
- Mixed-label strict groups: **18**; minority-label rows: **18**.
- Attack rows in mixed-label strict groups: **19**; attack categories: `{"Fuzzers": 19}`.

### Legacy threshold-only diagnostic at threshold 0.85 (superseded)

The MisdisposedAttack columns in this table are legacy values from the old threshold-only definition; they duplicate model FN and are not a valid grouping metric. The corrected definition counts Attack rows inside a top-K viewed group when the selected representative has ground-truth label Benign. That corrected metric is pending recomputation.

| Model/seed | Cohort | Attack support | TP | FN | Recall | Legacy MisdisposedAttack (deprecated) | Legacy rate (deprecated) | Fuzzers support | Fuzzers FN | Fuzzers Recall | Legacy Fuzzers Misdisposed (deprecated) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline-seed-42 | seen_in_train | 793 | 783 | 10 | 98.7390% | 10 | 1.2610% | 126 | 10 | 92.0635% | 10 |
| baseline-seed-42 | unseen_in_train | 9171 | 9011 | 160 | 98.2554% | 160 | 1.7446% | 2007 | 124 | 93.8216% | 124 |
| baseline-seed-43 | seen_in_train | 793 | 782 | 11 | 98.6129% | 11 | 1.3871% | 126 | 11 | 91.2698% | 11 |
| baseline-seed-43 | unseen_in_train | 9171 | 8991 | 180 | 98.0373% | 180 | 1.9627% | 2007 | 142 | 92.9248% | 142 |
| baseline-seed-44 | seen_in_train | 793 | 783 | 10 | 98.7390% | 10 | 1.2610% | 126 | 10 | 92.0635% | 10 |
| baseline-seed-44 | unseen_in_train | 9171 | 8997 | 174 | 98.1027% | 174 | 1.8973% | 2007 | 137 | 93.1739% | 137 |
| candidate-seed-42 | seen_in_train | 793 | 784 | 9 | 98.8651% | 9 | 1.1349% | 126 | 9 | 92.8571% | 9 |
| candidate-seed-42 | unseen_in_train | 9171 | 9007 | 164 | 98.2118% | 164 | 1.7882% | 2007 | 134 | 93.3234% | 134 |
| candidate-seed-43 | seen_in_train | 793 | 784 | 9 | 98.8651% | 9 | 1.1349% | 126 | 9 | 92.8571% | 9 |
| candidate-seed-43 | unseen_in_train | 9171 | 8991 | 180 | 98.0373% | 180 | 1.9627% | 2007 | 145 | 92.7753% | 145 |
| candidate-seed-44 | seen_in_train | 793 | 784 | 9 | 98.8651% | 9 | 1.1349% | 126 | 9 | 92.8571% | 9 |
| candidate-seed-44 | unseen_in_train | 9171 | 9002 | 169 | 98.1572% | 169 | 1.8428% | 2007 | 134 | 93.3234% | 134 |

## Interpretation and pending review

1. The predeclared maximum-possible no-go condition (<5 pp even under the best possible 50-group selection) is **not met for chronological batches**: the ceiling is above 5 pp.
2. The frozen score-ranked representative order achieves **less than 5 pp in all six runs**. Therefore practical performance is not yet demonstrated; do not describe B-1 as passing the 5 pp target.
3. Random seed-42 batching has a theoretical ceiling below 5 pp and is retained as sensitivity analysis only.
4. Do not run the queue until A reviews the discrepancy between the chronological theoretical ceiling and the frozen score-ranked result, and reviews the replacement Gate 3 leakage diagnostics.
5. DEC04 remains OPEN in docs/decisions.yaml. K=50 per 10,000-event batch is a working assumption only; FPR and recall targets are pending A+B agreement. The proposal and selection rules are recorded in the preregistration.

## Provenance

- Canonical split manifest SHA-256: `78773e43e613f64b27c9e4515326aa36f507f9fbe8946dde600f58d59f66b0c3`.
- Canonical validation IDs SHA-256: `ddb23566cac37005d2cdf3cf1203e251cbc01aacf9a19c86419867ae2f6f212c`.
- Canonical validation features SHA-256: `c33d9254a5795608356128f260478d89586495ca0184bf6473520bb15c90e955`.
- Canonical validation ground truth SHA-256: `f9cf99359b377722cd1c795ac2e82451d7b838737f457ce077c974528b563eee`.
- Validation metadata SHA-256: `e527ea1d2bfda95072ca11997377252560b0c10731678b8876da370da29726d1`.
- Source experiment: `20261123T051412018264Z` at commit `a1477acf1dea4cc39490dd92e9c3d04004140733`.
- Score-report split-manifest SHA: `92249537b86ed08b348b57468c17de347769e5404f8b49d0d5a74670611dcfe7`; canonical SHA: `78773e43e613f64b27c9e4515326aa36f507f9fbe8946dde600f58d59f66b0c3`.
- The score-report manifest hash differs; validation IDs/ground truth and score ID order match canonical rows, but A should review this manifest-level provenance discrepancy before freeze/queue.
- Test labels/scores: not read.
- Queue benchmark: not executed.

<!-- BEGIN K-SENSITIVITY-V1 -->
## Follow-up: K sensitivity and corrected MisdisposedAttack

The V_A/V_B follow-up was run after the split mapping had been frozen in preregistration. The previous full-validation values above remain historical diagnostics; this section reports the split follow-up.

- Split: SHA-256 of UTF-8 `record_id`; even = V_A (103,124 rows), odd = V_B (102,817 rows), applied before batching.
- Threshold 0.85; strict grouping; 10,000-event batches; K=25/50/100/200; baseline/candidate; seeds 42/43/44.
- Full-validation baseline seed-42 reproduction: PASS, 4.0931606848 pp (prior report: 4.0932 pp).
- Reconciliation: all 96 run configurations match their batch-detail sums; cohort and attack-category supports also reconcile.

### Chronological coverage gain (min / median / max across three seeds)

| Split | Model | K | Min (pp) | Median (pp) | Max (pp) |
|---|---|---:|---:|---:|---:|
| V_A | baseline | 25 | 0.7383 | 1.0910 | 2.5947 |
| V_A | baseline | 50 | 1.2304 | 1.5837 | 3.1732 |
| V_A | baseline | 100 | 2.3203 | 2.6570 | 4.1024 |
| V_A | baseline | 200 | 9.0621 | 9.0638 | 9.1404 |
| V_A | candidate | 25 | 0.6822 | 0.6839 | 0.6840 |
| V_A | candidate | 50 | 1.2594 | 1.2625 | 1.2627 |
| V_A | candidate | 100 | 2.2273 | 2.3321 | 2.4663 |
| V_A | candidate | 200 | 8.7673 | 9.1021 | 9.2706 |
| V_B | baseline | 25 | 0.6758 | 1.2450 | 2.9123 |
| V_B | baseline | 50 | 1.5595 | 2.0578 | 3.7567 |
| V_B | baseline | 100 | 2.8938 | 3.4238 | 4.7906 |
| V_B | baseline | 200 | 9.9983 | 10.0638 | 10.0986 |
| V_B | candidate | 25 | 0.6743 | 0.6744 | 0.6908 |
| V_B | candidate | 50 | 1.5214 | 1.5544 | 1.5563 |
| V_B | candidate | 100 | 2.7149 | 2.9188 | 2.9219 |
| V_B | candidate | 200 | 9.7755 | 9.8565 | 10.2870 |

### Corrected MisdisposedAttack

- Definition: Attack rows in a selected top-K viewed group whose selected representative has ground-truth label Benign (0).
- Result: **0 rows / 0 groups in all 96 configurations**. Selected Benign-representative groups did not contain Attack rows in these runs.
- Model FN is separate: summed across three seeds in chronological runs, V_A baseline 246, V_A candidate 238, V_B baseline 299, V_B candidate 302.

### Decision

- K=50 does not reach the 5 pp target on any model/seed in either V_A or V_B chronological results.
- K=100 also remains below 5 pp. K=200 exceeds 5 pp chronologically, but quadruples the K=50 quota and is sensitivity-only; random batching stays below 5 pp even at K=200.
- B-1 has **not demonstrated the 5 pp objective at K=50**. No queue experiment is authorized or executed. DEC04 remains pending A+B agreement.

Detailed output: `ml/experiments/v0.4.0-B-grouping/k-sensitivity-v1/summary.md` (run-manifest SHA-256 `c17a3dcf32b00f496a7b315623bfa27fd5070ad1fc1d3d4debf7409ab5a154cc`).
<!-- END K-SENSITIVITY-V1 -->


## B-2 threshold proposal cross-reference

The companion B-2 baseline 43-feature sweep selected `t_R=0.617296224162088`
on V_A and confirmed the recall requirement on V_B. It selected
`t_H=0.9496288076093665` on V_A at a 0.25% FPR cap. On V_B, maximum observed
FPR was 0.274029%, above that cap; Fuzzers and Analysis recall were also low.
These are validation-derived proposals only. DEC04 remains `pending_A_B`;
no production policy is approved.

## Validation metadata line-ending caveat

The Windows raw-byte SHA-256 recorded for `validation_metadata.csv`
(`e527ea1d...`) differs from the canonical hash (`8d1fe7f2...`).
Confirmed on 2026-12-02 (A): `e527ea1d...` is exactly the SHA-256 of the
canonical file after LF->CRLF conversion. The same holds for all seven data
inputs B used (train/validation features, ids, ground truth and validation
metadata), checked against `SOC-UNSW-v2-for-B.zip` (`affc2dcf...`); see
`data/reports/unsw-nb15-dataset-v2/b-line-ending-reconciliation.v1.json`.
Only B's local `split_manifest.json` (`92249537...`) does not match a simple
CRLF conversion; it is metadata and does not affect the data result.
Apply the repository line-ending policy in PR #80 before regenerating
manifests or checksums.
