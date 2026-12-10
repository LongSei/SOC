"""Cổng phát hành v1.0.0, phần rollback (deployment/release-gate/protocol.v1.json, parts.rollback).

Chuyển production (bundle seed 42 tại t_R, cấu hình #132) <-> shadow (ml/bundle) chỉ bằng biến
môi trường và restart (mỗi cấu hình một process mới), chấm 200 event đầu fixture validation qua
POST /api/v1/events và so score/feature trước-sau rollback. Phần chạy process chỉ chạy khi
SOC_RELEASE_GATE=1 (workflow release-gate); kiểm tĩnh luôn chạy.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deployment"))
import release_gate  # noqa: E402

GATE = os.environ.get("SOC_RELEASE_GATE", "").strip() == "1"
REQUIRE_FIXTURE = os.environ.get("SOC_RELEASE_GATE_REQUIRE_FIXTURE", "").strip() == "1"
SLICE = 200
SEQUENCE = ("production-a", "shadow-a", "production-b", "shadow-b")
SCHEMA = ROOT / "data/fixtures/unsw-v2-development/runtime/event.schema.json"
REPORT: dict = {"criteria": {}, "not_run": []}


def _manifest(rel: str) -> dict:
    return json.loads((ROOT / rel / "manifest.json").read_text(encoding="utf-8"))


def expected_columns(config: str) -> tuple[list, list]:
    """(event, model) theo luật của ml.adapter.PredictionAdapter và manifest của bundle."""
    if config == "production":
        manifest = _manifest(release_gate.SEED42_REL)
    else:
        manifest = _manifest(release_gate.SHADOW_REL)
    model = list(manifest["model_feature_columns"])
    # ml/bundle không khai event_feature_columns và preprocessor không có feature_columns -> = model.
    event = list(manifest.get("event_feature_columns") or model)
    return event, model


@pytest.fixture(scope="module")
def gate_dir(tmp_path_factory):
    return tmp_path_factory.mktemp("rg-rollback")


@pytest.fixture(scope="module")
def fixture_path(gate_dir):
    path, source = release_gate.resolve_fixture(gate_dir / "fixture")
    if path is None:
        if REQUIRE_FIXTURE:
            pytest.fail(source)
        pytest.skip(source)
    REPORT["fixture"] = {"path": release_gate.FIXTURE_REL, "source": source, "sha256": release_gate.FIXTURE_SHA256,
                         "slice": SLICE}
    return path


@pytest.fixture(scope="module")
def seed42(gate_dir):
    path, source = release_gate.stage_seed42(gate_dir / "seed-42")
    REPORT["seed42_source"] = source
    return path


def _need_gate():
    if not GATE:
        pytest.skip("Chỉ chạy trong workflow release-gate (SOC_RELEASE_GATE=1): mỗi cấu hình một process mới")


@pytest.fixture(scope="module")
def runs(fixture_path, seed42, gate_dir):
    _need_gate()
    out = {}
    for name in SEQUENCE:
        config = name.split("-")[0]
        if config == "production" and seed42 is None:
            out[name] = None
            continue
        overrides, unset = release_gate.config_env(config, seed42)
        out[name] = release_gate.score_in_fresh_process(fixture_path, SLICE, gate_dir, name, overrides, unset)
    overrides, unset = release_gate.config_env("missing-bundle", None)
    out["missing-bundle"] = release_gate.score_in_fresh_process(fixture_path, SLICE, gate_dir, "missing-bundle",
                                                               overrides, unset)
    return out


def _production(runs):
    if runs["production-a"] is None:
        REPORT["not_run"].append("production: bundle seed 42 không khớp manifest (" +
                                 str(REPORT.get("seed42_source")) + "); phụ thuộc #116/#132")
        pytest.skip("bundle seed 42 không dùng được: " + str(REPORT.get("seed42_source")))


def _key(pred: dict) -> tuple:
    return (pred["event_id"], pred["status"], pred["score"], pred["binary_prediction"], pred["model_version"])


# ----------------------------------------------------------------------- kiểm tĩnh (luôn chạy)
def test_seed42_bundle_staged_with_manifest_bytes(seed42):
    """Bundle seed 42 dùng được với đúng byte của manifest (checkout hoặc bản tạm LF -> CRLF)."""
    assert seed42 is not None, REPORT.get("seed42_source")
    manifest = _manifest(release_gate.SEED42_REL)
    for name, spec in manifest["artifacts"].items():
        data = (seed42 / name).read_bytes()
        assert release_gate.sha256_bytes(data) == spec["sha256"] and len(data) == spec["size_bytes"]
    # Không sửa file trong repo.
    assert release_gate.stage_seed42(seed42.parent / "again")[1] == REPORT["seed42_source"]


def test_feature_columns_of_both_bundles_are_in_runtime_schema():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    props = set(schema["properties"]["features"]["properties"])
    for config in ("production", "shadow"):
        event, model = expected_columns(config)
        assert len(event) == len(set(event)) and set(event) <= props, config
    assert expected_columns("production") == (expected_columns("production")[0],) * 2  # 43/43
    assert len(expected_columns("production")[0]) == 43 and len(expected_columns("shadow")[1]) == 37


def test_fixture_slice_has_every_bundle_feature(fixture_path):
    events = release_gate.load_events(fixture_path, SLICE)
    assert len(events) == SLICE
    needed = set(expected_columns("production")[0]) | set(expected_columns("shadow")[0])
    assert all(needed <= set(e["features"]) for e in events)
    assert not any({"label", "attack_cat"} & set(e["features"]) for e in events)


# ----------------------------------------------------------------------- rollback (process mới)
def test_r1_scores_reproduce_exactly_after_rollback(runs):
    for config in ("shadow", "production"):
        if config == "production":
            _production(runs)
        a, b = runs[f"{config}-a"], runs[f"{config}-b"]
        assert len(a["predictions"]) == SLICE == len(b["predictions"])
        assert [_key(p) for p in a["predictions"]] == [_key(p) for p in b["predictions"]], config
        assert a["alerts_by_priority"] == b["alerts_by_priority"] and a["not_flagged"] == b["not_flagged"]
        REPORT.setdefault("runs", {})[config] = {
            "model_version": a["adapter"]["model_version"], "alerts_by_priority": a["alerts_by_priority"],
            "not_flagged": a["not_flagged"], "http_codes": a["http_codes"],
            "identical_a_b": True,
        }
    REPORT["criteria"]["R1_reproducible"] = True


def test_r2_identity_of_each_configuration(runs):
    proto = release_gate.protocol()["common"]["configurations"]
    for config in ("shadow", "production"):
        if config == "production":
            _production(runs)
        for run in (runs[f"{config}-a"], runs[f"{config}-b"]):
            adapter = run["adapter"]
            assert adapter["loaded"] is True
            assert adapter["model_version"] == proto[config]["expected_model_version"]
            assert adapter["threshold"] == float(proto[config]["expected_threshold"])
            assert adapter["threshold_source"] == proto[config]["expected_threshold_source"]
            assert run["settings"]["policy_mode"] == "binary-review"
            assert {p["model_version"] for p in run["predictions"]} == {adapter["model_version"]}
            assert {p["status"] for p in run["predictions"]} == {"success"}
        if config == "shadow":
            assert runs["shadow-a"]["settings"]["bundle_dir_is_default"] is True
            assert runs["shadow-a"]["settings"]["threshold_override"] is None
    REPORT["criteria"]["R2_identity"] = True


def test_r3_serving_scores_equal_direct_adapter(runs, fixture_path, seed42):
    from ml.adapter import PredictionAdapter

    events = release_gate.load_events(fixture_path, SLICE)
    configs = [("shadow", ROOT / release_gate.SHADOW_REL, None)]
    if runs["production-a"] is not None:
        configs.append(("production", seed42, float(release_gate.T_R)))
    for config, bundle, override in configs:
        adapter = PredictionAdapter(bundle_dir=bundle, threshold_override=override)
        direct = {}
        for e in events:
            pred = adapter.predict(dict(e, run_id="rg-rollback"))
            direct[pred["event_id"]] = (pred["status"], pred["score"], pred["binary_prediction"])
        served = {p["event_id"]: (p["status"], p["score"], p["binary_prediction"])
                  for p in runs[f"{config}-a"]["predictions"]}
        assert served == direct, config
    _production(runs)
    REPORT["criteria"]["R3_offline_parity"] = True


def test_r4_feature_lists_match_manifest_before_and_after(runs):
    for config in ("shadow", "production"):
        if config == "production":
            _production(runs)
        event, model = expected_columns(config)
        for run in (runs[f"{config}-a"], runs[f"{config}-b"]):
            assert run["adapter"]["event_feature_columns"] == event
            assert run["adapter"]["model_feature_columns"] == model
        REPORT.setdefault("feature_counts", {})[config] = {"event": len(event), "model": len(model)}
    REPORT["criteria"]["R4_feature_lists"] = True


def test_r5_missing_bundle_is_unscored_not_normal(runs):
    run = runs["missing-bundle"]
    assert run["adapter"]["loaded"] is False
    assert run["http_codes"] == {"201": SLICE}
    assert run["alerts_by_priority"] == {"Unscored": SLICE}
    assert run["not_flagged"] == 0
    assert {p["status"] for p in run["predictions"]} == {"error"}
    REPORT["criteria"]["R5_fail_safe"] = True


def test_r6_status_endpoint_reports_serving_model(runs):
    """Bỏ xfail strict: cần #116 (/api/v1/status đọc model_version của bundle đang cấu hình) đã vào main.

    Bản tích hợp (main + #116 + ...) cho XPASS ở CI run 48522144398. Merge #149 sau #116.
    """
    _production(runs)
    run = runs["production-a"]
    REPORT["status_model_version_after_switch"] = run["status_model_version"]
    assert run["status_model_version"] == run["adapter"]["model_version"]
    REPORT["criteria"]["R6_status_reports_serving_model"] = True


def test_r7_running_process_keeps_loaded_bundle_until_restart(override_settings, seed42):
    """Đổi settings trong process đang chạy không đổi adapter đã nạp: rollback cần restart."""
    _need_gate()
    from app.backend.services import ml_adapter

    saved = ml_adapter._bundle_adapter
    ml_adapter._bundle_adapter = None
    try:
        override_settings(ml_adapter="bundle", ml_bundle_dir=release_gate.SHADOW_REL, ml_threshold_override="")
        first = ml_adapter.build_ml_adapter("bundle")
        override_settings(ml_bundle_dir=str(seed42), ml_threshold_override=release_gate.T_R)
        second = ml_adapter.build_ml_adapter("bundle")
        assert second is first and second.model_version == "v0.2.0_f2_optimized"
    finally:
        ml_adapter._bundle_adapter = saved
    REPORT["criteria"]["R7_restart_required"] = True


def test_zz_write_rollback_report():
    out = os.environ.get("SOC_RELEASE_GATE_OUT", "").strip()
    if not out or not GATE:
        pytest.skip("Chỉ ghi report trong workflow release-gate")
    wanted = ("R1_reproducible", "R2_identity", "R3_offline_parity", "R4_feature_lists", "R5_fail_safe",
              "R6_status_reports_serving_model", "R7_restart_required")
    criteria = {k: bool(REPORT["criteria"].get(k)) for k in wanted}
    report = {
        "protocol": "deployment/release-gate/protocol.v1.json", "part": "rollback",
        "commit": release_gate.git_commit(), "runner": release_gate.runner_info(),
        **{k: v for k, v in REPORT.items() if k != "criteria"},
        "verdict": {"criteria": criteria, "pass": all(criteria.values()) and not REPORT["not_run"],
                    "xfail": []},
    }
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / "rollback-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                    encoding="utf-8")
