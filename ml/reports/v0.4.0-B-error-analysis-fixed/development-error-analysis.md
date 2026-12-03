# v0.4.0-B – Development error analysis

- Experiment: `20261123T051412018264Z`
- Dataset version: `2.0.0`
- Validation N: 205,941
- Positive: 9,964; negative: 195,977
- Six score exports align exactly with Validation IDs and ground truth.
- All six bundles passed artifact checksum verification and contain 43/43 features.
- Final Test was not accessed.

## Per-model results

| Model | Seed | Threshold | TP | FP | TN | FN | Recall | FPR | AP | PR-AUC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | 42 | 0.55 | 9959 | 2761 | 193216 | 5 | 0.999498 | 0.014088 | 0.987243 | 0.987121 |
| baseline | 43 | 0.55 | 9955 | 2757 | 193220 | 9 | 0.999097 | 0.014068 | 0.987234 | 0.987238 |
| baseline | 44 | 0.55 | 9958 | 2751 | 193226 | 6 | 0.999398 | 0.014037 | 0.987216 | 0.987224 |
| candidate | 42 | 0.60 | 9959 | 2764 | 193213 | 5 | 0.999498 | 0.014104 | 0.987471 | 0.987470 |
| candidate | 43 | 0.60 | 9956 | 2750 | 193227 | 8 | 0.999197 | 0.014032 | 0.987288 | 0.987288 |
| candidate | 44 | 0.60 | 9960 | 2764 | 193213 | 4 | 0.999599 | 0.014104 | 0.987281 | 0.987279 |

## Paired comparison at common threshold 0.50

| Seed | Baseline Recall | Candidate Recall | Delta Recall | Baseline FPR | Candidate FPR |
|---:|---:|---:|---:|---:|---:|
| 42 | 0.999699 | 0.999599 | -0.000100 | 0.014221 | 0.014354 |
| 43 | 0.999097 | 0.999599 | +0.000502 | 0.014185 | 0.014328 |
| 44 | 0.999699 | 0.999799 | +0.000100 | 0.014221 | 0.014349 |

## Decision and limits

- The common 0.50 threshold is diagnostic only.
- Baseline 0.55 and Candidate 0.60 are historical Validation proposals, not approvals.
- No winner is declared; selection remains `blocked_DEC04`.
- Seeds share one Validation cohort and are not independent cohorts.
- Recall@K is not evaluated because K and ranking priorities are not approved.
- This package contains IDs, ground truth, six score exports, six model bundles, reports and error CSVs.

## Error category details

See `development-error-analysis.json` for category breakdowns at the reference and historical proposal thresholds.
See `errors/` for record-level false-positive and false-negative exports.
