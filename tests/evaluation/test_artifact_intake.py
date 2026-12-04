import json
from pathlib import Path

import pytest

from evaluation.artifact_intake import DATASET_FILES, inspect, main
from evaluation.paired_validation import digest


def bundle(tmp_path):
    run = tmp_path / "run"; data = tmp_path / "data"
    run.mkdir(); data.mkdir()
    for name in DATASET_FILES:
        (data / name).write_text("fixture")
    record = {"seed": 42}
    for role in ("baseline", "candidate"):
        scores = run / (role + ".csv"); scores.write_text("record_id,score\nx,0.5\n")
        report = run / (role + ".json")
        report.write_text(json.dumps({"role": role, "seed": 42,
            "validation_scores_file": scores.name, "validation_scores_sha256": digest(scores)}))
        record[role] = {"report": report.name, "report_sha256": digest(report)}
    experiment = {"dataset_version": "2.0.0", "release_acceptance": False, "seeds": [42], "run_records": [record],
                  "input_file_sha256": {n: digest(data / n) for n in DATASET_FILES}}
    (run / "experiment.json").write_text(json.dumps(experiment))
    return run, data, experiment


def test_missing_package_is_reported_without_inventing_score_paths(tmp_path):
    report = inspect(tmp_path / "missing-run", tmp_path / "missing-data")
    assert report["status"] == "blocked" and report["counts"]["missing"] == 4
    assert report["dependencies"] == ["experiment_missing_cannot_enumerate_seeds_reports_or_scores"]


def test_hash_readiness_is_not_content_or_release_acceptance(tmp_path):
    run, data, _ = bundle(tmp_path)
    report = inspect(run, data)
    assert report["status"] == "ready_for_content_audit"
    assert report["counts"]["hash_match"] == 7
    assert report["release_acceptance"] is False
    # The intentionally invalid fixture split above demonstrates this is only intake.


def test_tampered_or_missing_scores_block_intake(tmp_path):
    run, data, _ = bundle(tmp_path)
    (run / "baseline.csv").write_text("tampered")
    (run / "candidate.csv").unlink()
    report = inspect(run, data)
    assert report["status"] == "blocked"
    assert report["counts"]["hash_mismatch"] == report["counts"]["missing"] == 1


def test_absent_producer_report_does_not_hide_unknown_score_dependency(tmp_path):
    run, data, _ = bundle(tmp_path); (run / "baseline.json").unlink()
    report = inspect(run, data)
    assert "42/baseline:report_missing_cannot_enumerate_scores" in report["dependencies"]
    assert report["status"] == "blocked"


@pytest.mark.parametrize("name", ["../outside.json", "/tmp/outside.json"])
def test_paths_outside_package_are_rejected(tmp_path, name):
    run, data, exp = bundle(tmp_path)
    exp["run_records"][0]["baseline"]["report"] = name
    (run / "experiment.json").write_text(json.dumps(exp))
    with pytest.raises(ValueError):
        inspect(run, data)


def test_symlink_to_outside_package_is_rejected(tmp_path):
    run, data, _ = bundle(tmp_path)
    (run / "baseline.json").unlink()
    outside = tmp_path / "outside.json"; outside.write_text("{}")
    try:
        (run / "baseline.json").symlink_to(outside)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows symlink creation requires additional privileges")
        raise
    with pytest.raises(ValueError):
        inspect(run, data)


def test_only_explicit_validation_metadata_read_never_model_or_test(tmp_path, monkeypatch):
    run, data, _ = bundle(tmp_path)
    original = Path.read_bytes
    def guarded(path):
        assert path.name not in {"test.csv", "test_ground_truth.csv", "model.joblib", "train.csv"}
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", guarded)
    assert inspect(run, data)["status"] == "ready_for_content_audit"


def test_cli_records_missing_inputs_and_refuses_overwrite(tmp_path):
    target = tmp_path / "out.json"
    args = ["--run-root", str(tmp_path / "absent-run"), "--dataset-root", str(tmp_path / "absent-data"), "--output", str(target)]
    assert main(args) == 2
    assert json.loads(target.read_text())["counts"]["missing"] == 4
    before = target.read_bytes()
    with pytest.raises(SystemExit):
        main(args)
    assert target.read_bytes() == before
