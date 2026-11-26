# DEC04 proposal from B — validation selection and ranking

**Status: proposal only.** This file does not change `docs/decisions.yaml`, `shared/policy.v1.yaml`, or the A input proposal. A+B must review it; C must review the priority/output semantics before the decision is confirmed.

## Proposed semantics

1. **Positive class:** `label = 1` (malicious/attack); `label = 0` (normal).
2. **Model score:** raw `predict_proba` for class 1. The current model score is uncalibrated. It is useful as a ranking score but must not be described as a calibrated attack probability or business severity.
3. **Score direction:** propose higher score = more attack-like. Confirm this together with the positive-class contract before using it in ranking or policy.
4. **Detection denominator N:** all predeclared detection records in the A cohort manifest for the same run/cohort. Fault records are operational-only and never enter detection metrics or ranking denominators.
5. **K:** an explicit integer selected and recorded before reading model outputs, with `1 <= K <= N`. Do not clamp K or derive K from the number of successful alerts. The analyst queue budget and K value still need A+B/C agreement.
6. **Final ranking order:** C-applied priority descending, then score descending, then `event_id` ascending. `run_id` ascending is only a final disambiguator when multiple runs are intentionally combined. Missing/unscored outputs remain visible and make ranking incomplete; they are not converted to Normal.

## Proposed validation selection rule for A+B review

- Evaluate every baseline/candidate on the exact same frozen training split and validation split, with preprocessing fitted on train only.
- Produce the full threshold sweep for Recall, FPR, Precision, F1, F2, AP and trapezoidal PR-AUC. Keep both AP and PR-AUC separately named.
- **Candidate selection proposal:** maximize validation Recall subject to an A+B-approved FPR cap `alpha`; among candidates tied on Recall, prefer higher AP, then higher Precision, then lower FPR. If no model/threshold satisfies the approved cap, report no eligible selection rather than relaxing the cap.
- The value of `alpha`, tie tolerances, final model tie-break, threshold grid/refinement and whether F2 is instead the primary objective are unresolved and must be confirmed in DEC04. Existing F2-based threshold code is historical behavior, not an approved DEC04 rule.
- The chosen threshold and all three-way policy boundaries must cite the exact validation report ID and SHA-256. No final-test labels or scores may be used for model/threshold/policy selection.

## Three-state policy proposal

- `Not flagged`: score does not cross the review boundary.
- `Review Required`: score crosses the review boundary but not the high-priority boundary.
- `High Priority`: score crosses the high-priority boundary.
- Both boundary values and inclusivity (`>` versus `>=`, or `<` versus `<=` if score direction is reversed) must be explicit in the versioned policy artifact.
- The review/high boundary selection criteria and any queue-budget constraints remain unresolved; values must come from validation, not be guessed from the historical binary threshold 0.85.
- `Invalid/Unscored` is an error status with no classification. It must never become `Not flagged`.
- Do not emit `Unknown` unless a distinct validation rule for it is approved and locked.

## Open questions/blockers

| Item | Required decision/evidence | Owners |
|---|---|---|
| DEC01 | Confirm dataset files/checksums, split protocol, 43-feature allowlist and units | A+B |
| Existing B feature projection | Benchmark uses all 43 canonical A v2 features; document compatibility of the historical 37-feature serving bundle separately. | B proposes; A reviews |
| DEC04 | Confirm positive class, score direction, N/K, priority, tie-break, FPR cap/selection objective and boundary inclusivity | A+B; C consumer review |
| Policy compatibility | Confirm Prediction v1, model/preprocess/schema hashes and application mapping | B producer + C consumer |

Until these are resolved, the experiment outputs are validation-development evidence only; no winner, production threshold, or accepted policy is declared.
