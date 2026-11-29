"""Preflight B validation artifacts without models, training or final-test data."""
import argparse
import json
from pathlib import Path

from evaluation.paired_validation import ROLES, child, digest, json_file

DATASET_FILES = ("split_manifest.json", "validation_ids.csv", "validation_ground_truth.csv")


def inspect(run_root, dataset_root):
    roots = {"run": Path(run_root), "dataset": Path(dataset_root)}
    entries, dependencies = [], []

    def check(scope, name, expected=None):
        path = child(roots[scope], name)
        entry = {"scope": scope, "path": name, "status": "missing", "actual_sha256": None}
        if path.is_file():
            actual = digest(path)
            entry.update(actual_sha256=actual, status="present_unpinned" if expected is None else
                         "hash_match" if expected == actual else "hash_mismatch")
        entries.append(entry)
        return path if path.is_file() else None

    experiment_path = check("run", "experiment.json")
    experiment = json_file(experiment_path) if experiment_path else None
    if experiment is not None and not isinstance(experiment, dict):
        raise ValueError("Expected experiment object")
    hashes = experiment.get("input_file_sha256", {}) if isinstance(experiment, dict) else {}
    if not isinstance(hashes, dict):
        raise ValueError("Expected experiment input hash map")
    for name in DATASET_FILES:
        check("dataset", name, hashes.get(name))
    if experiment is None:
        dependencies.append("experiment_missing_cannot_enumerate_seeds_reports_or_scores")
    else:
        if experiment.get("dataset_version") != "2.0.0" or experiment.get("release_acceptance") is not False:
            raise ValueError("Expected B development dataset v2 experiment")
        seeds, records = experiment.get("seeds"), experiment.get("run_records")
        if (not isinstance(seeds, list) or not seeds or any(type(s) is not int for s in seeds)
                or len(set(seeds)) != len(seeds) or not isinstance(records, list)
                or any(not isinstance(r, dict) for r in records) or [r.get("seed") for r in records] != seeds):
            raise ValueError("Declared seeds and paired records must match exactly")
        for record in records:
            for role in ROLES:
                ref = record.get(role)
                if not isinstance(ref, dict):
                    raise ValueError("Missing paired producer reference")
                report_path = check("run", ref.get("report"), ref.get("report_sha256"))
                if report_path is None:
                    dependencies.append(f"{record['seed']}/{role}:report_missing_cannot_enumerate_scores")
                    continue
                report = json_file(report_path)
                if not isinstance(report, dict) or report.get("role") != role or report.get("seed") != record["seed"]:
                    raise ValueError("Producer role/seed mismatch")
                check("run", report.get("validation_scores_file"), report.get("validation_scores_sha256"))
    # The experiment itself is not externally authenticated; other inputs need
    # declared pins before A attempts the full membership/metrics audit.
    bad = [e for e in entries if e["status"] in {"missing", "hash_mismatch"}
           or e["status"] == "present_unpinned" and e["path"] != "experiment.json"]
    return {"protocol_version": "soc-validation-intake-dev-v1", "release_acceptance": False,
            "status": "blocked" if bad or dependencies else "ready_for_content_audit",
            "files": entries, "dependencies": dependencies,
            "counts": {s: sum(e["status"] == s for e in entries) for s in
                       ("missing", "hash_match", "hash_mismatch", "present_unpinned")},
            "final_test_read": False, "model_loaded": False,
            "limitations": ["Existence/hash checks are not membership, metric, model parity or provenance approval.",
                            "Run evaluation.paired_validation only after intake is ready; keep ranking blocked without C priority/DEC04.",
                            "No directories scanned; only experiment, declared reports/validation scores and three validation metadata files are read."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run-root", "dataset-root", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("Output exists; choose a new report")
    report = inspect(args.run_root, args.dataset_root)
    report["source_sha256"] = {n: digest(Path(__file__).with_name(n)) for n in ("artifact_intake.py", "paired_validation.py")}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"status": report["status"], "counts": report["counts"], "release_acceptance": False}))
    return 2 if report["status"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
