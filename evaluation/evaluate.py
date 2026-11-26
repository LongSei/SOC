"""CLI: python -m evaluation.evaluate --cohort ... --truth ... --observations ... --output ..."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

from evaluation.cohorts import evaluate


def read_input(path, *, truth=False):
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    if truth and path.suffix.lower() == ".csv":
        data = list(csv.DictReader(io.StringIO(text)))
        for row in data:
            if row.get("label") in {"0", "1"}:
                row["label"] = int(row["label"])
    elif path.suffix.lower() == ".jsonl":
        data = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        data = json.loads(text)
    return data, {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cohort", "truth", "observations", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("Output exists; use a new report path")
    inputs, hashes = {}, {}
    for name in ("cohort", "truth", "observations"):
        inputs[name], hashes[name] = read_input(getattr(args, name), truth=name == "truth")
    if not isinstance(inputs["cohort"], dict) or any(not isinstance(inputs[n], list) for n in ("truth", "observations")):
        parser.error("Cohort must be an object; truth and observations must be row arrays/JSONL/CSV truth")
    report = evaluate(inputs["cohort"], inputs["truth"], inputs["observations"])
    report["inputs"] = hashes
    report["evaluator_sources"] = {
        name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
        for name in ("evaluate.py", "cohorts.py")
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"status": report["status"], "counts": report["counts"], "release_acceptance": False}))
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
