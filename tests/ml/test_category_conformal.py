import hashlib
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from ml.category_conformal import (
    acceptance, class_scores, config_key, conformal_quantile, evaluate_sets,
    prediction_sets, true_class_scores, validate_conformal_config,
)

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "ml/experiments/v1.0.0-B-tier2-conformal.prereg.json"
FEATURES = [f"feature_{index:02d}" for index in range(43)]


def test_conformal_quantile_uses_finite_sample_rank():
    scores = np.arange(1, 20, dtype=float)  # n = 19
    assert conformal_quantile(scores, 0.1) == 18.0  # k = ceil(20 * 0.9) = 18
    assert conformal_quantile(scores, 0.2) == 16.0  # k = ceil(20 * 0.8) = 16
    assert conformal_quantile(np.arange(9, dtype=float), 0.1) == 8.0  # k = 9 = n
    assert math.isinf(conformal_quantile(np.arange(5, dtype=float), 0.1))  # k = 6 > n


@pytest.mark.parametrize("alpha", [0, 1, -0.1, True])
def test_conformal_quantile_rejects_bad_alpha(alpha):
    with pytest.raises(ValueError):
        conformal_quantile(np.arange(10, dtype=float), alpha)


def test_lac_and_aps_scores_match_definitions():
    probs = np.array([[0.5, 0.3, 0.2], [0.4, 0.4, 0.2]])
    np.testing.assert_allclose(class_scores(probs, "LAC"), 1 - probs)
    np.testing.assert_allclose(class_scores(probs, "APS"), [[0.5, 0.8, 1.0], [0.4, 0.4, 1.0]])
    np.testing.assert_allclose(true_class_scores(probs, np.array([1, 2]), "APS"), [0.8, 1.0])
    sets = prediction_sets(probs, "APS", 0.8)
    assert sets.tolist() == [[True, True, False], [True, True, False]]  # tie kept together
    assert prediction_sets(probs, "LAC", 0.6).tolist() == [[True, False, False], [True, True, False]]


def test_unknown_method_and_bad_probabilities_are_rejected():
    with pytest.raises(ValueError, match="Unknown conformal method"):
        class_scores(np.array([[0.5, 0.5]]), "RAPS")
    with pytest.raises(ValueError):
        class_scores(np.array([[0.5, np.nan]]), "LAC")
    with pytest.raises(ValueError):
        class_scores(np.array([0.5, 0.5]), "LAC")


@pytest.mark.parametrize("method", ["LAC", "APS"])
@pytest.mark.parametrize("alpha", [0.1, 0.2])
def test_split_conformal_reaches_marginal_coverage_on_exchangeable_data(method, alpha):
    rng = np.random.default_rng(7)
    probs = rng.dirichlet(np.ones(5) * 0.7, size=6000)
    labels = np.array([rng.choice(5, p=row) for row in probs])
    cal, test = slice(0, 3000), slice(3000, None)
    q_hat = conformal_quantile(true_class_scores(probs[cal], labels[cal], method), alpha)
    sets = prediction_sets(probs[test], method, q_hat)
    coverage = sets[np.arange(3000), labels[test]].mean()
    assert coverage >= 1 - alpha - 0.025
    assert sets.sum(axis=1).mean() < 5


def test_evaluate_sets_reports_rates_per_category_and_acceptance():
    classes = ["A", "B", "C"]
    sets = np.array([
        [True, False, False],   # covered singleton
        [True, True, False],    # covered, size 2
        [False, False, False],  # empty, abstain
        [True, True, True],     # size 3 answered with max 3
        [False, True, False],   # miss
    ])
    labels = np.array([0, 1, 2, 2, 0])
    result = evaluate_sets(sets, labels, classes, alpha=0.2, max_answer_set_size=2,
                           top1_index=np.array([0, 0, 0, 2, 1]))
    assert result["samples"] == 5
    assert result["covered"] == 3
    assert result["coverage"] == pytest.approx(0.6)
    assert result["empty_count"] == 1
    assert result["too_large_count"] == 1
    assert result["abstain_rate"] == pytest.approx(0.4)
    assert result["singleton_rate"] == pytest.approx(0.4)
    assert result["singleton_accuracy"] == pytest.approx(0.5)
    assert result["top1_accuracy_same_population"] == pytest.approx(0.4)
    assert result["set_size_histogram"] == {"0": 1, "1": 2, "2": 1, "3": 1}
    per = {row["attack_category"]: row for row in result["per_category"]}
    assert per["C"]["support"] == 2 and per["C"]["coverage"] == pytest.approx(0.5)
    decision = acceptance(result, n_classes=3)
    assert decision["A2_set_size"]["limit"] == 1.5
    assert decision["accepted"] is False


def _conformal_doc(classes, model_sha, **overrides):
    doc = {
        "format_version": 1,
        "categories": classes,
        "model_sha256": model_sha,
        "tier1_dependency": {"model_version": "t1"},
        "max_answer_set_size": 2,
        "configs": {
            config_key("LAC", 0.1): {"method": "LAC", "alpha": 0.1, "q_hat": 0.6},
            config_key("APS", 0.2): {"method": "APS", "alpha": 0.2, "q_hat": 0.9},
        },
        "selected": "LAC@alpha=0.1",
    }
    doc.update(overrides)
    return doc


def test_validate_conformal_config_accepts_and_selects():
    selected = validate_conformal_config(
        _conformal_doc(["A", "B"], "abc"), classes=["A", "B"], model_sha256="abc",
        tier1_dependency={"model_version": "t1"},
    )
    assert selected["method"] == "LAC" and selected["q_hat"] == 0.6
    assert selected["max_answer_set_size"] == 2
    assert validate_conformal_config(
        _conformal_doc(["A", "B"], "abc", selected=None), classes=["A", "B"], model_sha256="abc",
    ) is None


@pytest.mark.parametrize("overrides, kwargs, message", [
    ({}, {"classes": ["B", "A"]}, "categories"),
    ({}, {"model_sha256": "other"}, "different model"),
    ({}, {"tier1_dependency": {"model_version": "t2"}}, "Tier-1"),
    ({"selected": "APS@alpha=0.1"}, {}, "not listed"),
    ({"max_answer_set_size": 0}, {}, "max_answer_set_size"),
    ({"format_version": 2}, {}, "format"),
    ({"configs": {"LAC@alpha=0.2": {"method": "LAC", "alpha": 0.1, "q_hat": 0.5}}}, {}, "does not match"),
    ({"configs": {"LAC@alpha=0.1": {"method": "LAC", "alpha": 0.1, "q_hat": float("inf")}}}, {}, "q_hat"),
    ({"configs": {"LAC@alpha=0.1": {"method": "LAC", "alpha": 0.1, "q_hat": 1.5}}}, {}, "q_hat"),
])
def test_validate_conformal_config_rejects_inconsistent_artifacts(overrides, kwargs, message):
    args = {"classes": ["A", "B"], "model_sha256": "abc", "tier1_dependency": {"model_version": "t1"}}
    args.update(kwargs)
    with pytest.raises(ValueError, match=message):
        validate_conformal_config(_conformal_doc(["A", "B"], "abc", **overrides), **args)


def test_protocol_declares_methods_alphas_and_acceptance():
    protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    assert protocol["methods"]["alphas"] == [0.1, 0.2]
    assert {"LAC", "APS"} <= set(protocol["methods"])
    assert protocol["data"]["calibration_cohort"] == "V_A"
    assert protocol["data"]["evaluation_cohort"] == "V_B"
    assert protocol["data"]["final_test_accessed"] is False
    assert protocol["abstention_rule"]["max_answer_set_size"] == 3


# --- adapter and fit script on synthetic data -------------------------------------------------

def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class _IdentityPreprocessor:
    def transform(self, frame):
        return frame


def _stage1(tmp_path):
    stage1_dir = tmp_path / "stage1"
    stage1_dir.mkdir(parents=True, exist_ok=True)
    (stage1_dir / "manifest.json").write_text("{\"tier1\":true}\n", encoding="utf-8")
    (stage1_dir / "preprocessor.joblib").write_bytes(b"frozen-stage1-preprocessor")

    class FakeStage1:
        def __init__(self, bundle_dir=stage1_dir, threshold_override=0.5):
            self.bundle_dir = Path(bundle_dir)
            self.threshold = threshold_override
            self.model_version = "frozen-tier1-seed-42"
            self.preprocessing_version = "frozen-preproc"
            self.feature_schema_version = "unsw-nb15-v2.0.0-43f"
            self.event_feature_columns = FEATURES
            self.model_feature_columns = FEATURES
            self.preprocessor = _IdentityPreprocessor()

        def predict_proba_df(self, frame):
            return pd.Series(np.where(frame["feature_42"].to_numpy() > 0, 0.9, 0.1), index=frame.index)

    return stage1_dir, FakeStage1


def _synthetic(n, seed):
    rng = np.random.default_rng(seed)
    classes = np.array(["Analysis", "DoS", "Exploits"])
    labels = rng.integers(0, 3, size=n)
    matrix = pd.DataFrame(rng.normal(size=(n, 43)), columns=FEATURES)
    # Overlapping class signal so that some sets need more than one category.
    matrix["feature_00"] = labels * 0.8 + rng.normal(0, 0.6, n)
    matrix["feature_42"] = 1.0
    return matrix, classes[labels]


def _tier2_bundle(tmp_path, stage1_dir, threshold=0.5):
    import joblib
    from sklearn.ensemble import HistGradientBoostingClassifier

    matrix, target = _synthetic(900, 3)
    model = HistGradientBoostingClassifier(max_iter=20, random_state=42).fit(matrix, target)
    bundle = tmp_path / "tier2"
    bundle.mkdir()
    joblib.dump(model, bundle / "model.joblib")
    metadata = {
        "model_version": "tier2-test-seed-42",
        "score_type": "uncalibrated_predict_proba",
        "categories": [str(x) for x in model.classes_],
        "feature_schema_version": "unsw-nb15-v2.0.0-43f",
        "category_query_threshold": None,
    }
    (bundle / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    dependency = {
        "model_version": "frozen-tier1-seed-42",
        "manifest_sha256": _digest(stage1_dir / "manifest.json"),
        "preprocessor_sha256": _digest(stage1_dir / "preprocessor.joblib"),
        "threshold": threshold,
    }
    manifest = {
        "tier1_dependency": dependency,
        "model_feature_columns": FEATURES,
        "event_feature_columns": FEATURES,
        "category_query_threshold": None,
        "artifacts": {name: {"sha256": _digest(bundle / name)} for name in ("model.joblib", "metadata.json")},
    }
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return bundle, manifest


def _add_conformal(bundle, manifest, doc):
    (bundle / "conformal.json").write_text(json.dumps(doc), encoding="utf-8")
    manifest = dict(manifest)
    manifest["artifacts"] = dict(manifest["artifacts"], **{"conformal.json": {"sha256": _digest(bundle / "conformal.json")}})
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_predict_set_is_opt_in_and_predict_is_unchanged(tmp_path):
    from ml.attack_category import AttackCategoryAdapter

    stage1_dir, FakeStage1 = _stage1(tmp_path)
    bundle, manifest = _tier2_bundle(tmp_path, stage1_dir)
    adapter = AttackCategoryAdapter(bundle, FakeStage1())
    event = {name: 0.1 for name in FEATURES}
    assert adapter.conformal is None
    before = adapter.predict(event, tier1_binary_prediction=1)
    assert before["status"] == "predicted" and before["query_status"] == "abstained"
    out = adapter.predict_set(event, tier1_binary_prediction=1)
    assert out["status"] == "not_configured" and out["reason"] == "no_conformal_artifact"
    assert out["category_set"] is None and out["query_eligible"] is False

    classes = adapter.classes
    doc = {
        "format_version": 1, "categories": classes,
        "model_sha256": manifest["artifacts"]["model.joblib"]["sha256"],
        "tier1_dependency": manifest["tier1_dependency"], "max_answer_set_size": 2,
        "configs": {"LAC@alpha=0.1": {"method": "LAC", "alpha": 0.1, "q_hat": 1.0},
                    "LAC@alpha=0.2": {"method": "LAC", "alpha": 0.2, "q_hat": 0.0}},
        "selected": "LAC@alpha=0.1",
    }
    _add_conformal(bundle, manifest, doc)
    adapter = AttackCategoryAdapter(bundle, FakeStage1())
    assert adapter.predict(event, tier1_binary_prediction=1) == before
    full = adapter.predict_set(event, tier1_binary_prediction=1)
    assert full["status"] == "abstained" and full["reason"] == "set_too_large"
    assert sorted(full["category_set"]) == sorted(classes) and full["set_size"] == 3
    assert full["conformal_config"] == "LAC@alpha=0.1"
    assert full["target_coverage"] == pytest.approx(0.9)
    assert full["query_eligible"] is False
    assert adapter.predict_set(event, tier1_binary_prediction=0)["status"] == "not_run"
    assert adapter.predict_set(event, tier1_binary_prediction=None)["reason"] == "tier1_unscored"
    with pytest.raises(TypeError):
        adapter.predict_set(event, tier1_binary_prediction=1, alpha=0.5)

    doc["selected"] = "LAC@alpha=0.2"
    _add_conformal(bundle, manifest, doc)
    empty = AttackCategoryAdapter(bundle, FakeStage1()).predict_set(event, tier1_binary_prediction=1)
    assert empty["status"] == "abstained" and empty["reason"] == "empty_set" and empty["set_size"] == 0

    doc["selected"] = None
    _add_conformal(bundle, manifest, doc)
    unselected = AttackCategoryAdapter(bundle, FakeStage1()).predict_set(event, tier1_binary_prediction=1)
    assert unselected["status"] == "not_configured"
    assert unselected["reason"] == "conformal_config_not_selected"


def test_adapter_rejects_conformal_artifact_for_other_model_or_tampered(tmp_path):
    from ml.attack_category import AttackCategoryAdapter

    stage1_dir, FakeStage1 = _stage1(tmp_path)
    bundle, manifest = _tier2_bundle(tmp_path, stage1_dir)
    classes = sorted(["Analysis", "DoS", "Exploits"])
    doc = {"format_version": 1, "categories": classes, "model_sha256": "0" * 64,
           "tier1_dependency": manifest["tier1_dependency"], "max_answer_set_size": 3,
           "configs": {"LAC@alpha=0.1": {"method": "LAC", "alpha": 0.1, "q_hat": 0.5}},
           "selected": "LAC@alpha=0.1"}
    _add_conformal(bundle, manifest, doc)
    with pytest.raises(ValueError, match="different model"):
        AttackCategoryAdapter(bundle, FakeStage1())

    doc["model_sha256"] = manifest["artifacts"]["model.joblib"]["sha256"]
    _add_conformal(bundle, manifest, doc)
    AttackCategoryAdapter(bundle, FakeStage1())
    (bundle / "conformal.json").write_text(json.dumps(dict(doc, selected=None)), encoding="utf-8")
    with pytest.raises(ValueError, match="checksum mismatch: conformal.json"):
        AttackCategoryAdapter(bundle, FakeStage1())


def test_fit_category_conformal_end_to_end_on_synthetic_validation(tmp_path, monkeypatch):
    from ml import fit_category_conformal as fitter
    from ml.attack_category import AttackCategoryAdapter, validation_cohort

    stage1_dir, FakeStage1 = _stage1(tmp_path)
    bundle, manifest = _tier2_bundle(tmp_path, stage1_dir)
    original_manifest_bytes = (bundle / "manifest.json").read_bytes()

    n = 1500
    X_val, categories = _synthetic(n, 11)
    labels = np.ones(n, dtype=int)
    labels[::5] = 0
    categories = np.where(labels == 1, categories, "Normal")
    X_val.loc[labels == 0, "feature_42"] = np.where(np.arange((labels == 0).sum()) % 2 == 0, 1.0, -1.0)
    record_ids = [f"validation-{index:05d}" for index in range(n)]

    def fake_inputs(dataset_root, stage1_bundle):
        assert Path(stage1_bundle) == stage1_dir
        return X_val.copy(), labels.copy(), categories.copy(), list(record_ids), "2.0.0"

    monkeypatch.setattr(fitter, "load_validation_inputs", fake_inputs)
    monkeypatch.setattr(fitter, "PredictionAdapter", FakeStage1)
    run_dir = fitter.run_conformal(
        tmp_path / "dataset", stage1_dir, bundle, tmp_path / "runs",
        protocol_path=PROTOCOL, tier1_threshold=0.5,
    )
    assert (bundle / "manifest.json").read_bytes() == original_manifest_bytes  # input bundle untouched
    report = json.loads((run_dir / "conformal-report.json").read_text(encoding="utf-8"))
    assert report["final_test_accessed"] is False
    assert set(report["results"]) == {"LAC@alpha=0.1", "LAC@alpha=0.2", "APS@alpha=0.1", "APS@alpha=0.2"}
    cohorts = np.array([validation_cohort(r) for r in record_ids])
    assert report["population_sizes"]["calibration_V_A_flagged_attacks"] == int(((cohorts == "V_A") & (labels == 1)).sum())
    assert report["population_sizes"]["descriptive_V_B_benign_routed"] == int(
        ((cohorts == "V_B") & (labels == 0) & (X_val["feature_42"].to_numpy() > 0)).sum())
    for key, result in report["results"].items():
        primary = result["populations"]["primary_V_B_flagged_attacks"]
        assert primary["coverage"] >= 1 - result["alpha"] - 0.06
        assert "coverage" not in result["populations"]["descriptive_V_B_benign_routed"]
        assert set(result["acceptance_on_primary"]) >= {"A1_coverage", "A2_set_size", "accepted"}
    assert "/" not in json.dumps(report.get("runtime_consistency_check"))

    out_bundle = run_dir / "bundle"
    out_manifest = json.loads((out_bundle / "manifest.json").read_text(encoding="utf-8"))
    assert out_manifest["artifacts"]["conformal.json"]["sha256"] == _digest(out_bundle / "conformal.json")
    assert out_manifest["artifacts"]["model.joblib"] == manifest["artifacts"]["model.joblib"]
    conformal = json.loads((out_bundle / "conformal.json").read_text(encoding="utf-8"))
    assert conformal["protocol_sha256"] == _digest(PROTOCOL)
    assert conformal["selected"] == report["selected"]
    if report["selected"]:
        assert report["runtime_consistency_check"]["checked"] > 0
        assert report["runtime_consistency_check"]["mismatches"] == 0
        reloaded = AttackCategoryAdapter(out_bundle, FakeStage1())
        out = reloaded.predict_set({name: 0.1 for name in FEATURES}, tier1_binary_prediction=1)
        assert out["status"] in {"predicted_set", "abstained"}
