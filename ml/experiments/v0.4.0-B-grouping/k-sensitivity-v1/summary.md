# B-1 K sensitivity and corrected MisdisposedAttack

## Protocol and provenance

- Validation split: SHA-256 of UTF-8 `record_id`; even digest integer modulo 2 = V_A, odd = V_B.
- V_A: 103,124 rows; V_B: 102,817 rows. Split is applied before batching.
- Grouping key: strict; batch size: 10,000 events; chronological order: `stime` ascending, then `record_id` ascending.
- Sensitivity batching: `numpy RandomState(42).permutation` within each validation subset.
- Threshold: 0.85; K values: 25, 50, 100, 200; models: baseline and candidate; seeds: 42, 43, 44.
- Full-validation baseline seed-42 reproduction: **PASS**, 4.0931606848 pp (matches prior 4.0932 pp report).
- Four result tables were reconciled to batch details; cohort and attack-category counts also reconcile.
- Final Test labels/scores: not read. Queue experiment: not executed or authorized.

## Chronological coverage gain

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

## Random seed-42 sensitivity coverage gain

| Split | Model | K | Min (pp) | Median (pp) | Max (pp) |
|---|---|---:|---:|---:|---:|
| V_A | baseline | 25 | 0.1408 | 0.1582 | 0.5084 |
| V_A | baseline | 50 | 0.2815 | 0.2988 | 0.6662 |
| V_A | baseline | 100 | 0.8613 | 0.9116 | 0.9502 |
| V_A | baseline | 200 | 2.1621 | 2.1739 | 2.1819 |
| V_A | candidate | 25 | 0.1227 | 0.1228 | 0.1399 |
| V_A | candidate | 50 | 0.2630 | 0.2631 | 0.2799 |
| V_A | candidate | 100 | 0.8066 | 0.8769 | 0.9271 |
| V_A | candidate | 200 | 2.1690 | 2.1743 | 2.1747 |
| V_B | baseline | 25 | 0.1733 | 0.2248 | 0.5859 |
| V_B | baseline | 50 | 0.3466 | 0.4496 | 0.7065 |
| V_B | baseline | 100 | 1.0743 | 1.0894 | 1.1546 |
| V_B | baseline | 200 | 2.2402 | 2.2480 | 2.2526 |
| V_B | candidate | 25 | 0.0692 | 0.1554 | 0.1556 |
| V_B | candidate | 50 | 0.2593 | 0.3627 | 0.3631 |
| V_B | candidate | 100 | 1.0017 | 1.0548 | 1.1929 |
| V_B | candidate | 200 | 2.2453 | 2.2476 | 2.2480 |

## Corrected MisdisposedAttack and model FN

- Correct definition: count Attack rows in a selected top-K viewed group when the selected group representative has ground-truth label Benign (0).
- Result: **0 MisdisposedAttack rows and 0 MisdisposedAttack groups across all 96 configurations** (both partitions, both batching modes, two models, three seeds, four K values).
- Some selected groups have a Benign representative, but none of those selected groups contains Attack rows; therefore they are not MisdisposedAttack groups.
- Model false negatives are separate and non-zero. Summed across three seeds for chronological runs: V_A baseline 246, V_A candidate 238, V_B baseline 299, V_B candidate 302. These totals repeat across K because the model threshold is unchanged.

## Interpretation

- At K=50, chronological score-ranked coverage gain remains below 5 pp for every model/seed on both V_A and V_B.
- At K=100, chronological gain also remains below 5 pp across all model/seed combinations.
- K=200 exceeds 5 pp in chronological batches, but this quadruples the K=50 group quota; it is a sensitivity result, not grounds to retrospectively replace the declared K=50 working assumption.
- Random seed-42 batching remains below 5 pp even at K=200. The chronological gain is therefore sensitive to the batch composition/order.
- B-1 has not demonstrated the 5 pp objective at K=50. Do not claim a pass or authorize a queue run from these offline diagnostics.
- DEC04 remains pending A+B agreement; no operational threshold or quota is approved by this analysis.

## Artifact inventory

- `run-summary.csv` — SHA-256 `6cb6b3e482ec536d409d82bab9ead28d8b171a06e14b8b0dbb4994011dd57ebf`
- `cohort-metrics.csv` — SHA-256 `1746a54aebc68e057a12f6ce7c816e98e8e22bbaa523ae9fc117eb252ccc8b89`
- `batch-detail.csv` — SHA-256 `71184dab221fa6b3e9afe1f960500c36c3f9d8a219d8076169c8c7fb7e70877d`
- `attack-category-detail.csv` — SHA-256 `d483db8ea50d5a341f6e9c1a6931b0853f25299cafb2bdb1a3b492e85cfc0b97`
- `full-validation-reproduction.json` — SHA-256 `5e056db624302de8238a067bb3060769bce4056a3e3fc1315a9bf7ad4bfaa0a7`
- `run-manifest.json` — SHA-256 `017478076846b0a742bce6d2604ce6119903b5a05061652437c2e0f3342b61ab`
