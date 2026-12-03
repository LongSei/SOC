import hashlib
import json
from copy import deepcopy
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import HistGradientBoostingClassifier

from ml.adapter import PredictionAdapter
from ml.benchmark import measure_inference
from ml.features import transform_for_model
from ml.preprocess import Preprocessor
from ml.schema import validate_feature_columns, feature_schema_sha256


ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "data/reports/unsw-nb15-dataset-v2/split_manifest.json"


def canonical_columns():
    manifest = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return validate_feature_columns(manifest["feature_columns"])


def make_training_data(columns, n=96):
    rng = np.random.default_rng(2026)
    frame = pd.DataFrame(index=range(n))

    for col in columns:
        if col == "proto":
            frame[col] = rng.choice(["tcp", "udp", "icmp"], n)
        elif col == "state":
            frame[col] = rng.choice(["FIN", "CON", "INT"], n)
        elif col == "service":
            frame[col] = rng.choice(["http", "dns", "-"], n)
        elif col == "sport":
            frame[col] = rng.integers(1, 65536, n)
        elif col == "dsport":
            frame[col] = rng.integers(1, 65536, n)
        else:
            frame[col] = rng.normal(size=n)

    labels = (np.arange(n) % 2).astype(int)
    frame["sbytes"] = frame["sbytes"] + labels * 8.0

    return frame.loc[:, columns], labels


def write_fixture_bundle(bundle_dir, model, preprocessor, columns):
    bundle_dir.mkdir(parents=True)

    model_version = "v0.3.0-fixture-43f"
    preprocessing_version = "preproc-v0.3.0-fixture-43f"

    joblib.dump(model, bundle_dir / "model.joblib")
    joblib.dump(preprocessor, bundle_dir / "preprocessor.joblib")

    metadata = {
        "model_version": model_version,
        "preprocessing_version": preprocessing_version,
        "event_schema_version": "1.0.0",
        "feature_schema_version": "unsw-nb15-v2.0.0-43f",
        "event_feature_columns": columns,
        "model_feature_columns": columns,
        "algorithm": "HistGradientBoostingClassifier",
        "threshold": None,
        "threshold_selection_status": "blocked_DEC04",
        "score_type": "uncalibrated_predict_proba",
    }

    metadata_path = bundle_dir / "metadata.json"
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    artifact_hashes = {}
    for name in ("model.joblib", "preprocessor.joblib", "metadata.json"):
        artifact_hashes[name] = {
            "sha256": hashlib.sha256(
                (bundle_dir / name).read_bytes()
            ).hexdigest()
        }

    manifest = {
        "manifest_format_version": 1,
        "milestone": "v0.3.0-B",
        "dataset_version": "2.0.0",
        "model_version": model_version,
        "preprocessing_version": preprocessing_version,
        "event_schema_version": "1.0.0",
        "feature_schema_version": "unsw-nb15-v2.0.0-43f",
        "event_feature_count": 43,
        "model_feature_count": 43,
        "event_feature_columns": columns,
        "model_feature_columns": columns,
        "prediction_contract_version": "1.0.0",
        "score_type": "uncalibrated_predict_proba",
        "compatibility": {
            "model_feature_schema_sha256": feature_schema_sha256(
                columns, columns
            ),
            "runtime_usable": True,
        },
        "artifacts": artifact_hashes,
    }

    (bundle_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


@pytest.fixture
def bundle_43(tmp_path):
    columns = canonical_columns()
    assert len(columns) == 43

    train_x, train_y = make_training_data(columns)

    preprocessor = Preprocessor(
        forbidden_columns=Preprocessor.EVENT_43_FORBIDDEN_COLUMNS
    )
    preprocessor.fit(train_x)

    train_clean = transform_for_model(preprocessor, train_x, columns)

    model = HistGradientBoostingClassifier(
        max_iter=12,
        max_leaf_nodes=7,
        random_state=42,
    )
    model.fit(train_clean, train_y)

    bundle_dir = tmp_path / "bundle-43"
    write_fixture_bundle(bundle_dir, model, preprocessor, columns)

    return bundle_dir, train_x, columns


def make_probe_frame(train_x):
    probe = train_x.iloc[[0, 1, 2]].copy().reset_index(drop=True)

    # Category chưa xuất hiện trong Train.
    probe.loc[0, "proto"] = "gre"
    probe.loc[1, "state"] = "UNSEEN_STATE"

    # Giá trị '-' phải được giữ nguyên, không coi là missing.
    probe.loc[1, "service"] = "-"

    # Giá trị numeric thiếu phải được xử lý bằng thống kê học từ Train.
    probe.loc[2, "sbytes"] = np.nan

    return probe


def test_v030_43_feature_bundle_batch_serving_equivalence(bundle_43):
    bundle_dir, train_x, columns = bundle_43
    adapter = PredictionAdapter(
        bundle_dir=bundle_dir,
        threshold_override=0.5,
    )

    probe = make_probe_frame(train_x)
    before = probe.copy(deep=True)

    batch_scores = adapter.predict_proba_df(probe).to_numpy()
    batch_predictions = adapter.predict_df(probe).to_numpy()

    transformed_probe = transform_for_model(
        adapter.preprocessor, probe, columns
    )
    assert (
        transformed_probe.loc[2, "sbytes"]
        == adapter.preprocessor.fill_values["sbytes"]
    )

    results = []
    for index, event_features in enumerate(probe.to_dict(orient="records")):
        result = adapter.predict({
            "run_id": "v030-fixture-run",
            "event_id": f"v030-fixture-{index}",
            "schema_version": "1.0.0",
            "features": event_features,
        })
        results.append(result)

        assert result["status"] == "success", result
        assert result["error_code"] is None
        assert result["feature_schema_version"] == "unsw-nb15-v2.0.0-43f"
        assert result["model_version"] == "v0.3.0-fixture-43f"
        assert result["binary_prediction"] in (0, 1)

    serving_scores = np.array([item["score"] for item in results])
    serving_predictions = np.array(
        [item["binary_prediction"] for item in results]
    )

    np.testing.assert_allclose(
        serving_scores,
        batch_scores.astype(float),
        rtol=0.0,
        atol=1e-15,
    )
    assert any(
        float(value) != round(float(value), 4)
        for value in batch_scores
    )
    np.testing.assert_array_equal(
        batch_predictions, serving_predictions
    )

    assert list(probe.columns) == columns
    pd.testing.assert_frame_equal(probe, before)


def test_v030_43_feature_bundle_rejects_malformed_numeric_values(bundle_43):
    _, train_x, columns = bundle_43
    preprocessor = Preprocessor(
        forbidden_columns=Preprocessor.EVENT_43_FORBIDDEN_COLUMNS
    ).fit(train_x)

    malformed = train_x.iloc[[0]].copy()
    malformed["sbytes"] = malformed["sbytes"].astype(object)
    malformed.iloc[0, malformed.columns.get_loc("sbytes")] = "not-a-number"

    with pytest.raises(ValueError, match="Invalid non-numeric values"):
        transform_for_model(preprocessor, malformed, columns)


def test_v030_43_feature_bundle_rejects_schema_mismatch(bundle_43):
    bundle_dir, train_x, _ = bundle_43
    adapter = PredictionAdapter(
        bundle_dir=bundle_dir,
        threshold_override=0.5,
    )

    event = {
        "run_id": "mismatch-run",
        "event_id": "mismatch-event",
        "schema_version": "999.0.0",
        "features": train_x.iloc[0].to_dict(),
    }

    result = adapter.predict(event)

    assert result["status"] == "error"
    assert result["error_code"] == "VERSION_MISMATCH"
    assert result["score"] is None
    assert result["binary_prediction"] is None


def test_v030_43_feature_bundle_requires_explicit_threshold(bundle_43):
    bundle_dir, train_x, _ = bundle_43
    adapter = PredictionAdapter(bundle_dir=bundle_dir)

    event = {
        "run_id": "no-threshold-run",
        "event_id": "no-threshold-event",
        "schema_version": "1.0.0",
        "features": train_x.iloc[0].to_dict(),
    }

    result = adapter.predict(event)

    assert result["status"] == "error"
    assert result["error_code"] == "THRESHOLD_NOT_CONFIGURED"
    assert result["score"] is None
    assert result["binary_prediction"] is None


def test_v030_43_feature_latency_measurement(bundle_43):
    bundle_dir, train_x, _ = bundle_43
    adapter = PredictionAdapter(
        bundle_dir=bundle_dir,
        threshold_override=0.5,
    )

    probe = make_probe_frame(train_x)
    events = [
        {
            "run_id": "v030-latency-run",
            "event_id": f"latency-{index}",
            "schema_version": "1.0.0",
            "features": row,
        }
        for index, row in enumerate(probe.to_dict(orient="records"))
    ]

    report = measure_inference(adapter, events, repeats=100)

    assert report["measured_events"] == 100
    assert report["successful_events"] == 100
    assert report["failed_events"] == 0
    assert report["distinct_fixture_events"] == 3
    assert 0 <= report["mean_ms"] <= report["max_ms"]
    assert 0 <= report["p50_ms"] <= report["p95_ms"] <= report["max_ms"]
    assert report["latency_target_ms"] is None


def test_v030_43_feature_ports_follow_A_protocol():
    columns = canonical_columns()
    frame = pd.DataFrame({name: [1] * 6 for name in columns})

    frame["proto"] = ["tcp", "udp", "icmp", "tcp", "udp", "esp"]
    frame["state"] = ["FIN"] * 6
    frame["service"] = ["http", "-", "dns", "-", "http", "dns"]

    frame["sport"] = ["0x50", "-", "65535", "65536", "invalid", None]
    frame["dsport"] = ["0X1BB", 443, "-", "70000", "invalid", None]

    preprocessor = Preprocessor(
        forbidden_columns=Preprocessor.EVENT_43_FORBIDDEN_COLUMNS
    )
    preprocessor.fit(frame)
    clean = transform_for_model(preprocessor, frame, columns)

    assert clean["sport"].tolist() == [80, -1, 65535, -1, -1, -1]
    assert clean["dsport"].tolist() == [443, 443, -1, -1, -1, -1]
    assert str(clean["service"].iloc[1]) == "-"
    assert str(clean["proto"].iloc[2]) == "icmp"


def test_v030_43_bundle_derives_schema_version_from_dataset(tmp_path):
    import hashlib

    columns = canonical_columns()
    train_x, train_y = make_training_data(columns)
    preprocessor = Preprocessor(
        forbidden_columns=Preprocessor.EVENT_43_FORBIDDEN_COLUMNS
    ).fit(train_x)

    clean = transform_for_model(preprocessor, train_x, columns)
    model = HistGradientBoostingClassifier(
        max_iter=5, max_leaf_nodes=5, random_state=42
    ).fit(clean, train_y)

    bundle_dir = tmp_path / "schema-version-bundle"

    try:
        write_fixture_bundle(bundle_dir, model, preprocessor, columns)

        metadata_path = bundle_dir / "metadata.json"
        manifest_path = bundle_dir / "manifest.json"

        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        metadata.pop("feature_schema_version", None)
        manifest.pop("feature_schema_version", None)

        metadata_path.write_text(
            json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
        )
        manifest["artifacts"]["metadata.json"]["sha256"] = hashlib.sha256(
            metadata_path.read_bytes()
        ).hexdigest()

        manifest_path.write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )

        adapter = PredictionAdapter(
            bundle_dir=bundle_dir,
            threshold_override=0.5,
        )

        assert adapter.feature_schema_version == "unsw-nb15-v2.0.0-43f"
    finally:
        import shutil
        shutil.rmtree(bundle_dir, ignore_errors=True)


def test_v030_43_bundle_rejects_feature_schema_hash_mismatch(bundle_43):
    bundle_dir, _, _ = bundle_43
    manifest_path = bundle_dir / "manifest.json"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["compatibility"]["model_feature_schema_sha256"] = "0" * 64
    manifest_path.write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="schema checksum mismatch"):
        PredictionAdapter(
            bundle_dir=bundle_dir,
            threshold_override=0.5,
        )
