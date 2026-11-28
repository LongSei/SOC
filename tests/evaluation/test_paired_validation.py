import csv
import json
from pathlib import Path

import pytest
from evaluation.paired_validation import audit, digest


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)


def export(root):
    dataset, run = root / "dataset", root / "run"
    write_csv(dataset / "validation_ids.csv", ["record_id"], [[i] for i in "abcd"])
    write_csv(dataset / "validation_ground_truth.csv", ["record_id", "label", "attack_cat"],
              [[i, label, "synthetic"] for i, label in zip("abcd", [1, 0, 1, 0])])
    write_json(dataset / "split_manifest.json", {"dataset_version": "2.0.0", "artifacts": {
        n: {"sha256": digest(dataset / n)} for n in ("validation_ids.csv", "validation_ground_truth.csv")}})
    pins = {n: digest(dataset / n) for n in ("split_manifest.json", "validation_ids.csv", "validation_ground_truth.csv")}
    records = []
    for seed in (42, 43):
        record = {"seed": seed}
        for role, scores in [("baseline", [.9, .8, .3, .1]), ("candidate", [.9, .2, .8, .1])]:
            score_file = f"predictions/{role}/seed-{seed}.csv"
            write_csv(run / score_file, ["record_id", "score"], list(zip("abcd", scores))[::-1])
            report_file = f"reports/{role}/seed-{seed}.json"
            write_json(run / report_file, {"role": role, "seed": seed, "dataset_version": "2.0.0",
                       "split": "train_fit_validation_evaluate", "validation_samples": 4,
                       "input_file_sha256": pins, "final_test_accessed": False,
                       "reference_metrics": {"threshold": .5}, "model_version": f"synthetic-{role}-{seed}",
                       "validation_scores_file": score_file, "validation_scores_sha256": digest(run / score_file)})
            record[role] = {"report": report_file, "report_sha256": digest(run / report_file)}
        records.append(record)
    write_json(run / "experiment.json", {"dataset_version": "2.0.0", "release_acceptance": False,
               "input_file_sha256": pins, "seeds": [42, 43], "run_records": records})
    return dataset, run


def change_report(run, edit, role="candidate", seed=42):
    exp = json.loads((run / "experiment.json").read_text())
    record = next(r for r in exp["run_records"] if r["seed"] == seed)
    path = run / record[role]["report"]
    report = json.loads(path.read_text())
    edit(report)
    write_json(path, report)
    record[role]["report_sha256"] = digest(path)
    write_json(run / "experiment.json", exp)


def test_all_seeds_join_by_ids_without_runtime_priority_or_final_test(tmp_path, monkeypatch):
    dataset, run = export(tmp_path)
    original = Path.open
    def guarded(path, *args, **kwargs):
        assert not path.name.startswith(("test_", "train_")) and path.suffix != ".joblib"
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", guarded)
    result = audit(run, dataset, tmp_path / "out.json")
    assert result["seeds"] == [42, 43] and result["expected_N"] == 4
    for row in result["results"]:
        assert row["baseline"]["conditional_ml"]["confusion_matrix"] == {"TP": 1, "FP": 1, "TN": 1, "FN": 1}
        assert row["candidate_minus_baseline"]["f1"] == .5
        assert row["winner"] is None
    assert result["ranking"]["status"] == "blocked" and result["ranking"]["K"] is None
    assert result["release_acceptance"] is False and result["final_test_read"] is False
    with pytest.raises(FileExistsError):
        audit(run, dataset, tmp_path / "out.json")


def test_missing_orphan_outputs_keep_n_and_disable_paired_deltas(tmp_path):
    dataset, run = export(tmp_path)
    score = run / "predictions/candidate/seed-42.csv"
    write_csv(score, ["record_id", "score"], [["a", .9], ["b", .1], ["c", .8], ["orphan", .2]])
    change_report(run, lambda r: r.update(validation_scores_sha256=digest(score)))
    result = audit(run, dataset, tmp_path / "out.json")
    row = result["results"][0]
    assert result["status"] == "incomplete" and row["candidate"]["expected_N"] == 4
    assert row["candidate"]["scored_N"] == 3 and row["candidate"]["missing_ids"] == ["d"]
    assert row["candidate"]["unexpected_ids"] == ["orphan"]
    assert all(value is None for value in row["candidate_minus_baseline"].values())
    assert result["results"][1]["coverage_complete"] is True


@pytest.mark.parametrize("bad", ["nan", "inf", "-0.1", "1.1", "", "not-a-score"])
def test_invalid_scores_fail_before_output(tmp_path, bad):
    dataset, run = export(tmp_path)
    score = run / "predictions/candidate/seed-42.csv"
    write_csv(score, ["record_id", "score"], [["a", bad]])
    change_report(run, lambda r: r.update(validation_scores_sha256=digest(score)))
    with pytest.raises(ValueError):
        audit(run, dataset, tmp_path / "out.json")
    assert not (tmp_path / "out.json").exists()


@pytest.mark.parametrize("edit", [lambda r: r.update(seed=44), lambda r: r.update(validation_samples=3),
    lambda r: r.update(final_test_accessed=True), lambda r: r.update(validation_scores_file="../../outside.csv"),
    lambda r: r.update(reference_metrics={"threshold": .6})])
def test_wrong_producer_provenance_or_threshold_fails(tmp_path, edit):
    dataset, run = export(tmp_path)
    change_report(run, edit)
    with pytest.raises(ValueError):
        audit(run, dataset, tmp_path / "out.json")
    assert not (tmp_path / "out.json").exists()


def test_tampering_and_duplicate_outputs_are_not_silently_deduplicated(tmp_path):
    dataset, run = export(tmp_path)
    score = run / "predictions/candidate/seed-42.csv"
    write_csv(score, ["record_id", "score"], [["a", .8], ["a", .8]])
    with pytest.raises(ValueError, match="SHA256"):
        audit(run, dataset, tmp_path / "out.json")
    change_report(run, lambda r: r.update(validation_scores_sha256=digest(score)))
    with pytest.raises(ValueError, match="duplicate"):
        audit(run, dataset, tmp_path / "out.json")


def test_seed_cannot_be_dropped_from_summary(tmp_path):
    dataset, run = export(tmp_path)
    path = run / "experiment.json"
    exp = json.loads(path.read_text()); exp["run_records"].pop(); write_json(path, exp)
    with pytest.raises(ValueError, match="seed"):
        audit(run, dataset, tmp_path / "out.json")


def test_actual_b_exporter_to_a_metrics_on_small_synthetic_dataset(tmp_path):
    """Train tiny synthetic fixture through B; no full UNSW or final test involved."""
    from ml.train_compare import run_experiment
    root = Path(__file__).resolve().parents[2]
    columns = json.loads((root / "data/reports/unsw-nb15-dataset-v2/split_manifest.json").read_text())["feature_columns"]
    dataset = tmp_path / "synthetic-dataset"
    files = []
    for split, n in (("train", 80), ("validation", 20)):
        features = []
        for i in range(n):
            features.append(["tcp" if c == "proto" else "FIN" if c == "state" else "http" if c == "service"
                             else (i % 2) * 5 + (i % 7) / 10 for c in columns])
        for suffix, fields, values in (
            ("features", columns, features),
            ("ids", ["record_id"], [[f"{split}-{i}"] for i in range(n)]),
            ("ground_truth", ["record_id", "label", "attack_cat"],
             [[f"{split}-{i}", i % 2, "synthetic" if i % 2 else "Normal"] for i in range(n)])):
            name = f"{split}_{suffix}.csv"; write_csv(dataset / name, fields, values); files.append(name)
    write_json(dataset / "split_manifest.json", {"dataset_version": "2.0.0", "feature_columns": columns,
               "artifacts": {name: {"sha256": digest(dataset / name)} for name in files}})
    run = run_experiment(dataset, tmp_path / "runs", [42], [], 101)
    result = audit(run, dataset, tmp_path / "a-report.json")
    assert result["expected_N"] == 20 and result["status"] == "ml_complete_ranking_blocked"
    for role in ("baseline", "candidate"):
        producer = json.loads((run / f"reports/{role}/seed-42.json").read_text())
        consumer = result["results"][0][role]["conditional_ml"]
        assert consumer["confusion_matrix"] == producer["reference_metrics"]["confusion_matrix"]
        for metric in ("average_precision", "pr_auc_trapezoid", "recall", "fpr"):
            assert consumer[metric] == pytest.approx(producer["reference_metrics"][metric])
