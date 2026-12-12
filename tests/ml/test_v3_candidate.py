"""Test nhẹ cho ml/experiments/v3_candidate/v3_candidate.py.

Chỉ dùng dữ liệu tổng hợp nhỏ (không đọc dataset, bundle DEC04 hay file test_* thật). Đây là kiểm code, không phải
thí nghiệm.
"""
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "v3_candidate_under_test", ROOT / "ml/experiments/v3_candidate/v3_candidate.py")
v3c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v3c)


def test_protocol_constants_match_code():
    protocol = json.loads((ROOT / v3c.PROTOCOL_PATH).read_text(encoding="utf-8"))
    cfg = v3c.config(False)
    assert protocol["status"] == "declared_before_run"
    assert protocol["tool"] == "ml/experiments/v3_candidate/v3_candidate.py"
    recipe = protocol["recipe"]
    assert list(cfg["primary_seeds"]) == recipe["primary_seeds"] == [101, 102, 103, 104, 105]
    assert cfg["bundle_seed"] == recipe["bundle_seed"] == 42
    assert cfg["reference_seed"] == recipe["reference_seed"] == 42
    assert v3c.all_seeds(cfg) == [42, 101, 102, 103, 104, 105]
    assert set(protocol["variants"]) == set(v3c.VARIANTS)
    exp = protocol["threshold_rule"]["reproduction_expectations"]
    assert exp["t_R_V0_seed42"] == v3c.EXPECTED["t_R_V0_seed42"]
    assert exp["t_R_V3_seed42"] == v3c.EXPECTED["t_R_V3_seed42"]
    assert exp["V0_seed42_V_B_at_DEC04_t_R_0.617296224162088"] == v3c.EXPECTED["V0_seed42_V_B_at_DEC04_t_R"]
    assert (cfg["d_recall_min"], cfg["d_fpr_max"], cfg["alert_ratio_max"], cfg["recall_target"]) == \
        (-0.005, 0.0015, 1.10, 0.995)
    assert cfg["t_r_target"] == 0.998 and cfg["n_boot"] == 2000 and cfg["boot_seed"] == 42
    assert cfg["cv_blocks_per_period"] == 3 and cfg["purge_seconds"] == 900.0 and cfg["cv_seed"] == 101
    assert protocol["bundle_export"]["path_in_repo"] == "ml/reports/v1.0.0-B-v3-candidate/bundles/v3/seed-42/"


def test_time_blocks_equal_counts_within_period():
    period = np.array(["P1"] * 10 + ["P2"] * 7 + ["unknown"])
    stime = np.concatenate([np.arange(10)[::-1], 100 + np.arange(7), [np.nan]]).astype(float)
    rid = np.array([f"r{i}" for i in range(18)])
    fold = v3c.time_blocks(period, stime, rid, 3)
    assert fold[-1] == -1
    assert [int((fold == k).sum()) for k in range(6)] == [3, 3, 4, 2, 2, 3]
    # P1 có stime giảm dần theo chỉ số: dòng sớm nhất (chỉ số 9) thuộc khối 0.
    assert fold[9] == 0 and fold[0] == 2
    assert set(fold[10:17]) == {3, 4, 5}


def test_row_group_hash_treats_nan_equal():
    frame = pd.DataFrame({"a": [1.0, 1.0, np.nan, np.nan], "b": ["x", "x", "y", "y"]})
    h = v3c.row_group_hash(frame)
    assert h[0] == h[1] and h[2] == h[3] and h[0] != h[2]


def test_paired_bootstrap_zero_and_known_difference():
    rng = np.random.default_rng(0)
    n = 400
    labels = (rng.random(n) < 0.3).astype(int)
    info = pd.DataFrame({"period": np.where(np.arange(n) < 200, "P1", "P2"),
                         "stime": 1421884800.0 + np.arange(n) * 120.0})
    cc = v3c.tar.cluster_codes(info, "time15")
    base = labels.astype(bool)
    same = v3c.paired_cluster_bootstrap(labels, {"V0": {1: base, 2: base}, "V3": {1: base.copy(), 2: base.copy()}},
                                        cc, {"primary": [1, 2]}, 100, 42)
    g = same["groups"]["primary"]
    assert g["d_recall"] == 0.0 and g["d_fpr"] == 0.0 and g["d_recall_ci_95"] == [0.0, 0.0]
    # V3 thêm alert trên mọi benign của seed 2: dFPR trung bình = 0.5.
    more = base.copy() | (labels == 0)
    res = v3c.paired_cluster_bootstrap(labels, {"V0": {1: base, 2: base}, "V3": {1: base, 2: more}},
                                       cc, {"primary": [1, 2], "s2": [2]}, 100, 42)
    assert res["groups"]["primary"]["d_fpr"] == pytest.approx(0.5)
    assert res["groups"]["s2"]["d_fpr"] == pytest.approx(1.0)
    assert res["groups"]["primary"]["d_recall"] == 0.0


def _paired(d_rec_ci, d_fpr_ci):
    return {"groups": {"primary": {"d_recall": 0.0, "d_recall_ci_95": d_rec_ci, "d_fpr": 0.0,
                                   "d_fpr_ci_95": d_fpr_ci}}}


def test_decide_rule_boundaries():
    cfg = v3c.config(False)
    ok = v3c.decide(_paired([-0.005, 0.001], [-0.001, 0.0015]), {"V0": 1000, "V3": 1100}, 0.995, True, cfg)
    assert ok["passed"] and ok["failed"] == [] and "shadow" in ok["verdict"]
    fails = {
        "L1_recall": v3c.decide(_paired([-0.0051, 0.0], [0.0, 0.0]), {"V0": 10, "V3": 10}, 0.999, True, cfg),
        "L2_fpr": v3c.decide(_paired([0.0, 0.0], [0.0, 0.00151]), {"V0": 10, "V3": 10}, 0.999, True, cfg),
        "L3_alerts": v3c.decide(_paired([0.0, 0.0], [0.0, 0.0]), {"V0": 1000, "V3": 1101}, 0.999, True, cfg),
        "L4_bundle_R3": v3c.decide(_paired([0.0, 0.0], [0.0, 0.0]), {"V0": 10, "V3": 10}, 0.9949, True, cfg),
        "L5_ttl_invariance_E4": v3c.decide(_paired([0.0, 0.0], [0.0, 0.0]), {"V0": 10, "V3": 10}, 0.999, False, cfg),
    }
    for key, res in fails.items():
        assert res["failed"] == [key] and not res["passed"] and res["verdict"] == "giữ V3 ở stage experiment"
    assert not v3c.decide(_paired([0.0, 0.0], [0.0, 0.0]), {"V0": 10, "V3": 10}, None, True, cfg)["passed"]


def test_ttl_invariance_detects_ttl_use():
    frame = pd.DataFrame({c: [1.0] * 4 for c in v3c.tar.FEATURES_V2})
    frame["sttl"] = [254, 62, 31, 31]
    labels = np.array([1, 1, 0, 0])
    ignore = v3c.ttl_invariance(frame, labels, 0.5, np.array([0.9, 0.9, 0.1, 0.1]),
                                lambda f: np.array([0.9, 0.9, 0.1, 0.1]))
    assert ignore["all_unchanged"]
    uses = v3c.ttl_invariance(frame, labels, 0.5, (frame["sttl"].to_numpy() >= 62).astype(float),
                              lambda f: (pd.to_numeric(f["sttl"]).to_numpy() >= 62).astype(float))
    assert not uses["all_unchanged"]
    assert not uses["perturbations"]["benign_swap_fixed"]["counts_unchanged"]


@pytest.fixture(scope="module")
def smoke_report(tmp_path_factory):
    out = tmp_path_factory.mktemp("v3smoke")
    cfg = v3c.config(True)
    with threadpool_limits(limits=2):
        report = v3c.run_core(v3c.make_synthetic(), cfg, out,
                              dataset_info={"dataset_name": "synthetic-smoke", "synthetic": True},
                              dataset_version="smoke", split_manifest_sha256="smoke", commit="test")
    return report, out


def test_smoke_outputs_and_rule_fields(smoke_report):
    report, out = smoke_report
    assert report["smoke"] is True and report["test_split_accessed"] is False
    for name in ("v3-candidate.json", "summary.md", "cv-folds.csv", "progress.log"):
        assert (out / name).is_file()
    assert set(report["decision"]["checks"]) == {"L1_recall", "L2_fpr", "L3_alerts", "L4_bundle_R3",
                                                 "L5_ttl_invariance_E4"}
    assert set(report["per_seed"]["V3"]) == {"42", "101", "102"}
    assert report["paired_cluster_ci_time15_V_B"]["groups"]["primary"]["seeds"] == [101, 102]
    for v in v3c.VARIANTS:
        for s, entry in report["per_seed"][v].items():
            assert entry["V_B"]["threshold"] == entry["t_R"]
    text = json.dumps(report, ensure_ascii=False) + (out / "summary.md").read_text(encoding="utf-8")
    for marker in ["/" + name + "/" for name in ("private", "Users", "Volumes", "root", "tmp")]:
        assert marker not in text
    assert report["ttl_invariance_V3_V_B"]["42"]["all_unchanged"]


def test_smoke_cv_folds_disjoint_and_complete(smoke_report):
    report, _ = smoke_report
    cv = report["time_block_cv"]
    assert cv["design"]["uses_V_B"] is False and cv["design"]["uses_test"] is False
    assert len(cv["folds"]) == 6
    ok = [f for f in cv["folds"] if f["status"] == "ok"]
    assert sum(f["held_rows"] for f in cv["folds"]) == cv["pool_rows"] - cv["unknown_period_rows_excluded"]
    for f in ok:
        assert f["fit_rows"] + f["threshold_rows"] + f["held_rows"] + f["purged_time_rows"] + \
            f["purged_duplicate_rows"] == cv["pool_rows"] - cv["unknown_period_rows_excluded"]
    assert cv["pooled"]["V0"]["rows"] == sum(f["held_rows"] for f in ok)


def test_smoke_bundle_loads_with_adapter(smoke_report):
    from ml.adapter import PredictionAdapter

    report, out = smoke_report
    bundle = out / "bundle-v3-seed-42"
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    metadata = json.loads((bundle / "metadata.json").read_text(encoding="utf-8"))
    assert manifest["model_feature_count"] == 40 and manifest["event_feature_count"] == 43
    assert manifest["excluded_from_model_features"] == ["sttl", "dttl", "ct_state_ttl"]
    assert set(manifest["artifacts"]) == {"model.joblib", "preprocessor.joblib", "metadata.json",
                                          "training_receipt.json"}
    t_r = report["per_seed"]["V3"]["42"]["t_R"]
    assert metadata["threshold"] == t_r == manifest["threshold_selection"]["selected_threshold"]
    assert metadata["evaluation"]["at_threshold"]["V_B"]["threshold"] == t_r
    adapter = PredictionAdapter(bundle)
    assert adapter.threshold == t_r and adapter.threshold_source == "bundle_metadata"
    assert adapter.model_version == v3c.MODEL_VERSION
    check = report["bundle"]["verification"]
    assert check["max_abs_score_diff_vs_run"] == 0.0 and check["single_event_predict_status"] == "success"
    assert check["ttl_invariance_V_B"]["all_unchanged"]
    assert check["V_B_at_threshold"]["recall"] == report["per_seed"]["V3"]["42"]["V_B"]["recall"]
    # Event có field lạ bị từ chối (schema chặt 43 feature).
    event = {"schema_version": "1.0.0", "features": {**{c: 1 for c in manifest["event_feature_columns"]}, "x": 1}}
    for c in ("proto", "state", "service"):
        event["features"][c] = "tcp" if c == "proto" else "-"
    assert adapter.predict(event)["status"] == "error"


def test_committed_bundle_loads_and_ignores_ttl():
    """Bundle V3 seed 42 đã commit: load qua adapter (kiểm hash), đúng schema, bằng chứng R3, bất biến TTL."""
    from ml.adapter import PredictionAdapter

    bundle = ROOT / "ml/reports/v1.0.0-B-v3-candidate/bundles/v3/seed-42"
    if not (bundle / "manifest.json").is_file():
        pytest.skip("bundle chưa commit")
    adapter = PredictionAdapter(bundle)
    metadata = json.loads((bundle / "metadata.json").read_text(encoding="utf-8"))
    assert adapter.model_version == v3c.MODEL_VERSION
    assert len(adapter.event_feature_columns) == 43 and len(adapter.model_feature_columns) == 40
    assert not set(adapter.model_feature_columns) & {"sttl", "dttl", "ct_state_ttl"}
    vb = metadata["evaluation"]["at_threshold"]["V_B"]
    assert vb["threshold"] == adapter.threshold == metadata["threshold"]
    assert vb["recall"] >= 0.995
    rng = np.random.default_rng(1)
    frame = pd.DataFrame({c: rng.random(20) * 100 for c in adapter.event_feature_columns})
    frame["proto"], frame["state"], frame["service"] = "tcp", "FIN", "-"
    base = adapter.predict_proba_df(frame).to_numpy()
    for perturb in v3c.PERTURBATIONS.values():
        assert np.array_equal(adapter.predict_proba_df(perturb(frame)).to_numpy(), base)
