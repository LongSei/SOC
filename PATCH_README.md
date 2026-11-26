# SOC v0.2.0-B implementation patch (B-owned paths)

This patch is based on the user-provided B/A audit ZIPs and bundle binaries. It is designed to be applied on a separate worktree from `origin/main`; it does not contain or modify the user's current `app/backend`, `prototype`, or `ml/bundle` working-tree changes.

## Included paths

- `ml/train_compare.py` — paired baseline/candidate training on the same train/validation split; writes isolated versioned experiment bundles under `runs/`, not `ml/bundle/`.
- `ml/policy.py` — strict policy validation and three-state classification; rejects proposed/unapproved policy and reports invalid/unscored values as errors.
- `ml/policy.v0.2.0.proposed.json` — policy artifact skeleton with threshold values, direction and inclusivity intentionally unresolved.
- `ml/DEC04-proposal.md` — B proposal for A+B/C review; does not update shared decision files.
- `ml/README-v0.2.0-B.md` — command and implementation notes.
- `ml/train.py` — fixes legacy receipt to use best-threshold metrics and matching model version; disables the old CLI because it overwrites the serving bundle and uses an unapproved F2 rule.
- `tests/ml/test_train_compare.py`, `tests/ml/test_policy.py` — tests for paired configuration, ranking, metrics, rare slices, policy boundaries and invalid/unscored behavior.

## Important status

This is an implementation patch, **not a completed or accepted Issue #27**. The initial patch snapshot preceded access to the processed v2 artifacts. A full UNSW v2 paired benchmark has since completed in runs/v0.2.0-B/20261123T051412018264Z (seeds 42, 43, 44; baseline and candidate; all six manifests use 43/43 features). No threshold or model winner is selected; selection and release acceptance remain blocked pending DEC04. The candidate is a controlled `HistGradientBoostingClassifier` configuration variant; A may review whether a second algorithm is additionally required.

The completed v0.2.0-B benchmark uses all 43 canonical A v2 features. All six baseline/candidate manifests confirm event_feature_count=43, model_feature_count=43 and excluded_from_model_features=[]. The historical 37-feature serving bundle was not overwritten.

## Apply on a separate worktree

From the original SOC repository (do not clean or switch the current branch):

```powershell
git fetch origin --prune
git worktree add -b v0.2/b-ml-validation-policy "..\SOC-v020-B" origin/main
Expand-Archive -LiteralPath "..\SOC-v020-B-implementation.zip" -DestinationPath "..\SOC-v020-B" -Force
```

Then enter the new worktree and create the pinned environment:

```powershell
cd "..\SOC-v020-B"
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ml\requirements-test.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest tests\ml -q
```

Do not run the actual training command until DEC01 data/protocol files and their hashes have been confirmed. After confirmation, the paired experiment command is:

```powershell
.\.venv\Scripts\python.exe -m ml.train_compare --seeds 42,43,44
```

Optional K values must not be invented. Only after A+B/C agree DEC04 should you supply `--ranking-k K1 K2 ...` and interpret the resulting model-score ranking as part of the approved ranking protocol.

The command creates a new folder below `runs/v0.2.0-B` for every run. It does not overwrite the current serving bundle. The policy proposal is not runtime-usable until DEC04 and C review are complete.

## Validation performed on the patch

In the isolated audit workspace:

- `py_compile` passed for `ml/train.py`, `ml/train_compare.py`, `ml/policy.py`.
- B ML tests: 46 passed in the verified tests/ml run (79 pandas FutureWarnings); the existing v0.3.0 B integration test was not run because its replay fixture was not included in the supplied ZIP.
- A evaluator tests: 43 passed; one test requiring the full dataset manifest/split files was not run because those files were not included in the supplied ZIP.
- Combined selected tests: 86 passed, 1 deselected.
- Paired-training smoke test with a temporary synthetic in-memory dataset completed and wrote two isolated bundle manifests/reports. This is a code-path smoke test only, not a model-quality result or UNSW benchmark.
- Existing baseline bundle loaded and 5 adapter tests passed, but the audit runtime had scikit-learn 1.8.0 while the bundle manifest pins 1.9.1; warnings were emitted. Re-run in the pinned environment before treating bundle compatibility as verified.

## Still blocked for issue acceptance

1. Review the completed v2 dataset and six benchmark manifests confirming 43/43 features; document historical serving-bundle compatibility separately.
2. DEC04 A+B decision: positive class, score direction, N/K, priority ordering/tie-break, selection objective, FPR target and policy boundary inclusivity.
3. Full paired baseline/candidate training with all seeds retained, real validation reports, and A's cohort evaluator on the agreed cohort.
4. C consumer review and integration with the actual Prediction/policy bundle contract.
5. Independent A review, PR merge, handoff evidence and task/release state updates by the authorized owners.
