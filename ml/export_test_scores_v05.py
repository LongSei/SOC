from pathlib import Path
import csv
import gc
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
import sklearn

# Add repository root to Python import path.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import sklearn

from ml.features import transform_for_model

ROOT = Path("data/processed/unsw-dataset-v2")
BUNDLE_ROOT = Path("ml/reports/v0.4.0-B-error-analysis-fixed/bundles")
REPORTS = Path("ml/reports")
OUTPUT = REPORTS / "v0.5.0-B-final-test-scores"
STAGING = REPORTS / ".v0.5.0-B-final-test-scores.staging"

PROTOCOL_COMMIT = "827f236564986bf3dc00fe0087aea4d2ab1f0c63"
PROTOCOL_PATH = "data/protocols/final-ml-tiered.v2.json"

EXPECTED_IDS = "832e28df45cc3588db3d1e11c1155f4fd7ec69da3ff8fe96c7b22388e8292e25"
EXPECTED_METADATA = "4baf17821cec13996893933b0f35c68acade47109a1e65831327733bb3bcdec2"
EXPECTED_SPLIT = "78773e43e613f64b27c9e4515326aa36f507f9fbe8946dde600f58d59f66b0c3"

SEEDS = (42, 43, 44)
ROLES = ("baseline", "candidate")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_lf(path):
    return sha256_bytes(Path(path).read_bytes().replace(b"\r\n", b"\n"))


def git_text(*args):
    return subprocess.check_output(
        ["git", *args], text=True
    ).strip()


def verify(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    verify(
        git_text("branch", "--show-current") == "v0.4/b-ml-model-policy",
        "Sai branch B-2"
    )
    commit = git_text("rev-parse", "HEAD")

    verify(not OUTPUT.exists(), f"Output already exists: {OUTPUT}")
    verify(not STAGING.exists(), f"Staging already exists: {STAGING}")

    protocol_bytes = subprocess.check_output([
        "git", "show", f"{PROTOCOL_COMMIT}:{PROTOCOL_PATH}"
    ])
    protocol = json.loads(protocol_bytes.decode("utf-8"))

    verify(protocol["status"] == "frozen", "Protocol is not frozen")
    verify(protocol["protocol_version"] == "soc-final-ml-tiered-v2",
           "Wrong protocol version")
    verify(set(map(str, protocol["seeds"])) == set(map(str, SEEDS)),
           "Protocol seeds mismatch")

    ids_path = ROOT / "test_ids.csv"
    metadata_path = ROOT / "test_metadata.csv"
    features_path = ROOT / "test_features.csv"
    canonical_manifest = Path(
        "data/reports/unsw-nb15-dataset-v2/split_manifest.json"
    )

    checks = [
        (ids_path, EXPECTED_IDS, "test_ids.csv"),
        (metadata_path, EXPECTED_METADATA, "test_metadata.csv"),
        (canonical_manifest, EXPECTED_SPLIT, "canonical split_manifest"),
    ]

    for path, expected, name in checks:
        verify(path.is_file(), f"Missing {name}")
        actual = sha256_lf(path)
        verify(actual == expected, f"Hash mismatch: {name}: {actual}")
        print(f"PASS {name} SHA256-LF")

    ids_df = pd.read_csv(
        ids_path, dtype={"record_id": "string"}, keep_default_na=False
    )
    verify("record_id" in ids_df.columns, "test_ids missing record_id")
    verify(len(ids_df) == 205942, "Unexpected test ID count")
    verify(ids_df["record_id"].is_unique, "Duplicate test record_id")
    verify((ids_df["record_id"] != "").all(), "Empty test record_id")

    metadata_ids = pd.read_csv(
        metadata_path,
        usecols=["record_id"],
        dtype={"record_id": "string"},
        keep_default_na=False,
    )["record_id"]

    verify(len(metadata_ids) == 205942, "Unexpected metadata row count")
    verify(set(metadata_ids) == set(ids_df["record_id"]),
           "Metadata IDs do not match test IDs")

    print("PASS IDs and metadata alignment")

    # Chỉ đọc test_features, test_ids và test_metadata.
    # Không mở test_ground_truth hoặc bất kỳ file nhãn Test nào.
    X = pd.read_csv(features_path, low_memory=False)
    ids = ids_df["record_id"].tolist()

    verify(len(X) == len(ids) == 205942, "Features/IDs row count mismatch")
    verify(len(X.columns) == 43, "Expected exactly 43 features")
    verify(not X.columns.duplicated().any(), "Duplicate feature columns")

    print("PASS test feature shape:", X.shape)

    script_hash = sha256_file(Path(__file__))
    protocol_hash = sha256_bytes(protocol_bytes)
    protocol_split_hash = protocol["split_manifest_sha256"]

    verify(protocol_split_hash == EXPECTED_SPLIT,
           "Protocol/canonical manifest mismatch")

    STAGING.mkdir(parents=True)

    bundle_records = {}
    output_records = []

    try:
        for role in ROLES:
            for seed in SEEDS:
                key = f"{role}-seed-{seed}"
                folder = BUNDLE_ROOT / role / f"seed-{seed}"

                manifest_path = folder / "manifest.json"
                model_path = folder / "model.joblib"
                prep_path = folder / "preprocessor.joblib"

                verify(manifest_path.is_file(), f"Missing {key} manifest")
                verify(model_path.is_file(), f"Missing {key} model")
                verify(prep_path.is_file(), f"Missing {key} preprocessor")

                bundle_manifest = json.loads(
                    manifest_path.read_text(encoding="utf-8")
                )

                verify(bundle_manifest.get("seed") == seed,
                       f"{key}: seed mismatch")
                verify(bundle_manifest.get("artifact_role") == role,
                       f"{key}: role mismatch")

                artifact_hashes = {}
                for name in (
                    "model.joblib",
                    "preprocessor.joblib",
                    "metadata.json",
                    "training_receipt.json",
                ):
                    path = folder / name
                    verify(path.is_file(), f"{key}: missing {name}")

                    actual = sha256_file(path)
                    expected = bundle_manifest["artifacts"][name]["sha256"]
                    verify(actual == expected, f"{key}: {name} hash mismatch")
                    artifact_hashes[name] = actual

                model = joblib.load(model_path)
                prep = joblib.load(prep_path)

                expected_features = list(model.feature_names_in_)
                verify(expected_features == list(X.columns),
                       f"{key}: test feature order differs from model")
                verify(model.n_features_in_ == 43,
                       f"{key}: model feature count mismatch")

                classes = list(model.classes_)
                verify(1 in classes, f"{key}: positive class 1 missing")
                positive_index = classes.index(1)

                # Verify the model's fitted categorical encoder handles
                # unseen values using the frozen training-time mapping.
                encoder = model._preprocessor.named_transformers_["encoder"]
                verify(
                    encoder.handle_unknown == "use_encoded_value",
                    f"{key}: unexpected encoder unknown-category policy"
                )
                verify(
                    isinstance(encoder.unknown_value, float)
                    and np.isnan(encoder.unknown_value),
                    f"{key}: unexpected unknown category value"
                )

                Xt = transform_for_model(
                    prep, X.copy(), expected_features
                )
                verify(list(Xt.columns) == expected_features,
                       f"{key}: transformed feature order mismatch")
                verify(Xt.shape == (205942, 43),
                       f"{key}: transformed shape mismatch")

                scores = np.asarray(
                    model.predict_proba(Xt)[:, positive_index],
                    dtype=np.float64,
                )

                verify(len(scores) == 205942, f"{key}: score count mismatch")
                verify(np.isfinite(scores).all(), f"{key}: non-finite score")
                verify(
                    ((scores >= 0) & (scores <= 1)).all(),
                    f"{key}: score outside [0,1]"
                )

                filename = f"test-scores-{role}-seed-{seed}.csv"
                out_path = STAGING / filename

                with out_path.open(
                    "w", encoding="utf-8", newline=""
                ) as f:
                    writer = csv.writer(f, lineterminator="\n")
                    writer.writerow(["record_id", "score"])
                    for record_id, score in zip(ids, scores):
                        writer.writerow([record_id, repr(float(score))])

                output_hash = sha256_file(out_path)

                output_records.append({
                    "file": filename,
                    "role": role,
                    "seed": seed,
                    "rows": len(scores),
                    "columns": ["record_id", "score"],
                    "sha256": output_hash,
                })

                bundle_records[key] = {
                    "bundle_manifest_sha256": sha256_file(manifest_path),
                    "artifacts": artifact_hashes,
                }

                print(f"PASS exported {filename}: 205942 rows")
                print(f"  score SHA256: {output_hash}")

                del Xt, scores, model, prep
                gc.collect()

        verify(len(output_records) == 6, "Did not produce six score files")

        export_manifest = {
            "format_version": 1,
            "status": "scores_exported_awaiting_A_evaluation",
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "purpose": "Final ML score-only export; no Test labels accessed",
            "repository_commit_before_export": commit,
            "export_script_sha256": script_hash,
            "python_version": sys.version,
            "pandas_version": pd.__version__,
            "numpy_version": np.__version__,
            "scikit_learn_version": sklearn.__version__,
            "protocol": {
                "source_commit": PROTOCOL_COMMIT,
                "protocol_version": protocol["protocol_version"],
                "sha256": protocol_hash,
                "status": protocol["status"],
                "t_R": protocol["t_R"],
                "t_H": protocol["t_H"],
                "seeds": protocol["seeds"],
                "K": protocol["review_budget"]["K"],
                "sensitivity": protocol["review_budget"]["sensitivity"],
            },
            "dataset": {
                "version": protocol["dataset_version"] if "dataset_version" in protocol else "2.0.0",
                "rows": 205942,
                "test_features_sha256_raw": sha256_file(features_path),
                "test_ids_sha256_lf": sha256_lf(ids_path),
                "test_metadata_sha256_lf": sha256_lf(metadata_path),
                "canonical_split_manifest_sha256_lf": sha256_lf(canonical_manifest),
            },
            "score_semantics": "uncalibrated class-1 predict_proba; no threshold applied",
            "labels_accessed": False,
            "bundles": bundle_records,
            "outputs": output_records,
        }

        manifest_out = STAGING / "export-manifest.json"
        manifest_out.write_text(
            json.dumps(export_manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )

        STAGING.rename(OUTPUT)

    except Exception:
        shutil.rmtree(STAGING, ignore_errors=True)
        raise

    print("\n===== EXPORT COMPLETE =====")
    print("OUTPUT:", OUTPUT)
    print("FILES:", len(output_records))
    print("ROWS PER FILE: 205942")
    print("LABELS ACCESSED: False")
    print("MANIFEST:", OUTPUT / "export-manifest.json")
    print("No evaluation metrics were calculated.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("\nSTOP:", repr(exc), file=sys.stderr)
        sys.exit(1)
