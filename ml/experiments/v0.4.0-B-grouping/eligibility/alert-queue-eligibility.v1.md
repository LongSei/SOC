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
