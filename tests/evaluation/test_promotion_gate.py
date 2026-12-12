import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evaluation import promotion_gate as pg

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "ml/registry/models.v1.json"
# Registry trước đề xuất nâng DEC04 seed 42 (byte giống ml/registry/models.v1.json ở #127): seed 42 còn shadow.
# Các test luật gate dùng bản này; registry đã commit (sau đề xuất) được kiểm riêng ở cuối file.
BASE_REGISTRY = ROOT / "tests/evaluation/fixtures/registry-before-dec04-promotion.json"
CI_REPORT = ROOT / "evaluation/reports/v1.0.0-A-online-monitor/ci-48046224061/online-report.json"
CANDIDATE = "v0.2.0-baseline-seed-42"
OLD_PRODUCTION = "v0.2.0_f2_optimized"


def registry():
    return json.loads(BASE_REGISTRY.read_text(encoding="utf-8"))


def report():
    return json.loads(CI_REPORT.read_text(encoding="utf-8"))


def fake_loader(bundle, threshold):
    meta = json.loads((Path(bundle) / "metadata.json").read_text(encoding="utf-8-sig"))
    return SimpleNamespace(model_version=meta["model_version"], threshold=threshold)


def test_base_registry_snapshot_is_valid_with_one_production():
    reg = registry()
    assert pg.validate_registry(reg) == []
    assert pg.production_entry(reg)["model_version"] == OLD_PRODUCTION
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
    before = BASE_REGISTRY.read_bytes()
    pinned = tmp_path / "seed-42"
    pinned.mkdir()
    src = ROOT / registry()["models"][1]["bundle_dir"]
    for name in ("manifest.json", "metadata.json"):
        (pinned / name).write_bytes((src / name).read_bytes())
    decision = pg.run_gate(BASE_REGISTRY, CANDIDATE, CI_REPORT, pinned, root=ROOT, loader=fake_loader)
    assert decision["decision"] == "eligible_for_promotion_pr", [g for g in decision["gates"] if not g["passed"]]
    assert BASE_REGISTRY.read_bytes() == before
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


# Đề xuất nâng DEC04 seed 42 (t_R, binary-review), bản ghi ml/registry/promotions/dec04-seed42-binary-review.v1.json.
PROMOTION_RECORD = ROOT / "ml/registry/promotions/dec04-seed42-binary-review.v1.json"
SELECTION = ROOT / "ml/experiments/v0.4.0-B-threshold-sweep-v1/selection.json"


def committed():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def record():
    return json.loads(PROMOTION_RECORD.read_text(encoding="utf-8"))


def env_example():
    values = {}
    for line in (ROOT / "deployment/server.env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            assert key not in values, f"{key} khai báo hai lần"
            values[key] = value
    return values


def test_committed_registry_promotes_seed42_and_keeps_old_bundle_as_shadow():
    base, head = registry(), committed()
    assert pg.validate_registry(head) == []
    new = pg.production_entry(head)
    assert new["model_version"] == CANDIDATE
    assert (new["policy_mode"], new["high_tier"]) == ("binary-review", "disabled")
    assert new["promotion_record"] == PROMOTION_RECORD.relative_to(ROOT).as_posix()
    old = pg.model_entry(head, OLD_PRODUCTION)
    assert old["stage"] == "shadow"
    keep = ("bundle_dir", "manifest_sha256", "threshold", "threshold_source", "validation_evidence")
    for version in (CANDIDATE, OLD_PRODUCTION):
        assert {k: pg.model_entry(head, version)[k] for k in keep} == {k: pg.model_entry(base, version)[k] for k in keep}
    # Entry có từ trước giữ nguyên; entry thêm sau (vd candidate V3 ở shadow, #208) không bao giờ là production.
    base_versions = {m["model_version"] for m in base["models"]}
    others = [m for m in head["models"]
              if m["model_version"] not in (CANDIDATE, OLD_PRODUCTION) and m["model_version"] in base_versions]
    assert others == [m for m in base["models"] if m["model_version"] not in (CANDIDATE, OLD_PRODUCTION)]
    assert all(m["stage"] != "production" for m in head["models"] if m["model_version"] not in base_versions)
    for entry in (new, old):
        assert pg.sha256_file(ROOT / entry["bundle_dir"] / "manifest.json") == entry["manifest_sha256"]


def test_committed_transition_needs_eligible_gate_for_seed42():
    base, head = registry(), committed()
    ok = {"candidate": CANDIDATE, "decision": "eligible_for_promotion_pr"}
    result = pg.check_transition(base, head, ok)
    assert result["passed"] and result["production_changed"], result["failures"]
    assert not pg.check_transition(base, head, None)["passed"]
    assert not pg.check_transition(base, head, ok | {"decision": "blocked"})["passed"]
    assert pg.gate_offline(head, CANDIDATE, ROOT)["passed"]


def test_production_bundle_bytes_match_bundle_manifest():
    bundle = ROOT / pg.production_entry(committed())["bundle_dir"]
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    for name, artifact in manifest["artifacts"].items():
        data = (bundle / name).read_bytes()
        assert len(data) == artifact["size_bytes"], name
        assert pg.sha256_file(bundle / name) == artifact["sha256"], name
    assert record()["bundle_bytes"]["verified_sha256"] == {
        name: manifest["artifacts"][name]["sha256"] for name in ("metadata.json", "training_receipt.json")}


def test_runtime_config_points_at_registry_production_in_binary_review():
    env, new = env_example(), pg.production_entry(committed())
    assert env["SOC_ML_ADAPTER"] == "bundle"
    assert env["SOC_ML_BUNDLE_DIR"] == new["bundle_dir"]
    assert float(env["SOC_ML_THRESHOLD_OVERRIDE"]) == new["threshold"]
    assert env["SOC_POLICY_MODE"] == "binary-review"
    assert (ROOT / "ml/bundle/manifest.json").is_file(), "bundle cũ phải còn để rollback"


def test_promotion_record_matches_sources():
    rec, new = record(), pg.production_entry(committed())
    selection = json.loads(SELECTION.read_text(encoding="utf-8"))
    decisions = (ROOT / "docs/decisions.yaml").read_text(encoding="utf-8")
    t_r = rec["serving_threshold"]["threshold"]
    assert t_r == new["threshold"] == rec["change"]["to"]["threshold"]
    assert t_r == pg.resolve_pointer(selection, rec["serving_threshold"]["source_pointer"])
    assert f"t_R: {t_r!r}" in decisions
    assert f"t_H: {rec['serving_threshold']['t_H']['value']!r}" in decisions
    assert rec["serving_threshold"]["t_H"]["enabled"] is False
    assert rec["serving_threshold"]["final_test_used_for_tuning"] is False
    assert rec["change"]["to"]["manifest_sha256"] == new["manifest_sha256"]
    assert rec["advisory_votes"]["result"]["PROMOTE_WITH_CONDITIONS"] == rec["advisory_votes"]["count"] == 3

    cand = rec["evidence"]["candidate_validation"]
    totals = {k: 0 for k in ("TP", "FN", "FP", "alerts")}
    for split in ("V_A", "V_B"):
        source = pg.resolve_pointer(selection, cand[split]["pointer"])
        assert source["seed"] == 42 and source["threshold"] == t_r
        for key in ("TP", "FN", "FP"):
            assert cand[split][key] == source[key]
            totals[key] += source[key]
        assert cand[split]["alerts"] == source["alert_count"]
        totals["alerts"] += source["alert_count"]
    assert {k: cand["total_V_A_plus_V_B"][k] for k in totals} == totals

    prod = rec["evidence"]["production_current"]
    cm = json.loads((ROOT / "ml/bundle/metadata.json").read_text(encoding="utf-8-sig"))["metrics"]["confusion_matrix"]
    assert {k: prod[k] for k in ("TP", "FP", "FN", "TN")} == cm
    assert prod["alerts"] == cm["TP"] + cm["FP"]
    assert sum(cm.values()) == cand["total_V_A_plus_V_B"]["rows"]
    ratio = totals["alerts"] / prod["alerts"]
    assert cand["alert_ratio_vs_production"] == pytest.approx(ratio, abs=1e-4)
    assert ratio <= pg.ALERT_VOLUME_MAX_RATIO

    final = json.loads((ROOT / "evaluation/reports/v0.5.0-A-final-ml/final-ml-report.json").read_text(encoding="utf-8"))
    seed42 = final["per_seed"]["42"]
    at_t_r = rec["evidence"]["candidate_final_test"]["at_t_R"]
    assert {k: at_t_r[k] for k in ("TP", "FN", "FP", "alerts")} == {k: seed42["at_t_R"][k] for k in ("TP", "FN", "FP", "alerts")}
    assert seed42["at_t_H"]["fpr"] > 0.0025 and rec["evidence"]["candidate_final_test"]["at_t_H"]["meets_fpr_max"] is False
    assert {c["id"] for c in rec["conditions"]} >= {"C1", "C2", "C3", "C4a", "C4b", "C4c", "C4d", "C5"}


def test_validate_registry_rejects_malformed_container_shapes():
    malformed = []
    bad = registry(); bad["stages"] = None; malformed.append(bad)
    bad = registry(); bad["models"] = [None]; malformed.append(bad)
    bad = registry(); bad["models"] = ["invalid"]; malformed.append(bad)
    bad = registry(); bad["models"][0]["validation_evidence"] = []; malformed.append(bad)
    for doc in malformed:
        assert pg.validate_registry(doc), doc


# ---- Protocol v2 (data/protocols/model-promotion.v2.json): rollback_target, promotion_blocked, R6 tự chặn ----
BLOCK = {"reason": "V_B đã dùng để chọn", "until": "có xác nhận sạch trên dữ liệu chưa dùng để chọn"}


def test_gate_uses_protocol_v2_and_v1_is_kept():
    assert pg.PROTOCOL_PATH.as_posix() == "data/protocols/model-promotion.v2.json"
    v1 = json.loads((ROOT / "data/protocols/model-promotion.v1.json").read_text(encoding="utf-8"))
    v2 = json.loads((ROOT / pg.PROTOCOL_PATH).read_text(encoding="utf-8"))
    assert (v1["protocol_version"], v2["protocol_version"]) == ("soc-model-promotion-v1", "soc-model-promotion-v2")
    assert v2["supersedes"]["protocol"] == "data/protocols/model-promotion.v1.json"
    for name in ("R2_bundle_integrity", "R3_offline_validation", "R4_shadow_operational", "R5_shadow_quality"):
        assert v2["gates"][name] == v1["gates"][name]
    assert "promotion_blocked" in v2["gates"]["R6_transition"] and "rollback_target" in v2["gates"]["R1_registry"]


def test_optional_v2_fields_are_valid_on_shadow():
    reg = registry()
    reg["models"][1].update(rollback_target=True, promotion_blocked=dict(BLOCK))
    assert pg.validate_registry(reg) == []


@pytest.mark.parametrize("mutate, message", [
    (lambda r: r["models"][1].update(rollback_target=False), "rollback_target chỉ nhận true"),
    (lambda r: r["models"][0].update(rollback_target=True), "rollback_target phải ở stage shadow"),
    (lambda r: r["models"][2].update(rollback_target=True), "rollback_target phải ở stage shadow"),
    (lambda r: (r["models"][1].update(rollback_target=True), r["models"].append(
        copy.deepcopy(r["models"][1]) | {"model_version": "x-shadow-2"})), "Tối đa một rollback_target"),
    (lambda r: r["models"][1].update(promotion_blocked="yes"), "promotion_blocked phải là object"),
    (lambda r: r["models"][1].update(promotion_blocked={"reason": "x"}), "promotion_blocked cần until"),
    (lambda r: r["models"][1].update(promotion_blocked={"reason": " ", "until": "x"}), "promotion_blocked cần reason"),
    (lambda r: r["models"][0].update(promotion_blocked=dict(BLOCK)), "không được ở production"),
])
def test_v2_field_schema_errors(mutate, message):
    reg = registry()
    mutate(reg)
    assert any(message in e for e in pg.validate_registry(reg)), pg.validate_registry(reg)


def test_r6_blocks_promoting_entry_with_promotion_blocked():
    ok = {"candidate": CANDIDATE, "decision": "eligible_for_promotion_pr"}
    base = registry()
    base["models"][1]["promotion_blocked"] = dict(BLOCK)
    # Giữ trường trong head: head không hợp lệ và R6 ghi rõ lý do chặn.
    head = promoted(base)
    result = pg.check_transition(base, head, ok)
    assert result["production_changed"] and not result["passed"]
    assert any("promotion_blocked ở registry base" in f for f in result["failures"])
    assert any("promotion_blocked ở registry head" in f for f in result["failures"])
    # Xóa trường trong cùng PR nâng model vẫn bị chặn (gỡ chặn phải là PR riêng).
    del head["models"][1]["promotion_blocked"]
    result = pg.check_transition(base, head, ok)
    assert not result["passed"] and result["failures"] == [
        f"{CANDIDATE} có promotion_blocked ở registry base: {BLOCK['reason']!r}"]
    # PR không đổi production thì trường này không làm R6 trượt.
    assert pg.check_transition(base, base, None)["passed"]


def test_r6_still_passes_candidate_without_promotion_blocked():
    ok = {"candidate": CANDIDATE, "decision": "eligible_for_promotion_pr"}
    base = registry()
    # Entry khác bị chặn không ảnh hưởng candidate không bị chặn.
    base["models"][2]["promotion_blocked"] = dict(BLOCK)
    result = pg.check_transition(base, promoted(base), ok)
    assert result["passed"] and result["production_changed"], result["failures"]
    # Gỡ chặn ở PR trước (base không còn trường) thì PR nâng model đạt như v1.
    unblocked = registry()
    assert pg.check_transition(unblocked, promoted(unblocked), ok)["passed"]


V3 = "v1.0.0-B-v3-nottl-seed-42"
V3_DECISION = ROOT / "evaluation/reports/v1.0.0-A-v3-shadow-gate/promotion-decision.json"


def test_committed_registry_marks_rollback_target_and_blocks_v3():
    head = committed()
    assert head["protocol"] == pg.PROTOCOL_PATH.as_posix()
    assert [m["model_version"] for m in head["models"] if "rollback_target" in m] == [OLD_PRODUCTION]
    assert pg.model_entry(head, OLD_PRODUCTION)["stage"] == "shadow"
    shadows = [m["model_version"] for m in head["models"] if m["stage"] == "shadow"]
    assert shadows == [V3, OLD_PRODUCTION]
    assert pg._promotion_blocked_errors(pg.model_entry(head, V3)["promotion_blocked"]) == []


def test_r6_blocks_hypothetical_v3_promotion_with_eligible_gate_decision():
    # Quyết định thật của gate R1-R5 cho V3 (run 48985181135) là eligible; R6 v2 vẫn phải chặn.
    decision = json.loads(V3_DECISION.read_text(encoding="utf-8"))
    assert (decision["candidate"], decision["decision"]) == (V3, "eligible_for_promotion_pr")
    base = committed()
    head = copy.deepcopy(base)
    for m in head["models"]:
        if m["model_version"] == V3:
            m["stage"] = "production"
        elif m["stage"] == "production":
            m["stage"] = "shadow"
    result = pg.check_transition(base, head, decision)
    assert result["production_changed"] and result["head_production"] == V3 and not result["passed"]
    assert any("promotion_blocked ở registry base" in f for f in result["failures"])
    # Bỏ trường trong cùng PR vẫn bị chặn vì base còn trường.
    for m in head["models"]:
        m.pop("promotion_blocked", None)
    result = pg.check_transition(base, head, decision)
    assert not result["passed"] and len(result["failures"]) == 1 and "registry base" in result["failures"][0]
