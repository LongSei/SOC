# B-2 baseline threshold sweep

- Scope: baseline 43-feature bundles, seeds 42/43/44.
- Validation split: V_A=103,124, V_B=102,817; even SHA-256 parity is V_A.
- Selection uses V_A only; V_B is confirmation only.
- Score semantics: uncalibrated class-1 `predict_proba`; alert rule `score >= threshold`.
- Provenance caveat: inspect `run-manifest.json` for any per-seed source split-manifest hash mismatch against the canonical data manifest; retain for A review.
- Final Test: not accessed. Queue: not executed.

## t_R result

- Common t_R: `0.617296224162088`
- V_A status: **True** (recall >=99.8% for all seeds)
- V_B confirmation: **True** (recall >=99.5% for all seeds)

| Seed | V_A max threshold | V_A recall | V_A FN | V_A recall Wilson 95% | V_B recall | V_B FN | V_B recall Wilson 95% |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 42 | 0.6837831379 | 99.919143% | 4 | [99.792267%, 99.968552%] | 99.840542% | 8 | [99.685641%, 99.919177%] |
| 43 | 0.6172962242 | 99.818072% | 9 | [99.654578%, 99.904255%] | 99.880407% | 6 | [99.739308%, 99.945178%] |
| 44 | 0.6507836782 | 99.919143% | 4 | [99.792267%, 99.968552%] | 99.880407% | 6 | [99.739308%, 99.945178%] |

## t_H FPR candidates

| FPR cap | Common threshold | V_A min recall | V_A max FPR | All rare categories represented | Feasible V_A | V_B min recall | V_B max FPR |
|---:|---:|---:|---:|---|---|---:|---:|
| 0.10% | 0.9720797482 | 86.820295% | 0.099820% | True | False | 86.047439% | 0.107362% |
| 0.25% | 0.9496288076 | 91.429149% | 0.249549% | True | True | 90.492326% | 0.274029% |
| 0.50% | 0.9146842904 | 95.714574% | 0.499099% | True | True | 95.056807% | 0.532720% |
| 1.00% | 0.8198300913 | 98.888215% | 0.999216% | True | True | 98.405422% | 1.031697% |

## t_H conclusion

Selected lowest feasible FPR cap: **0.25%** at common threshold `0.9496288076`.

## Files

- `threshold-sweep.csv`: overall metrics for each threshold, split, and seed.
- `attack-slices.csv`: support, TP/FN, recall, and Wilson 95% CI for rare attack categories.
- `tH-candidates.json`: per-alpha common-threshold feasibility details.
- `selection.json`: V_A selection and V_B confirmation status.
- `run-manifest.json`: input hashes, per-seed bundle provenance, and frozen split.

## V_B confirmation details and reviewer caveats

- Selected t_H: `0.9496288076093665`, selected on V_A at FPR cap 0.25%.
- V_A minimum recall: 91.429149%; maximum FPR: 0.249549%.
- V_B minimum overall recall: 90.492326%; maximum observed FPR: 0.274029%.
- V_B FPR exceeds the 0.25% selection cap by approximately 0.02403 percentage points. This is recorded as confirmation-set deviation; the threshold was not retuned on V_B.
- All five rare attack categories have at least one true positive for every seed on V_B. This satisfies the literal non-exclusion condition, but does not imply adequate category-level recall.

### V_B rare-category results at t_H

| Seed | Category | TP / support | Recall | Wilson 95% CI |
|---:|---|---:|---:|---:|
| 42 | Fuzzers | 680 / 1,100 | 61.818% | 58.911?64.643% |
| 43 | Fuzzers | 673 / 1,100 | 61.182% | 58.268?64.018% |
| 44 | Fuzzers | 673 / 1,100 | 61.182% | 58.268?64.018% |
| 42 | Analysis | 89 / 112 | 79.464% | 71.066?85.908% |
| 43 | Analysis | 89 / 112 | 79.464% | 71.066?85.908% |
| 44 | Analysis | 87 / 112 | 77.679% | 69.123?84.399% |
| All | Worms | 10 / 10 per seed | 100% | 72.247?100% |
| All | Shellcode | 65 / 65 per seed | 100% | 94.420?100% |
| All | Backdoor | 109 / 109 per seed | 100% | 96.596?100% |

### Decision status

`t_R` and `t_H` are validation-derived proposals for A+B review only. DEC04 remains open. No production policy is created, no queue experiment is executed, and final Test is not accessed. A must review the V_B FPR deviation and low Fuzzers/Analysis recall before any policy freeze.
