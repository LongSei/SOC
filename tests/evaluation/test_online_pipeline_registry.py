"""Production/shadow theo registry (C3 của #132) và FPR theo đợt ghi P1/P2 (C4c của #132).

Protocol: data/protocols/online-monitor-registry-period-fpr.v1.json.
"""
import csv
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evaluation import online_monitor as om
from evaluation import online_pipeline as op
from evaluation.promotion_gate import production_entry

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "ml/registry/models.v1.json"
REFERENCE = ROOT / "evaluation/reports/v1.0.0-A-online-monitor/reference/train-reference.json"
F2 = "v0.2.0_f2_optimized"
SEED42 = "v0.2.0-baseline-seed-42"
T_R = 0.617296224162088
V3 = "v1.0.0-B-v3-nottl-seed-42"


def registry_with(production, shadow):
    """Registry đã commit với stage đặt lại, để test không phụ thuộc #132 đã merge hay chưa.

    Entry shadow khác (vd candidate V3 thêm sau) chuyển về experiment để giữ đúng trạng thái lịch sử.
    Trường protocol v2 (rollback_target, promotion_blocked) có sau các trạng thái đó nên bị bỏ.
    """
    reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
    for m in reg["models"]:
        m.pop("rollback_target", None)
        m.pop("promotion_blocked", None)
        if m["model_version"] == production:
            m["stage"] = "production"
        elif m["model_version"] == shadow:
            m["stage"] = "shadow"
        elif m["stage"] in ("shadow", "production"):
            m["stage"] = "experiment"
    return reg


def main_registry():
    """Trạng thái main khi viết: f2_optimized production, seed 42 shadow."""
    return registry_with(F2, SEED42)


def promoted_registry():
    """Registry như #132: seed 42 production (t_R), f2_optimized xuống shadow."""
    return registry_with(SEED42, F2)


def write(tmp_path, doc, name="models.v1.json"):
    path = tmp_path / name
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return path


class FakeAdapter:
    def __init__(self, bundle, override, *, version=None, threshold=None):
        meta = json.loads((Path(bundle) / "metadata.json").read_text(encoding="utf-8"))
        self.model_version = version or meta.get("model_version")
        self.threshold = threshold if threshold is not None else (override if override is not None
                                                                  else meta.get("threshold"))
        self.threshold_source = "diagnostic_override" if override is not None else "bundle_metadata"
        self.bundle, self.override = Path(bundle), override


def fake_loader(bundle, override):
    return FakeAdapter(bundle, override)


# --- C3: production/shadow theo registry --------------------------------------------------
def test_main_registry_production_is_ml_bundle_without_override_and_shadow_is_seed42(tmp_path):
    models = op.resolve_models(write(tmp_path, main_registry()), loader=fake_loader)
    prod = models["production"]
    assert prod["model_version"] == F2 and prod["bundle_dir"] == "ml/bundle"
    assert prod["threshold_override"] is None  # metadata đã ghi 0,85: giữ threshold_source của bundle
    assert models["production_adapter"].threshold == pytest.approx(0.85)
    assert models["shadow_entry"]["model_version"] == SEED42
    env = op.server_env({"analyst-a": "a", "reader-1": "r", "sim-ingest": "s"}, tmp_path / "db", 1234, prod)
    assert Path(env["SOC_ML_BUNDLE_DIR"]) == (ROOT / "ml/bundle").resolve()
    assert "SOC_ML_THRESHOLD_OVERRIDE" not in env


def test_promoted_registry_production_is_seed42_at_t_r_and_shadow_is_f2(tmp_path):
    models = op.resolve_models(write(tmp_path, promoted_registry()), loader=fake_loader)
    prod = models["production"]
    assert prod["model_version"] == SEED42
    assert prod["threshold_override"] == T_R  # metadata seed 42 không có ngưỡng: cần override như server.env của #132
    env = op.server_env({"analyst-a": "a", "reader-1": "r", "sim-ingest": "s"}, tmp_path / "db", 1234, prod)
    assert Path(env["SOC_ML_BUNDLE_DIR"]).as_posix().endswith("bundles/baseline/seed-42")
    assert float(env["SOC_ML_THRESHOLD_OVERRIDE"]) == T_R
    cand, info, source = op.select_candidate(models["shadow_entry"], None, None, loader=fake_loader)
    assert info["status"] == "loaded" and info["model_version"] == F2 and info["registry_stage"] == "shadow"
    assert info["threshold"] == pytest.approx(0.85) and cand.override is None
    assert source == "ml/bundle (registry stage shadow)"


@pytest.mark.parametrize("make_registry,prod,shadow", [(main_registry, F2, SEED42),
                                                        (promoted_registry, SEED42, F2)])
def test_real_bundles_load_for_both_registry_states(tmp_path, make_registry, prod, shadow):
    models = op.resolve_models(write(tmp_path, make_registry()))
    assert models["production_adapter"].model_version == prod
    cand, info, _ = op.select_candidate(models["shadow_entry"], None, None)
    assert info["status"] == "loaded", info
    assert cand.model_version == shadow


def test_explicit_candidate_bundle_keeps_old_behaviour(tmp_path):
    models = op.resolve_models(write(tmp_path, main_registry()), loader=fake_loader)
    bundle = ROOT / models["shadow_entry"]["bundle_dir"]
    cand, info, source = op.select_candidate(models["shadow_entry"], bundle, T_R, "pin X", loader=fake_loader)
    assert info == {"status": "loaded", "model_version": SEED42, "threshold": T_R,
                    "threshold_source": "diagnostic_override"}
    assert source == "pin X"
    _, info, _ = op.select_candidate(None, None, None, loader=fake_loader)
    assert info == {"status": "not_configured"}


def test_committed_registry_resolves(tmp_path):
    models = op.resolve_models(REGISTRY, loader=fake_loader)
    assert models["registry"] == "ml/registry/models.v1.json"
    assert models["production"]["model_version"] in (F2, SEED42)
    # Shadow đầu tiên là candidate monitor chạy cạnh production: V3 (#208) đứng trước f2_optimized.
    assert models["shadow_entry"]["model_version"] in (F2, SEED42, V3)


def test_shadow_failure_is_recorded_not_fatal(tmp_path):
    entry = dict(next(m for m in promoted_registry()["models"] if m["model_version"] == F2), manifest_sha256="0" * 64)
    cand, info, _ = op.select_candidate(entry, None, None, loader=fake_loader)
    assert cand is None and info["status"] == "candidate_unavailable" and "manifest sha256" in info["reason"]


def _two_productions():
    reg = main_registry()
    for m in reg["models"]:
        if m["model_version"] == SEED42:
            m["stage"] = "production"
    return reg


def _bad_manifest():
    reg = main_registry()
    production_entry(reg)["manifest_sha256"] = "f" * 64
    return reg


def _missing_bundle():
    reg = main_registry()
    production_entry(reg)["bundle_dir"] = "ml/does-not-exist"
    return reg


@pytest.mark.parametrize("doc,needle", [
    ("{not json", "không đọc được"),
    ("[]", "không phải JSON object"),
    (json.dumps({**main_registry(), "registry_version": 2}), "registry_version"),
    (json.dumps(_two_productions()), "đúng một model production"),
    (json.dumps(_bad_manifest()), "manifest sha256"),
    (json.dumps(_missing_bundle()), "manifest.json"),
])
def test_broken_registry_fails_closed(tmp_path, doc, needle):
    with pytest.raises(op.ModelSetupError, match=needle):
        op.resolve_models(write(tmp_path, doc), loader=fake_loader)


def test_missing_registry_file_fails_closed(tmp_path):
    with pytest.raises(op.ModelSetupError):
        op.resolve_models(tmp_path / "absent.json", loader=fake_loader)


@pytest.mark.parametrize("loader,needle", [
    (lambda b, o: (_ for _ in ()).throw(ValueError("Bundle checksum mismatch: model.joblib")), "không load được"),
    (lambda b, o: FakeAdapter(b, o, version="other"), "model_version"),
    (lambda b, o: FakeAdapter(b, o, threshold=0.5), "ngưỡng"),
])
def test_production_load_problems_fail_closed(tmp_path, loader, needle):
    with pytest.raises(op.ModelSetupError, match=needle):
        op.resolve_models(write(tmp_path, main_registry()), loader=loader)


def test_run_with_broken_registry_writes_failed_closed_report_and_never_starts_server(tmp_path, monkeypatch):
    def no_server(*args, **kwargs):
        raise AssertionError("server không được dựng khi registry hỏng")

    monkeypatch.setattr(op.subprocess, "Popen", no_server)
    out = tmp_path / "out"
    code = op.run(out, REFERENCE, None, None, 100.0, "abc", registry_path=write(tmp_path, "{broken"))
    assert code == 2
    report = json.loads((out / "online-report.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed_closed" and report["cohorts"] == {}
    assert report["acceptance"] == {"production_model_loaded_from_registry": False}
    assert str(tmp_path) not in json.dumps(report)


def test_failed_closed_report_is_blocked_by_promotion_gate(tmp_path, monkeypatch):
    from evaluation.promotion_gate import gate_shadow_operational, gate_shadow_quality

    monkeypatch.setattr(op.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError()))
    out = tmp_path / "out"
    op.run(out, REFERENCE, None, None, 100.0, "abc", registry_path=write(tmp_path, json.dumps(_bad_manifest())))
    report = json.loads((out / "online-report.json").read_text(encoding="utf-8"))
    assert not gate_shadow_operational(report, SEED42)["passed"]
    assert not gate_shadow_quality(report)["passed"]


def test_cli_default_registry_and_flag(monkeypatch):
    seen = {}
    monkeypatch.setattr(op, "run", lambda *a: seen.setdefault("args", a) and 0)
    op.main(["--output-dir", "x", "--reference", "r"])
    assert seen["args"][-1] == op.REGISTRY == ROOT / "ml/registry/models.v1.json"
    seen.clear()
    op.main(["--output-dir", "x", "--reference", "r", "--registry", "other.json", "--candidate-bundle", "b",
             "--candidate-threshold", "0.6"])
    assert seen["args"][-1] == Path("other.json") and seen["args"][2] == Path("b") and seen["args"][3] == 0.6


def test_workflows_pass_registry_to_online_pipeline():
    promotion = (ROOT / ".github/workflows/model-promotion.yml").read_text(encoding="utf-8")
    monitor = (ROOT / ".github/workflows/online-monitor.yml").read_text(encoding="utf-8")
    assert '--registry "${{ steps.pick.outputs.gate_registry }}"' in promotion
    assert '--registry "$REGISTRY"' in monitor and "ml/registry/**" in monitor
    assert "--candidate-bundle" not in monitor  # shadow theo registry, không cố định seed 42


def test_promotion_gate_shadow_quality_ignores_period_block():
    from evaluation.promotion_gate import gate_shadow_quality

    conf = {"tp": 10, "fp": 2, "recall": 1.0}
    report = {"cohorts": {"demo": {"evaluation": {"production_served": conf, "candidate_shadow": conf,
                                                  "fpr_by_period": {"production_served": {}}}}}}
    assert gate_shadow_quality(report)["passed"]


# --- C4c: FPR theo đợt ghi P1/P2 (chỉ evaluator) -------------------------------------------
@pytest.mark.parametrize("value,period", [
    (1422748799, "P1"), ("1422748800", "P2"), (" 1424258734 ", "P2"), ("1421900000", "P1"),
    ("", "unknown"), (None, "unknown"), ("abc", "unknown"), ("nan", "unknown"), ("inf", "unknown"),
])
def test_period_of_stime(value, period):
    assert om.period_of_stime(value) == period


def test_period_rule_matches_existing_evaluator_rule():
    import pandas as pd
    from evaluation.simple_rule_baseline import period_of

    values = ["1421900000", "1422748799", "1422748800", "1424258734", "", "x"]
    assert list(period_of(pd.Series(values))) == [om.period_of_stime(v) for v in values]


def test_fpr_by_period_keeps_missing_in_denominator_and_reports_empty_period():
    labels = {("r", "a"): 0, ("r", "b"): 0, ("r", "c"): 0, ("r", "d"): 1, ("r", "e"): 0, ("r", "f"): 0}
    periods = {("r", "a"): "P2", ("r", "b"): "P2", ("r", "c"): "P2", ("r", "d"): "P2", ("r", "e"): "unknown"}
    predicted = {("r", "a"): 1, ("r", "b"): 0, ("r", "c"): None, ("r", "d"): 1, ("r", "e"): 1, ("r", "f"): 0}
    out = om.fpr_by_period(labels, periods, predicted)
    assert out["P1"] == {"rows": 0, "attacks": 0, "benign": 0, "fp": 0, "tp": 0, "benign_no_prediction": 0,
                         "evaluable": False, "fpr": None, "fpr_wilson_95": None, "fpr_scored_only": None,
                         "recall": None}
    p2 = out["P2"]
    assert (p2["benign"], p2["fp"], p2["benign_no_prediction"], p2["attacks"], p2["tp"]) == (3, 1, 1, 1, 1)
    assert p2["fpr"] == round(1 / 3, 6) and p2["fpr_scored_only"] == 0.5 and p2["recall"] == 1.0
    lo, hi = p2["fpr_wilson_95"]
    assert 0 < lo < 1 / 3 < hi < 1
    # Không có trong bảng đợt ghi (f) và stime hỏng (e) đều vào unknown, không bị bỏ.
    assert out["unknown"]["benign"] == 2 and out["unknown"]["fp"] == 1
    assert sum(out[p]["rows"] for p in om.PERIODS) == len(labels)


def test_wilson_zero_and_full():
    assert om.wilson(0, 0) is None
    assert om.wilson(0, 100)[0] == 0.0 and om.wilson(100, 100)[1] == 1.0


def test_demo_fixture_periods_come_from_evaluator_file_and_are_all_p2():
    truth = ROOT / "data/fixtures/unsw-v2-demo-val/evaluator/ground_truth.csv"
    periods = om.read_evaluator_periods(truth)
    labels = om.read_ground_truth(truth)
    assert set(periods) == set(labels) and len(periods) == 1000
    assert set(periods.values()) == {"P2"}  # cửa sổ 18/02/2015, như protocol đã khai báo trước
    with truth.open(newline="", encoding="utf-8") as stream:
        assert "stime" in csv.DictReader(stream).fieldnames


def test_runtime_events_carry_no_period_or_label_fields():
    from simulator.events import load_replay

    events, _, _ = load_replay(ROOT / "data/fixtures/unsw-v2-demo-val/runtime/replay.jsonl")
    for e in events[:50]:
        assert not (om.FORBIDDEN | {"period"}) & set(e["features"])
        assert not {"label", "attack_cat", "stime", "period"} & set(e)


def test_summary_renders_period_table_and_skips_it_in_generic_list():
    kpis = {"event_states": {}, "alerts": 0, "alerts_by_priority": {}, "alerts_by_brief_status": {},
            "flag_rate": 0, "unscored_rate": 0, "brief_failure_rate": None, "time_to_first_action_ms": None,
            "analyst_false_positive": 0, "actioned_alerts": 0, "prediction_error_but_not_flagged": 0}
    per = om.fpr_by_period({("r", "a"): 0}, {("r", "a"): "P2"}, {("r", "a"): 1})
    report = {"commit": "c", "production": {"model_version": F2, "threshold": 0.85},
              "candidate": {"status": "not_configured"}, "acceptance": {"x": True},
              "cohorts": {"demo": {"run_id": "r", "sent": 1, "accepted": 1, "kpis": kpis, "parity": {}, "shadow": {},
                                   "drift_windows": [],
                                   "evaluation": {"production_served": {"tp": 0}, "fpr_by_period": {
                                       "production_served": per}}}}}
    text = om.summary_markdown(report)
    assert "FPR theo đợt ghi" in text and "| production_served | P2 | 1 | 1 | 1.0 |" in text
    assert "- fpr_by_period:" not in text


def test_manifest_read_oserror_is_wrapped_as_model_setup_error(monkeypatch):
    entry = production_entry(main_registry())

    def denied(_path):
        raise PermissionError("access denied")

    monkeypatch.setattr(op.om, "sha256", denied)
    with pytest.raises(op.ModelSetupError, match="không đọc được manifest"):
        op.load_entry(entry, loader=fake_loader)
