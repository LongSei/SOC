import numpy as np
import pandas as pd
import pytest

from ml.attack_category import (
    build_category_model, classification_metrics, top1_predictions,
    validation_cohort,
)


def test_validation_cohort_is_deterministic_and_binary():
    a = validation_cohort("unsw-v1-1-1")
    b = validation_cohort("unsw-v1-1-1")
    assert a == b
    assert a in {"V_A", "V_B"}


def test_validation_cohort_matches_frozen_sha256_mapping():
    import hashlib
    record_id = "sample-record"
    expected = "V_A" if int(hashlib.sha256(record_id.encode("utf-8")).hexdigest(), 16) % 2 == 0 else "V_B"
    assert validation_cohort(record_id) == expected


def test_validation_cohort_rejects_empty_id():
    with pytest.raises(ValueError):
        validation_cohort("")


def test_category_model_uses_balanced_multiclass_hgb_settings():
    model = build_category_model(seed=43, max_iter=120)
    assert model.random_state == 43
    assert model.max_iter == 120
    assert model.class_weight == "balanced"
    assert model.learning_rate == 0.1


def test_top1_predictions_return_raw_max_score():
    class FakeModel:
        classes_ = np.array(["Analysis", "Worms"])
        def predict_proba(self, matrix):
            return np.array([[0.2, 0.8], [0.7, 0.3]])
    labels, scores = top1_predictions(FakeModel(), pd.DataFrame(index=range(2)))
    assert labels.tolist() == ["Worms", "Analysis"]
    assert scores.tolist() == [0.8, 0.7]


def test_classification_metrics_include_rare_class_support_and_wilson():
    result = classification_metrics(
        ["Analysis", "Worms", "Worms"],
        ["Analysis", "Analysis", "Worms"],
        ["Analysis", "Worms", "Fuzzers"],
    )
    assert result["samples"] == 3
    assert result["accuracy"] == pytest.approx(2 / 3)
    assert result["per_category"][0]["support"] == 1
    assert result["per_category"][1]["support"] == 2
    assert result["per_category"][2]["support"] == 0
    assert result["per_category"][2]["recall"] is None
    assert result["per_category"][1]["recall_wilson_95"] is not None


def test_classification_metrics_reject_unknown_category():
    with pytest.raises(ValueError, match="Unknown category"):
        classification_metrics(["Unknown"], ["Unknown"], ["Analysis", "Worms"])


def _tier2_fixture(tmp_path, *, threshold=None, artifact_names=("model.joblib", "metadata.json"),
                   manifest_threshold="same", tier1_threshold=0.617296224162088):
    import hashlib
    import json
    from types import SimpleNamespace

    import joblib
    from sklearn.ensemble import HistGradientBoostingClassifier

    class IdentityPreprocessor:
        def transform(self, frame):
            return frame

    features = [f"feature_{index:02d}" for index in range(43)]
    rng = np.random.default_rng(17)
    matrix = pd.DataFrame(rng.normal(size=(120, 43)), columns=features)
    target = np.array(["Analysis", "Worms"] * 60)
    model = HistGradientBoostingClassifier(max_iter=5, random_state=42).fit(matrix, target)

    stage1_dir = tmp_path / "stage1"
    stage1_dir.mkdir(parents=True, exist_ok=True)
    (stage1_dir / "manifest.json").write_text("{\"tier1\":true}\n", encoding="utf-8")
    (stage1_dir / "preprocessor.joblib").write_bytes(b"frozen-stage1-preprocessor")
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    stage1 = SimpleNamespace(
        bundle_dir=stage1_dir,
        model_version="frozen-tier1-seed-42",
        preprocessing_version="frozen-preproc",
        feature_schema_version="unsw-nb15-v2.0.0-43f",
        event_schema_version="1.0.0",
        event_feature_columns=features,
        model_feature_columns=features,
        preprocessor=IdentityPreprocessor(),
        threshold=tier1_threshold,
        prediction={"status": "success", "binary_prediction": 1},
    )
    def fake_stage1_predict(payload):
        if payload.get("schema_version") != stage1.event_schema_version:
            return {"status": "error", "binary_prediction": None}
        raw = payload.get("features")
        if not isinstance(raw, dict) or set(raw) != set(features):
            return {"status": "error", "binary_prediction": None}
        return dict(stage1.prediction)
    stage1.predict = fake_stage1_predict

    bundle = tmp_path / "tier2"
    bundle.mkdir()
    joblib.dump(model, bundle / "model.joblib")
    metadata = {
        "model_version": "tier2-test-seed-42",
        "score_type": "uncalibrated_predict_proba",
        "categories": [str(x) for x in model.classes_],
        "feature_schema_version": stage1.feature_schema_version,
        "category_query_threshold": threshold,
    }
    (bundle / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    manifest = {
        "tier1_dependency": {
            "model_version": stage1.model_version,
            "manifest_sha256": digest(stage1_dir / "manifest.json"),
            "preprocessor_sha256": digest(stage1_dir / "preprocessor.joblib"),
            "threshold": tier1_threshold,
        },
        "model_feature_columns": features,
        "event_feature_columns": features,
        "category_query_threshold": threshold if manifest_threshold == "same" else manifest_threshold,
        "artifacts": {name: {"sha256": digest(bundle / name)} for name in artifact_names},
    }
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    event = {name: float(0.25) for name in features}
    return bundle, stage1, event


def test_attack_category_adapter_is_gated_and_defaults_to_abstain(tmp_path):
    from ml.attack_category import AttackCategoryAdapter

    bundle, stage1, event = _tier2_fixture(tmp_path, threshold=None)
    adapter = AttackCategoryAdapter(bundle, stage1)
    assert adapter.category_query_threshold is None

    # The actual Tier-1 result, not caller input, controls whether Tier-2 runs.
    stage1.prediction = {"status": "success", "binary_prediction": 0}
    not_flagged = adapter.predict(event)
    assert not_flagged["status"] == "not_run"
    assert not_flagged["attack_category"] is None
    assert not_flagged["query_eligible"] is False
    assert not_flagged["reason"] == "tier1_not_flagged"

    stage1.prediction = {"status": "success", "binary_prediction": 1}
    no_threshold = adapter.predict(event)
    assert no_threshold["status"] == "predicted"
    assert no_threshold["query_status"] == "abstained"
    assert no_threshold["query_eligible"] is False
    assert no_threshold["reason"] == "category_score_threshold_not_selected"
    with pytest.raises(ValueError, match="event schema mismatch"):
        adapter.predict({})


def test_attack_category_adapter_rejects_caller_supplied_threshold(tmp_path):
    from ml.attack_category import AttackCategoryAdapter

    bundle, stage1, event = _tier2_fixture(tmp_path, threshold=None)
    adapter = AttackCategoryAdapter(bundle, stage1)
    with pytest.raises(TypeError):
        adapter.predict(event, tier1_binary_prediction=1)


def test_attack_category_adapter_uses_threshold_frozen_in_bundle(tmp_path):
    from ml.attack_category import AttackCategoryAdapter

    bundle, stage1, event = _tier2_fixture(tmp_path / "low", threshold=0.0)
    accepted = AttackCategoryAdapter(bundle, stage1).predict(event)
    assert accepted["status"] == "predicted"
    assert accepted["attack_category"] in {"Analysis", "Worms"}
    assert accepted["query_eligible"] is True
    assert accepted["query_status"] == "eligible"

    bundle, stage1, event = _tier2_fixture(tmp_path / "high", threshold=1.0)
    adapter = AttackCategoryAdapter(bundle, stage1)
    blocked = adapter.predict(event)
    if blocked["attack_category_score"] < 1.0:
        assert blocked["query_eligible"] is False
        assert blocked["reason"] == "score_below_v_a_selected_threshold"


def test_attack_category_adapter_fails_closed_when_tier1_is_unscored(tmp_path):
    from ml.attack_category import AttackCategoryAdapter

    bundle, stage1, event = _tier2_fixture(tmp_path, threshold=0.0)
    adapter = AttackCategoryAdapter(bundle, stage1)
    stage1.prediction = {"status": "error", "binary_prediction": None}

    result = adapter.predict(event)
    assert result["status"] == "not_run"
    assert result["query_eligible"] is False
    assert result["reason"] == "tier1_unscored"


def test_attack_category_adapter_rejects_tier1_threshold_dependency_mismatch(tmp_path):
    from ml.attack_category import AttackCategoryAdapter

    bundle, stage1, _ = _tier2_fixture(tmp_path)
    stage1.threshold = 0.5
    with pytest.raises(ValueError, match="Tier-1 threshold differs"):
        AttackCategoryAdapter(bundle, stage1)


@pytest.mark.parametrize("threshold, manifest_threshold, message", [
    (1.5, "same", "finite number in"),
    (True, "same", "finite number in"),
    (0.5, None, "disagree"),
    (0.5, 0.6, "disagree"),
])
def test_attack_category_adapter_rejects_invalid_bundle_threshold(tmp_path, threshold, manifest_threshold, message):
    from ml.attack_category import AttackCategoryAdapter

    bundle, stage1, _ = _tier2_fixture(tmp_path, threshold=threshold, manifest_threshold=manifest_threshold)
    with pytest.raises(ValueError, match=message):
        AttackCategoryAdapter(bundle, stage1)


@pytest.mark.parametrize("artifact_names", [(), ("metadata.json",), ("model.joblib",)])
def test_attack_category_adapter_requires_checksums_for_model_and_metadata(tmp_path, artifact_names):
    from ml.attack_category import AttackCategoryAdapter

    bundle, stage1, _ = _tier2_fixture(tmp_path, artifact_names=artifact_names)
    with pytest.raises(ValueError, match="no sha256"):
        AttackCategoryAdapter(bundle, stage1)


def test_attack_category_adapter_rejects_tampered_model_before_loading(tmp_path, monkeypatch):
    import ml.attack_category as module

    bundle, stage1, _ = _tier2_fixture(tmp_path)
    with (bundle / "model.joblib").open("ab") as stream:
        stream.write(b"tampered")
    def refuse_load(*args, **kwargs):
        raise AssertionError("joblib.load must not run on an unverified artifact")
    monkeypatch.setattr(module.joblib, "load", refuse_load)
    with pytest.raises(ValueError, match="checksum mismatch: model.joblib"):
        module.AttackCategoryAdapter(bundle, stage1)



def test_run_experiment_trains_only_attack_rows_and_never_loads_test(tmp_path, monkeypatch):
    import hashlib
    import json
    from pathlib import Path
    from types import SimpleNamespace

    import joblib

    from ml import train_attack_category as trainer

    feature_columns = [f"feature_{index:02d}" for index in range(43)]
    rng = np.random.default_rng(23)

    def make_frame(n, prefix, attack_every=2):
        frame = pd.DataFrame(rng.normal(size=(n, 43)), columns=feature_columns)
        labels = np.array([1 if index % attack_every == 0 else 0 for index in range(n)], dtype=int)
        frame["feature_00"] = labels * 5.0 + rng.normal(0, 0.05, n)
        ids = pd.DataFrame({"record_id": [f"{prefix}-{index:04d}" for index in range(n)]})
        return frame, labels, ids

    train_x, train_y, train_ids = make_frame(180, "train")
    val_x, val_y, val_ids = make_frame(80, "validation")
    train_categories = np.full(len(train_y), "Normal", dtype=object)
    val_categories = np.full(len(val_y), "Normal", dtype=object)
    attack_names = ["Analysis", "Fuzzers", "Worms"]
    train_attack_positions = np.flatnonzero(train_y == 1)
    val_attack_positions = np.flatnonzero(val_y == 1)
    for ordinal, position in enumerate(train_attack_positions):
        train_categories[position] = attack_names[ordinal % len(attack_names)]
    for ordinal, position in enumerate(val_attack_positions):
        val_categories[position] = attack_names[ordinal % len(attack_names)]

    dataset_root = tmp_path / "dataset"
    dataset_root.mkdir()
    (dataset_root / "split_manifest.json").write_text(json.dumps({
        "dataset_version": "2.0.0", "feature_columns": feature_columns,
    }), encoding="utf-8")
    input_names = [
        "split_manifest.json", "train_features.csv", "train_ids.csv", "train_ground_truth.csv",
        "validation_features.csv", "validation_ids.csv", "validation_ground_truth.csv",
    ]
    for name in input_names:
        p = dataset_root / name
        if not p.exists():
            p.write_text("synthetic-test-placeholder\n", encoding="utf-8")
    pd.DataFrame({
        "record_id": train_ids.record_id,
        "label": train_y,
        "attack_cat": train_categories,
    }).to_csv(dataset_root / "train_ground_truth.csv", index=False)
    pd.DataFrame({
        "record_id": val_ids.record_id,
        "label": val_y,
        "attack_cat": val_categories,
    }).to_csv(dataset_root / "validation_ground_truth.csv", index=False)

    def synthetic_split_metadata(labels, categories, ids):
        label_counts = {str(int(value)): int((labels == value).sum()) for value in sorted(set(labels.tolist()))}
        category_counts = {
            str(value): int((categories == value).sum())
            for value in sorted(set(categories.tolist()))
        }
        id_digest = hashlib.sha256("\n".join(ids["record_id"].astype(str)).encode("utf-8")).hexdigest()
        return {
            "rows": int(len(labels)),
            "label_counts": label_counts,
            "attack_category_counts": category_counts,
            "id_order_sha256": id_digest,
        }

    six_csvs = [name for name in input_names if name != "split_manifest.json"]
    canonical_payload = {
        "dataset_version": "2.0.0",
        "feature_columns": feature_columns,
        "splits": {
            "train": synthetic_split_metadata(train_y, train_categories, train_ids),
            "validation": synthetic_split_metadata(val_y, val_categories, val_ids),
        },
        "artifacts": {
            name: {"sha256": trainer.normalized_sha256_file(dataset_root / name)}
            for name in six_csvs
        },
    }
    (dataset_root / "split_manifest.json").write_text(
        json.dumps(canonical_payload), encoding="utf-8"
    )
    canonical_manifest_path = tmp_path / "canonical_split_manifest.json"
    canonical_manifest_path.write_text(
        json.dumps(canonical_payload), encoding="utf-8"
    )
    monkeypatch.setattr(trainer, "CANONICAL_SPLIT_MANIFEST_PATH", canonical_manifest_path)
    monkeypatch.setattr(
        trainer, "CANONICAL_SPLIT_MANIFEST_SHA256",
        hashlib.sha256(canonical_manifest_path.read_bytes()).hexdigest(),
    )

    stage1_dir = tmp_path / "stage1"
    stage1_dir.mkdir()
    (stage1_dir / "manifest.json").write_text("{\"frozen\":true}\n", encoding="utf-8")
    (stage1_dir / "preprocessor.joblib").write_bytes(b"same-preprocessor")
    hashes = {
        name: hashlib.sha256((dataset_root / name).read_bytes()).hexdigest()
        for name in input_names
    }
    (stage1_dir / "training_receipt.json").write_text(json.dumps({
        "dataset_provenance": {"input_file_sha256": hashes},
    }), encoding="utf-8")

    class IdentityPreprocessor:
        def transform(self, frame):
            return frame

    class FakeStage1Adapter:
        def __init__(self, bundle_dir, threshold_override=None):
            assert threshold_override == 0.6
            self.bundle_dir = Path(bundle_dir)
            self.model_version = "v0.2.0-baseline-seed-42"
            self.preprocessing_version = "preproc-v0.2.0-paired-train-only"
            self.feature_schema_version = "unsw-nb15-v2.0.0-43f"
            self.event_feature_columns = feature_columns
            self.model_feature_columns = feature_columns
            self.preprocessor = IdentityPreprocessor()
        def predict_proba_df(self, frame):
            return pd.Series(np.where(frame["feature_00"].to_numpy() > 2.5, 0.9, 0.1), index=frame.index)

    def fake_load_split(_root, split, with_labels=False):
        assert split in {"train", "validation"}, "final test must never be opened"
        assert with_labels is True
        if split == "train":
            return train_x.copy(), pd.Series(train_y), train_ids.copy()
        return val_x.copy(), pd.Series(val_y), val_ids.copy()

    monkeypatch.setattr(trainer, "load_split", fake_load_split)
    monkeypatch.setattr(trainer, "PredictionAdapter", FakeStage1Adapter)
    run_dir = trainer.run_experiment(
        dataset_root, stage1_dir, tmp_path / "runs", seed=42,
        max_iter=5, tier1_threshold=0.6,
    )
    report = json.loads((run_dir / "validation-report.json").read_text(encoding="utf-8"))
    manifest = json.loads((run_dir / "bundle" / "manifest.json").read_text(encoding="utf-8"))
    receipt = json.loads((run_dir / "bundle" / "training_receipt.json").read_text(encoding="utf-8"))
    loaded_model = joblib.load(run_dir / "bundle" / "model.joblib")
    assert receipt["training_configuration"]["working_tree_status"] in {"clean", "dirty", "unknown"}
    assert isinstance(receipt["training_configuration"]["working_tree_changes"], list)
    assert report["final_test_accessed"] is False
    assert report["selective_threshold_selection"]["selected_threshold"] is None
    assert manifest["model_feature_count"] == 43
    assert "attack_cat" not in manifest["model_feature_columns"]
    assert "label" not in manifest["model_feature_columns"]
    assert set(loaded_model.classes_) == {"Analysis", "Fuzzers", "Worms"}
    assert report["cohorts"]["V_A"]["tier1_gated_metrics"]["tier1"]["samples"] > 0
    assert report["cohorts"]["V_B"]["threshold_selection"].startswith("V_B is confirmation only")
