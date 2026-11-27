# Baseline ML Report – SOC v0.2.0

## 1. Overview

This report documents the baseline machine learning model for the SOC system v0.2.0.

The objective is to establish a reproducible network intrusion detection baseline using the canonical UNSW-NB15 v2 dataset.

Three independent training runs were performed using random seeds 42, 43 and 44.

The candidate model is retained separately for experimental comparison and is not selected as the release baseline.

## 2. Dataset

Dataset: UNSW-NB15 v2.0.0

| Split | Samples |
|---|---:|
| Train | 1,647,531 |
| Validation | 205,941 |
| Test | 205,942 |
| Total | 2,059,414 |

Validation class distribution:

- Normal samples: 195,977
- Attack samples: 9,964
- Attack prevalence: 4.8383%

The model uses all 43 canonical input features defined by the A v2 dataset protocol.

The following fields are excluded from model input: `srcip`, `dstip`, `stime`, `ltime`, `label` and `attack_cat`.

The grouped stratified split uses seed 42 and has zero feature-group overlap between Train, Validation and Test.

Dataset verification passed, including artifact checksums, record ID alignment, metadata consistency and exact feature-group overlap checks.

## 3. Model and preprocessing

Model: HistGradientBoostingClassifier.

Main configuration:

| Parameter | Value |
|---|---|
| Loss | log_loss |
| Learning rate | 0.1 |
| Maximum iterations | 100 |
| Maximum leaf nodes | 31 |
| Minimum samples per leaf | 20 |
| Maximum bins | 255 |
| Class weighting | balanced |
| Early stopping | auto |
| Random seeds | 42, 43, 44 |

Preprocessing version: `preproc-v0.2.0-paired-train-only`.

Preprocessing is fitted exclusively on the training split and reused for validation transformation.

All 43 canonical features are used. No features are excluded from this benchmark projection.

## 4. Validation methodology

The baseline is evaluated on the same 205,941 validation records for all three seeds.

A reference classification threshold of 0.5 is used for diagnostic metric reporting.

A threshold sweep from 0.10 to 0.90 with increments of 0.05 is generated.

No production threshold is selected because the DEC04 decision remains unresolved.

The final Test split is not loaded or used for training, model selection or threshold selection.

## 5. Validation results

Mean and sample standard deviation across three seeds:

| Metric | Mean | Std |
|---|---:|---:|
| Precision | 78.1486% | 0.0189% |
| Recall | 99.9498% | 0.0348% |
| FPR | 1.4209% | 0.0021% |
| F1 | 87.7149% | 0.0015% |
| F2 | 94.6679% | 0.0194% |
| Average Precision | 98.7231% | 0.0014% |
| PR-AUC | 98.7194% | 0.0064% |

Individual confusion matrices at threshold 0.5:

| Seed | TP | FP | TN | FN |
|---|---:|---:|---:|---:|
| 42 | 9,961 | 2,787 | 193,190 | 3 |
| 43 | 9,955 | 2,780 | 193,197 | 9 |
| 44 | 9,961 | 2,787 | 193,190 | 3 |

## 6. Attack category analysis

Average recall across the three seeds:

| Attack category | Validation samples | Mean recall |
|---|---:|---:|
| Analysis | 223 | 99.2526% |
| Backdoor | 204 | 100% |
| DoS | 611 | 100% |
| Exploits | 2,790 | 100% |
| Fuzzers | 2,133 | 99.8750% |
| Generic | 2,514 | 100% |
| Reconnaissance | 1,343 | 99.9504% |
| Shellcode | 122 | 100% |
| Worms | 24 | 100% |

The small sample counts for Shellcode and Worms mean their observed recall should be interpreted cautiously.

## 7. Environment and reproducibility

Training environment:

- Python 3.13.14
- scikit-learn 1.9.1
- NumPy 2.2.6
- pandas 2.3.0
- SciPy 1.15.3
- joblib 1.5.3

Training duration:

| Seed | Seconds |
|---|---:|
| 42 | 38.93 |
| 43 | 41.72 |
| 44 | 36.40 |

Each baseline run has its own model, preprocessor, metadata, manifest and training receipt.

Artifact and dataset checksums are recorded for provenance and reproducibility.

The historical serving bundle is not overwritten by this development benchmark.

## 8. Limitations

1. Results are based on the validation split only.
2. The final Test split has not been accessed.
3. Threshold 0.5 is diagnostic and is not an approved production threshold.
4. DEC04 threshold and ranking decisions remain unresolved.
5. Full logical cohort evaluation by A and complete priority export from C remain separate integration requirements.
6. No production model winner or release acceptance is claimed.

## 9. Conclusion

The baseline establishes a reproducible SOC intrusion detection ML implementation using all 43 canonical UNSW-NB15 v2 features.

Across three independent seeds, the model demonstrates high and stable validation recall, with a mean recall of 99.9498% and mean F1 of 87.7149%.

The baseline is suitable as the development reference for SOC v0.2.0 and as the comparison point for subsequent model improvements.

Further threshold optimization, ranking policy decisions, cohort evaluation and production integration are reserved for subsequent development and review.
