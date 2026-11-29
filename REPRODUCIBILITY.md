# SOC v0.2.0-B — Reproducibility Guide

This guide describes how to create a fresh Windows environment, restore the UNSW-NB15 input files, rebuild the canonical dataset, run the test suite, and reproduce the paired Baseline–Candidate benchmark for branch `v0.2/b-ml-validation-policy`.

> **Scope:** This procedure is for the v0.2.0-B development benchmark. A successful benchmark run does not mean that a production threshold has been approved or that the model has been accepted for production.

## 1. Supported environment

The benchmark was run and validated on:

- Windows with PowerShell
- Python **3.13.14**
- Packages pinned in [`requirements-repro.txt`](requirements-repro.txt)

The requirements file is a snapshot of the tested Windows environment. It is intended to reproduce that environment, not to claim cross-platform compatibility.

## 2. Clone the branch

Open PowerShell in the directory where you keep project workspaces:

```powershell
git clone --branch v0.2/b-ml-validation-policy --single-branch https://github.com/LongSei/SOC.git SOC-v020-B
Set-Location .\SOC-v020-B
```

Check that the expected branch is checked out:

```powershell
git branch --show-current
git log -1 --oneline
```

Use the latest commit on `v0.2/b-ml-validation-policy`. The branch contains `.gitattributes`, which specifies LF line endings for text files to avoid Windows checkout conversions that can invalidate byte-level SHA256 checks.

## 3. Create a clean Python environment

Install Python 3.13.14 first and make sure the `python` command resolves to that installation. Confirm the version, then create a virtual environment inside the repository:

```powershell
python --version
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r .\requirements-repro.txt
```

Verify the interpreter and package consistency:

```powershell
& $py --version
& $py -m pip check
```

Expected package check result:

```text
No broken requirements found.
```

Use this `$py` executable for all subsequent Python commands. Do not rely on a globally installed `python` or `pip`.

## 4. Obtain the eight raw input files

The raw data directory is intentionally excluded from Git by `.gitignore`, so a Git clone **does not contain the dataset files**. The team publishes the raw-data archive as a GitHub Release asset:

**[Download: SOC v0.2.0-B – Reproducibility Data](https://github.com/LongSei/SOC/releases/tag/v0.2.0-B-repro-data)**

Download both release assets into a temporary location:

- `UNSW-NB15-raw-data.zip` — the eight raw source files.
- `UNSW-NB15-raw-data.zip.sha256` — the SHA256 checksum of the ZIP archive.

Before extracting, verify the archive itself from PowerShell. Run this from the repository root after placing the two downloaded files in the current directory (or adjust `$zip` to their download path):

```powershell
$zip = ".\UNSW-NB15-raw-data.zip"
$sidecar = "$zip.sha256"
$expected = ((Get-Content $sidecar -Raw).Trim() -split '\s+')[0].ToLowerInvariant()
$actual = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()

if ($actual -ne $expected) {
    throw "Archive SHA256 mismatch. Do not extract this ZIP."
}

Write-Host "Archive SHA256: OK" -ForegroundColor Green
```

Create `data\raw\` and extract the ZIP directly into it (the archive contains the eight files at its root, not inside an additional folder):

```powershell
New-Item -ItemType Directory -Force .\data\raw | Out-Null
Expand-Archive -LiteralPath $zip -DestinationPath .\data\raw -Force
```

Then verify each extracted source file against the repository's authoritative `file_manifest.csv` using Section 5 below. The archive checksum verifies the downloaded ZIP; the per-file manifest independently verifies the eight extracted files.

The expected filenames are:

```text
NUSW-NB15_features.csv
UNSW-NB15_1.csv
UNSW-NB15_2.csv
UNSW-NB15_3.csv
UNSW-NB15_4.csv
UNSW-NB15_LIST_EVENTS.csv
UNSW_NB15_testing-set.csv
UNSW_NB15_training-set.csv
```

Do not rename, edit, re-save, or open-and-save the CSV files in spreadsheet software. The verification is byte-based.

## 5. Verify the raw files against the repository manifest

The authoritative file list and expected SHA256 values are in:

```text
data/manifests/unsw-nb15-kaggle-v1/file_manifest.csv
```

Run this PowerShell check from the repository root:

```powershell
$manifest = Import-Csv .\data\manifests\unsw-nb15-kaggle-v1\file_manifest.csv
$errors = @()

foreach ($row in $manifest) {
    $path = Join-Path ".\data\raw" $row.file

    if (!(Test-Path -LiteralPath $path)) {
        $errors += "MISSING: $($row.file)"
        continue
    }

    $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    $expected = $row.sha256.ToLowerInvariant()

    if ($actual -ne $expected) {
        $errors += "CHECKSUM MISMATCH: $($row.file)"
    }
    else {
        Write-Host "OK: $($row.file)" -ForegroundColor Green
    }
}

Write-Host "Manifest entries: $($manifest.Count)"
Write-Host "Errors: $($errors.Count)"
$errors

if ($errors.Count -gt 0) {
    throw "Raw dataset verification failed. Do not run dataset preparation."
}
```

Proceed only when all manifest entries are present and `Errors: 0` is printed. The manifest includes file metadata as well as file hashes; verify every listed entry rather than checking only the four large flow files.

## 6. Configure the Python process for UTF-8

For Windows terminals where the default encoding is not UTF-8, set UTF-8 mode for the current PowerShell session:

```powershell
$env:PYTHONUTF8 = "1"
$env:PYTHONPATH = (Get-Location).Path
```

This avoids decoding UTF-8 project text using a legacy Windows code page.

## 7. Rebuild the canonical UNSW-NB15 v2 dataset

Open the repository in VS Code and open:

```text
data/notebooks/03_unsw_canonical_dataset_v2.ipynb
```

Select the kernel from this repository's virtual environment:

```text
.venv\Scripts\python.exe
```

Then run all notebook cells in order (**Run All**). Do not copy `data/processed/` or `runs/` from another workspace: the purpose of this step is to rebuild the prepared dataset from the verified raw inputs.

The previously validated dataset preparation produced:

| Split | Rows |
|---|---:|
| Train | 1,647,531 |
| Validation | 205,941 |
| Test | 205,942 |
| **Total** | **2,059,414** |

The notebook's verification stage should report `status: pass`, `input_contract_ready: True`, and `benchmark_ready: True`. Stop if any raw checksum, artifact checksum, split reconciliation, feature contract, or group-overlap check fails.

## 8. Run the tests

From the repository root, with the virtual environment active (or using `$py` explicitly):

```powershell
$env:PYTHONUTF8 = "1"
$env:PYTHONPATH = (Get-Location).Path
& $py -m pytest tests -q
```

The latest clean-clone test run recorded **253 passed and 1 failed**. The remaining failure was:

```text
tests/llm/test_retrieval.py::test_byte_query_returns_real_source_and_text
```

It concerns the LLM retrieval corpus/index text, not the paired ML benchmark. Do not report the entire repository test suite as fully passing until that test is fixed and the full suite is rerun.

The directly relevant paired benchmark tests passed in the clean clone:

```powershell
& $py -m pytest tests/ml/test_policy.py tests/ml/test_train_compare.py -q
```

The additional Data, Evaluation, Adapter, and Simulator tests also passed after restoring text fixtures to the exact LF bytes recorded in Git:

```powershell
& $py -m pytest `
    tests/ml/test_adapter.py `
    tests/simulator/test_boundary_fixtures.py `
    tests/evaluation/test_cohorts.py `
    tests/data/test_prepare_split.py -q
```

## 9. Reproduce the paired Baseline–Candidate benchmark

Only run this after the dataset in Section 7 has been regenerated and verified.

```powershell
$env:PYTHONPATH = (Get-Location).Path
& $py -m ml.train_compare `
    --dataset-root .\data\processed\unsw-dataset-v2 `
    --output-root .\runs\v0.2.0-B-repro `
    --seeds 42,43,44
```

The benchmark should complete for seeds 42, 43, and 44 and create a new run directory under:

```text
runs/v0.2.0-B-repro/
```

Expected status is `completed_not_accepted`. This means the benchmark completed but release acceptance remains false. It is not a production approval.

Each seed should produce Baseline and Candidate bundles, validation reports, and validation prediction CSVs, together with paired comparison JSON. Check that the run contains:

- 6 model bundles (Baseline and Candidate for seeds 42, 43, 44)
- 6 validation reports
- 6 validation prediction CSVs
- 3 comparison reports
- `experiment.json` and provenance/training receipts within the model bundles

The benchmark uses the Validation split. Do not use the final Test split for training, model selection, or threshold selection. Threshold 0.5 in the report is diagnostic; no production threshold is approved by this procedure.

## 10. Check the generated artifacts

List the newly generated files:

```powershell
Get-ChildItem .\runs\v0.2.0-B-repro -Recurse -File |
    Select-Object FullName, Length
```

For a release/review handoff, package the run directory and generate SHA256 checksums for the package contents. Keep generated run artifacts separate from the repository's historical serving bundle at `ml/bundle/`.

## 11. Troubleshooting

### Missing raw CSV files

The raw files are excluded by `.gitignore`. Obtain them from the team's approved shared storage and place them under `data\raw\`. Do not remove the ignore rule or commit the large raw dataset unless the team has explicitly agreed on a data-hosting policy.

### SHA256 mismatch on text fixtures or metadata

Check line endings:

```powershell
git ls-files --eol -- data/fixtures/unsw-v2-development/runtime/replay.jsonl ml/bundle/metadata.json
```

For the repository's checksum-sensitive text files, the working-tree form should be LF (`w/lf`). The branch's `.gitattributes` defines LF for text files. Do not edit the expected SHA256 values to make verification pass. If a tracked file was converted locally, restore its exact bytes from Git before investigating further.

### UnicodeDecodeError on Windows

Set this in the current PowerShell session and rerun the command:

```powershell
$env:PYTHONUTF8 = "1"
```

### Missing Python module

Confirm that the command uses `.venv\Scripts\python.exe`, then reinstall the pinned environment:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r .\requirements-repro.txt
& .\.venv\Scripts\python.exe -m pip check
```

## 12. Current limitations and acceptance status

- `data/raw/` is not part of the Git clone; download `UNSW-NB15-raw-data.zip` and its `.sha256` sidecar from the [GitHub reproducibility-data Release](https://github.com/LongSei/SOC/releases/tag/v0.2.0-B-repro-data).
- `requirements-repro.txt` is a snapshot of the tested Windows/Python 3.13.14 environment; other operating systems and Python versions have not been validated by this guide.
- The latest full repository test run had one known LLM retrieval failure; see Section 8.
- The paired benchmark can complete with `release_acceptance: false`; this does not approve a production model, production threshold, or integrated SOC release.
- A clean-clone reproduction is complete only after the raw-data checks pass, the canonical dataset is regenerated, the paired benchmark finishes, and the output artifacts/checksums are verified.
