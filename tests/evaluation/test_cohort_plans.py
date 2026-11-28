from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest
from evaluation.cohort_plans import GROUPS, REPLAY, assess, build

ROOT = Path(__file__).resolve().parents[2]
PLANS = ROOT / "data/evaluation/v0.4.0-A-proposed"


def test_five_separate_manifests_are_reproducible_and_blocked():
    generated = build(ROOT)
    assert [p["group"] for p in generated] == list(GROUPS)
    for plan in generated:
        assert plan == json.loads((PLANS / (plan["group"] + ".json")).read_text())
        report = assess(plan, ROOT)
        assert report["integrity"] == "valid" and report["readiness"] == "blocked"
        assert report["blockers"] and report["release_acceptance"] is False
    assert {p["group"]: p["expected_N"] for p in generated} == {
        "ml_ranking": 50, "retrieval_brief": 5, "user_tasks": 0, "load": 50, "fault": 18}
    assert len({p["denominator_unit"] for p in generated}) == 3
    assert generated[2]["settings"]["participant_N"] is None


@pytest.mark.parametrize("edit", [lambda p: p.update(expected_N=49),
    lambda p: p["cases"].pop(), lambda p: p["cases"].append(p["cases"][0]),
    lambda p: p["cases"][0].update(case_id="best-output-only"),
    lambda p: p.update(seed=99), lambda p: p.update(status="locked"),
    lambda p: p.update(release_acceptance=True), lambda p: p.update(selection_rule="best_outputs"),
    lambda p: p.update(denominator_unit="successful_alerts")])
def test_denom_selection_or_acceptance_tamper_is_rejected(edit):
    plan = deepcopy(build(ROOT)[0]); edit(plan)
    with pytest.raises(ValueError):
        assess(plan, ROOT)


@pytest.mark.parametrize("label", ["label", "attack_cat", "ground_truth", "target"])
def test_fault_and_nested_lookup_labels_rejected(label):
    plan = deepcopy(build(ROOT)[4])
    plan["cases"][0]["nested"] = {"payload": {label: 1}}
    with pytest.raises(ValueError, match="Labels"):
        assess(plan, ROOT)
    plan = deepcopy(build(ROOT)[4]); plan["detection_metrics_eligible"] = True
    with pytest.raises(ValueError, match="detection"):
        assess(plan, ROOT)


@pytest.mark.parametrize("value", [0, -1, True, float("nan"), float("inf"), 1.5, 51])
def test_invalid_k_not_clamped(value):
    plan = deepcopy(build(ROOT)[0]); plan["settings"]["K"] = value
    with pytest.raises(ValueError):
        assess(plan, ROOT)


def test_source_hash_tamper_and_expectation_changes_rejected():
    plan = deepcopy(build(ROOT)[4]); plan["sources"][0]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="hash"):
        assess(plan, ROOT)
    plan = deepcopy(build(ROOT)[4]); plan["cases"][2]["expected_behavior"]["expected_http_statuses"] = [201]
    with pytest.raises(ValueError, match="expectations"):
        assess(plan, ROOT)


def test_retrieval_selection_depends_only_on_input_ids():
    plan = build(ROOT)[1]
    assert len(plan["cases"]) == 5
    assert all("source_event_id" in c and "features" not in c for c in plan["cases"])
    assert plan == build(ROOT)[1]
    assert plan["settings"]["query_gold_sha256"] is None


def test_cli_build_check_no_overwrite_or_fake_ready(tmp_path):
    out = tmp_path / "plans"
    cmd = [sys.executable, "-m", "evaluation.cohort_plans", "--root", str(ROOT)]
    first = subprocess.run(cmd + ["--output-dir", str(out)], cwd=ROOT, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    second = subprocess.run(cmd + ["--output-dir", str(out)], cwd=ROOT, capture_output=True)
    assert second.returncode != 0
    check = subprocess.run(cmd + ["--check-dir", str(out), "--require-ready"], cwd=ROOT, capture_output=True, text=True)
    assert check.returncode == 2 and json.loads(check.stdout)["release_acceptance"] is False
    (out / "fault.json").unlink()
    missing = subprocess.run(cmd + ["--check-dir", str(out)], cwd=ROOT, capture_output=True)
    assert missing.returncode != 0
