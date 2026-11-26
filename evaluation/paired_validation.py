"""Audit B's score-only validation exports using A's metrics, without inference."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

from evaluation.cohorts import binary_metrics, finite

ROLES = ("baseline", "candidate")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def json_file(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Nonfinite JSON")))


def pinned(path, expected):
    if (not isinstance(expected, str) or len(expected) != 64
            or any(c not in "0123456789abcdef" for c in expected) or digest(path) != expected):
        raise ValueError("Missing or mismatching SHA256: " + Path(path).name)
    return expected


def child(root, name):
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        raise ValueError("Expected relative artifact path")
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Artifact escapes its input root")
    return path


def rows(path, required, exact=False):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        if (len(fields) != len(set(fields)) or not set(required) <= set(fields)
                or (exact and set(fields) != set(required))):
            raise ValueError("Unexpected CSV columns: " + Path(path).name)
        result = list(reader)
    seen = set()
    for row in result:
        identity = row.get("record_id")
        if (None in row or any(v is None for v in row.values()) or not isinstance(identity, str)
                or not identity.strip() or identity in seen):
            raise ValueError("Malformed or duplicate CSV record_id")
        seen.add(identity)
    return result


def audit(run_root, dataset_root, output):
    """All seeds retained; only explicit validation IDs/GT are read from dataset."""
    run_root, dataset_root, output = map(Path, (run_root, dataset_root, output))
    if output.exists():
        raise FileExistsError("Use a new output directory")
    experiment = json_file(run_root / "experiment.json")
    if experiment.get("dataset_version") != "2.0.0" or experiment.get("release_acceptance") is not False:
        raise ValueError("Expected B development dataset v2 experiment")
    hashes = experiment.get("input_file_sha256", {})
    # Deliberately never enumerate/open train features, model pickles or test files.
    for name in ("split_manifest.json", "validation_ids.csv", "validation_ground_truth.csv"):
        pinned(dataset_root / name, hashes.get(name))
    split = json_file(dataset_root / "split_manifest.json")
    if split.get("dataset_version") != "2.0.0":
        raise ValueError("Dataset version mismatch")
    for name in ("validation_ids.csv", "validation_ground_truth.csv"):
        if split.get("artifacts", {}).get(name, {}).get("sha256") != hashes[name]:
            raise ValueError("Split/experiment input pin mismatch")
    ids = [r["record_id"] for r in rows(dataset_root / "validation_ids.csv", ["record_id"], exact=True)]
    if not ids:
        raise ValueError("Expected nonempty validation membership")
    truth = rows(dataset_root / "validation_ground_truth.csv", ["record_id", "label"])
    labels = {}
    for row in truth:
        if row["label"] not in {"0", "1"}:
            raise ValueError("Expected binary validation labels")
        labels[row["record_id"]] = int(row["label"])
    if set(labels) != set(ids):
        raise ValueError("Truth membership differs from expected validation IDs")
    seeds, records = experiment.get("seeds"), experiment.get("run_records")
    if (not isinstance(seeds, list) or not seeds or any(type(s) is not int for s in seeds)
            or len(set(seeds)) != len(seeds) or not isinstance(records, list)
            or any(not isinstance(r, dict) for r in records)
            or [r.get("seed") for r in records] != seeds):
        raise ValueError("Every declared seed must have exactly one paired record, in order")
    expected, results, report_pins, thresholds = set(ids), [], {}, set()
    for record in records:
        seed, pair = record["seed"], {}
        for role in ROLES:
            ref = record[role]
            report_path = child(run_root, ref["report"])
            pinned(report_path, ref.get("report_sha256"))
            report = json_file(report_path)
            if (report.get("role") != role or report.get("seed") != seed
                    or report.get("dataset_version") != "2.0.0"
                    or report.get("validation_samples") != len(ids)
                    or report.get("split") != "train_fit_validation_evaluate"
                    or report.get("final_test_accessed") is not False):
                raise ValueError("Producer report role/seed/scope/count mismatch")
            for name in ("split_manifest.json", "validation_ids.csv", "validation_ground_truth.csv"):
                if report.get("input_file_sha256", {}).get(name) != hashes[name]:
                    raise ValueError("Producer uses a different validation cohort")
            threshold = report.get("reference_metrics", {}).get("threshold")
            if not finite(threshold) or not 0 <= threshold <= 1:
                raise ValueError("Producer must pin its diagnostic threshold")
            thresholds.add(threshold)
            score_path = child(run_root, report["validation_scores_file"])
            pinned(score_path, report.get("validation_scores_sha256"))
            predictions = rows(score_path, ["record_id", "score"], exact=True)
            scores = {}
            for row in predictions:
                try:
                    score = float(row["score"])
                except ValueError:
                    raise ValueError("Invalid validation score") from None
                if not finite(score) or not 0 <= score <= 1:
                    raise ValueError("Validation score outside [0,1]")
                scores[row["record_id"]] = score
            available = expected & scores.keys()
            missing, unexpected = expected - scores.keys(), scores.keys() - expected
            # No priority is invented, no policy/threshold is tuned, no runtime ID inferred.
            metrics = binary_metrics([(labels[i], int(scores[i] >= threshold), scores[i])
                                      for i in ids if i in available])
            pair[role] = {"expected_N": len(ids), "scored_N": len(available),
                          "missing_N": len(missing), "unexpected_N": len(unexpected),
                          "coverage": len(available) / len(ids),
                          "missing_ids": sorted(missing), "unexpected_ids": sorted(unexpected),
                          "conditional_ml": metrics, "diagnostic_threshold": threshold,
                          "model_version": report.get("model_version"),
                          "preprocessing_version": report.get("preprocessing_version"),
                          "producer_report_sha256": digest(report_path),
                          "scores_sha256": digest(score_path)}
            report_pins[f"{seed}/{role}"] = {"report": digest(report_path), "scores": digest(score_path)}
        complete = all(p["scored_N"] == len(ids) and p["unexpected_N"] == 0 for p in pair.values())
        fields = ("precision", "recall", "f1", "fpr", "average_precision", "pr_auc_trapezoid")
        deltas = {}
        for field in fields:
            before, after = (pair[r]["conditional_ml"][field] for r in ROLES)
            deltas[field] = after - before if complete and before is not None and after is not None else None
        results.append({"seed": seed, "coverage_complete": complete, **pair,
                        "candidate_minus_baseline": deltas, "winner": None})
    if len(thresholds) != 1:
        raise ValueError("All paired runs must share the same declared diagnostic threshold")
    result = {"protocol_version": "soc-paired-validation-dev-v1", "mode": "development",
              "status": "ml_complete_ranking_blocked" if all(r["coverage_complete"] for r in results) else "incomplete",
              "release_acceptance": False, "expected_N": len(ids), "seeds": seeds,
              "input_sha256": {name: hashes[name] for name in ("split_manifest.json", "validation_ids.csv", "validation_ground_truth.csv")},
              "experiment_sha256": digest(run_root / "experiment.json"), "producer_artifacts": report_pins,
              "identity_mapping": "record_id is offline evaluator identity only; no runtime event mapping asserted",
              "binary_prediction_source": "score >= producer reference_metrics.threshold; diagnostic, not serving output/policy",
              "ranking": {"status": "blocked", "K": None, "reasons": ["DEC04 N/K/policy not approved", "No full-cohort C priority export"]},
              "results": results, "final_test_read": False, "model_loaded": False,
              "source_sha256": {name: digest(Path(__file__).with_name(name)) for name in ("paired_validation.py", "cohorts.py")},
              "limitations": ["Artifact hashes establish integrity, not authenticity or independent training provenance approval.",
                              "Conditional metrics are diagnostic; deltas withheld if either coverage is incomplete.",
                              "No seed selection, final-test evaluation or release verdict."]}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("run-root", "dataset-root", "output"):
        p.add_argument("--" + name, required=True, type=Path)
    a = p.parse_args(argv)
    result = audit(a.run_root, a.dataset_root, a.output)
    print(json.dumps({"status": result["status"], "N": result["expected_N"], "seeds": result["seeds"]}))
    return 0 if result["status"] == "ml_complete_ranking_blocked" else 2


if __name__ == "__main__":
    raise SystemExit(main())
