from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

from evaluation import rerun
from evaluation.paired_validation import digest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "evaluation/fixtures/v0.2-arithmetic"


def recipe(tmp_path):
    inputs = {}
    for name in ("cohort", "truth", "baseline", "candidate"):
        path = tmp_path / (name + ".json"); path.write_bytes((FIXTURE / path.name).read_bytes())
        inputs[name] = {"path": path.name, "sha256": digest(path)}
    steps = [{"id": name, "engine": "ml", "inputs": {"cohort": "cohort", "truth": "truth", "observations": name}}
             for name in ("baseline", "candidate")]
    steps.append({"id": "comparison", "engine": "compare", "inputs": {"baseline": "step:baseline", "candidate": "step:candidate"}})
    plan = {"protocol_version": "soc-evaluator-rerun-dev-v1", "scope": "development_only", "release_acceptance": False,
            "source_sha256": rerun.source_pins(), "inputs": inputs, "steps": steps}
    path = tmp_path / "recipe.json"; path.write_text(json.dumps(plan))
    return path, plan


def test_real_arithmetic_pipeline_keeps_known_answers(tmp_path):
    path, _ = recipe(tmp_path)
    result = rerun.run(path, tmp_path, tmp_path / "output")
    assert result["status"] == "complete" and result["release_acceptance"] is False
    comparison = json.loads((tmp_path / "output/comparison.json").read_text())
    assert comparison["metrics"]["recall"]["baseline"] == .5
    assert comparison["metrics"]["recall"]["candidate"] == 1
    assert result["independent_rerun"] == "not_attested"
    assert all(len(step["output_sha256"]) == 64 for step in result["steps"])
    with pytest.raises(FileExistsError):
        rerun.run(path, tmp_path, tmp_path / "output")


@pytest.mark.parametrize("edit", [lambda p: p.update(release_acceptance=True),
    lambda p: p.update(scope="final"), lambda p: p["source_sha256"].update(rerun_py="0"*64),
    lambda p: p["steps"][0].update(engine="shell"), lambda p: p["steps"][0].update(command="echo forbidden"),
    lambda p: p["steps"][0].update(id="../escape"), lambda p: p["steps"][0].update(id="rerun-receipt"),
    lambda p: p["steps"].append(deepcopy(p["steps"][0])),
    lambda p: p["steps"][0]["inputs"].update(cohort="step:comparison"),
    lambda p: p["inputs"]["truth"].update(sha256="0"*64),
    lambda p: p["inputs"]["truth"].update(path="../outside"),
    lambda p: p["inputs"].update(unused={"path":"unused","sha256":"0"*64})])
def test_unsafe_or_unpinned_plan_rejected_before_output(tmp_path, edit):
    path, plan = recipe(tmp_path); edit(plan); path.write_text(json.dumps(plan))
    with pytest.raises(ValueError):
        rerun.run(path, tmp_path, tmp_path / "output")
    assert not (tmp_path / "output").exists()


def test_missing_output_blocks_dependent_step_but_preserves_other_results(tmp_path, monkeypatch):
    path, _ = recipe(tmp_path)
    original, roles = rerun.ENGINES["ml"]
    calls = 0
    def fail_once(args):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ValueError("do not copy raw input or secret into receipt")
        return original(args)
    monkeypatch.setitem(rerun.ENGINES, "ml", (fail_once, roles))
    report = rerun.run(path, tmp_path, tmp_path / "output")
    assert [s["status"] for s in report["steps"]] == ["error", "complete", "blocked"]
    assert report["steps"][0]["error_type"] == "ValueError"
    assert report["status"] == "incomplete"
    assert "do not copy raw" not in (tmp_path / "output/rerun-receipt.json").read_text()


@pytest.mark.parametrize("remove", [False, True])
def test_input_changed_during_execution_invalidates_receipt(tmp_path, monkeypatch, remove):
    path, _ = recipe(tmp_path)
    original, roles = rerun.ENGINES["compare"]
    def mutate(args):
        code = original(args)
        if remove:
            (tmp_path / "truth.json").unlink()
        else:
            (tmp_path / "truth.json").write_text("tampered after evaluation")
        return code
    monkeypatch.setitem(rerun.ENGINES, "compare", (mutate, roles))
    result = rerun.run(path, tmp_path, tmp_path / "output")
    assert result["status"] == "incomplete" and result["changed_inputs_during_run"] == ["truth"]


def test_cli_works_from_unrelated_directory_with_explicit_root(tmp_path):
    path, _ = recipe(tmp_path)
    import os
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    result = subprocess.run([sys.executable, "-m", "evaluation.rerun", "--recipe", str(path),
        "--root", str(tmp_path), "--output", str(tmp_path / "output")], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "complete"


def test_zero_exit_without_report_is_not_a_success(tmp_path, monkeypatch):
    path, _ = recipe(tmp_path)
    monkeypatch.setitem(rerun.ENGINES, "ml", (lambda args: 0, rerun.ENGINES["ml"][1]))
    report = rerun.run(path, tmp_path, tmp_path / "output")
    assert [s["status"] for s in report["steps"]] == ["error", "error", "blocked"]
    assert report["status"] == "incomplete"


def test_terminal_engine_reports_expired_outcome_without_claiming_complete(tmp_path):
    manifest = {"protocol_version": "soc-terminal-dev-v1", "clock_id": "observer",
                "clock_kind": "monotonic_elapsed_ms", "cutoff_ms": 100,
                "events": [{"run_id": "run", "event_id": "1", "sent_at_ms": 0,
                            "deadline_ms": 100, "cohort": "nominal", "expected_terminal_states": ["brief_ready"]}]}
    paths = {"manifest": tmp_path / "manifest.json", "observations": tmp_path / "observations.json"}
    paths["manifest"].write_text(json.dumps(manifest)); paths["observations"].write_text("[]")
    plan = {"protocol_version": "soc-evaluator-rerun-dev-v1", "scope": "development_only", "release_acceptance": False,
            "source_sha256": rerun.source_pins(), "inputs": {n: {"path": p.name, "sha256": digest(p)} for n, p in paths.items()},
            "steps": [{"id": "trace", "engine": "terminal", "inputs": {"manifest": "manifest", "observations": "observations"}}]}
    path = tmp_path / "recipe.json"; path.write_text(json.dumps(plan))
    result = rerun.run(path, tmp_path, tmp_path / "output")
    assert result["status"] == "incomplete" and result["steps"][0]["exit_code"] == 2
    assert json.loads((tmp_path / "output/trace.json").read_text())["outcomes"]["timeout"] == 1
