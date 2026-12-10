import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evaluation import promotion_gate as pg

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "ml/registry/models.v1.json"
CI_REPORT = ROOT / "evaluation/reports/v1.0.0-A-online-monitor/ci-48046224061/online-report.json"
CANDIDATE = "v0.2.0-baseline-seed-42"


def registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def report():
    return json.loads(CI_REPORT.read_text(encoding="utf-8"))


def fake_loader(bundle, threshold):
    meta = json.loads((Path(bundle) / "metadata.json").read_text(encoding="utf-8-sig"))
    return SimpleNamespace(model_version=meta["model_version"], threshold=threshold)


def test_committed_registry_is_valid_with_one_production():
    reg = registry()
    assert pg.validate_registry(reg) == []
    assert pg.production_entry(reg)["model_version"] == "v0.2.0_f2_optimized"
    assert pg.model_entry(reg, CANDIDATE)["stage"] == "shadow"


@pytest.mark.parametrize("mutate, message", [
    (lambda r: r["models"][1].update(stage="production"), "đúng một model production"),
    (lambda r: r["models"].append(copy.deepcopy(r["models"][0]) | {"stage": "retired"}), "trùng"),
    (lambda r: r["models"][1].update(threshold=None), "cần threshold"),
    (lambda r: r["models"][1].update(stage="canary"), "stage không hợp lệ"),
    (lambda r: r["models"][1].update(validation_evidence={"file": "x"}), "file và pointer"),
])
def test_registry_schema_errors(mutate, message):
    reg = registry()
    mutate(reg)
    assert any(message in e for e in pg.validate_registry(reg))


def test_only_shadow_models_can_be_candidates():
    reg = registry()
    assert pg.gate_registry(reg, CANDIDATE)["passed"]
    assert not pg.gate_registry(reg, "v1.0.0-B-tier2-attack-category-seed-42")["passed"]
    assert not pg.gate_registry(reg, "unknown")["passed"]


def test_offline_evidence_for_candidate_meets_dec04_recall_target():
    result = pg.gate_offline(registry(), CANDIDATE, ROOT)
    assert result["passed"], result["failures"]
    assert result["details"]["recall"] >= 0.995
    assert result["details"]["threshold"] == pytest.approx(0.617296224162088, abs=1e-12)


def test_offline_evidence_rejects_threshold_mismatch_and_low_recall(tmp_path):
    reg = registry()
    reg["models"][1]["threshold"] = 0.7
    assert any("Ngưỡng" in f for f in pg.gate_offline(reg, CANDIDATE, ROOT)["failures"])
    evidence = tmp_path / "ev.json"
    evidence.write_text(json.dumps({"m": {"threshold": 0.617296224162088, "recall": 0.99}}), encoding="utf-8")
    reg = registry()
    reg["models"][1]["validation_evidence"] = {"file": "ev.json", "pointer": "/m"}
    assert any("Recall validation" in f for f in pg.gate_offline(reg, CANDIDATE, tmp_path)["failures"])


def test_bundle_gate_checks_registry_hash_and_model_version(tmp_path):
    reg = registry()
    pinned = tmp_path / "seed-42"
    pinned.mkdir()
    src = ROOT / reg["models"][1]["bundle_dir"]
    for name in ("manifest.json", "metadata.json"):
        (pinned / name).write_bytes((src / name).read_bytes())
    ok = pg.gate_bundles(reg, CANDIDATE, pinned, ROOT, loader=fake_loader)
    assert ok["passed"], ok["failures"]
    reg["models"][1]["manifest_sha256"] = "0" * 64
    bad = pg.gate_bundles(reg, CANDIDATE, pinned, ROOT, loader=fake_loader)
    assert any("manifest sha256" in f for f in bad["failures"])

    def broken(bundle, threshold):
        raise ValueError("Bundle checksum mismatch: metadata.json")

    reg = registry()
    assert any("không load được" in f for f in pg.gate_bundles(reg, CANDIDATE, pinned, ROOT, loader=broken)["failures"])


def test_shadow_gates_pass_on_committed_ci_report():
    assert pg.gate_shadow_operational(report(), CANDIDATE)["passed"]
    quality = pg.gate_shadow_quality(report())
    assert quality["passed"], quality["failures"]
    assert quality["details"]["candidate_alerts"] == 286 and quality["details"]["production_alerts"] == 277


@pytest.mark.parametrize("mutate, gate, message", [
    (lambda r: r["candidate"].update(model_version="other"), "op", "không phải"),
    (lambda r: r["cohorts"]["shifted"]["parity"].update(passed=False), "op", "parity"),
    (lambda r: r["cohorts"]["demo"]["shadow"].update(candidate_errors=3), "op", "candidate lỗi"),
    (lambda r: r["cohorts"]["demo"]["kpis"].update(prediction_error_but_not_flagged=1), "op", "Not flagged"),
    (lambda r: r["acceptance"].update(parity_passed_all_cohorts=False), "op", "Acceptance"),
    (lambda r: r["cohorts"]["demo"]["evaluation"]["candidate_shadow"].update(recall=0.98), "q", "Recall candidate"),
    (lambda r: r["cohorts"]["demo"]["evaluation"]["candidate_shadow"].update(fp=60), "q", "Số alert"),
])
def test_shadow_gates_fail_on_bad_reports(mutate, gate, message):
    rep = report()
    mutate(rep)
    result = pg.gate_shadow_operational(rep, CANDIDATE) if gate == "op" else pg.gate_shadow_quality(rep)
    assert not result["passed"] and any(message in f for f in result["failures"])


@pytest.mark.parametrize("cohort", ["demo", "shifted"])
def test_shadow_operational_rejects_missing_required_cohort(cohort):
    rep = report()
    del rep["cohorts"][cohort]
    result = pg.gate_shadow_operational(rep, CANDIDATE)
    assert not result["passed"]
    assert any(f"cohort bắt buộc" in f and cohort in f for f in result["failures"])


@pytest.mark.parametrize("key", pg.REQUIRED_SHADOW_ACCEPTANCE)
def test_shadow_operational_rejects_missing_required_acceptance_key(key):
    rep = report()
    del rep["acceptance"][key]
    result = pg.gate_shadow_operational(rep, CANDIDATE)
    assert not result["passed"]
    assert any(f"Thiếu acceptance bắt buộc" in f and key in f for f in result["failures"])


def test_shadow_operational_rejects_non_true_acceptance_values():
    rep = report()
    rep["acceptance"]["parity_passed_all_cohorts"] = 1
    result = pg.gate_shadow_operational(rep, CANDIDATE)
    assert not result["passed"]
    assert any("parity_passed_all_cohorts" in f for f in result["failures"])


def test_run_gate_end_to_end_is_eligible_and_never_writes_registry(tmp_path):
    before = REGISTRY.read_bytes()
    pinned = tmp_path / "seed-42"
    pinned.mkdir()
    src = ROOT / registry()["models"][1]["bundle_dir"]
    for name in ("manifest.json", "metadata.json"):
        (pinned / name).write_bytes((src / name).read_bytes())
    decision = pg.run_gate(REGISTRY, CANDIDATE, CI_REPORT, pinned, root=ROOT, loader=fake_loader)
    assert decision["decision"] == "eligible_for_promotion_pr", [g for g in decision["gates"] if not g["passed"]]
    assert REGISTRY.read_bytes() == before
    md = pg.summary_markdown(decision)
    assert "eligible_for_promotion_pr" in md and "\u2014" not in md


def promoted(reg, old_stage="retired"):
    head = copy.deepcopy(reg)
    head["models"][0]["stage"] = old_stage
    head["models"][1]["stage"] = "production"
    return head


def test_transition_rules():
    base = registry()
    assert pg.check_transition(base, base, None)["passed"]
    head = promoted(base)
    assert not pg.check_transition(base, head, None)["passed"]
    ok = {"candidate": CANDIDATE, "decision": "eligible_for_promotion_pr"}
    assert pg.check_transition(base, head, ok)["passed"]
    assert not pg.check_transition(base, head, ok | {"decision": "blocked"})["passed"]
    assert not pg.check_transition(base, head, ok | {"candidate": "other"})["passed"]
    assert not pg.check_transition(base, promoted(base, old_stage="experiment"), ok)["passed"]
    skip = copy.deepcopy(base)
    skip["models"][2].update(stage="production", bundle_dir="x", manifest_sha256="y", threshold=0.5,
                             validation_evidence={"file": "f", "pointer": "/p"})
    skip["models"][0]["stage"] = "retired"
    result = pg.check_transition(base, skip, {"candidate": skip["models"][2]["model_version"],
                                              "decision": "eligible_for_promotion_pr"})
    assert not result["passed"] and any("phải ở shadow" in f for f in result["failures"])


def test_protocol_constants_match_code():
    protocol = json.loads((ROOT / pg.PROTOCOL_PATH).read_text(encoding="utf-8"))
    assert "0.995" in protocol["gates"]["R3_offline_validation"]
    assert "0.005" in protocol["gates"]["R5_shadow_quality"] and "1.10" in protocol["gates"]["R5_shadow_quality"]
    assert (pg.RECALL_TARGET, pg.RECALL_NONINFERIORITY, pg.ALERT_VOLUME_MAX_RATIO) == (0.995, 0.005, 1.10)
