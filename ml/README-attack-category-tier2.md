# Component B — Tier-2 attack-category experiment

## Scope

This experiment adds a second-stage multiclass `HistGradientBoostingClassifier` for `attack_cat`.
The existing binary Tier-1 model, its 43-feature schema, model artifact, preprocessing artifact,
and frozen `t_R=0.617296224162088` remain unchanged. Tier-2 training uses only Train rows with
`label == 1`; `attack_cat` is the target (`y`) and is never a model feature. The exact Tier-1
preprocessor is reused; no second preprocessing fit is performed.

Tier-2 is not wired into the application contract yet. C owns the executable `PredictionResult`
contract and D owns retrieval query changes. No changes to either component are made here.

## Reproducible experiment

Run from repository root in the project's pinned Python environment:

```powershell
python -m ml.train_attack_category `
  --dataset-root data/processed/unsw-dataset-v2 `
  --stage1-bundle ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42 `
  --seed 42 `
  --tier1-threshold 0.617296224162088
```

Outputs are written to a fresh timestamped directory under `runs/ml-attack-category/`. Existing
outputs are never overwritten. Before training, the program verifies the six input CSV SHA-256
values against the frozen Tier-1 `training_receipt.json`, their LF-normalized hashes against the
canonical split manifest, and the Train/Validation manifest fields structurally. It does not open
or read the final Test split.

## Evaluation design

Validation is partitioned before examining scores or labels using the group-frozen mapping:
`int(sha256(record_id.encode('utf-8')).hexdigest(), 16) % 2`; even -> V_A, odd -> V_B.
V_A is the only selection cohort; V_B is confirmation only. The report includes:

- Multiclass accuracy, macro-F1, confusion matrix, per-category recall and Wilson 95% intervals
  on true attack rows.
- Tier-1 gated metrics at the unchanged `t_R`, including true attacks routed to Tier-2, missed
  attacks, and benign false positives routed to Tier-2.
- A V_A-only selective score curve to show category accuracy/coverage and how many benign
  Tier-1 false positives would still be eligible for RAG at each candidate score threshold.

The top-1 score is raw, uncalibrated `predict_proba`; it is not a calibrated probability. No
category query threshold is invented. The report leaves it unset until the team agrees a V_A
selection objective and confirms the chosen threshold on V_B. Category predictions must be
labelled as model predictions, not ground truth.

## Runtime adapter

`AttackCategoryAdapter` requires the existing Tier-1 adapter and verifies the Tier-1 model,
manifest and preprocessor hashes. Its `predict()` method accepts event features only and invokes the frozen Tier-1 adapter on
the same event. It never accepts a caller-supplied Tier-1 class; Tier-2 runs only when that
inference returns `status=success` and `binary_prediction=1`, and fails closed to `not_run`
when Tier-1 is unscored or errors. The Tier-1 threshold loaded by the adapter must match the
threshold pinned in the Tier-2 bundle dependency. The category query threshold is read only from the bundle
(`category_query_threshold` in `metadata.json`, which must match `manifest.json`); callers cannot
pass their own. While it is `null`, `predict()` returns the top-1 prediction with
`status=predicted` but sets `query_eligible=false` / `query_status=abstained`; this keeps
prediction provenance clear while preventing unreviewed labels from reaching RAG. The adapter
refuses a bundle whose manifest lacks SHA-256 entries for `model.joblib` and `metadata.json`, and
verifies every listed artifact before parsing metadata or loading the model.

## Required follow-up with C and D

C must approve optional fields for `PredictionResult` and the API/UI semantics. D must add a
category-aware retrieval query, using only a category explicitly marked `query_eligible`; query
comparisons must hold the corpus, event cohort, K and rubric constant. Neither integration nor
production deployment is enabled by this B experiment.
