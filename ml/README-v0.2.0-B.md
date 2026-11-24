# v0.2.0-B paired model experiment and policy proposal

## Safety and status

- `ml/bundle/` is the current serving bundle. The v0.2.0-B experiment does not overwrite it.
- The legacy `python -m ml.train` entrypoint is disabled because it overwrites `ml/bundle` and uses the historical F2 threshold rule. Use only `python -m ml.train_compare` for this issue.
- Train and validation are loaded through `data.load_dataset.load_split`; final test is never loaded.
- Baseline and candidate use the same train split, validation split, train-only preprocessor fit, and all 43 canonical A v2 model input features. The historical 37-feature serving bundle remains unchanged and was not overwritten.
- The current Event/data proposal describes 43 input features, while the historical B bundle projects 37 into the model (six excluded columns). This is recorded in each report/manifest and remains subject to A+B review under DEC01.
- Threshold 0.5 is only a diagnostic reference. The script writes full validation threshold sweeps but does not select a winner or production threshold while DEC04 is open.
- Optional `Precision@K`/`Recall@K` values use provisional score-only ranking (`score DESC`, `record_id ASC`). They are not a substitute for the final DEC04/C priority ranking.
- Policy JSON is a proposal with null thresholds and cannot be loaded as a runtime-approved policy.

## Environment

Use the pinned ML environment from `ml/requirements.txt` / `ml/requirements-test.txt`. Do not load the existing sklearn 1.9.1 model bundle with a different scikit-learn version and call it verified.

## Paired training command

From repository root:

```powershell
python -m ml.train_compare --seeds 42,43,44 --ranking-k 50 100 200
```

Or specify paths:

```powershell
python -m ml.train_compare `
  --dataset-root data/processed/unsw-dataset-v2 `
  --output-root runs/v0.2.0-B `
  --seeds 42,43,44 `
  --ranking-k 50 100 200
```

Each invocation creates a new UTC run folder. It writes paired baseline/candidate bundles, per-model training receipts and manifests, validation score CSVs (IDs and scores only), per-model reports and `experiment.json`. No output is overwritten.

### Compared estimators

- Baseline: `HistGradientBoostingClassifier(max_iter=100, learning_rate=0.1, l2_regularization=0.0, class_weight="balanced")`.
- Candidate: same estimator family with `max_iter=200` by default, `learning_rate=0.05`, `l2_regularization=1.0`, and the same class weight and seed.

This is a controlled hyperparameter candidate, not a claim that it is better. All seed results are kept; the script never picks the best seed.

## Policy

`ml/policy.v0.2.0.proposed.json` records the required contract but leaves score direction, thresholds, inclusivity, and validation report provenance unresolved. `ml.policy.classify_score` only accepts a policy whose status is `approved`, includes both validation report ID/hash, explicit `>`/`>=` or `<`/`<=` boundaries, and a compatibility manifest. Invalid/unscored values return an error state and never become `Not flagged`.

Do not approve or use the proposed policy until A+B confirms DEC01/DEC04 and C reviews the consumer mapping.

## Checks

```powershell
python -m pytest tests/ml -q
```

These tests cover helper logic and policy boundaries. They do not train on the full UNSW dataset, prove benchmark performance, or satisfy milestone acceptance. The full command requires the actual split files and the accepted protocol inputs.
